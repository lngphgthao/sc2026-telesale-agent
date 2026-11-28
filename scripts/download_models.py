"""Download the pinned Hynt offline + Silero/Reverb/ERes2Net BTC bundle."""
import argparse
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'apps' / 'api' / 'src'))
from vectoriis.modules.speech.model_assets import INVENTORY, MODEL_ROOT, file_sha256, verified


def fetch(url: str, destination: Path) -> None:
    with urlopen(url, timeout=120) as source, destination.open('wb') as output:
        shutil.copyfileobj(source, output, length=4 * 1024 * 1024)


def install(asset: dict, root: Path) -> str:
    target = root / asset['path']
    if verified(target, asset):
        print(f"Verified, skip: {target} ({asset['bytes']:,} bytes)", flush=True)
        return 'verified_existing'
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"Download {asset['bytes']:,} extracted bytes: {asset['url']}", flush=True)
    # Temporary files stay on the target filesystem for atomic replacement.
    with tempfile.TemporaryDirectory(prefix='model-download-', dir=target.parent) as work:
        partial = Path(work) / 'model.partial'
        if 'member' in asset:
            archive = Path(work) / 'archive.tar.bz2'
            fetch(asset['url'], archive)
            if file_sha256(archive) != asset['archive_sha256']:
                raise ValueError('Archive SHA256 mismatch: ' + asset['url'])
            with tarfile.open(archive, 'r:bz2') as bundle:
                member = bundle.getmember(asset['member'])
                if not member.isfile() or member.size != asset['bytes']:
                    raise ValueError('Unexpected model archive member')
                stream = bundle.extractfile(member)
                if stream is None:
                    raise ValueError('Missing archive model')
                with stream, partial.open('wb') as output:
                    shutil.copyfileobj(stream, output)
        else:
            fetch(asset['url'], partial)
        # This release was reserialized with a different producer_version.
        # Accept only the two explicitly hashed exports, never arbitrary input.
        # Restore the deployed protobuf header; graph/tensor bytes are untouched.
        if not verified(partial, asset) and 'producer_version_normalization' in asset:
            rule = asset['producer_version_normalization']
            if (partial.stat().st_size != asset['download_bytes']
                    or file_sha256(partial) != asset['download_sha256']):
                raise ValueError('Unrecognized upstream model SHA256: ' + asset['path'])
            data = partial.read_bytes()
            prefix = bytes.fromhex(rule['source_prefix_hex'])
            if not data.startswith(prefix):
                raise ValueError('Unexpected ONNX producer metadata')
            partial.write_bytes(bytes.fromhex(rule['target_prefix_hex']) + data[len(prefix):])
            print('Normalized ONNX producer_version metadata only; verifying deployed SHA256.', flush=True)
        if not verified(partial, asset):
            raise ValueError('Model SHA256/size mismatch: ' + asset['path'])
        partial.replace(target)
    return 'downloaded'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=MODEL_ROOT)
    args = parser.parse_args(argv)
    print(f"Hynt {INVENTORY['repo']} @ {INVENTORY['revision']}")
    print(f"Total extracted model size: {INVENTORY['total_bytes']:,} bytes "
          f"({INVENTORY['total_bytes']/1024**2:.2f} MiB)")
    for asset in INVENTORY['files']:
        install(asset, args.output_dir.expanduser().resolve())
    print('All 7 files verified. No streaming model or system packages changed.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
