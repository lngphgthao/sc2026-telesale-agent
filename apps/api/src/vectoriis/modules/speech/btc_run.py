"""One-step, offline BTC batch: python -m vectoriis.modules.speech.btc_run --help."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import date
import importlib.metadata
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
from time import perf_counter

from . import catalog
from .audio.vad import reuse_silero_detectors
from .audio.zipformer_engine import ZipFormerEngine, MODEL_REVISION
from .btc_export import export_hypotheses
from .model_assets import INVENTORY, MODEL_ROOT, ROOT, file_sha256, verify_models
from .pipeline import transcribe_file

SCORER_HASH = 'a99265d5a62d4da879b70cc899aac993f221042d4b3992b3394c708983247def'
CATALOG = ROOT / 'reference/catalog/products.json'


def iso_date(value: str) -> date:
    result = date.fromisoformat(value)
    if result.isoformat() != value:
        raise ValueError('Date must be YYYY-MM-DD')
    return result


def reference_date_from_gt(path: Path) -> str | None:
    """Read only a root reference_date string, skipping other JSON values.

    The scanner does not decode/store transcript/entity values. Full GT JSON
    is parsed only by the scoring phase after every inference attempt ends.
    """
    with path.open('r', encoding='utf-8-sig') as stream:
        def nonspace():
            c = stream.read(1)
            while c and c.isspace():
                c = stream.read(1)
            return c

        def string(keep=False):
            chars = ['"'] if keep else None
            escaped = False
            while True:
                c = stream.read(1)
                if not c:
                    raise ValueError('Truncated JSON string')
                if chars is not None:
                    chars.append(c)
                if escaped:
                    escaped = False
                elif c == '\\':
                    escaped = True
                elif c == '"':
                    return json.loads(''.join(chars)) if chars is not None else None

        def skip(c):
            if c == '"':
                string()
                return nonspace()
            if c in ('[', '{'):
                stack = [c]
                while stack:
                    c = stream.read(1)
                    if not c:
                        raise ValueError('Truncated GT JSON')
                    if c == '"':
                        string()
                    elif c in ('[', '{'):
                        stack.append(c)
                    elif c in (']', '}'):
                        opening = stack.pop()
                        if (opening, c) not in (('[', ']'), ('{', '}')):
                            raise ValueError('Invalid GT JSON nesting')
                return nonspace()
            while c and c not in (',', '}'):
                c = stream.read(1)
            return c

        if nonspace() != '{':
            raise ValueError('GT root must be an object')
        found = None
        seen = False
        token = nonspace()
        while token != '}':
            if token != '"':
                raise ValueError('Invalid GT object key')
            key = string(True)
            if nonspace() != ':':
                raise ValueError('Invalid GT object separator')
            first = nonspace()
            if key == 'reference_date':
                if seen:
                    raise ValueError('Duplicate GT reference_date')
                seen = True
                if first == '"':
                    found = string(True)
                    iso_date(found)
                elif first == 'n' and stream.read(3) == 'ull':
                    found = None
                else:
                    raise ValueError('GT reference_date must be a date string or null')
                token = nonspace()
            else:
                token = skip(first)
            if token == ',':
                token = nonspace()
            elif token != '}':
                raise ValueError('Invalid GT object delimiter')
        return found


def choose_reference_date(explicit: str | None, gt: Path | None) -> tuple[str, str, list[str]]:
    if explicit is not None:
        return iso_date(explicit).isoformat(), 'argument', []
    if gt is not None:
        value = reference_date_from_gt(gt)
        if value is not None:
            return value, 'gt.reference_date (metadata only)', []
    raise ValueError(
        'Thiếu reference_date: truyền --reference-date YYYY-MM-DD theo ngày BTC công bố.'
    )


def wav_files(folder: Path) -> list[Path]:
    files = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == '.wav'),
                   key=lambda p: p.name)
    if not files:
        raise ValueError(f'No WAV files: {folder}')
    ids = [p.stem for p in files]
    if len(set(ids)) != len(ids):
        raise ValueError('Duplicate call IDs from file stems')
    return files


def save(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


@contextmanager
def batch_environment():
    """Fixed handoff configuration, restored when used as a Python function."""
    settings = dict(ASR_QWEN_ENABLED='0', ASR_FILE_RECOVERY_ENABLED='1',
                    ASR_FILE_ACOUSTIC_GATE_ENABLED='1',
                    ASR_DIARIZATION_SEGMENTATION_MODEL=str(MODEL_ROOT/'speaker-diarization/sherpa-onnx-reverb-diarization-v1/model.onnx'),
                    ASR_DIARIZATION_EMBEDDING_MODEL=str(MODEL_ROOT/'speaker-diarization/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx'))
    old = {k: os.environ.get(k) for k in settings}
    products = tuple(json.loads(CATALOG.read_text(encoding='utf-8'))['products'])
    with catalog._lock:
        old_catalog = catalog._cached, catalog._expires_at
        catalog._cached, catalog._expires_at = products, float('inf')
    os.environ.update(settings)
    try:
        with reuse_silero_detectors():
            yield
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        with catalog._lock:
            catalog._cached, catalog._expires_at = old_catalog


def new_engine():
    return ZipFormerEngine(MODEL_ROOT/'zipformer-30m-rnnt', 4,
        segmentation_method='silero', vad_model_path=MODEL_ROOT/'silero-vad/silero_vad.onnx',
        enable_diarization=True, decoding_method='modified_beam_search',
        max_active_paths=4, decode_padding_seconds=.16)


def score_output(output: Path, gt: Path) -> dict:
    scorer = Path(__file__).with_name('reference_eval.py')
    if file_sha256(scorer) != SCORER_HASH:
        raise ValueError('Frozen BTC scorer hash mismatch')
    # This is the first FULL GT read. Inference has already finished for all files.
    reference = json.loads(gt.read_text(encoding='utf-8-sig'))
    target = output/'scoring'
    save(target/'ground_truth.json', reference)
    save(target/'hypotheses.json', json.loads((output/'hypotheses.json').read_text(encoding='utf-8')))
    result = runpy.run_path(str(scorer))['wer_cer'](str(target))
    save(output/'metrics.json', result)
    print('WER(%)  CER(%)  Entity-call(%)  Entity-turn(%)')
    print(f"{result['WER']:<7} {result['CER']:<7} {result['entity_accuracy']:<15} {result['entity_accuracy_per_turn']}")
    return result


def run_batch(audio_dir: Path, output: Path, reference_date: str | None = None,
              gt: Path | None = None) -> int:
    files = wav_files(audio_dir)
    if output.exists() and any(output.iterdir()):
        raise ValueError('Output directory must be new or empty; nothing is overwritten')
    chosen, source, warnings = choose_reference_date(reference_date, gt)
    output.mkdir(parents=True, exist_ok=True)
    print(f'Reference date: {chosen}; source: {source}')
    for warning in warnings:
        print('WARNING: '+warning, file=sys.stderr)
    try:
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT,
                                         stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    manifest = dict(commit=commit, model_repo=INVENTORY['repo'], model_revision=INVENTORY['revision'],
        reference_date=chosen, reference_date_source=source, warnings=warnings,
        config=dict(provider='cpu', U1=True, U3=True, segmentation='silero', threads=4,
                    decoding='modified_beam_search', beam=4, padding_seconds=.16,
                    post_ASR_gap=.6, Qwen=False, export='T3b raw+safe'),
        catalog=dict(path=str(CATALOG),sha256=file_sha256(CATALOG)), files=[],
        raw_schema='Full current pipeline output per file; empty BTC entry on failure',
        model_load_count=0, model_load_seconds=0., gt_full_read_after_inference=True)
    manifest['runtime'] = {name: importlib.metadata.version(name) for name in
                           ('sherpa-onnx', 'onnxruntime', 'numpy', 'soundfile')}
    manifest['source_sha256'] = {
        str(path.relative_to(ROOT)): file_sha256(path)
        for path in sorted(Path(__file__).parent.rglob('*.py'))
    }
    hypotheses = {}
    started = perf_counter()
    with batch_environment():
        engine = None
        load_error = None
        try:
            if MODEL_REVISION != INVENTORY['revision']:
                raise ValueError('Runtime and pinned Hynt revisions differ')
            manifest['model_files'] = verify_models()
            model_started = perf_counter()
            engine = new_engine()
            engine.load_model()
            manifest['model_load_count'] = 1
            manifest['model_load_seconds'] = perf_counter()-model_started
        except Exception as error:
            load_error = error
        for index, audio in enumerate(files, 1):
            cid = audio.stem
            entry = dict(id=cid, audio=str(audio.resolve()), status='error')
            file_started = perf_counter()
            full = None
            try:
                entry['audio_sha256'] = file_sha256(audio)
                if load_error is not None:
                    raise load_error
                full = transcribe_file(audio, cid, MODEL_ROOT/'zipformer-30m-rnnt',
                    recorded_at=chosen+'T00:00:00+07:00', num_threads=4,
                    segmentation_method='silero', vad_model_path=MODEL_ROOT/'silero-vad/silero_vad.onnx',
                    diarization=True, decoding_method='modified_beam_search',max_active_paths=4,
                    decode_padding_seconds=.16,asr_engine=engine)
                save(output/'raw'/(cid+'.json'), full)
                hypotheses[cid] = export_hypotheses({cid: full})[cid]
                entry.update(status='ok', phases=full.get('processing_phases_seconds',{}),
                             turns=len(hypotheses[cid]['turns']))
            except Exception as error:
                hypotheses[cid] = dict(text='', entities={}, turns=[])
                entry.update(error_type=type(error).__name__,error=str(error))
                if full is not None:
                    save(output/'raw'/(cid+'.json'),dict(full,batch_error=entry['error']))
                else:
                    save(output/'raw'/(cid+'.json'),dict(transcript_id=cid,**hypotheses[cid],error=entry['error']))
            entry['wall_seconds'] = perf_counter()-file_started
            manifest['files'].append(entry)
            save(output/'hypotheses.json', hypotheses)
            save(output/'run_manifest.json', manifest)
            print(f"[{index}/{len(files)}] {audio.name}: {entry['status']} ({entry['wall_seconds']:.3f}s)")
    manifest['inference_complete'] = True
    manifest['failed_files'] = sum(x['status']!='ok' for x in manifest['files'])
    exit_code = int(bool(manifest['failed_files']))
    if manifest['failed_files']:
        manifest['warnings'].append('Frozen turn accuracy omits empty turns; inspect failed-file coverage and exit code')
    if gt is not None:
        try:
            manifest['metrics'] = score_output(output, gt)
            if manifest['metrics']['n_dialogues'] != len(files):
                manifest['warnings'].append('GT/scored call coverage differs from the number of input WAV files')
        except Exception as error:
            manifest['scoring_error'] = str(error)
            exit_code = 1
    manifest.update(total_wall_seconds=perf_counter()-started,exit_code=exit_code)
    save(output/'run_manifest.json',manifest)
    return exit_code


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument('--audio-dir', type=Path, required=True)
    result.add_argument('--output', type=Path, required=True)
    result.add_argument('--reference-date', type=lambda s: iso_date(s).isoformat())
    result.add_argument('--gt', type=Path)
    return result


def main(argv=None) -> int:
    for stream in (sys.stdout,sys.stderr):
        if hasattr(stream,'reconfigure'):
            stream.reconfigure(encoding='utf-8')
    args = parser().parse_args(argv)
    try:
        return run_batch(args.audio_dir,args.output,args.reference_date,args.gt)
    except (ValueError,OSError) as error:
        print(f'ERROR: {error}',file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
