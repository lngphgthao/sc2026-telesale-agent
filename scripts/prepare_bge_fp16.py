"""Save BGE-M3 as FP16 safetensors in .models/bge-m3-fp16 (about 1.1 GB, one time).

The downloaded checkpoint is a 2.3 GB FP32 pickle that has to be read into RAM before it can be
halved: loading it costs about 1.4 GB more memory in the running backend than the FP16 copy.

    python scripts/prepare_bge_fp16.py
"""
from pathlib import Path

import torch
from sentence_transformers import SentenceTransformer

target = Path(__file__).resolve().parents[1] / ".models" / "bge-m3-fp16"
SentenceTransformer("BAAI/bge-m3", device="cpu", model_kwargs={"torch_dtype": torch.float16}).save_pretrained(
    str(target), safe_serialization=True)
print(f"saved to {target}")
