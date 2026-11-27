"""Sandbox observer: unchanged inference functions, trace through return hooks."""
import argparse,copy,hashlib,json,os,random,sys,time,subprocess
from pathlib import Path
import numpy as np
ROOT=Path(r'D:\Sudo\FinalProject\Project\SC2026')
EXP=Path(r'D:\Sudo\FinalProject\Data_gen_v07\SC2026\eval\asr_short_turn_experiments_20261126')
MODEL=Path(r'C:\Users\vyx\AppData\Local\Temp\sc2026-cabin-r2-btc-augmented-20261126/model')
sys.path.insert(0,str(ROOT/'backend')); sys.dont_write_bytecode=True
os.environ['ASR_QWEN_ENABLED']='0'
from src.asr.audio import diarization as dia
from src.asr.audio import zipformer_engine as eng
from src.asr.pipeline import transcribe_file
from src.asr import catalog
catalog._cached=tuple(json.loads((ROOT/'BTC-cap-nhat-11-2026/catalog/products.json').read_text(encoding='utf-8'))['products']); catalog._expires_at=float('inf')
eng.MODEL_FILES=('encoder-epoch-12-avg-8.int8.onnx','decoder-epoch-12-avg-8.onnx','joiner-epoch-12-avg-8.int8.onnx','tokens.txt')

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def serial(v):
    if isinstance(v,np.ndarray): return v.tolist()
    if isinstance(v,np.generic): return v.item()
    if isinstance(v,dict): return {str(k):serial(x) for k,x in v.items()}
    if isinstance(v,(list,tuple)): return [serial(x) for x in v]
    if isinstance(v,float) and not np.isfinite(v): return None
    return v
def write(p,x):
    p.parent.mkdir(parents=True,exist_ok=True); p.write_text(json.dumps(serial(x),ensure_ascii=False,indent=2),encoding='utf-8')

class Observer:
    def __init__(self): self.trace={'merge_decisions':[]}; self.arrays={}; self.index=0
    def profile(self,frame,event,arg):
        if event!='return' or 'backend\\src\\asr' not in frame.f_code.co_filename.replace('/','\\'): return
        name=frame.f_code.co_name; local=frame.f_locals
        keys={'split_with_silero':'silero_regions','candidate_regions':'candidate_regions','voice_windows':'embedding_windows','region_turns':'regions_with_speakers','refine_voice_boundaries':'refined_regions','asr_chunks':'asr_segments_before_padding','merge_adjacent_voice_segments':'merged_segments'}
        if name in keys: self.trace[keys[name]]=copy.deepcopy(arg)
        if name=='separate' and 'vectors' in local:
            self.arrays['embedding_vectors']=local['vectors'].copy()
            self.trace['embedding_labels']=copy.deepcopy(local['labels'])
            self.trace['embedding_windows']=copy.deepcopy(local['spans'])
            vectors=local['vectors']; spans=local['spans']; labels=local['labels']; centers=[]
            for lab in (0,1):
                ids=[i for i,(s,l) in enumerate(zip(spans,labels)) if l==lab and s['end']-s['start']>=1.5 and s['overlap_fraction']<.1]
                c=np.mean(vectors[ids],axis=0) if ids else np.zeros(vectors.shape[1]); centers.append(c/max(np.linalg.norm(c),1e-12))
            self.trace['diagnostic_cosine_distances_to_final_centers']=1-vectors@np.stack(centers).T
            self.trace['centroid_note']='Recomputed from final labels for diagnosis, not a replacement for inference scores.'
        if name=='cluster_embeddings': self.trace['initial_cluster_labels']=copy.deepcopy(arg)
        if name=='assign_roles': self.trace['decoded_segments_before_merge']=copy.deepcopy(local['segments'])
        if name=='continuation_decision': self.trace['merge_decisions'].append({'previous':copy.deepcopy(local['previous']),'following':copy.deepcopy(local['following']),'decision':copy.deepcopy(arg),'speech_gap':local.get('gap')})
        if name=='decode_interval':
            self.trace.setdefault('decode_intervals',[]).append({'segment_index':local['index'],'target':copy.deepcopy(local['span']),'decode_start':arg[0],'decode_end':arg[1]})
    def raw(self,outputs):
        frame=sys._getframe(2); start=frame.f_locals.get('start')
        key=f'reverb_logits_{self.index:04d}'; self.arrays[key]=outputs[0].copy()
        self.trace.setdefault('reverb_raw_windows',[]).append({'key':key,'start_sample':start,'input_samples':160000,'sample_rate':16000})
        self.index+=1

ACTIVE=None
class SessionProxy:
    def __init__(self,session): self.session=session
    def __getattr__(self,k): return getattr(self.session,k)
    def run(self,*a,**kw):
        result=self.session.run(*a,**kw)
        if ACTIVE: ACTIVE.raw(result)
        return result
original_models=dia._models
def observed_models(*a):
    m=original_models(*a)
    if not isinstance(m.segmentation,SessionProxy): m.segmentation=SessionProxy(m.segmentation)
    return m
dia._models=observed_models

def inference(cid,out,trace):
    global ACTIVE
    random.seed(2026); np.random.seed(2026)
    observer=Observer() if trace else None; ACTIVE=observer
    started=time.perf_counter()
    if observer: sys.setprofile(observer.profile)
    try:
        h=transcribe_file(EXP/'dev/audio'/(cid+'.wav'),cid,MODEL,num_threads=4,recorded_at=DATES[cid],segmentation_method='silero',vad_model_path=ROOT/'.models/silero-vad/silero_vad.onnx',diarization=True,decoding_method='modified_beam_search',max_active_paths=4,decode_padding_seconds=.16)
    finally: sys.setprofile(None); ACTIVE=None
    h['benchmark_wall_seconds']=time.perf_counter()-started
    write(out/'calls'/(cid+'.json'),h)
    if observer:
        folder=out/'traces'/cid; folder.mkdir(parents=True,exist_ok=True)
        np.savez_compressed(folder/'arrays.npz',**observer.arrays)
        observer.trace['final_turns']=h['turns']; observer.trace['decode_timings']=h['decode_timings']; observer.trace['skipped_audio_regions']=h['skipped_audio_regions']
        observer.trace['raw_arrays']='arrays.npz'; observer.trace['reverb_metadata']=observed_models(str(dia.SEGMENTATION_MODEL.resolve()),str(dia.EMBEDDING_MODEL.resolve()),4).segmentation.get_modelmeta().custom_metadata_map
        write(folder/'trace.json',observer.trace)
    print(cid,round(h['benchmark_wall_seconds'],2),len(h['turns']),flush=True)
    return h

def canonical(h):
    def clean(x):
        if isinstance(x,dict): return {k:clean(v) for k,v in x.items() if not any(s in k for s in ['seconds','timing','duration_ms']) and k not in ['asr_time_seconds']}
        if isinstance(x,list): return [clean(v) for v in x]
        return x
    return clean(h)

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--out',type=Path,required=True); args=ap.parse_args(); out=args.out
    if out.exists(): raise SystemExit('Output already exists')
    split=json.loads((EXP/'splits.json').read_text()); ids=split['dev']; assert len(ids)==70
    # Read recording dates only. No reference text, boundaries or labels reach inference.
    refs=json.loads((EXP/'dev/ground_truth.json').read_text(encoding='utf-8'))['dialogues']
    DATES={d['id']:(d.get('recorded_at') or (d['call_date']+'T00:00:00+07:00' if d.get('call_date') else None)) for d in refs}; del refs
    noisy=set(split['noisy']); pilot=sorted([i for i in ids if i in noisy][:2]+[i for i in ids if i not in noisy][:3])
    sources={str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'backend/src/asr').rglob('*.py')}
    manifest={'experiment':'E0 observational trace','model':json.loads((MODEL/'download-manifest.json').read_text()),'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'source_hashes':sources,'split_sha256':sha(EXP/'splits.json'),'audio_sha256':{i:sha(EXP/'dev/audio'/(i+'.wav')) for i in ids},'config':{'seed':2026,'threads':4,'provider':'cpu','beam':4,'padding':.16,'Qwen':False,'catalog':'packaged BTC catalog','trace':True},'pilot':pilot,'observer_hash':sha(Path(__file__))}
    write(out/'manifest.json',manifest)
    allh={}; determ=[]
    for cid in pilot:
        a=inference(cid,out,True); b=inference(cid,out/'determinism_repeat',False)
        equal=canonical(a)==canonical(b); determ.append({'call_id':cid,'trace_vs_untraced_repeat_equal_excluding_timing':equal})
        allh[cid]=a
    write(out/'determinism.json',determ)
    if not all(r['trace_vs_untraced_repeat_equal_excluding_timing'] for r in determ): raise SystemExit('Determinism check failed; stopped before remaining dev')
    for cid in ids:
        if cid not in allh: allh[cid]=inference(cid,out,True)
        write(out/'progress.json',{'completed':len(allh),'expected':70,'last_call':cid})
    assert sources=={str(p.relative_to(ROOT)):sha(p) for p in (ROOT/'backend/src/asr').rglob('*.py')},'ASR source changed'
    write(out/'hypotheses.json',allh); write(out/'complete.json',{'calls':len(allh)})
