"""Hợp đồng pipeline mới: không extend catalog, TTS repo trước, ground truth ASR dạng BTC."""
from __future__ import annotations

import os
import subprocess
import sys
import wave
from pathlib import Path

from data_gen import gen_data

ROOT = Path(__file__).resolve().parents[2]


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
