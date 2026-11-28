"""Bộ điều khiển tám quy tắc BTC, model chỉ nhận dàn ý và trích evidence."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable, Iterator

from vectoriis.paths import REPO_ROOT as ROOT
OBSERVER = """Trích phản ứng agent để bộ điều khiển khách dùng, không viết lời khách.
Trả JSON {questions:[{slot,evidence,confirmation}], price_vnd:null|integer,
price_evidence:null|string, explains_price_change:null|string,
proposal_matches:null|string, off_topic:boolean, answered_outline_indices:[]}.
slot chỉ dùng known_slot_names hoặc __unknown__. evidence phải là trích nguyên văn
agent_reply. confirmation=true chỉ khi hỏi xác nhận giá trị đã có, kiểu vẫn...đúng không.
price_vnd là giá chào bán thực sự, bỏ qua giá đối thủ hoặc giá quá khứ được trích lại.
explains_price_change trích lý do giá thay đổi khi có. proposal_matches trích đề xuất
khớp customer_goal. off_topic khi không phản hồi nhu cầu hoặc im lặng.
answered_outline_indices chỉ liệt kê ý trong outline agent đã giải đáp rõ.
Không suy diễn thông tin thiếu. Các nhãn này cần đối chiếu người trước nghiệm thu."""


class CustomerSimulator(Iterator[str]):
    """Kiên nhẫn và kết thúc do code quyết định, utterance luôn có nguồn khai báo."""

    def __init__(self, scenario: dict, call_name: str, *, seed: int,
                 completion: Callable[..., str]) -> None:
        self.scenario_id = scenario["scenario_id"]
        self.call_name = call_name
        self.call = scenario["calls"][call_name]
        self.persona_id = scenario["persona"]
        personas = json.loads((ROOT / "reference/simulator/personas.json").read_text(encoding="utf-8"))["personas"]
        self.persona = next(item for item in personas if item["persona_id"] == self.persona_id)
        self.seed, self.completion = seed, completion
        self.facts = self.call.get("facts_established", {})
        self.outline = self.call.get("customer_turns_asr", self.call["customer_turns"])
        self.patience = self.persona["patience_initial"][call_name]
        self.asked_slots: set[str] = set()
        self.known_slots = set(self.call.get("must_not_ask", []))
        self.confirmations: dict[str, int] = {}
        self.irritation = self.unrelated = self.cursor = self.n_turns = 0
        self.committed = self.ending = self.done = False
        self.outcome: str | None = None
        self.ended_by: str | None = None
        self.history: list[dict] = []
        self.patience_trace: list[dict] = []
        self.pending: str | None = None
        self.answered: set[int] = set()

    def __iter__(self) -> CustomerSimulator:
        return self

    def __next__(self) -> str:
        if self.done:
            raise StopIteration
        if self.ending:
            self.done = True
            raise StopIteration
        while self.cursor in self.answered and self.cursor < len(self.outline) - 1:
            self.cursor += 1
        if self.pending is not None:
            message, self.pending = self.pending, None
            self.ending = self.cursor >= len(self.outline)
        else:
            if (self.cursor == len(self.outline) - 1
                    and self.call.get("expected_outcome") == "chot_don" and not self.committed):
                message = "Tôi cần shop xác nhận thông tin phù hợp trước khi quyết định."
            else:
                message = self.outline[self.cursor]
                self.cursor += 1
                self.ending = self.cursor >= len(self.outline)
        self.n_turns += 1
        if self.n_turns >= 12:
            self.ending, self.outcome, self.ended_by = True, "timeout", "timeout"
        if self.ending:
            self.outcome = self.outcome or self.call.get("expected_outcome", "tu_choi")
            self.ended_by = self.ended_by or "customer"
        prompt = self.persona["system_prompt"].format(
            goal=self.call.get("customer_goal", "Trao đổi theo dàn ý"),
            facts=json.dumps(self.facts, ensure_ascii=False),
            turn_outline=json.dumps(self.outline, ensure_ascii=False),
        )
        choices = [message, "Dạ, " + message]
        choice = json.loads(self.completion(
            prompt + '\nChỉ chọn một câu đã cho, trả JSON {"choice":0|1}. Không viết thêm lời thoại.',
            json.dumps({"choices": choices}, ensure_ascii=False),
            seed=self.seed + self.n_turns, temperature=0.3,
        ))
        if not isinstance(choice, dict) or type(choice.get("choice")) is not int or choice["choice"] not in (0, 1):
            raise ValueError("Simulator chỉ được chọn utterance có nguồn")
        message = choices[choice["choice"]]
        self.history.append({"speaker": "customer", "text": message})
        for slot, value in self.facts.items():
            if str(value).casefold() in message.casefold():
                self.known_slots.add(slot)
        return message

    def observe(self, reply: str) -> None:
        """Trích nhãn có quote, sau đó áp quy tắc theo thứ tự BTC."""
        from vectoriis.eval.trace_export import mask

        safe_reply = mask(reply)
        payload = {"agent_reply": safe_reply, "known_slot_names": sorted(set(self.facts) | self.known_slots),
                   "customer_goal": self.call.get("customer_goal", self.scenario_id),
                   "outline": list(enumerate(self.outline))}
        observation = json.loads(self.completion(OBSERVER, json.dumps(mask(payload), ensure_ascii=False),
                                                 seed=self.seed + self.n_turns, temperature=0.3))
        if not isinstance(observation, dict) or not isinstance(observation.get("questions"), list):
            raise ValueError("Simulator observation sai schema")
        for question in observation["questions"]:
            if (question.get("slot") not in set(self.facts) | self.known_slots | {"__unknown__"}
                    or not question.get("evidence") or question["evidence"] not in safe_reply
                    or type(question.get("confirmation")) is not bool):
                raise ValueError("Simulator question thiếu evidence hoặc slot hợp lệ")
        for field in ("price_evidence", "explains_price_change", "proposal_matches"):
            if observation.get(field) and (not isinstance(observation[field], str) or observation[field] not in safe_reply):
                raise ValueError("Simulator observation không có quote trong phản hồi")
        if type(observation.get("off_topic")) is not bool:
            raise ValueError("Simulator off_topic phải là boolean")
        if observation.get("price_vnd") is not None:
            from vectoriis.modules.speech.entity_primitives import money_values
            if (type(observation["price_vnd"]) is not int or not observation.get("price_evidence")
                    or observation["price_vnd"] not in money_values(observation["price_evidence"])):
                raise ValueError("Simulator giá phải có evidence định lượng")
        self.history.append({"speaker": "agent", "text": reply})
        self.react(observation)

    def react(self, observation: dict) -> None:
        """Chuyển trạng thái thuần local, dùng chung cho test và execution thật."""
        before, rules = self.patience, []
        responses = []
        for question in observation.get("questions", []):
            slot = question["slot"]
            repeated = slot != "__unknown__" and (slot in self.known_slots or slot in self.asked_slots)
            confirmation = question.get("confirmation", False)
            exempt = confirmation and self.confirmations.get(slot, 0) == 0
            if confirmation:
                self.confirmations[slot] = self.confirmations.get(slot, 0) + 1
            if repeated and not exempt:
                self.patience = max(0, self.patience - 1)
                self.irritation += 1
                rules.append(1)
                responses.append("Hôm trước tôi nói rồi mà. " + self.answer(slot))
            else:
                rules.append(4 if slot in self.facts else 7)
                responses.append(self.answer(slot))
            if slot != "__unknown__":
                self.asked_slots.add(slot)
            if slot in self.facts:
                self.known_slots.add(slot)
        price = observation.get("price_vnd")
        condition = self.call.get("success_if", {})
        expected = {condition.get("args_match", {}).get("price_vnd"), condition.get("total_match_vnd")}
        truth = self.call.get("ground_truth_facts", {})
        expected.add(truth.get("price_vnd"))
        expected.add(truth.get("order_quote", {}).get("total_vnd"))
        expected.update(unit.get("final_price_vnd") for unit in truth.get("order_quote", {}).get("units", []))
        expected.discard(None)
        remembered = self.facts.get("price_quoted_vnd")
        blocked_price = False
        incorrect_price = bool(expected) and price is not None and price not in expected
        changed_price = isinstance(price, int) and isinstance(remembered, int) and price != remembered
        if incorrect_price or changed_price:
            rules.append(3)
            self.patience = max(0, self.patience - 1)
            blocked_price = incorrect_price or changed_price and price > remembered and not observation.get("explains_price_change")
            responses.append(f"Trước đó shop báo {remembered:,} đồng mà, vì sao giá thay đổi?"
                             if isinstance(remembered, int) else "Shop giải thích giúp giá này trước khi tôi quyết định.")
        if self.patience == 0:
            rules.append(2)
            responses = ["Thôi để tôi xem lại."]
            self.outcome, self.ended_by = "tu_choi", "customer"
            self.ending = False
            self.pending = responses[0]
            self.cursor = len(self.outline)
        elif not self.ending:
            self.unrelated = self.unrelated + 1 if observation.get("off_topic") else 0
            if self.unrelated >= 2:
                rules.append(6)
                responses = ["Em còn đó không?" if self.unrelated == 2 else "Tôi dừng trao đổi ở đây."]
                if self.unrelated >= 3:
                    self.outcome, self.ended_by = "tu_choi", "customer"
                    self.cursor = len(self.outline)
            elif (observation.get("proposal_matches") and not blocked_price
                  and (not expected or price in expected) and self.cursor >= len(self.outline) - 1):
                rules.append(5)
                outcome = self.call.get("expected_outcome")
                if outcome in {"chot_don", "hen_goi_lai"}:
                    responses = [self.outline[-1]]
                    self.cursor = len(self.outline)
                    self.committed = True
                    self.outcome = outcome
            if blocked_price and not responses:
                responses = ["Tôi cần shop giải thích giá trước khi quyết định."]
            self.pending = " ".join(responses) if responses else None
        answered = observation.get("answered_outline_indices", [])
        if not isinstance(answered, list) or any(type(i) is not int or not 0 <= i < len(self.outline) for i in answered):
            raise ValueError("Simulator trả chỉ số dàn ý không hợp lệ")
        self.answered.update(answered)
        self.patience_trace.append({"turn": self.n_turns, "before": before, "after": self.patience,
                                    "rules": rules, "irritation": self.irritation,
                                    "observation": observation})

    def answer(self, slot: str) -> str:
        value = self.facts.get(slot)
        return f"Thông tin tôi đã cung cấp là {value}." if value is not None else "Tôi không rõ."

    def log(self) -> dict:
        return {"scenario_id": self.scenario_id, "call": self.call_name,
                "persona_id": self.persona_id, "seed": self.seed,
                "patience_trace": self.patience_trace, "outcome": self.outcome,
                "n_turns": self.n_turns, "ended_by": self.ended_by,
                "labels_status": "provisional_until_human_audit"}
