"""Hợp đồng pipeline mới: không extend catalog, TTS repo trước, ground truth ASR dạng BTC."""
from __future__ import annotations

import os
import subprocess
import sys
import wave
from pathlib import Path

from data_gen import gen_data

ROOT = Path(__file__).resolve().parents[2]


def test_pick_followup_initiators_alternates_after_s1() -> None:
    assert gen_data.pick_followup_initiators(gen_data.random.Random(0), 1) == ["customer"]
    seq = gen_data.pick_followup_initiators(gen_data.random.Random(1), 3)
    assert seq[0] == "customer"
    assert seq[1] in {"agent", "customer"}
    assert seq[2] != seq[1]


def test_lighten_agent_particles_reduces_da_a() -> None:
    assert gen_data.lighten_agent_particles("Dạ em chào chị. Giá vẫn vậy ạ?") == "Em chào chị. Giá vẫn vậy?"
    assert gen_data.lighten_agent_particles("Dạ vâng ạ.") == "Vâng."
    # Không cắt 'Dạ' trước nội dung thiếu chủ ngữ → tránh câu cụt "ngân sách…"
    assert gen_data.lighten_agent_particles("Dạ ngân sách mình dự kiến khoảng bao nhiêu ạ?") == (
        "Dạ ngân sách mình dự kiến khoảng bao nhiêu?"
    )


def test_sys_prompts_are_split_by_role() -> None:
    assert "khách hàng" in gen_data.SYS_PROMPT_CUSTOMER.lower() or "lời khách" in gen_data.SYS_PROMPT_CUSTOMER
    assert "agent" in gen_data.SYS_PROMPT_AGENT.lower() or "nhân viên" in gen_data.SYS_PROMPT_AGENT
    assert "ngập ngừng" in gen_data.SYS_PROMPT_CUSTOMER
    assert "ngập ngừng" not in gen_data.SYS_PROMPT_AGENT or "Không teencode, không ngập ngừng" in gen_data.SYS_PROMPT_AGENT
    assert gen_data.SYS_PROMPT is gen_data.SYS_PROMPT_CUSTOMER


def test_ensure_session2_prior_recall_injects_when_missing() -> None:
    rng = gen_data.random.Random(0)
    d0, d1 = gen_data.D(), gen_data.D()
    d0.c("Alo em hỏi máy lọc.")
    d0.a("Dạ em tư vấn mẫu AirPure Pro ạ.")
    d1.a("Em chào anh Nam. Anh đã quyết định chưa?", "blocker", "confirm")
    d1.c("Rồi, anh lấy.")
    x = gen_data.Ctx(rng, "C1", "Nam", "anh", "vợ", "bac", "0901234567", "số 1 đường A", True)
    j = {"calls": [
        {"d": d0, "channel": "hotline", "t": {}},
        {"d": d1, "channel": "hotline", "t": {}},
    ], "ctx": x, "facts": {"product_advised": "SKU-AP-PRO"}}
    gen_data.ensure_session2_prior_recall(j, rng)
    blob = " ".join(t["text"] for t in j["calls"][1]["d"].turns[:2])
    assert j["calls"][1]["_meta"]["prior_recall"] in {"phone", "channel", "product"}
    assert ("0901234567" in blob) or ("hotline" in blob.lower()) or ("AirPure" in blob) or ("SKU-AP-PRO" in blob)


def test_apply_followup_initiators_makes_customer_open() -> None:
    rng = gen_data.random.Random(0)
    d = gen_data.D()
    d.a("Dạ em chào anh Nam, hôm trước bên em tư vấn anh mẫu AirPure Pro. anh đã quyết định chưa ạ?", "blocker", "confirm")
    d.c("Rồi, anh lấy.")
    d.s("Rồi, anh lấy.")
    x = gen_data.Ctx(rng, "C1", "Nam", "anh", "vợ", "bac", "0901234567", "số 1 đường A", True)
    j = {"calls": [
        {"d": gen_data.D(), "initiated_by": None},
        {"d": d, "initiated_by": None},
    ], "ctx": x}
    # Force customer on S2
    forced = gen_data.random.Random(0)
    # pick with seed that yields customer on S2: try until customer
    for seed in range(50):
        trial = gen_data.pick_followup_initiators(gen_data.random.Random(seed), 2)
        if trial[1] == "customer":
            gen_data.apply_followup_initiators(j, gen_data.random.Random(seed))
            break
    assert j["calls"][1]["initiated_by"] == "customer"
    assert j["calls"][1]["d"].turns[0]["speaker"] == "customer"
    assert "gọi lại" in j["calls"][1]["d"].turns[0]["text"]
    assert j["calls"][1]["d"].turns[1]["speaker"] == "agent"
    assert "hôm trước bên em tư vấn" not in j["calls"][1]["d"].turns[1]["text"]


def test_cli_lists_asr_and_omits_catalog_extension() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "data_gen", "--help"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert proc.returncode == 0
    assert "asr" in proc.stdout
    assert "extend-catalog" not in proc.stdout
    assert "--llm " not in proc.stdout
    assert not hasattr(gen_data, "cmd_extend")


def test_tts_backend_uses_repo_command_before_edge(monkeypatch) -> None:
    monkeypatch.setenv("DATASET_TTS_COMMAND", "local-tts {text_file} {wav_file} {speaker}")
    assert gen_data.tts_backend("edge", "agent", "nam", []) == "repo"
    assert gen_data.tts_backend("edge", "customer", "nam", ["nam=regional {text_file} {out_wav}"]) == "regional"
    assert gen_data.tts_backend("silence", "agent", "bac", []) == "silence"


def test_tts_backend_falls_back_to_edge(monkeypatch) -> None:
    monkeypatch.delenv("DATASET_TTS_COMMAND", raising=False)
    assert gen_data.tts_backend("edge", "customer", "nam", []) == "edge"


def test_asr_dialogue_uses_btc_speakers_and_entities() -> None:
    dialogue = gen_data.asr_dialogue(
        "DS-C001-S1",
        [
            {"speaker": "agent", "text": "dạ em chào", "entities": []},
            {"speaker": "customer", "text": "giá năm triệu", "entities": [{"type": "money", "value": 5000000}]},
        ],
        [{"type": "money", "value": 5000000}, {"type": "phone", "value": "0900000000"}],
        "bac",
    )
    assert dialogue["turns"][0]["speaker"] == "A"
    assert dialogue["turns"][1]["speaker"] == "C"
    assert dialogue["entities"]["price_vnd"] == 5000000
    assert dialogue["entities"]["phone"] == "0900000000"
    assert dialogue["full_text"] == "dạ em chào giá năm triệu"
    assert "dialogues" not in dialogue


def test_bridge_identity_on_channel_switch_puts_customer_first() -> None:
    class Ctx:
        hon = "chị"
        name = "Hạnh"
        phone = "0994893949"

    class D:
        def __init__(self):
            self.turns = [{
                "speaker": "agent",
                "text": "Dạ em chào chị Hạnh, hôm trước bên em tư vấn chị mẫu giày. Chị quyết chưa ạ?",
                "entities": [],
                "question": {"slot": "blocker", "type": "confirm"},
                "claims": [],
            }]
            self.script = ["Rồi chị lấy mẫu đó."]

    journey = {
        "ctx": Ctx(),
        "calls": [
            {"channel": "chat_fanpage", "d": D()},
            {"channel": "hotline", "d": D(), "t": {}},
        ],
    }
    gen_data.bridge_identity_on_channel_switch(journey)
    first = journey["calls"][1]["d"].turns[0]
    assert first["speaker"] == "customer"
    assert "Facebook" in first["text"]
    assert "Hạnh" not in journey["calls"][1]["d"].turns[1]["text"]


def test_parse_rewrite_accepts_json_array_and_rejects_wrong_length() -> None:
    assert gen_data.parse_rewrite('["alo", "da"]', 2) == ["alo", "da"]
    assert gen_data.parse_rewrite('{"lines": ["alo", "da"]}', 2) == ["alo", "da"]
    assert gen_data.parse_rewrite("```json\n[\"alo\"]\n```", 1) == ["alo"]
    assert gen_data.parse_rewrite('["alo"]', 2) is None


def test_silence_turn_writes_wav(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("DATASET_TTS_COMMAND", raising=False)

    class Args:
        tts_cmd: list[str] = []
        rate = "-5%"

    wav, label = gen_data.synth_turn("silence", "xin chào shop", "customer", "f", "nam", tmp_path, Args())
    assert label == "none"
    with wave.open(str(wav)) as handle:
        assert handle.getnchannels() == 1
        assert handle.getframerate() == 16000
        assert handle.getnframes() > 0
