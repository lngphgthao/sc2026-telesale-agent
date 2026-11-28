"""Audio-only speech regions, overlapping voice evidence and bounded ASR chunks.

Thresholds are initial operating settings, not benchmark-derived guarantees.
No reference transcript, expected turn count or alternating-role rule is used.
"""
from __future__ import annotations

import numpy as np
import re
import unicodedata

SAME_VOICE_MAX_GAP = 0.5
# Y: selected on dev70 for post-decoder continuation only. Do not widen the
# pre-ASR region/window grouping above: it would change the audio ASR hears.
CONTINUATION_MAX_GAP = 0.6
SHORT_TURN_MAX_SECONDS = 1.5
SHORT_TURN_MIN_PAUSE = 0.12
SHORT_RESPONSES = frozenset({
    "ừ", "ừm", "vâng", "dạ", "đúng", "không", "ok", "ô kê",
    "đúng rồi", "dạ vâng", "dạ đúng", "dạ đúng rồi", "vâng ạ", "dạ không",
})


def mark_short_response(segment):
    """Match the whole response only; never split prefixes or infer a role."""
    text = unicodedata.normalize("NFC", segment.get("text", "")).casefold()
    text = " ".join(re.sub(r"[^\w\s]", " ", text).split())
    if (segment.get("short_turn_candidate") and text in SHORT_RESPONSES
            and segment.get("speech_evidence", {}).get("status") == "speech"):
        segment["protection_reason"] = "protected_short_response"
        segment["short_response_confirmed"] = True


def speech_evidence(audio, sample_rate, start, end, *, vad_supported=False):
    """Measure target audio only; padding must never justify a new turn.

    Low volume alone is not a rejection. Only a near-silent region without
    independent Silero support is rejected; weak supported speech is retained.
    """
    samples = np.asarray(audio[max(0, round(start*sample_rate)):round(end*sample_rate)])
    if not len(samples) or not np.any(samples):
        return dict(status="silent_audio", peak=0., rms=0.)
    peak = float(np.max(np.abs(samples)))
    rms = float(np.sqrt(np.mean(samples**2)))
    status = "near_silent_without_vad" if peak < .001 and rms < .0001 and not vad_supported else "speech"
    return dict(status=status, peak=peak, rms=rms, vad_supported=bool(vad_supported))


def continuation_decision(previous, following):
    """Reconsider pause boundaries after decoding, without inventing voice labels."""
    if previous.get("speaker_id") is None or previous.get("speaker_id") != following.get("speaker_id"):
        return False, "different_or_unknown_voice"
    if previous.get("short_response_confirmed") or following.get("short_response_confirmed"):
        return False, "confirmed_short_response"
    if following.get("boundary_reason") == "voice_evidence_change":
        return False, "voice_change_boundary"
    gap = following.get("speech_start", following["start"]) - previous.get("speech_end", previous["end"])
    if gap < 0 or gap >= .9:
        return False, "independent_speech_pause"
    left = previous.get("text", "").strip().casefold().rstrip(".,!? ")
    right = following.get("text", "").strip().casefold().rstrip(".,!? ")
    # Whole responses remain independent even if the acoustic confirmation was weak.
    if left in SHORT_RESPONSES or right in SHORT_RESPONSES:
        return False, "possible_short_response"
    # Narrow evidence of an unfinished phrase; complete sentences do not merge
    # solely because their voice labels happen to match.
    incomplete = (left in {"alo em", "a lô em", "em ơi"}
                  or right in {"em", "ạ", "nhé", "nha"}
                  or right.startswith(("để anh ", "để chị ", "chưa ", "anh vẫn ", "chị vẫn ", "chú vẫn ")))
    if gap <= CONTINUATION_MAX_GAP or incomplete:
        return True, "same_voice_continuation"
    return False, "pause_without_continuation_evidence"


def candidate_regions(vad_spans, speech, duration, *, audio=None, sample_rate=16000,
                      recover_reverb=True, recovery_filter=None):
    """Keep VAD regions and recover uncovered Reverb speech without bridging pauses."""
    covered = np.zeros(len(speech), dtype=bool)
    regions = [dict(s, boundary_reason="vad_pause") for s in vad_spans]
    for s in vad_spans:
        covered[int(s["start"] * 100):int(np.ceil(s["end"] * 100))] = True
    active = np.flatnonzero(speech & ~covered)
    if len(active) and recover_reverb:
        for group in np.split(active, np.flatnonzero(np.diff(active) > 1) + 1):
            if len(group) >= 10:
                regions.append(dict(start=group[0] / 100,
                                    end=min(duration, (group[-1] + 1) / 100),
                                    boundary_reason="reverb_only_speech"))
    if recovery_filter is not None:
        regions = recovery_filter(regions)
    merged = []
    for s in sorted(regions, key=lambda x: x["start"]):
        if merged and s["start"] <= merged[-1]["end"] + 0.05:
            merged[-1]["end"] = max(merged[-1]["end"], s["end"])
        else:
            merged.append(s.copy())
    if audio is not None:
        merged = split_internal_pauses(merged, speech, audio, sample_rate)
        for s in merged:
            s["vad_supported"] = any(min(s["end"],v["end"])-max(s["start"],v["start"]) >= .05 for v in vad_spans)
            evidence = speech_evidence(audio, sample_rate, s["start"], s["end"], vad_supported=s["vad_supported"])
            s["speech_evidence"] = evidence
            # Trim detector overshoot using relative energy, retaining weak speech.
            frame = max(1, round(sample_rate*.01))
            a, b = round(s["start"]*sample_rate), round(s["end"]*sample_rate)
            energies = np.array([np.sqrt(np.mean(audio[i:min(i+frame,b)]**2)) for i in range(a,b,frame)])
            active = np.flatnonzero(energies > max(1e-8, float(energies.max())*.02)) if len(energies) else []
            if len(active):
                s["speech_start"] = max(s["start"], (a+int(active[0])*frame)/sample_rate-.02)
                s["speech_end"] = min(s["end"], (a+(int(active[-1])+1)*frame)/sample_rate+.02)
    for i, s in enumerate(merged):
        s.update(region_id=i, pause_before_seconds=float(s["start"] - merged[i-1]["end"]) if i else None)
    return merged


def split_internal_pauses(regions, speech, audio, sample_rate):
    """Reject speech-detector bridges using sustained quiet audio, never GT.

    Require >=650 ms quiet when Reverb still reports speech, or >=350 ms
    when Reverb also reports silence. Short phoneme gaps cannot trigger cuts.
    Keep 40 ms of each silence edge, leaving a measurable gap for ASR padding.
    """
    frame = max(1, round(sample_rate * .01))
    rms = np.array([float(np.sqrt(np.mean(audio[i:i+frame] ** 2)))
                    for i in range(0, len(audio), frame)])
    output = []
    for region in regions:
        begin, end = int(np.ceil(region["start"]*100)), min(len(rms), int(region["end"]*100))
        local = rms[begin:end]
        if not len(local):
            output.append(region.copy())
            continue
        threshold = max(1e-5, min(.003, float(np.percentile(local, 75)) * .03))
        quiet = np.flatnonzero(local < threshold) + begin
        groups = np.split(quiet, np.flatnonzero(np.diff(quiet) > 1)+1) if len(quiet) else []
        left = region["start"]
        pending = {}
        for group in groups:
            a, b = float(group[0]/100), float((group[-1]+1)/100)
            reverb = speech[group[0]:group[-1]+1]
            corroborated = len(reverb) and float(reverb.mean()) < .5
            if b-a < (.35 if corroborated else .65):
                continue
            # Require actual above-threshold audio on both sides, not only silence.
            if (a-left < .12 or region["end"]-b < .12
                    or np.count_nonzero(rms[int(np.ceil(left*100)):group[0]] >= threshold) < 10
                    or np.count_nonzero(rms[group[-1]+1:end] >= threshold) < 10):
                continue
            reason = "energy_reverb_pause" if corroborated else "sustained_energy_pause"
            boundary = dict(start=a, end=b, reason=reason, rms_threshold=threshold)
            output.append(dict(region, **pending, start=left, end=a+.04,
                               boundary_lock_after=True, pause_evidence_after=boundary))
            left = b-.04
            pending = dict(boundary_lock_before=True, boundary_reason=reason,
                           pause_evidence_before=boundary)
        output.append(dict(region, **pending, start=left))
    return output


def voice_windows(regions, overlap, width=3.0, step=0.75):
    """Tail windows look backwards within their region; never isolate a tiny tail."""
    windows = []
    for region in regions:
        start, end = region["start"], region["end"]
        starts = [start]
        if end - start > width:
            starts = list(np.arange(start, end - width, step)) + [end - width]
        for left in sorted(set(starts)):
            right = min(end, left + width)
            mask = overlap[int(left * 100):int(np.ceil(right * 100))]
            windows.append(dict(start=float(left), end=float(right), region_id=region["region_id"],
                                overlap_fraction=float(mask.mean()) if len(mask) else 0.0))
    return windows


def conservative_labels(vectors, windows, cluster_labels, num_speakers):
    """Recheck every window against clean centers, including training windows."""
    if num_speakers == 1:
        return [0] * len(windows)
    centers = []
    for label in (0, 1):
        indexes = [i for i, w in enumerate(windows) if cluster_labels[i] == label
                   and w["end"] - w["start"] >= 1.5 and w["overlap_fraction"] < .1]
        if not indexes:
            return [None] * len(windows)
        center = np.mean(vectors[indexes], axis=0)
        centers.append(center / max(np.linalg.norm(center), 1e-12))
    if centers[0] @ centers[1] > .85:
        return [None] * len(windows)
    scores = vectors @ np.stack(centers).T
    return [int(np.argmax(row)) if max(row) >= .25 and abs(row[0]-row[1]) >= .08
            and w["overlap_fraction"] < .1 else None for row, w in zip(scores, windows)]


def region_turns(regions, windows, labels):
    """A switch needs two consecutive supporting windows; uncertainty stays explicit."""
    turns = []
    for region in regions:
        evidence = [(w, label) for w, label in zip(windows, labels)
                    if w["region_id"] == region["region_id"]]
        # Use window centers as acoustic change candidates, not window edges.
        runs = []
        for w, label in evidence:
            if runs and runs[-1]["label"] == label:
                runs[-1]["items"].append(w)
            else:
                runs.append(dict(label=label, items=[w]))
        for run in runs:
            if len(evidence) > 1 and len(run["items"]) < 2:
                run["label"] = None
        consolidated = []
        for run in runs:
            if consolidated and consolidated[-1]["label"] == run["label"]:
                consolidated[-1]["items"].extend(run["items"])
            else:
                consolidated.append(run)
        left = region["start"]
        for i, run in enumerate(consolidated):
            right = region["end"]
            if i + 1 < len(consolidated):
                last, following = run["items"][-1], consolidated[i+1]["items"][0]
                right = (last["start"] + last["end"] + following["start"] + following["end"]) / 4
            turns.append(dict(start=left, end=right, speaker_id=run["label"],
                              turn_group_id=len(turns), region_id=region["region_id"],
                              boundary_reason=region["boundary_reason"] if i == 0 else "voice_evidence_change",
                              voice_reason="acoustic_support" if run["label"] is not None else "insufficient_voice_evidence",
                              voice_evidence=[dict(w, speaker_id=run["label"]) for w in run["items"]],
                              boundary_lock_before=region.get("boundary_lock_before",False) if i == 0 else False,
                              boundary_lock_after=region.get("boundary_lock_after",False) if i+1 == len(consolidated) else False,
                              pause_evidence_before=region.get("pause_evidence_before") if i == 0 else None,
                              pause_evidence_after=region.get("pause_evidence_after") if i+1 == len(consolidated) else None,
                              speech_start=max(left, region.get("speech_start",left)),
                              speech_end=min(right, region.get("speech_end",right)),
                              speech_evidence=region.get("speech_evidence",{}),
                              vad_supported=region.get("vad_supported",False),
                              pause_before_seconds=region.get("pause_before_seconds") if i == 0 else 0.0))
            left = right
    # A real pause on each available side protects a whole short speech region.
    # A short tail inside a continuous region is deliberately not a candidate.
    for i, turn in enumerate(turns):
        region = next(r for r in regions if r["region_id"] == turn["region_id"])
        before = turn["start"] - turns[i-1]["end"] if i else float("inf")
        after = turns[i+1]["start"] - turn["end"] if i+1 < len(turns) else float("inf")
        turn["short_turn_candidate"] = bool(
            turn["start"] == region["start"] and turn["end"] == region["end"]
            and turn["end"] - turn["start"] <= SHORT_TURN_MAX_SECONDS
            and before >= SHORT_TURN_MIN_PAUSE and after >= SHORT_TURN_MIN_PAUSE)
        if turn["short_turn_candidate"]:
            turn["protection_reason"] = "isolated_short_speech_region"
    joined = []
    for turn in turns:
        previous = joined[-1] if joined else None
        if (previous and not turn.get("speech_evidence") and turn["speaker_id"] is not None
                and not previous.get("short_turn_candidate")
                and not turn.get("short_turn_candidate")
                and not previous.get("boundary_lock_after")
                and not turn.get("boundary_lock_before")
                and turn["speaker_id"] == previous["speaker_id"]
                and previous["region_id"] != turn["region_id"]
                and 0 <= turn["start"] - previous["end"] <= SAME_VOICE_MAX_GAP):
            previous["end"] = turn["end"]
            previous["boundary_lock_after"] = turn.get("boundary_lock_after",False)
            previous["pause_evidence_after"] = turn.get("pause_evidence_after")
            previous.setdefault("joined_regions", [previous["region_id"]]).append(turn["region_id"])
            previous["merge_reason"] = "same_voice_short_pause"
            previous["voice_evidence"].extend(turn["voice_evidence"])
        else:
            joined.append(turn)
    for i, turn in enumerate(joined):
        turn["turn_group_id"] = i
    return joined


def asr_chunks(turns, audio, sample_rate, max_seconds=15.0):
    """Bound model inputs; choose low-energy cuts and preserve parent turn identity."""
    chunks = []
    for turn in turns:
        first_chunk = len(chunks)
        left = turn["start"]
        while turn["end"] - left > max_seconds:
            limit = left + max_seconds
            candidates = np.arange(left + max_seconds * .65, limit, .02)
            energy = [float(np.mean(audio[int(t*sample_rate):int((t+.02)*sample_rate)] ** 2))
                      for t in candidates]
            cut = float(candidates[int(np.argmin(energy))]) if energy else limit
            chunks.append(dict(turn, start=left, end=cut, chunk_reason="model_length_low_energy_cut"))
            left = cut
        chunks.append(dict(turn, start=left, chunk_reason="region_remainder"))
        for index in range(first_chunk, len(chunks)):
            chunks[index]["boundary_lock_before"] = bool(turn.get("boundary_lock_before") and index == first_chunk)
            chunks[index]["boundary_lock_after"] = bool(turn.get("boundary_lock_after") and index == len(chunks)-1)
    return chunks


def refine_voice_boundaries(turns, audio, sample_rate):
    """Snap an internal change by <=80 ms only when a quiet frame is evidenced."""
    refined = [dict(t) for t in turns]
    for previous, following in zip(refined, refined[1:]):
        if (previous["region_id"] != following["region_id"]
                or abs(previous["end"] - following["start"]) > 1e-6):
            continue
        boundary = following["start"]
        left = max(previous["start"] + .05, boundary - .08)
        right = min(following["end"] - .05, boundary + .08)
        candidates = np.arange(left, right, .01)
        energy = [float(np.mean(audio[int(t*sample_rate):int((t+.01)*sample_rate)]**2))
                  for t in candidates]
        if energy and min(energy) < max(float(np.median(energy)) * .2, 1e-10):
            cut = float(candidates[int(np.argmin(energy))])
            previous["end"] = following["start"] = cut
            following["boundary_adjustment_seconds"] = cut - boundary
    return refined
