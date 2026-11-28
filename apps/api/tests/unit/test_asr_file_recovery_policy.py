import ast
from pathlib import Path
import numpy as np
from vectoriis.modules.speech.audio import file_recovery_policy as policy
from vectoriis.modules.speech.audio.speech_turns import candidate_regions


def test_controller_is_registered_algorithm():
    root=Path(__file__).resolve().parents[4]
    old=ast.parse((root/'experiments/asr_K_20261127/bundle/run_n1_dev.py').read_text(encoding='utf-8'))
    new=ast.parse(Path(policy.__file__).read_text(encoding='utf-8'))
    functions=lambda tree:next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='controller')
    assert ast.dump(functions(old),include_attributes=False)==ast.dump(functions(new),include_attributes=False)


def test_call_state_resets_and_fallback_stays_original(monkeypatch):
    class Session:
        def __init__(self):self.i=0;self.starts=[]
        def run(self,outputs,inputs):
            if self.i%80==0:self.starts.append((inputs['h'].copy(),inputs['c'].copy()))
            j=self.i%80;self.i+=1
            return np.array([[.9 if 20<=j<60 else .3]],np.float32),np.ones((2,1,64),np.float32),np.ones((2,1,64),np.float32)
    session=Session();monkeypatch.setattr(policy,'_vad_session',lambda path:session)
    def original(*args,**kwargs):raise AssertionError('Adaptive gate should be active')
    audio=np.ones(80*512,np.float32)
    a,ga=policy.adaptive_regions(audio,16000,Path('model.onnx'),original)
    b,gb=policy.adaptive_regions(audio,16000,Path('model.onnx'),original)
    assert ga and gb and a==b and len(a)==1
    assert all(not h.any() and not c.any() for h,c in session.starts)
    class Quiet:
        def run(self,outputs,inputs):return np.array([[0.]],np.float32),inputs['h'],inputs['c']
    monkeypatch.setattr(policy,'_vad_session',lambda path:Quiet())
    sentinel=[dict(start=.1,end=.5)]
    out,gate=policy.adaptive_regions(audio,16000,Path('model.onnx'),lambda *a,**k:sentinel)
    assert not gate and out is sentinel


def test_recovery_argument_default_preserves_original_and_filter_is_opt_in():
    audio=np.ones(48000,np.float32);vad=[dict(start=0.,end=1.),dict(start=2.,end=3.)];speech=np.ones(300,bool)
    baseline=candidate_regions(vad,speech,3.,audio=audio)
    explicit=candidate_regions(vad,speech,3.,audio=audio,recover_reverb=True)
    gated=candidate_regions(vad,speech,3.,audio=audio,recover_reverb=False)
    assert baseline==explicit and len(baseline)==1 and len(gated)==2
