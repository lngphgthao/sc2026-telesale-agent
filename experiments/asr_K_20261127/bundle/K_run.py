"""K1 one-shot inference. GT is read only for ids/recording metadata, never boundaries/text."""
import pathlib,json,sys,os,subprocess
from I_run_U3 import b,activate,install
import run_E_candidates as c
D=pathlib.Path(__file__).resolve().parents[1]
def rd(p):return json.loads(p.read_text(encoding='utf-8'))
def main(mode,cohort):
 spec=rd(D/'SPEC.json');reg=rd(D/'REGISTRATION.json');P=pathlib.Path(spec['data_root']);root=b.ROOT
 assert mode in ['U1','U3','E0'];assert cohort in ['test','btc','dev']
 assert b.sha(P/'ACCEPTANCE_CRITERIA.json')==spec['criteria_sha256']
 for n,h in spec['model']['hashes'].items():assert b.sha(pathlib.Path(spec['model']['directory'])/n)==h
 assert {str(p.relative_to(root)):b.sha(p) for p in (root/'backend/src/asr').rglob('*.py')}==spec['source_hashes'],'Production changed before K1'
 b.MODEL=pathlib.Path(spec['model']['directory']);b.eng.MODEL_FILES=tuple(spec['model']['files']);install(b);activate(mode)
 source=P/spec['inputs'][cohort]['folder'];refs=rd(source/'ground_truth.json')['dialogues'];ids=[g['id'] for g in refs]
 b.DATES={g['id']:g.get('recorded_at') or (g.get('call_date','2026-10-19')+'T00:00:00+07:00') for g in refs};del refs
 original=b.transcribe_file
 def transcribe(audio,*args,**kw):return original(source/'audio'/audio.name,*args,**kw)
 b.transcribe_file=transcribe;out=D/'runs'/mode/cohort;out.mkdir(parents=True,exist_ok=True)
 assert not (out/'complete.json').exists(),'Already completed: refuse a second run'
 b.write(out/'manifest.json',dict(mode=mode,cohort=cohort,model=spec['model'],commit=reg['commit'],spec_sha256=b.sha(D/'SPEC.json'),source_hashes=spec['source_hashes']))
 hs={}
 for i,cid in enumerate(ids,1):
  assert b.sha(source/'audio'/(cid+'.wav'))==spec['inputs'][cohort]['audio'][cid]
  call=out/'calls'/(cid+'.json')
  if call.exists():
   assert (out/'traces'/cid/'trace.json').exists(),'Incomplete existing call: stop, do not repeat';hs[cid]=rd(call)
  else:hs[cid]=b.inference(cid,out,True)
  b.write(out/'progress.json',dict(done=i,total=len(ids),last=cid))
 b.write(out/'hypotheses.json',hs);b.write(out/'complete.json',dict(calls=len(hs),mode=mode,cohort=cohort,registration_commit=reg['commit']))
if __name__=='__main__':main(*sys.argv[1:])
