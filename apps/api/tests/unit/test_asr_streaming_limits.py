import asyncio
from dataclasses import replace
import numpy as np
import pytest
import time
from vectoriis.api.routers import transcriptions as route
from vectoriis.modules.speech.streaming import recognizer


class Socket:
    headers={'origin':'http://localhost:3000'}
    query_params={}
    def __init__(self,messages=(),failure=False):
        self.messages=iter(messages);self.sent=[];self.codes=[];self.failure=failure;self.ready=asyncio.Event()
    async def accept(self):pass
    async def receive(self):
        if self.failure:raise RuntimeError('peer closed')
        return next(self.messages,{'type':'websocket.disconnect'})
    async def send_json(self,value):
        if self.failure and value['type']!='ready':raise RuntimeError('closed socket')
        self.sent.append(value)
        if value['type']=='ready':self.ready.set()
    async def close(self,code=1000):
        if self.failure:raise RuntimeError('already closed')
        self.codes.append(code)

class Session:
    instances=[]
    def __init__(self,*args):self.samples=0;self.closed=False;self.instances.append(self)
    def accept(self,data):
        if not np.isfinite(np.frombuffer(data,dtype='<f4')).all():raise ValueError('invalid')
        self.samples+=len(data)//4;return ''
    def finish(self):return 'test'
    def audio_snapshot(self):return np.zeros(self.samples,dtype=np.float32)
    def close(self):self.closed=True

@pytest.fixture
def setup(monkeypatch):
    from vectoriis.modules.speech import pipeline
    monkeypatch.setenv('ASR_STREAM_MODEL_DIR','unused');monkeypatch.setenv('BACKEND_INTERNAL_TOKEN','');monkeypatch.setenv('FRONTEND_ORIGIN','http://localhost:3000')
    monkeypatch.setattr(route,'SESSIONS',route.SessionQuota());monkeypatch.setattr(route,'STREAM_SETTINGS',route.StreamSettings())
    monkeypatch.setattr(recognizer,'StreamingSession',Session)
    monkeypatch.setattr(pipeline,'finalize_segments',lambda *args:{'text':'test'})
    return monkeypatch

@pytest.mark.parametrize('data,code',[(b'',1007),(b'abc',1007),(np.array([np.nan],dtype='<f4').tobytes(),1007),(bytes(64004),1009)])
def test_malformed_frames_rejected_without_quota_leak(setup,data,code):
    s=Socket([{'bytes':data}]);asyncio.run(route.stream_transcription(s))
    assert s.codes==[code] and route.SESSIONS.active==0 and Session.instances[-1].closed

def test_b2_closed_socket_does_not_raise_secondary_exception(setup):
    asyncio.run(route.stream_transcription(Socket(failure=True)))
    assert route.SESSIONS.active==0 and Session.instances[-1].closed

def test_third_session_is_rejected(setup):
    class Hold(Socket):
        async def receive(self):await asyncio.Event().wait()
    async def check():
        first,second=Hold(),Hold();tasks=[asyncio.create_task(route.stream_transcription(s)) for s in [first,second]]
        try:
            await asyncio.gather(first.ready.wait(),second.ready.wait())
            third=Socket();await route.stream_transcription(third)
            assert third.codes==[1013] and third.sent[0]['code']=='ASR_BUSY' and route.SESSIONS.active==2
        finally:
            for t in tasks:t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
        assert route.SESSIONS.active==0
    asyncio.run(check())

@pytest.mark.parametrize('jump,expected',[(21,'ASR_IDLE'),(181,'wall_limit')])
def test_idle_and_wall_use_original_deadlines(setup,jump,expected):
    now=[0.0];setup.setattr(route.time,'perf_counter',lambda:now[0])
    class Delayed(Socket):
        async def receive(self):
            if expected=='wall_limit':
                now[0]+=15  # Valid packets keep idle alive until the original wall deadline.
                return {'bytes':bytes(4)}
            now[0]+=jump
            raise asyncio.TimeoutError
    s=Delayed();asyncio.run(route.stream_transcription(s))
    assert any(m.get('code',m.get('fallback_reason'))==expected for m in s.sent)
    if expected=='wall_limit':
        assert next(m for m in s.sent if m['type']=='final')['message']=='Đã đạt giới hạn phiên. Bạn có thể bắt đầu lượt nói mới.'
    assert route.SESSIONS.active==0

def test_exact_audio_cap_finishes_without_artificial_duration(setup):
    s=Socket([{'bytes':bytes(64000)} for _ in range(120)])
    asyncio.run(route.stream_transcription(s))
    final=next(m for m in s.sent if m['type']=='final')
    assert final['duration_ms']==120000 and final['fallback_reason']=='audio_limit'
    assert final['message']=='Đã đạt giới hạn phiên. Bạn có thể bắt đầu lượt nói mới.'
    assert route.SESSIONS.active==0

def test_packet_crossing_audio_cap_rejected(setup):
    class Near(Session):
        def __init__(self,*args):super().__init__(*args);self.samples=16000*120-1
    setup.setattr(recognizer,'StreamingSession',Near)
    s=Socket([{'bytes':bytes(8)}]);asyncio.run(route.stream_transcription(s));assert s.codes==[1009]


def test_router_commits_fallback_once_while_two_second_job_retains_slot(setup):
    from vectoriis.modules.speech.streaming import finalizer
    calls=[]
    def slow(*args):calls.append(1);time.sleep(2);return 'late result'
    f=finalizer.OfflineFinalizer();f._model=object()
    setup.setattr(f,'warm',lambda *args:None)
    setup.setattr(finalizer,'decode_offline',slow)
    setup.setattr(route,'FINALIZER',f)
    setup.setattr(route,'STREAM_SETTINGS',replace(route.StreamSettings(),offline=True,raw_deadline_s=.12))
    async def check():
        one=Socket([{'bytes':bytes(4)},{'text':'stop'}]);start=time.perf_counter()
        await route.stream_transcription(one)
        assert time.perf_counter()-start<1
        finals=[m for m in one.sent if m['type']=='final']
        assert len(finals)==1 and finals[0]['fallback_reason']=='timeout'
        assert 'message' not in finals[0]
        two=Socket([{'bytes':bytes(4)},{'text':'stop'}]);await route.stream_transcription(two)
        assert next(m for m in two.sent if m['type']=='final')['fallback_reason']=='busy'
        await asyncio.sleep(2.05)
        assert len([m for m in one.sent if m['type']=='final'])==1 and len(calls)==1 and not f._pending
        assert route.SESSIONS.active==0
    try:asyncio.run(check())
    finally:f._executor.shutdown(wait=True)


@pytest.mark.parametrize('reason',['busy','budget','timeout','offline_error','empty','long_audio','model_unavailable','disabled','offline'])
def test_final_fallback_is_logged_without_ui_notice(setup,caplog,reason):
    mode='d' if reason=='offline' else 'a'
    async def choose(*args):
        return dict(text='raw',mode=mode,reason=reason,estimate_s=.1,offline_s=0)
    setup.setattr(route.FINALIZER,'choose',choose)
    session=Session();session.samples=16000
    socket=Socket();now=time.perf_counter()
    asyncio.run(route.finish_microphone(socket,session,route.StreamSettings(),now,'2026-12-02T00:00:00+07:00',now))
    event=next(m for m in socket.sent if m['type']=='final')
    assert 'message' not in event and event['text']=='test'
    assert event['mode']==mode and event['fallback_reason']==reason
    assert event['model']==('zipformer-30m-rnnt' if mode=='d' else 'zipformer-30m-rnnt-streaming')
    assert f'reason={reason}' in caplog.text and socket.codes==[1000]
