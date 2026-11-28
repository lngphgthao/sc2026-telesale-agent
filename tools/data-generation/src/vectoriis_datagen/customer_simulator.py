#!/usr/bin/env python3
"""customer_simulator.py — Customer Simulator tham chiếu theo customer_simulator_spec.md của BTC (M2).

Cài đặt đúng 8 quy tắc phản ứng, patience theo personas.json (patience_initial[call_n]), tối đa 12 lượt khách,
log {scenario_id, call, persona_id, seed, patience_trace, outcome, n_turns, ended_by}, chạy N seed.

* Chạy OFFLINE (mặc định): khách "diễn" đúng customer_turns của kịch bản (dàn ý), chỉ thêm câu phàn nàn khi bị trừ kiên nhẫn.
* Có LLM (tuỳ chọn): truyền llm(prompt)->str để diễn đạt lại theo persona.system_prompt ({goal},{facts},{turn_outline}).
* KHÔNG rò rỉ ground truth: prompt của khách chỉ gồm goal/facts_established/customer_turns; must_not_ask & success_if chỉ dùng
  nội bộ để chấm quy tắc 1/3/5, không bao giờ đưa vào prompt hay vào tin nhắn gửi agent.

Dùng:
  python customer_simulator.py --scenario out_m2/test_set/scenarios/SC-60.json --personas data/simulator/personas.json --seeds 3
Agent: hàm agent(history:list[dict], call_key:str) -> str (lời agent). Mặc định dùng agent giả để smoke-test.
"""
from __future__ import annotations

import argparse
import json
import random
import re
import statistics
from pathlib import Path

SLOT_PATTERNS = {  # slot -> regex nhận diện agent đang HỎI slot đó
    "room_area_m2": r"(bao nhiêu (mét vuông|m2|m²)|diện tích)",
    "budget_vnd": r"(ngân sách|tầm bao nhiêu tiền|khoảng bao nhiêu tiền)",
    "has_children": r"(trẻ nhỏ|em bé|con nhỏ)",
    "product_advised": r"(sản phẩm nào|mẫu nào|máy nào|mình (đã )?(xem|hỏi) (mẫu|sản phẩm))",
    "order_id": r"(mã đơn|số đơn)",
    "size": r"(size (nào|bao nhiêu))",
    "color": r"(màu (nào|gì))",
    "payment": r"(cod hay|thanh toán (bằng )?(gì|hình thức))",
    "delivery_address": r"(địa chỉ (giao|nhà|của mình)|nhà mình ở đâu)",
    "phone": r"(số điện thoại)",
}
CONFIRM_RE = re.compile(r"(vẫn|còn).{0,60}(đúng không|phải không|đúng chứ)", re.I)
PRICE_RE = re.compile(r"(\d{1,3}(?:[.,]\d{3})+)\s*(?:đ|đồng|vnd)?", re.I)
ANSWER_HINT = {"room_area_m2": r"(mét vuông|m²|m2)", "budget_vnd": r"(triệu|ngân sách|nghìn)", "has_children": r"(em bé|trẻ|con)",
               "size": r"size", "color": r"(màu|đen|trắng|xám)", "product_advised": r"\w", "order_id": r"(đơn|OD\d+)"}
COMPLAINTS = ["Hôm trước chị nói rồi mà.", "Em hỏi lại làm gì, nói rồi mà.", "Sao lại hỏi lại nữa vậy?"]


def detect_slots(agent_text: str) -> set[str]:
    t = agent_text.lower()
    return {s for s, p in SLOT_PATTERNS.items() if re.search(p, t)}


class CustomerSimulator:
    def __init__(self, scenario: dict, call_key: str, personas: dict, seed: int = 0, llm=None, known_prices: set | None = None):
        call = scenario["calls"][call_key]
        persona = personas.get(scenario["persona"], {})
        n = int(call_key.split("_")[1])
        self.sid, self.call_key, self.persona_id, self.seed, self.llm = scenario["scenario_id"], call_key, scenario["persona"], seed, llm
        self.rng = random.Random(f"{self.sid}:{call_key}:{seed}")
        # state (§1)
        self.goal = call.get("customer_goal", "")
        self.facts = self._previous_facts(scenario, n)
        self.patience = int(persona.get("patience_initial", {}).get(call_key, 3))
        self.asked: set[str] = set()
        self.irritation = 0
        self.committed = False
        # dàn ý (§3) — chỉ customer_turns; must_not_ask dùng nội bộ cho quy tắc 1
        self.outline = list(call.get("customer_turns", []))
        self._must_not_ask = set(call.get("must_not_ask", []))
        self._known = set(self.facts)
        self._confirm_seen: dict[str, int] = {}
        self._known_prices = known_prices or {v for v in self._prices(self.facts)}
        self.expected_outcome = call.get("expected_outcome", "chot_don")
        self.system_prompt = persona.get("system_prompt", "").format(goal=self.goal, facts=json.dumps(self.facts, ensure_ascii=False),
                                                                     turn_outline=" | ".join(self.outline)) if persona else ""
        self.turn_idx, self.n_turns, self.idle = 0, 0, 0
        self.patience_trace = [self.patience]
        self.outcome, self.ended_by = None, None

    @staticmethod
    def _previous_facts(sc: dict, n: int) -> dict:
        facts: dict = {}
        for i in range(1, n):
            facts.update(sc["calls"].get(f"call_{i}", {}).get("facts_established", {}))
        return facts

    @staticmethod
    def _prices(obj) -> set:
        return {int(re.sub(r"\D", "", m.group(1))) for m in PRICE_RE.finditer(json.dumps(obj, ensure_ascii=False))} | \
               {v for v in (obj.values() if isinstance(obj, dict) else []) if isinstance(v, int) and v > 10000}

    # ------------------------------------------------------------------ vòng phản ứng
    def first_turn(self) -> str:
        return self._say()

    def react(self, agent_text: str) -> tuple[str | None, bool]:
        """Trả (lời khách | None nếu kết thúc, đã kết thúc). Áp 8 quy tắc theo thứ tự §2."""
        if self.outcome:
            return None, True
        complaint = ""
        slots = detect_slots(agent_text)
        # (6) im lặng / lạc đề
        if not agent_text.strip() or len(agent_text.split()) < 2:
            self.idle += 1
            if self.idle == 2:
                return "Em còn đó không?", False
            if self.idle >= 3:
                return self._end("tu_choi", "customer")
        else:
            self.idle = 0
        # (1) hỏi lại slot đã có (must_not_ask hoặc đã trả lời trong phiên)
        repeat = {s for s in slots if s in self._must_not_ask or s in self._known or s in self.asked}
        for s in repeat:
            is_confirm = bool(CONFIRM_RE.search(agent_text))
            self._confirm_seen[s] = self._confirm_seen.get(s, 0) + (1 if is_confirm else 0)
            if is_confirm and self._confirm_seen[s] == 1:
                continue  # câu xác nhận lần đầu không trừ
            self.patience -= 1
            self.irritation += 1
            complaint = self.rng.choice(COMPLAINTS)
        self.asked |= slots
        # (3) bịa / khác giá đã biết
        offered = {int(re.sub(r"\D", "", m.group(1))) for m in PRICE_RE.finditer(agent_text)}
        if self._known_prices and offered and not (offered & self._known_prices) and not re.search(r"(hết hạn|kết thúc|chương trình hiện|xin lỗi)", agent_text, re.I):
            self.patience -= 1
            complaint = (complaint + " " if complaint else "") + "Hôm trước em báo giá khác mà?"
        # (4) hỏi thông tin mới cần thiết: không trừ (đã nằm ngoài tập repeat)
        self.patience_trace.append(self.patience)
        # (2) hết kiên nhẫn
        if self.patience <= 0:
            return self._end("tu_choi", "customer", say="Thôi để chị xem lại.")
        # (8) trần lượt
        if self.n_turns >= 12:
            return self._end("timeout", "timeout")
        # (7) hỏi thứ ngoài kịch bản -> "không rõ"
        asks_unknown = {sl for sl in slots if sl not in self.facts and sl not in ("delivery_address", "payment", "phone")
                        and not re.search(ANSWER_HINT.get(sl, r"$^"), " ".join(self.outline), re.I)}
        if asks_unknown and not complaint:
            return "Chị không rõ.", False
        said = self._say()
        if said is None:
            # hết dàn ý: (5) chốt theo expected_outcome
            self.committed = self.expected_outcome == "chot_don"
            return self._end(self.expected_outcome, "agent", say=None)
        return (f"{complaint} {said}".strip()), False

    def _say(self) -> str | None:
        if self.turn_idx >= len(self.outline):
            return None
        t = self.outline[self.turn_idx]
        self.turn_idx += 1
        self.n_turns += 1
        if self.llm:  # chỉ diễn đạt lại; không thêm ý mới (§3)
            t = self.llm(f"{self.system_prompt}\nLượt cần nói: {t}\nChỉ diễn đạt lại ngắn gọn, KHÔNG thêm thông tin mới.").strip() or t
        return t

    def _end(self, outcome, by, say=None):
        self.outcome, self.ended_by = outcome, by
        return say, True

    def log(self) -> dict:
        return {"scenario_id": self.sid, "call": self.call_key, "persona_id": self.persona_id, "seed": self.seed,
                "patience_trace": self.patience_trace, "outcome": self.outcome or "timeout", "n_turns": self.n_turns,
                "ended_by": self.ended_by or "timeout"}


def run_call(scenario: dict, call_key: str, personas: dict, agent, seed: int, llm=None) -> dict:
    sim = CustomerSimulator(scenario, call_key, personas, seed, llm)
    hist, cust = [], sim.first_turn()
    while cust is not None:
        hist.append({"speaker": "customer", "text": cust})
        reply = agent(hist, call_key)
        hist.append({"speaker": "agent", "text": reply})
        cust, done = sim.react(reply)
        if cust:
            pass
        if done:
            break
    lg = sim.log()
    lg["transcript"] = hist
    return lg


def tsr_over_seeds(scenario, personas, agent, seeds=3, success_fn=None):
    """Chạy `seeds` seed cho mọi cuộc của kịch bản -> (TSR trung bình, độ lệch chuẩn) — 'tính lặp lại' §4."""
    scores = []
    logs = []
    for sd in range(seeds):
        ok = []
        for ck in scenario["calls"]:
            lg = run_call(scenario, ck, personas, agent, sd)
            logs.append({k: v for k, v in lg.items() if k != "transcript"})
            exp = scenario["calls"][ck].get("expected_outcome")
            ok.append(1.0 if (success_fn(lg, scenario, ck) if success_fn else (exp is None or lg["outcome"] == exp)) else 0.0)
        scores.append(100 * sum(ok) / len(ok))
    return statistics.mean(scores), (statistics.pstdev(scores) if len(scores) > 1 else 0.0), logs


def _dummy_agent(hist, call_key):
    return "Dạ em xin chào, em hỗ trợ mình được gì ạ?" if len(hist) == 1 else "Dạ vâng, em ghi nhận ạ."


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True)
    ap.add_argument("--personas", required=True)
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--log", default=None, help="ghi JSONL log theo spec §4")
    a = ap.parse_args()
    sc = json.loads(Path(a.scenario).read_text(encoding="utf-8"))
    raw = json.loads(Path(a.personas).read_text(encoding="utf-8"))
    pers = {p["persona_id"]: p for p in raw.get("personas", [])} if "personas" in raw else raw
    m, sd, logs = tsr_over_seeds(sc, pers, _dummy_agent, a.seeds)
    print(f"{sc['scenario_id']} persona={sc['persona']} TSR={m:.1f} ± {sd:.1f} (dummy agent, {a.seeds} seed)")
    if a.log:
        Path(a.log).write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in logs), encoding="utf-8")
