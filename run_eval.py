"""Điểm vào theo hợp đồng BTC: `python run_eval.py --scenarios <dir> --config ... --out ...`.

Logic nằm ở `tools/evaluation` (package `vectoriis_eval`, cài bằng `pip install -e tools/evaluation`).
"""
import runpy

if __name__ == "__main__":
    runpy.run_module("vectoriis_eval.run_eval", run_name="__main__")
