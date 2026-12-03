import asyncio
from dataclasses import replace
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from vectoriis.modules.speech.streaming import recognizer as online
from vectoriis.modules.speech.streaming import finalizer as final


class Stream:
    def __init__(self): self.audio=[];self.finished=0
    def accept_waveform(self, rate, data): self.audio.append(np.array(data))
    def input_finished(self): self.finished+=1

class Model:
    def create_stream(self): self.stream=Stream();return self.stream
    def is_ready(self, stream): return False
    def get_result(self, stream): return 'hello'

def test_tail_snapshot_idempotence_and_input_validation(monkeypatch):
    model=Model();monkeypatch.setattr(online,'load_recognizer',lambda p:model)
    session=online.StreamingSession('unused')
    session.accept(np.ones(80,dtype='<f4').tobytes())
    assert session.finish()==session.finish()=='hello'
    assert session.samples==80 and len(session.audio_snapshot())==80
    assert len(model.stream.audio[-1])==16000 and model.stream.finished==1
    with pytest.raises(ValueError):session.accept(bytes(4))
    session.close();assert len(session.audio_snapshot())==0

@pytest.mark.parametrize('data',[b'',b'abc',np.array([np.nan],dtype='<f4').tobytes()])
def test_invalid_samples_do_not_enter_buffer(monkeypatch,data):
    monkeypatch.setattr(online,'load_recognizer',lambda p:Model())
    s=online.StreamingSession('unused')
    with pytest.raises(ValueError):s.accept(data)
    assert s.samples==0 and not len(s.audio_snapshot())

def test_timeout_keeps_native_slot_and_does_not_queue(monkeypatch,caplog):
    started=threading.Event();calls=[]
    def decode(*args):
        calls.append(1);started.set();time.sleep(2);raise RuntimeError('private payload')
    monkeypatch.setattr(final,'decode_offline',decode)
    f=final.OfflineFinalizer();f._model=object()
    cfg=replace(final.StreamSettings(),offline=True,raw_deadline_s=.12)
    async def check():
        first=await f.choose(np.ones(16),'fallback',time.perf_counter(),1,cfg)
        assert first['reason']=='timeout' and first['text']=='fallback'
        assert started.is_set()
        second=await f.choose(np.ones(16),'fallback',time.perf_counter(),1,cfg)
        assert second['reason']=='busy' and len(calls)==1
    try:asyncio.run(check())
    finally:f._executor.shutdown(wait=True)
    assert not f._pending
    assert 'private payload' not in caplog.text


def test_missing_model_fails_before_calling_native(tmp_path):
    with pytest.raises(FileNotFoundError):final.load_offline_recognizer(str(tmp_path))


def test_two_stops_never_create_a_native_queue(monkeypatch):
    started=threading.Event();release=threading.Event();calls=[]
    def decode(*args):calls.append(1);started.set();release.wait(2);return 'offline'
    monkeypatch.setattr(final,'decode_offline',decode)
    f=final.OfflineFinalizer();f._model=object();cfg=replace(final.StreamSettings(),offline=True)
    async def check():
        first=asyncio.create_task(f.choose(np.ones(16),'fallback',time.perf_counter(),2,cfg))
        while not started.is_set():await asyncio.sleep(.001)
        second=await f.choose(np.ones(16),'fallback',time.perf_counter(),2,cfg)
        assert second['reason']=='busy' and len(calls)==1
        release.set();assert (await first)['mode']=='d'
    try:asyncio.run(check())
    finally:release.set();f._executor.shutdown(wait=True)


def test_long_audio_never_calls_offline(monkeypatch):
    monkeypatch.setattr(final,'decode_offline',lambda *a:pytest.fail('long offline decode'))
    f=final.OfflineFinalizer();f._model=object()
    try:
        result=asyncio.run(f.choose(np.zeros(31*16000),'fallback',time.perf_counter(),1,replace(final.StreamSettings(),offline=True)))
        assert result['mode']=='a' and result['reason']=='long_audio'
    finally:f._executor.shutdown(wait=True)

@pytest.mark.parametrize('name,value',[('ASR_FINAL_MAX_CONCURRENCY','2'),('ASR_STREAM_MAX_SESSIONS','3'),('ASR_STREAM_TAIL_PAD_S','nan'),('ASR_FINAL_RAW_DEADLINE_MS','1000')])
def test_config_rejects_unsafe_limits(monkeypatch,name,value):
    monkeypatch.setenv(name,value)
    with pytest.raises(ValueError):final.StreamSettings.from_env()


@pytest.mark.parametrize('seconds,bucket',[(5,0),(15,1),(30,2)])
def test_slow_sample_expires_and_next_request_probes_at_600s(monkeypatch,seconds,bucket):
    now=[100.0];calls=[]
    monkeypatch.setattr(final,'time',SimpleNamespace(monotonic=lambda:now[0],perf_counter=time.perf_counter))
    monkeypatch.setattr(final,'decode_offline',lambda *args:calls.append(1) or 'recovered')
    f=final.OfflineFinalizer();f._model=object()
    f._history[bucket].append((now[0],1.134))
    cfg=replace(final.StreamSettings(),offline=True)
    audio=np.zeros(seconds*16000,dtype=np.float32)
    async def check():
        assert f.estimate(seconds,1)==pytest.approx(1.2474)
        assert (await f.choose(audio,'fallback',time.perf_counter(),1,cfg))['reason']=='budget'
        now[0]+=final.HISTORY_TTL_S-.001
        assert f.estimate(seconds,1)==pytest.approx(1.2474)
        now[0]+=.001
        assert f.estimate(seconds,1)==pytest.approx(.04+.026*seconds)
        result=await f.choose(audio,'fallback',time.perf_counter(),1,cfg)
        assert result['mode']=='d' and result['text']=='recovered' and calls==[1]
        assert f._history[bucket][0][0]==now[0]
    try:asyncio.run(check())
    finally:f._executor.shutdown(wait=True)


def test_many_normal_samples_and_one_slow_sample_do_not_block_probe(monkeypatch):
    monkeypatch.setattr(final,'time',SimpleNamespace(monotonic=lambda:100.0,perf_counter=time.perf_counter))
    monkeypatch.setattr(final,'decode_offline',lambda *args:'offline')
    f=final.OfflineFinalizer();f._model=object()
    f._history[2].extend([(100.0,.7)]*39+[(100.0,.84),(100.0,1.134)])
    try:
        assert f.estimate(30,1)==pytest.approx(.82)
        result=asyncio.run(f.choose(np.zeros(30*16000),'fallback',time.perf_counter(),1,replace(final.StreamSettings(),offline=True)))
        assert result['mode']=='d'
    finally:f._executor.shutdown(wait=True)


@pytest.mark.parametrize('seconds,bucket',[(5,0),(15,1),(30,2)])
@pytest.mark.parametrize('count',[1,21])
def test_expired_samples_are_removed_from_max_and_p95(monkeypatch,seconds,bucket,count):
    monkeypatch.setattr(final,'time',SimpleNamespace(monotonic=lambda:700.0,perf_counter=time.perf_counter))
    f=final.OfflineFinalizer()
    try:
        f._history[bucket].extend([(100.0,10.0)]*count+[(101.0,.1)])
        assert f.estimate(seconds,1)==pytest.approx(.04+.026*seconds)
        assert list(f._history[bucket])==[(101.0,.1)]
    finally:f._executor.shutdown(wait=True)


@pytest.mark.parametrize('seconds',[5,15,30])
@pytest.mark.parametrize('active',[1,2])
def test_empty_history_preserves_seed_and_concurrency_multiplier(seconds,active):
    f=final.OfflineFinalizer()
    try:assert f.estimate(seconds,active)==pytest.approx((1.25 if active>1 else 1)*(.04+.026*seconds))
    finally:f._executor.shutdown(wait=True)
