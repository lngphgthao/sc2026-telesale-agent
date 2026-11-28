"""U1/U3: chính sách vùng tiếng nói cho file hội thoại hai người.

U1 chọn vùng Silero từ xác suất toàn cuộc; U3 chỉ chặn cầu recovery
khi hai vùng kề cầu có bằng chứng khác giọng. Không dùng chữ, vai hay GT."""

import numpy as np
from functools import lru_cache
from pathlib import Path

# Đây là lớp nền khi chỉ bật recovery. Mặc định sản phẩm do pipeline chọn U3;
# SELECTED_POLICY không có nghĩa U1 là cấu hình mặc định của sản phẩm.
SELECTED_POLICY = 'U1'


def controller(probs, on, off, min_sil=0.2):
    # Hysteresis: ngưỡng vào/ra khác nhau tránh bật/tắt liên tục vì nhiễu.
    frames = []
    start = None
    silent = None
    for i, p in enumerate(probs):
        if start is None:
            if p >= on:
                start = i
                silent = None
            continue
        if p < off:
            if silent is None:
                silent = i
            if (i - silent + 1) * 0.032 >= min_sil:
                if (silent - start) * 0.032 >= 0.2:
                    frames.append((start * 512, silent * 512))
                start = None
                silent = None
        else:
            silent = None
        if start is not None and (i - start + 1) * 0.032 >= 30:
            frames.append((start * 512, (i + 1) * 512))
            start = None
            silent = None
    if start is not None:
        end = silent if silent is not None else len(probs)
        if (end - start) * 0.032 >= 0.2:
            frames.append((start * 512, end * 512))
    return frames

@lru_cache(maxsize=2)
def _vad_session(model_path):
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.inter_op_num_threads = 1
    return ort.InferenceSession(model_path, sess_options=options, providers=['CPUExecutionProvider'])

def adaptive_regions(
    audio, sample_rate, model_path, original, *, padding_seconds=0.0, num_threads=4
):
    session = _vad_session(str(Path(model_path).resolve()))
    # Trạng thái Silero được tạo mới cho từng cuộc; chỉ session model được cache.
    h = np.zeros((2, 1, 64), np.float32)
    c = h.copy()
    probs = []
    for i in range(0, len(audio), 512):
        chunk = audio[i:i + 512]
        chunk = np.pad(chunk, (0, 512 - len(chunk)))[None]
        p, h, c = session.run(None, {'x': chunk, 'h': h, 'c': c})
        probs.append(float(p[0, 0]))
    # Giữ nguyên các phân vị và ngưỡng đã đăng ký cho U1.
    q10, q90 = np.quantile(probs, [0.1, 0.9])
    gate = 0.12 <= q10 <= 0.6 and q90 >= 0.85
    on = float(np.clip(q10 + 0.35 * (q90 - q10), 0.25, 0.65))
    off = float(np.clip(q10 + 0.15 * (q90 - q10), 0.15, 0.5))
    # Không qua cổng thích nghi thì dùng cách cắt Silero ban đầu.
    if not gate:
        regions = original(audio, sample_rate, model_path, padding_seconds=padding_seconds)
    else:
        intervals = controller(probs, on, off)
        pad = round(padding_seconds * sample_rate)
        regions = [
            dict(
                start=max(0, a - pad) / sample_rate,
                end=min(len(audio), b + pad) / sample_rate,
            )
            for a, b in intervals
        ]
    return (regions, bool(gate))


NEARBY_GAP = 0.05

def filter_bridges(regions):
    vad = sorted(
        [(i, r) for i, r in enumerate(regions)
         if r.get('boundary_reason') != 'reverb_only_speech'],
        key=lambda x: x[1]['start'],
    )
    # Nhóm các vùng Silero nối sát nhau, rồi tìm chuỗi recovery bắc qua khe nghỉ.
    components = []
    for i, r in vad:
        if components and r['start'] <= components[-1]['end'] + NEARBY_GAP:
            components[-1]['end'] = max(components[-1]['end'], r['end'])
            components[-1]['indices'].append(i)
        else:
            components.append(dict(start=r['start'], end=r['end'], indices=[i]))
    recovery = sorted(
        [(i, r) for i, r in enumerate(regions)
         if r.get('boundary_reason') == 'reverb_only_speech'],
        key=lambda x: x[1]['start'],
    )
    blocked = set()
    bridges = []
    for left, right in zip(components, components[1:]):
        reach = left['end']
        path = []
        for i, r in recovery:
            if r['end'] <= left['end'] or r['start'] >= right['start']:
                continue
            if r['start'] > reach + NEARBY_GAP:
                break
            if r['end'] > reach:
                reach = r['end']
                path.append(i)
        if path and right['start'] <= reach + NEARBY_GAP:
            blocked.update(path)
            bridges.append(dict(
                left=left, right=right, recovery_indices=path,
                reason='recovery_chain_erases_original_Silero_gap_via_existing_50ms_union',
            ))
    return (
        [r for i, r in enumerate(regions) if i not in blocked],
        dict(
            components=components, bridges=bridges,
            blocked_indices=sorted(blocked),
            blocked_regions=[regions[i] for i in sorted(blocked)],
        ),
    )

def filter_recovery(
    regions, vad_spans, speech, overlap, duration, audio, sample_rate, models,
    num_speakers, cluster_embeddings,
):
    """U3 audio-only prepass, identical to the frozen sandbox eligibility rule.

    Unknown/same cluster keeps U1. The final diarizer still embeds/clusters
    the filtered regions; provisional vectors are not substituted for it.
    """
    import numpy as np
    from .speech_turns import candidate_regions, voice_windows, conservative_labels
    _, graph = filter_bridges(regions)
    bridges = graph['bridges']
    if not bridges:
        return regions
    # Prepass dùng vùng U1 chưa lọc để tạo bank giọng trước khi quyết định chặn cầu.
    # Không truyền recovery_filter ở đây, tránh đệ quy vào chính U3.
    pre_regions = candidate_regions(
        vad_spans, speech, duration, audio=audio, sample_rate=sample_rate
    )
    windows = voice_windows(pre_regions, overlap)
    if not windows:
        return regions
    bank = np.stack([
        models.embed(audio[round(w['start'] * sample_rate):round(w['end'] * sample_rate)])
        for w in windows
    ])
    banklabels = cluster_embeddings(bank, windows, num_speakers)
    # Query là nguyên vùng Silero ở hai đầu cầu, không kéo thêm lời người bên cạnh.
    ids = sorted(
        {q['left']['indices'][-1] for q in bridges}
        | {q['right']['indices'][0] for q in bridges}
    )
    queries, vectors = ([], [])
    for i in ids:
        region = regions[i]
        mask = overlap[int(region['start'] * 100):int(np.ceil(region['end'] * 100))]
        queries.append(dict(
            start=region['start'], end=region['end'],
            overlap_fraction=float(mask.mean()) if len(mask) else 0,
        ))
        vectors.append(models.embed(
            audio[round(region['start'] * sample_rate):round(region['end'] * sample_rate)]
        ))
    labels = conservative_labels(
        np.concatenate([bank, np.stack(vectors)]), windows + queries,
        banklabels + [None] * len(queries), num_speakers,
    )[len(bank):]
    # Chỉ chặn khi cả hai nhãn đều rõ và khác nhau; null/cùng giọng giữ U1.
    lookup = dict(zip(ids, labels))
    blocked = set()
    for bridge in bridges:
        left = lookup[bridge['left']['indices'][-1]]
        right = lookup[bridge['right']['indices'][0]]
        if left is not None and right is not None and (left != right):
            blocked.update(bridge['recovery_indices'])
    return [region for i, region in enumerate(regions) if i not in blocked]
