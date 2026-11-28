"""Pinned BTC model inventory. Importable using only the Python standard library."""
import hashlib
import json
from pathlib import Path

from vectoriis.paths import REPO_ROOT as ROOT

MODEL_ROOT = ROOT / '.models'
INVENTORY = json.loads(Path(__file__).with_name('model_assets.json').read_text(encoding='utf-8'))


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def verified(path: Path, asset: dict) -> bool:
    return (path.is_file() and path.stat().st_size == asset['bytes']
            and file_sha256(path) == asset['sha256'])


def verify_models(root: Path = MODEL_ROOT) -> dict:
    result = {}
    for asset in INVENTORY['files']:
        path = root / asset['path']
        if not verified(path, asset):
            raise ValueError(f'Missing/wrong model: {path}; run python scripts/download_models.py')
        result[asset['path']] = {'sha256': asset['sha256'], 'bytes': asset['bytes']}
    return result
