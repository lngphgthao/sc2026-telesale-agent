import pathlib,json,os,copy,sys,inspect,collections,time,argparse
import run_n1_dev as n1
b=n1.base;P=b.EXP;O=pathlib.Path(r'C:\Users\vyx\AppData\Local\Temp\sc2026-E-20261127')
def read(p):return json.loads(p.read_text(encoding='utf-8'))
def r1(segments):
 from src.asr.audio.role_inference import AGENT_CUE,CUSTOMER_CUE
 groups=collections.defaultdict(list);votes=collections.defaultdict(collections.Counter);evidence=[]
 for i,s in enumerate(segments):
  k=s.get('speaker_id');s.update(speaker=None,role_source='unknown')
  if k is not None:groups[k,s.get('turn_group_id',s.get('region_id',i))].append(s)
 for (k,g),ss in groups.items():
  text=' '.join(s['text'] for s in ss);a=bool(AGENT_CUE.search(text));c=bool(CUSTOMER_CUE.search(text));role='A' if a and not c else 'C' if c and not a else None
  if role:votes[k][role]+=1
  evidence.append(dict(cluster=k,group=g,A=a,C=c,vote=role))
 resolved={};conflict=False
 for k,v in votes.items():
  a,c=v['A'],v['C'];margin=abs(a-c)/(a+c)
  if not a or not c or (max(a,c)>=2 and margin>=1/3):resolved[k]='A' if a>c else 'C'
  else:conflict=True
 clusters={s['speaker_id'] for s in segments if s.get('speaker_id') is not None}
 collision=len(set(resolved.values()))!=len(resolved)
 if not conflict and not collision:
  if len(clusters)==2 and len(resolved)==1:resolved[next(iter(clusters-resolved.keys()))]='C' if next(iter(resolved.values()))=='A' else 'A'
  for s in segments:
   if s.get('speaker_id') in resolved:s.update(speaker=resolved[s['speaker_id']],role_source='R1_cluster_margin')
 return dict(groups=evidence,votes={str(k):dict(v) for k,v in votes.items()},conflict=conflict,collision=collision,resolved={} if conflict or collision else resolved)
def replay():
 out=O/'R1_dev';out.mkdir(exist_ok=False);allh={};logs={}
 for cid in read(P/'splits.json')['dev']:
  tr=read(P/'N1_dev_20261127/traces'/cid/'trace.json');segs=copy.deepcopy(tr['decoded_segments_before_merge']);start=time.perf_counter();log=r1(segs);elapsed=time.perf_counter()-start;h=read(P/'N1_dev_20261127/calls'/(cid+'.json'));original=copy.deepcopy(h)
  mapping={s['speaker_id']:(s.get('speaker'),s.get('role_source')) for s in segs if s.get('speaker_id') is not None}
  for t in h['turns']:
   role,source=mapping.get(t.get('speaker_id'),(None,'unknown'));t.update(speaker=role,role_source=source)
  # Do not rerun merge or extractor: role-only registered invariants.
  assert [(t['start'],t['end'],t['text'],t.get('entities')) for t in h['turns']]==[(t['start'],t['end'],t['text'],t.get('entities')) for t in original['turns']]
  h['R1_replay_seconds']=elapsed;h['timing_note']='archived parent wall time; role replay is not full timing';allh[cid]=h;logs[cid]=log;b.write(out/'calls'/(cid+'.json'),h)
 b.write(out/'hypotheses.json',allh);b.write(out/'role_votes.json',logs);b.write(out/'complete.json',{'calls':len(allh),'mode':'offline role replay, frozen turns/text/entities'})
def setup_u1():
 from src.asr.audio import speech_turns as st
 code=inspect.getsource(st.candidate_regions);assert 'active = np.flatnonzero(speech & ~covered)' in code
 code=code.replace('if len(active):','if len(active) and not U1_GATE():',1)
 scope=dict(st.__dict__);scope['U1_GATE']=lambda:os.getenv('U1_RECOVERY_GATE')=='1' and bool(b.ACTIVE and b.ACTIVE.trace.get('N1_policy',{}).get('adaptive_gate'))
 exec(compile(code,st.__file__,'exec'),scope);b.dia.candidate_regions=scope['candidate_regions']
def run(mode):
 assert mode in ['U1','P1','BTC_E0','BTC_N1']
 out=O/(mode+'_dev' if mode in ['U1','P1'] else mode);out.mkdir(exist_ok=False)
 split=read(P/'splits.json');refs=read(P/('btc_diagnostics' if mode.startswith('BTC') else 'dev')/'ground_truth.json')['dialogues'];b.DATES={g['id']:g.get('recorded_at') or g.get('call_date','2026-10-19')+'T00:00:00+07:00' for g in refs}
 if mode.startswith('BTC'):
  ids=[g['id'] for g in refs];original=b.transcribe_file
  def transcribe(audio,*args,**kwargs):return original(P/'btc_diagnostics/audio'/audio.name,*args,**kwargs)
  b.transcribe_file=transcribe
 else:ids=split['dev'] if mode=='P1' else [g['id'] for g in refs if g['noisy']]
 os.environ['N1_ADAPTIVE_VAD']='0' if mode=='BTC_E0' else '1'
 os.environ['U1_RECOVERY_GATE']='1' if mode=='U1' else '0'
 if mode=='U1':setup_u1()
 if mode=='P1':
  original=b.transcribe_file
  def transcribe(*args,**kwargs):kwargs['decode_padding_seconds']=.32;return original(*args,**kwargs)
  b.transcribe_file=transcribe
 h={}
 if mode=='U1':
  for g in refs:
   if not g['noisy']:h[g['id']]=read(P/'N1_dev_20261127/calls'/(g['id']+'.json'));b.write(out/'calls'/(g['id']+'.json'),h[g['id']])
 for i,cid in enumerate(ids,1):h[cid]=b.inference(cid,out,True);b.write(out/'progress.json',{'done':i,'n':len(ids)})
 b.write(out/'hypotheses.json',h);b.write(out/'complete.json',dict(calls=len(h),new_inferences=len(ids),mode=mode))
 b.write(out/'manifest.json',dict(mode=mode,parent='N1' if mode!='BTC_E0' else 'E0',runner_hash=b.sha(pathlib.Path(__file__)),criteria_hash=b.sha(P/'ACCEPTANCE_CRITERIA.json'),model=read(b.MODEL/'download-manifest.json')))
if __name__=='__main__':
 mode=sys.argv[1]
 if mode=='R1':replay()
 else:run(mode)
