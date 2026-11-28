"""Owner-amended controlled timing: CPU-only validity sealed before ratios."""
import pathlib,sys,json,os,time,subprocess,threading,statistics,hashlib,contextlib
R=pathlib.Path(__file__).resolve().parents[2];D=pathlib.Path(__file__).resolve().parent;K=R/'experiments/asr_K_20261127';O=D/'N1a_timing'
def rd(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,x):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def worker():
 sys.path.insert(0,str(K/'frozen_backend'));import src.asr.audio.diarization
 sys.path.insert(0,str(K/'bundle'));from I_run_U3 import b,activate,install
 from K_equivalence import sha as semantic_sha
 spec=rd(D/'N1a_SPEC.json');oldspec=rd(D/'N1_SPEC.json')
 assert {str(p.relative_to(R)):sha(p) for p in (R/'backend/src/asr').rglob('*.py')}==oldspec['source_hashes']
 for n,h in oldspec['model']['hashes'].items():assert sha(pathlib.Path(oldspec['model']['directory'])/n)==h
 for n,h in oldspec['algorithm_hashes'].items():assert sha(K/'bundle'/n)==h
 assert sha(pathlib.Path(oldspec['data_root'])/'ACCEPTANCE_CRITERIA.json')==oldspec['criteria_sha256']
 b.MODEL=pathlib.Path(oldspec['model']['directory']);b.eng.MODEL_FILES=tuple(oldspec['model']['files']);b.dia.SEGMENTATION_MODEL=R/'.models/speaker-diarization/sherpa-onnx-reverb-diarization-v1/model.onnx';b.dia.EMBEDDING_MODEL=R/'.models/speaker-diarization/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx';install(b)
 old={v:rd(K/'runs'/v/'test/hypotheses.json') for v in ['U1','U3']};source=pathlib.Path(oldspec['data_root']);current=['dev'];original=b.transcribe_file
 def transcribe(audio,*a,**kw):return original(source/current[0]/'audio'/audio.name,*a,**kw)
 b.transcribe_file=transcribe
 def emit(x):print(json.dumps(x),flush=True)
 emit(dict(event='ready',pid=os.getpid()))
 for line in sys.stdin:
  msg=json.loads(line)
  if msg['op']=='quit':break
  cid,mode=msg['call_id'],msg['mode'];current[0]=msg['cohort'];activate(mode)
  if current[0]=='test':b.DATES={cid:old[mode][cid]['recorded_at']}
  else:
   g=next(g for g in rd(source/'dev/ground_truth.json')['dialogues'] if g['id']==cid);b.DATES={cid:g.get('recorded_at') or g.get('call_date','2026-10-19')+'T00:00:00+07:00'}
  out=pathlib.Path(msg['out']);assert not (out/'calls'/(cid+'.json')).exists();out.mkdir(parents=True,exist_ok=True)
  with (out/'stdout.log').open('w',encoding='utf-8') as log,contextlib.redirect_stdout(log):
   begin=time.perf_counter();h=b.inference(cid,out,True);end=time.perf_counter()
  emit(dict(event='done',start=begin,end=end,call_id=cid,mode=mode,path=str(out/'calls'/(cid+'.json')),equal_K1=semantic_sha(h)==semantic_sha(old[mode][cid]) if current[0]=='test' else None))

def controller():
 import psutil
 spec=rd(D/'N1a_SPEC.json');old=rd(D/'N1_SPEC.json');assert sha(pathlib.Path(__file__))==spec['runner_sha256'];reg=rd(D/'N1a_REGISTRATION.json');assert not O.exists(),'Never overwrite/restart a measured experiment';assert not rd(D/'N0_RESULT.json')['stop']
 O.mkdir();save(O/'manifest.json',dict(spec=spec,registration=reg,source_model=old['model'],model_default_unchanged=True))
 def snapshot(name):
  processes=[]
  for p in psutil.process_iter(['pid','name','cpu_times','memory_info','create_time']):
   try:
    z=p.info;processes.append(dict(pid=z['pid'],name=z['name'],cpu_seconds=sum(z['cpu_times'][:2]) if z['cpu_times'] else None,RSS=z['memory_info'].rss if z['memory_info'] else None,create_time=z['create_time']))
   except (psutil.NoSuchProcess,psutil.AccessDenied):pass
  power=subprocess.run(['powercfg','/getactivescheme'],capture_output=True,text=True,errors='replace')
  thermal=subprocess.run(['powershell','-NoProfile','-Command',"try {Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop | Select-Object InstanceName,CurrentTemperature | ConvertTo-Json} catch {'null'}"],capture_output=True,text=True,errors='replace')
  save(O/(name+'.json'),dict(processes=processes,power=power.stdout,thermal=thermal.stdout,thermal_note='ACPI if exposed, not necessarily CPU die; null means unavailable',timestamp=time.time(),logical_cpus=psutil.cpu_count()))
 err=(O/'worker_stderr.log').open('w',encoding='utf-8');w=subprocess.Popen([str(K/'.venv-infer/Scripts/python.exe'),str(__file__),'--worker'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True,encoding='utf-8',bufsize=1)
 def recv():
  line=w.stdout.readline()
  if not line:raise RuntimeError('Worker exited; inspect worker_stderr.log, do not silently rerun model')
  return json.loads(line)
 assert recv()['event']=='ready'
 stop=threading.Event();samples=[];lock=threading.Lock();root=psutil.Process(os.getpid());cores=psutil.cpu_count()
 def tree_times():
  out={}
  try:procs=[root]+root.children(recursive=True)
  except (psutil.NoSuchProcess,psutil.AccessDenied):procs=[root]
  for p in procs:
   try:t=p.cpu_times();out[(p.pid,p.create_time())]=t.user+t.system
   except (psutil.NoSuchProcess,psutil.AccessDenied):pass
  return out
 def sample_cpu():
  previous=tree_times();a=time.perf_counter()
  with (O/'cpu_samples.jsonl').open('w',encoding='utf-8') as f:
   while not stop.is_set():
    total=psutil.cpu_percent(interval=1);b=time.perf_counter();current=tree_times();own=100*sum(max(0,v-previous.get(k,0)) for k,v in current.items())/max(1e-9,(b-a)*cores);row=dict(start=a,end=b,total=total,measurement_tree=own,outside=max(0,min(100,total-own)),pids=[k[0] for k in current])
    with lock:samples.append(row)
    f.write(json.dumps(row)+'\n');f.flush();previous=current;a=b
 def rpc(msg):w.stdin.write(json.dumps(msg)+'\n');w.stdin.flush();return recv()
 validity=[];events={};chosen={}
 try:
  idle=[];streak=0
  while streak<5:
   a=time.perf_counter();value=psutil.cpu_percent(interval=30);streak=streak+1 if value<=10 else 0;idle.append(dict(start=a,end=time.perf_counter(),CPU=value,consecutive=streak));save(O/'idle_samples.json',idle);save(O/'progress.json',dict(phase='waiting_idle',last_CPU=value,consecutive=streak,required=5));print('IDLE',value,streak,'/5',flush=True)
  snapshot('processes_start');thread=threading.Thread(target=sample_cpu,daemon=True);thread.start()
  for mode in ['U1','U3']:rpc(dict(op='run',cohort='dev',call_id=old['warmup_id'],mode=mode,out=str(O/'warmup'/mode)))
  ids=old['selected_ids']
  def pair(index,cid,attempt):
   ev=[]
   for mode in (['U1','U3'] if index%2==0 else ['U3','U1']):
    h=rpc(dict(op='run',cohort='test',call_id=cid,mode=mode,out=str(O/'raw'/('attempt'+str(attempt))/cid/mode)));ev.append(h)
   deadline=ev[-1]['end']
   while True:
    with lock:covered=bool(samples and samples[-1]['end']>=deadline)
    if covered:break
    time.sleep(.05)
   results=[]
   with lock:log=list(samples)
   for h in ev:
    weights=[(max(0,min(h['end'],s['end'])-max(h['start'],s['start'])),s['outside']) for s in log];covered=sum(z for z,p in weights);mean=sum(z*p for z,p in weights)/covered if covered else None;ok=mean is not None and covered>=.99*(h['end']-h['start']) and mean<=15;results.append(dict(mode=h['mode'],outside_CPU_mean=mean,coverage=covered/(h['end']-h['start']),valid=ok))
   valid=all(r['valid'] for r in results);record=dict(call_id=cid,attempt=attempt,valid=valid,CPU=results);validity.append(record);events[cid,attempt]=ev
   save(O/'validity_decisions.json',validity);save(O/'progress.json',dict(phase='timing_CPU_validation',pairs_completed=len(validity),unique_calls=len({x['call_id'] for x in validity}),attempt=attempt,last=cid,valid=valid,CPU=results));print('PAIR',len(validity),cid,'attempt',attempt,'valid',valid,flush=True)
   if valid:chosen[cid]=attempt
  for i,cid in enumerate(ids):pair(i,cid,1)
  for i,cid in enumerate(ids):
   if cid not in chosen:pair(i,cid,2)
  sealed=dict(complete=len(chosen)==30,selected_attempts=chosen,decisions=validity,selection='CPU only, no ratio or raw wall fields read before this file',ratios_not_yet_computed=True);save(O/'VALIDITY_FINAL.json',sealed)
  snapshot('processes_end');stop.set();thread.join();w.stdin.write(json.dumps(dict(op='quit'))+'\n');w.stdin.flush();w.wait();err.close()
  if not sealed['complete']:
   save(D/'N1a_RESULT.json',dict(status='inconclusive',reason='CPU contamination persisted after one pair retry; no ratios computed',valid_calls=len(chosen),ratio=None,limit=1.25,validity_sha256=sha(O/'VALIDITY_FINAL.json'),no_N2=True));print('N1a_INCONCLUSIVE_CPU',flush=True);return
  # Only now read raw measured durations. Invalid attempts never participate.
  rows=[];equiv=[]
  for cid in ids:
   ev=events[cid,chosen[cid]];values={h['mode']:rd(pathlib.Path(h['path']))['benchmark_wall_seconds'] for h in ev};rows.append(dict(call_id=cid,attempt=chosen[cid],U1=values['U1'],U3=values['U3'],ratio=values['U3']/values['U1']));equiv.extend(dict(call_id=cid,mode=h['mode'],equal=h['equal_K1']) for h in ev)
  import numpy as np
  ratios=[r['ratio'] for r in rows];median=statistics.median(ratios);same=all(r['equal'] for r in equiv);intact={str(p.relative_to(R)):sha(p) for p in (R/'backend/src/asr').rglob('*.py')}==old['source_hashes']
  result=dict(status='pass' if median<=1.25 and same and intact else 'fail' if median>1.25 else 'inconclusive',median_paired_ratio=median,limit=1.25,valid_calls=30,retried_calls=sum(x==2 for x in chosen.values()),ratio_percentiles=dict(zip(['min','p10','p25','median','p75','p90','max'],np.quantile(ratios,[0,.1,.25,.5,.75,.9,1]).tolist())),slowest=sorted(rows,key=lambda r:r['ratio'],reverse=True)[:10],rows=rows,equivalence=equiv,source_unchanged=intact,K1_totals=old['K1_totals'],registration_commit=reg['commit'],validity_sha256=sha(O/'VALIDITY_FINAL.json'),posthoc=True,quality_test=False)
  save(D/'N1a_RESULT.json',result);print('N1a_RESULT',result['status'],median,flush=True)
 finally:
  stop.set()
  if w.poll() is None:
   try:w.stdin.write(json.dumps(dict(op='quit'))+'\n');w.stdin.flush();w.wait(timeout=30)
   except Exception:w.terminate()
  err.close()
if __name__=='__main__':worker() if '--worker' in sys.argv else controller()
