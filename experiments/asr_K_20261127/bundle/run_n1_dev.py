"""Preregistered N1 sandbox. No ground-truth/noise labels in segmentation."""
import os,json,time,sys
from pathlib import Path
import numpy as np
import onnxruntime as ort
import run_e0_trace as base
EXP=base.EXP; OUT=Path(r'C:\Users\vyx\AppData\Local\Temp\sc2026-N1-dev-20261127')
SPEC=json.loads((EXP/'N1_SPEC.json').read_text(encoding='utf-8'))
original=base.dia.split_with_silero
session=None

def controller(probs,on,off,min_sil=.2):
    frames=[]; start=None; silent=None
    for i,p in enumerate(probs):
        if start is None:
            if p>=on:start=i;silent=None
            continue
        if p<off:
            if silent is None:silent=i
            if (i-silent+1)*.032>=min_sil:
                if (silent-start)*.032>=.2:frames.append((start*512,silent*512))
                start=None;silent=None
        else:silent=None
        if start is not None and (i-start+1)*.032>=30:
            frames.append((start*512,(i+1)*512));start=None;silent=None
    if start is not None:
        end=silent if silent is not None else len(probs)
        if (end-start)*.032>=.2:frames.append((start*512,end*512))
    return frames

def adaptive(audio,sample_rate,model_path,*,padding_seconds=.16):
    global session
    if os.environ.get('N1_ADAPTIVE_VAD','0')!='1':return original(audio,sample_rate,model_path,padding_seconds=padding_seconds)
    if session is None:
        options=ort.SessionOptions();options.intra_op_num_threads=4;options.inter_op_num_threads=1
        session=ort.InferenceSession(str(model_path),sess_options=options,providers=['CPUExecutionProvider'])
    h=np.zeros((2,1,64),np.float32);c=h.copy();probs=[]
    for i in range(0,len(audio),512):
        chunk=audio[i:i+512];chunk=np.pad(chunk,(0,512-len(chunk)))[None]
        p,h,c=session.run(None,{'x':chunk,'h':h,'c':c});probs.append(float(p[0,0]))
    q10,q90=np.quantile(probs,[.1,.9]);gate=.12<=q10<=.60 and q90>=.85
    on=float(np.clip(q10+.35*(q90-q10),.25,.65));off=float(np.clip(q10+.15*(q90-q10),.15,.50))
    if not gate:regions=original(audio,sample_rate,model_path,padding_seconds=padding_seconds)
    else:
        intervals=controller(probs,on,off);pad=round(padding_seconds*sample_rate)
        regions=[dict(start=max(0,a-pad)/sample_rate,end=min(len(audio),b+pad)/sample_rate) for a,b in intervals]
    if base.ACTIVE:
        base.ACTIVE.trace['N1_policy']={'q10':float(q10),'q90':float(q90),'adaptive_gate':bool(gate),'onset':on if gate else .25,'offset':off if gate else .25,'min_silence':.2 if gate else .35,'padding_seconds':padding_seconds}
        base.ACTIVE.arrays['silero_posterior']=np.asarray(probs)
        base.ACTIVE.trace['silero_regions']=regions
    return regions
base.dia.split_with_silero=adaptive

if __name__=='__main__':
    assert controller([0]*10,.5,.3)==[]
    assert len(controller([0]*5+[.9]*10+[0]*10,.5,.3))==1
    assert len(controller([.9]*10+[0]*10+[.9]*10,.5,.3))==2
    if OUT.exists():raise SystemExit('Output exists')
    old=json.loads((EXP/'E0_dev/manifest.json').read_text(encoding='utf-8'))
    sources={str(p.relative_to(base.ROOT)):base.sha(p) for p in (base.ROOT/'backend/src/asr').rglob('*.py')}
    assert sources==old['source_hashes'],'Project ASR differs from E0'
    ids=json.loads((EXP/'splits.json').read_text())['dev']
    refs=json.loads((EXP/'dev/ground_truth.json').read_text(encoding='utf-8'))['dialogues']
    base.DATES={d['id']:(d.get('recorded_at') or (d['call_date']+'T00:00:00+07:00' if d.get('call_date') else None)) for d in refs};del refs
    manifest={**old,'experiment':'N1 single adaptive Silero policy','spec':SPEC,'spec_sha256':base.sha(EXP/'N1_SPEC.json'),'criteria_sha256':base.sha(EXP/'ACCEPTANCE_CRITERIA.json'),'spec_commit':'764a04b','runner_sha256':base.sha(Path(__file__))}
    base.write(OUT/'manifest.json',manifest)
    # Verify feature-off equals stored E0 before enabling N1. No role/word references used.
    os.environ['N1_ADAPTIVE_VAD']='0';cid=old['pilot'][0]
    check=base.inference(cid,OUT/'flag_off_check',True)
    prior=json.loads((EXP/'E0_dev/calls'/(cid+'.json')).read_text(encoding='utf-8'))
    equal=base.canonical(check)==base.canonical(prior)
    base.write(OUT/'flag_off_equivalence.json',{'call_id':cid,'equal_to_E0_excluding_timing':equal})
    if not equal:raise SystemExit('Feature-off equivalence failed')
    os.environ['N1_ADAPTIVE_VAD']='1';allh={}
    for i,cid in enumerate(ids,1):
        allh[cid]=base.inference(cid,OUT,True)
        base.write(OUT/'progress.json',{'completed':i,'expected':len(ids),'last_call':cid})
    assert sources=={str(p.relative_to(base.ROOT)):base.sha(p) for p in (base.ROOT/'backend/src/asr').rglob('*.py')}
    base.write(OUT/'hypotheses.json',allh);base.write(OUT/'complete.json',{'calls':len(allh)})
