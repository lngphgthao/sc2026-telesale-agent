import pathlib,json,os
import run_E_candidates as c
from U3_runtime import install
b=c.b;P=b.EXP;E=pathlib.Path(r'C:\Users\vyx\AppData\Local\Temp\sc2026-E-20261127');F=E.parent/'sc2026-F-20261127';O=E.parent/'sc2026-I-20261127'
def rd(p):return json.loads(p.read_text(encoding='utf-8'))
def activate(mode):
 os.environ['N1_ADAPTIVE_VAD']='0' if mode=='E0' else '1';os.environ['U1_RECOVERY_GATE']='0' if mode=='E0' else '1';os.environ['U3_ACOUSTIC_RECOVERY_GATE']='1' if mode=='U3' else '0'
def check():
 old=rd(E/'FINAL_MANIFEST.json');spec=rd(O/'U3_SPEC.json');assert {str(p.relative_to(b.ROOT)):b.sha(p) for p in (b.ROOT/'backend/src/asr').rglob('*.py')}==old['source_hashes'];assert {n:b.sha(b.MODEL/n) for n in old['model_hashes']}==old['model_hashes'];assert b.sha(O.parent/'U3_runtime.py')==spec['runtime_code_sha256'];assert b.sha(P/'ACCEPTANCE_CRITERIA.json')==old['criteria_hash'];assert b.sha(b.dia.EMBEDDING_MODEL)==rd(O/'STEP1_COMPLETE.json')['model_sha256']
def main():
 check();install(b);refs=rd(P/'dev/ground_truth.json')['dialogues'];b.DATES={g['id']:rd(E/'controlled_dev/U1/calls'/(g['id']+'.json')).get('recorded_at') for g in refs}
 activate('U1');cid='DS-S038-S1';h=b.inference(cid,O/'U3_flag_off_check',True);eq=b.canonical(h)==b.canonical(rd(E/'controlled_dev/U1/calls'/(cid+'.json')));b.write(O/'U3_flag_off_equivalence.json',dict(call_id=cid,equal_U1_excluding_timing=eq));assert eq
 activate('U3');out=O/'U3_dev';assert not out.exists();out.mkdir();hy={};reuse={}
 for g in refs:
  if g['noisy']:
   cid=g['id'];tr=rd(E/'controlled_dev/U1/traces'/cid/'trace.json');assert tr['N1_policy']['adaptive_gate'];hy[cid]=rd(E/'controlled_dev/U1/calls'/(cid+'.json'));b.write(out/'calls'/(cid+'.json'),hy[cid]);reuse[cid]=str(E/'controlled_dev/U1/traces'/cid)
 ids=[g['id'] for g in refs if not g['noisy']];assert len(ids)==60
 for i,cid in enumerate(ids,1):hy[cid]=b.inference(cid,out,True);b.write(out/'progress.json',dict(completed=i,expected=60,last=cid))
 b.write(out/'hypotheses.json',hy);b.write(out/'complete.json',dict(calls=70,new_clean=60,reused_noisy=10));b.write(out/'reused_noisy_trace_sources.json',reuse)
 out=O/'BTC_U3';assert not out.exists();out.mkdir();original=b.transcribe_file
 def btc(audio,*args,**kw):return original(P/'btc_diagnostics/audio'/audio.name,*args,**kw)
 b.transcribe_file=btc;refs=rd(P/'btc_diagnostics/ground_truth.json')['dialogues'];b.DATES={g['id']:rd(F/'BTC_U1/calls'/(g['id']+'.json')).get('recorded_at') for g in refs};hy={}
 for g in refs:hy[g['id']]=b.inference(g['id'],out,True)
 b.write(out/'hypotheses.json',hy);b.write(out/'complete.json',dict(calls=4));check();b.write(O/'U3_INFERENCE_COMPLETE.json',dict(new_clean=60,new_BTC=4,no_test=True,source_unchanged=True,spec_commit='c8d0d98'))
if __name__=='__main__':main()
