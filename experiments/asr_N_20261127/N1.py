import pathlib,sys,json,os,subprocess,statistics,hashlib
R=pathlib.Path(__file__).resolve().parents[2];D=pathlib.Path(__file__).resolve().parent;K=R/'experiments/asr_K_20261127';O=D/'timing'
sys.path.insert(0,str(K/'frozen_backend'));import src.asr.audio.diarization
sys.path.insert(0,str(K/'bundle'));from I_run_U3 import b,activate,install
from K_equivalence import sha as semantic_sha
def rd(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def snap(name):
 script=r'''$ErrorActionPreference='Continue'; $p=Get-Process | Select-Object Id,ProcessName,CPU,WorkingSet64,StartTime; $cpu=(Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor -Filter "Name='_Total'").PercentProcessorTime; $fresh=(Get-Counter '\Processor(_Total)\% Processor Time' -SampleInterval 2 -MaxSamples 3).CounterSamples | Select-Object Timestamp,CookedValue; $power=(& powercfg /getactivescheme | Out-String); $thermal=$null; try {$thermal=Get-CimInstance -Namespace root/wmi -ClassName MSAcpi_ThermalZoneTemperature -ErrorAction Stop | Select-Object InstanceName,CurrentTemperature} catch {}; @{processes=$p;cpu_percent=$cpu;fresh_cpu_samples=$fresh;power_scheme=$power;thermal=$thermal;thermal_note='Not guaranteed CPU die temperature; null if unavailable';timestamp=(Get-Date -Format o)} | ConvertTo-Json -Depth 5'''
 q=subprocess.run(['powershell','-NoProfile','-Command',script],capture_output=True,encoding='utf-8',errors='replace');assert q.returncode==0,q.stderr;x=json.loads(q.stdout.lstrip('\ufeff'));b.write(D/(name+'.json'),x);return x
def main():
 spec=rd(D/'N1_SPEC.json');assert b.sha(pathlib.Path(__file__))==spec['runner_sha256'];reg=rd(D/'N1_REGISTRATION.json');assert not O.exists(),'No timing reruns/overwrite'
 assert {str(p.relative_to(R)):b.sha(p) for p in (R/'backend/src/asr').rglob('*.py')}==spec['source_hashes']
 for n,h in spec['model']['hashes'].items():assert b.sha(pathlib.Path(spec['model']['directory'])/n)==h
 for n,h in spec['algorithm_hashes'].items():assert b.sha(K/'bundle'/n)==h
 assert b.sha(pathlib.Path(spec['data_root'])/'ACCEPTANCE_CRITERIA.json')==spec['criteria_sha256']
 b.MODEL=pathlib.Path(spec['model']['directory']);b.eng.MODEL_FILES=tuple(spec['model']['files']);b.dia.SEGMENTATION_MODEL=R/'.models/speaker-diarization/sherpa-onnx-reverb-diarization-v1/model.onnx';b.dia.EMBEDDING_MODEL=R/'.models/speaker-diarization/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx';install(b)
 start=snap('processes_start');fresh=[float(x['CookedValue']) for x in start['fresh_cpu_samples']];idle=start['cpu_percent'] is not None and float(start['cpu_percent'])<=10 and len(fresh)==3 and statistics.mean(fresh)<=10
 prohibited=[p for p in start['processes'] if p['ProcessName'].lower() in ['vmmemwsl','wsl','ffmpeg','llama-server','python','python3'] and p['Id'] not in {os.getpid(),os.getppid()}]
 if not idle or prohibited:
  b.write(D/'N1_NOT_STARTED.json',dict(reason='machine_not_idle_or_parallel_job',CPU=start['cpu_percent'],fresh_CPU=fresh,prohibited=prohibited,model_calls=0));raise SystemExit('N1_NOT_STARTED: machine not idle; no model calls')
 source=pathlib.Path(spec['data_root']);original=b.transcribe_file
 def transcribe(audio,*args,**kwargs):return original(source/('dev' if warmup[0] else 'test')/'audio'/audio.name,*args,**kwargs)
 b.transcribe_file=transcribe;warmup=[True];cid=spec['warmup_id'];g=rd(source/'dev/ground_truth.json')['dialogues'];b.DATES={x['id']:x.get('recorded_at') or x.get('call_date','2026-10-19')+'T00:00:00+07:00' for x in g};del g
 for mode in ['U1','U3']:activate(mode);b.inference(cid,D/'warmup'/mode,True)
 warmup[0]=False;ids=spec['selected_ids'];old={v:rd(K/'runs'/v/'test/hypotheses.json') for v in ['U1','U3']};b.DATES={cid:old['U1'][cid]['recorded_at'] for cid in ids};rows=[];equal=[];b.write(O/'manifest.json',dict(spec_sha256=b.sha(D/'N1_SPEC.json'),registration_commit=reg['commit'],model=spec['model'],config=spec))
 for i,cid in enumerate(ids):
  for mode in (['U1','U3'] if i%2==0 else ['U3','U1']):
   activate(mode);h=b.inference(cid,O/mode,True);rows.append(dict(call_id=cid,mode=mode,seconds=h['benchmark_wall_seconds'],first_in_pair=mode==('U1' if i%2==0 else 'U3')));equal.append(dict(call_id=cid,mode=mode,equal_K1=semantic_sha(h)==semantic_sha(old[mode][cid])));b.write(O/'timing_rows.json',rows);b.write(O/'progress.json',dict(completed_pairs=i,completed_model_runs=len(rows),total_model_runs=60,last=cid,mode=mode))
 end=snap('processes_end');by={r['call_id']:r['seconds'] for r in rows if r['mode']=='U1'};ratios=[dict(call_id=r['call_id'],ratio=r['seconds']/by[r['call_id']],U1=by[r['call_id']],U3=r['seconds']) for r in rows if r['mode']=='U3'];median=statistics.median(r['ratio'] for r in ratios);b.write(D/'N1_EQUIVALENCE.json',equal)
 import numpy as np
 result=dict(calls=30,median_paired_ratio=median,limit=1.25,status='pass' if median<=1.25 and all(x['equal_K1'] for x in equal) else 'fail' if median>1.25 else 'inconclusive',output_equivalence=all(x['equal_K1'] for x in equal),ratio_percentiles=dict(zip(['min','p10','p25','median','p75','p90','max'],np.quantile([r['ratio'] for r in ratios],[0,.1,.25,.5,.75,.9,1]).tolist())),slowest=sorted(ratios,key=lambda r:r['ratio'],reverse=True)[:10],ratios=ratios,K1_totals=spec['K1_totals'],registration_commit=reg['commit'],posthoc=True,quality_scoring=False,production_source_unchanged=True)
 b.write(D/'N1_RESULT.json',result);b.write(O/'complete.json',dict(model_runs=60,warmups_excluded=2));print(json.dumps(result,indent=2))
if __name__=='__main__':main()
