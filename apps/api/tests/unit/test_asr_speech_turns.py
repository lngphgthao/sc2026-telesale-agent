"""Functional checks only: no model inference or dataset evaluation."""
import numpy as np
import pytest

from vectoriis.modules.speech.audio.speech_turns import candidate_regions, voice_windows, region_turns, asr_chunks, conservative_labels, mark_short_response
from vectoriis.modules.speech.audio.diarization import merge_adjacent_voice_segments
from vectoriis.modules.speech.audio.speech_turns import speech_evidence, continuation_decision


def test_silence_gate_keeps_quiet_vad_supported_speech():
    assert speech_evidence(np.zeros(16000),16000,0,1)["status"] == "silent_audio"
    audio = np.ones(16000)*.00002
    assert speech_evidence(audio,16000,0,1)["status"] == "near_silent_without_vad"
    assert speech_evidence(audio,16000,0,1,vad_supported=True)["status"] == "speech"
    audio[:8000] = 0
    assert speech_evidence(audio,16000,0,.5,vad_supported=True)["status"] == "silent_audio"


def test_pause_reconsideration_preserves_reply_and_uses_speech_edges():
    left = dict(start=0,end=2,speech_end=1.2,speaker_id=0,text="alo em")
    right = dict(start=2.1,end=4,speech_start=2.3,speaker_id=0,text="anh hỏi mua máy")
    assert not continuation_decision(left,right)[0]  # true speech gap is 1.1 s
    left["speech_end"] = 1.7
    assert continuation_decision(left,right)[0]
    right.update(text="ừ",short_response_confirmed=True)
    assert not continuation_decision(left,right)[0]
    right.update(text="em",short_response_confirmed=False,speaker_id=None)
    assert not continuation_decision(left,right)[0]


def test_soft_pause_lock_can_merge_fragments_after_asr():
    parts = [dict(start=0,end=2,speaker_id=0,text="khoảng một triệu nha",confidence=.8,
                  turn_group_id=0,utterance_index=0,boundary_lock_after=True),
             dict(start=2.3,end=2.6,speaker_id=0,text="em",confidence=.8,
                  turn_group_id=1,utterance_index=1,boundary_lock_before=True,short_turn_candidate=True)]
    for p in parts:
        p.update(speech_evidence={"status":"speech"},speaker="C",role_source="test")
    result = merge_adjacent_voice_segments(parts)
    assert len(result) == 1
    assert result[0]["text"] == "khoảng một triệu nha em"


def test_tail_uses_full_backward_window_and_does_not_create_a_turn():
    regions = [dict(start=0., end=6.2, region_id=0, boundary_reason="vad_pause")]
    windows = voice_windows(regions, np.zeros(620))
    assert windows[-1]["start"] == pytest.approx(3.2)
    assert all(w["end"]-w["start"] == pytest.approx(3.) for w in windows)
    turns = region_turns(regions, windows, [0]*len(windows))
    assert len(turns) == 1 and turns[0]["end"] == 6.2


def test_isolated_short_unknown_survives_between_same_voice():
    regions = [dict(start=a, end=b, region_id=i, boundary_reason="vad_pause")
               for i, (a,b) in enumerate([(0,2), (3,3.3), (4.3,6.3)])]
    windows = voice_windows(regions, np.zeros(630))
    turns = region_turns(regions, windows, [0,None,0])
    assert [t["speaker_id"] for t in turns] == [0,None,0]
    assert turns[1]["end"]-turns[1]["start"] == pytest.approx(.3)


def test_uncovered_speech_is_retained_and_one_second_pause_stays():
    mask = np.zeros(400,dtype=bool)
    mask[0:100] = mask[200:230] = True
    regions = candidate_regions([dict(start=0.,end=1.)],mask,4.)
    assert len(regions) == 2
    assert regions[1]["pause_before_seconds"] == 1.
    assert regions[1]["boundary_reason"] == "reverb_only_speech"


def test_similar_centers_do_not_assert_two_voices():
    vectors = np.array([[1.,0.],[.999,.01]])
    windows = [dict(start=0,end=2,overlap_fraction=0)]*2
    assert conservative_labels(vectors,windows,[0,1],2) == [None,None]


def test_same_voice_short_pause_can_continue_but_one_second_stays_separate():
    regions = [dict(start=a,end=b,region_id=i,boundary_reason="vad_pause")
               for i,(a,b) in enumerate([(0,2),(2.4,4.4),(5.4,7.4)])]
    windows = voice_windows(regions,np.zeros(740))
    turns = region_turns(regions,windows,[0,0,0])
    assert [(t["start"],t["end"]) for t in turns] == [(0,4.4),(5.4,7.4)]
    assert turns[0]["merge_reason"] == "same_voice_short_pause"


def test_single_outlier_cannot_become_a_confident_switch():
    regions = [dict(start=0.,end=7.,region_id=0,boundary_reason="vad_pause")]
    windows = voice_windows(regions,np.zeros(700))
    labels = [0]*len(windows)
    labels[len(labels)//2] = 1
    assert all(t["speaker_id"] != 1 for t in region_turns(regions,windows,labels))


def test_length_chunks_rejoin_even_when_voice_unknown_but_not_across_missing_chunk():
    audio = np.ones(40*16000,dtype=np.float32)
    chunks = asr_chunks([dict(start=0.,end=40.,speaker_id=None,turn_group_id=0)],audio,16000)
    assert all(c["end"]-c["start"] <= 15. for c in chunks)
    parts = [dict(c,text="không",confidence=.8,speaker=None,role_source="unknown",utterance_index=i)
             for i,c in enumerate(chunks)]
    merged = merge_adjacent_voice_segments(parts)
    assert len(merged) == 1
    assert merged[0]["text"].split() == ["không"]*len(chunks)
    assert len(merge_adjacent_voice_segments([parts[0],parts[-1]])) == 2


@pytest.mark.parametrize("label", [0, None])
def test_short_reply_is_not_swallowed_by_matching_neighbors(label):
    regions = [dict(start=a,end=b,region_id=i,boundary_reason="vad_pause")
               for i,(a,b) in enumerate([(0,2),(2.3,2.6),(2.9,4.9)])]
    windows = voice_windows(regions,np.zeros(490))
    turns = region_turns(regions,windows,[0,label,0])
    assert len(turns) == 3
    assert turns[1]["short_turn_candidate"]
    assert turns[1]["speaker_id"] == label
    parts = [dict(t,text=text,confidence=.8,speaker=None,role_source="unknown",utterance_index=i)
             for i,(t,text) in enumerate(zip(turns,["anh lấy nhé", "Ừ!", "dạ em lên đơn"]))]
    for part in parts:
        part["speech_evidence"] = {"status": "speech"}
        mark_short_response(part)
    merged = merge_adjacent_voice_segments(parts)
    assert len(merged) == 3
    assert merged[1]["protection_reason"] == "protected_short_response"
    assert merged[1]["text"] == "Ừ!"


@pytest.mark.parametrize("gap,expected", [(.5,1),(.51,2),(.6,2)])
def test_merge_limit_is_half_a_second(gap,expected):
    regions = [dict(start=a,end=b,region_id=i,boundary_reason="vad_pause")
               for i,(a,b) in enumerate([(0,2),(2+gap,4+gap)])]
    windows = voice_windows(regions,np.zeros(500))
    assert len(region_turns(regions,windows,[0,0])) == expected


def test_reply_prefix_is_not_a_whole_short_response():
    part = dict(text="dạ bên em còn hàng",short_turn_candidate=True,speaker_id=None)
    mark_short_response(part)
    assert "protection_reason" not in part
    assert part["text"] == "dạ bên em còn hàng"
    assert part["speaker_id"] is None
    standalone = dict(text="ừ",short_turn_candidate=False)
    mark_short_response(standalone)
    assert "protection_reason" not in standalone


def test_reverb_bridge_cannot_swallow_short_response():
    audio = np.zeros(7*16000,dtype=np.float32)
    for a,b in [(0,2),(3,3.3),(4.4,7)]:
        audio[int(a*16000):int(b*16000)] = .1
    regions = candidate_regions([dict(start=0,end=2),dict(start=3,end=3.3),dict(start=4.4,end=7)],
                                np.ones(700,dtype=bool),7,audio=audio)
    assert len(regions) == 3
    windows = voice_windows(regions,np.zeros(700))
    turns = region_turns(regions,windows,[0]*len(windows))
    assert len(turns) == 3
    assert turns[1]["short_turn_candidate"]
    assert turns[1]["boundary_lock_before"] and turns[1]["boundary_lock_after"]


def test_short_hesitation_and_leading_reply_do_not_force_split():
    audio = np.ones(6*16000,dtype=np.float32)*.1
    audio[2*16000:int(2.2*16000)] = 0
    regions = candidate_regions([dict(start=0,end=6)],np.ones(600,dtype=bool),6,audio=audio)
    assert len(regions) == 1


def test_locked_parent_chunks_can_rejoin_inside_parent():
    chunks = asr_chunks([dict(start=0.,end=35.,speaker_id=None,turn_group_id=0,
                             boundary_lock_before=True,boundary_lock_after=True)],np.ones(560000),16000)
    parts = [dict(c,text="lời",confidence=.8,speaker=None,role_source="unknown",utterance_index=i)
             for i,c in enumerate(chunks)]
    assert len(merge_adjacent_voice_segments(parts)) == 1
