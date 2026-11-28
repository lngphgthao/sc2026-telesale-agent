"""U3 must preserve U1 unless existing acoustic rules identify different voices."""
import ast
from pathlib import Path

import numpy as np
import pytest

from vectoriis.modules.speech.audio import file_recovery_policy as policy
from vectoriis.modules.speech.audio import speech_turns


def bridge():
    return [dict(start=0., end=2., boundary_reason='vad_pause'),
            dict(start=3., end=5., boundary_reason='vad_pause'),
            dict(start=2., end=3., boundary_reason='reverb_only_speech')]


def test_registered_bridge_geometry_is_unchanged():
    root=Path(__file__).resolve().parents[4]
    old=ast.parse((root/'experiments/asr_K_20261127/bundle/u2_bridge.py').read_text(encoding='utf-8'))
    new=ast.parse(Path(policy.__file__).read_text(encoding='utf-8'))
    fn=lambda t:next(n for n in t.body if isinstance(n,ast.FunctionDef) and n.name=='filter_bridges')
    assert ast.dump(fn(old),include_attributes=False)==ast.dump(fn(new),include_attributes=False)


@pytest.mark.parametrize('query_labels,expected_count', [([0,1],2),([0,0],3),([None,1],3),([0,None],3)])
def test_only_confident_different_voices_block_recovery(monkeypatch,query_labels,expected_count):
    monkeypatch.setattr(speech_turns,'candidate_regions',lambda *a,**kw:[dict(start=0.,end=5.)])
    windows=[dict(start=0.,end=2.,overlap_fraction=0),dict(start=3.,end=5.,overlap_fraction=0)]
    monkeypatch.setattr(speech_turns,'voice_windows',lambda *a:windows)
    monkeypatch.setattr(speech_turns,'conservative_labels',lambda vectors,spans,labels,n:[0,1]+query_labels)
    class Models:
        def embed(self,a):return np.array([1.,0.])
    regions=bridge()
    result=policy.filter_recovery(regions,[],np.ones(500,bool),np.zeros(500,bool),5.,np.ones(80000),16000,Models(),2,lambda *a:[0,1])
    assert len(result)==expected_count
    assert regions==bridge()  # no in-place mutation of the U1 evidence


def test_no_bridge_skips_embedding():
    class Models:
        def embed(self,a):raise AssertionError('No bridge must take the U1 fast path')
    regions=bridge()[:2]
    assert policy.filter_recovery(regions,[],None,None,5.,None,16000,Models(),2,None) is regions


def test_old_acoustic_import_uses_the_same_implementation():
    from vectoriis.modules.speech.audio import acoustic_recovery_policy as compatibility
    assert compatibility.filter_recovery is policy.filter_recovery
    assert compatibility.filter_bridges is policy.filter_bridges


@pytest.mark.parametrize('master,acoustic,diarization,customer,expected',[
    ('0','0',True,False,None),('0','1',True,False,None),
    ('1','0',True,False,'U1'),('1','1',True,False,'U3'),
    ('1','1',False,False,None),('1','1',True,True,None),
    (None,None,True,False,'U3'),(None,None,False,False,None),
    (None,None,True,True,None),
])
def test_file_flag_matrix_never_changes_single_customer_or_disabled_path(monkeypatch,tmp_path,master,acoustic,diarization,customer,expected):
    from vectoriis.modules.speech import pipeline
    seen=[]
    class StopAfterPolicy(Exception):pass
    class Engine:
        def __init__(self,*a,**kw):self.file_recovery_policy=None
        def load_model(self):
            seen.append(self.file_recovery_policy)
            raise StopAfterPolicy
    for name,value in [('ASR_FILE_RECOVERY_ENABLED',master),('ASR_FILE_ACOUSTIC_GATE_ENABLED',acoustic)]:
        if value is None:monkeypatch.delenv(name,raising=False)
        else:monkeypatch.setenv(name,value)
    monkeypatch.setattr(pipeline,'ZipFormerEngine',Engine)
    monkeypatch.setattr(pipeline,'preprocess_audio',lambda audio,target,**kw:target)
    monkeypatch.setattr(pipeline.sf,'info',lambda path:type('Info',(),{'duration':1.})())
    with pytest.raises(StopAfterPolicy):
        pipeline.transcribe_file(tmp_path/'a.wav','demo',tmp_path,diarization=diarization,single_speaker_customer=customer)
    assert seen==[expected]


@pytest.mark.parametrize('extra,expected', [([],True),(['--no-diarization'],False)])
def test_cli_enables_call_diarization_by_default_and_allows_explicit_disable(monkeypatch,tmp_path,extra,expected):
    import sys
    from vectoriis.modules.speech import __main__ as cli
    seen={}
    def transcribe(*args,**kwargs):seen.update(kwargs);return {}
    monkeypatch.setattr(sys,'argv',['asr','a.wav','--call-id','demo','--model-dir',str(tmp_path),'--output-dir',str(tmp_path)]+extra)
    monkeypatch.setattr('vectoriis.settings.load_env_files',lambda:None)
    monkeypatch.setattr(cli,'transcribe_file',transcribe)
    monkeypatch.setattr(cli,'write_hypothesis',lambda *args:[])
    cli.main()
    assert seen['diarization'] is expected
    assert seen['segmentation_method']=='silero'
