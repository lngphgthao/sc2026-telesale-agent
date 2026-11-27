"""One-factor U1 extension: eligibility of recovery using existing voice rules."""
import os,sys,inspect,copy
import numpy as np
from u2_bridge import filter_bridges
def install(base):
 from src.asr.audio import speech_turns as st
 dia=base.dia
 original=inspect.getsource(st.candidate_regions)
 baseline_code=original.replace('if len(active):','if len(active) and not U1_GATE():',1)
 scope=dict(st.__dict__);scope['U1_GATE']=lambda:os.getenv('U1_RECOVERY_GATE','0')=='1' and bool(base.ACTIVE and base.ACTIVE.trace.get('N1_policy',{}).get('adaptive_gate'))
 exec(compile(baseline_code,st.__file__,'exec'),scope);baseline=scope['candidate_regions']
 def apply(regions,vad_spans,speech,duration,audio,sample_rate):
  if os.getenv('U3_ACOUSTIC_RECOVERY_GATE','0')!='1':return regions
  _,graph=filter_bridges(regions);bridges=graph['bridges']
  if not bridges:
   if base.ACTIVE:base.ACTIVE.trace['U3_recovery_filter']=dict(reason='no_candidate_bridge',blocked_indices=[],bridges=[])
   return regions
  caller=sys._getframe(2);assert caller.f_code.co_name=='separate' and sample_rate==16000 and audio is not None
  overlap=caller.f_locals['overlap'];models=caller.f_locals['models'];num_speakers=caller.f_locals['num_speakers'];assert num_speakers==2
  pre_regions=baseline(vad_spans,speech,duration,audio=audio,sample_rate=sample_rate);windows=st.voice_windows(pre_regions,overlap)
  if not windows:
   if base.ACTIVE:base.ACTIVE.trace['U3_recovery_filter']=dict(reason='no_anchor_windows',blocked_indices=[])
   return regions
  bank=np.stack([models.embed(audio[round(w['start']*sample_rate):round(w['end']*sample_rate)]) for w in windows]);banklabels=dia.cluster_embeddings(bank,windows,num_speakers)
  ids=sorted({q['left']['indices'][-1] for q in bridges}|{q['right']['indices'][0] for q in bridges});qs=[];vectors=[]
  for i in ids:
   r=regions[i];mask=overlap[int(r['start']*100):int(np.ceil(r['end']*100))];qs.append(dict(start=r['start'],end=r['end'],overlap_fraction=float(mask.mean()) if len(mask) else 0));vectors.append(models.embed(audio[round(r['start']*sample_rate):round(r['end']*sample_rate)]))
  vectors=np.stack(vectors);labels=st.conservative_labels(np.concatenate([bank,vectors]),windows+qs,banklabels+[None]*len(qs),num_speakers)[len(bank):];lookup=dict(zip(ids,labels));blocked=set();decisions=[]
  for q in bridges:
   a,b=q['left']['indices'][-1],q['right']['indices'][0];l,r=lookup[a],lookup[b];relation='unknown' if l is None or r is None else 'same' if l==r else 'different'
   if relation=='different':blocked.update(q['recovery_indices'])
   decisions.append(dict(q,left_label=l,right_label=r,relation=relation,blocked=relation=='different'))
  if base.ACTIVE:
   base.ACTIVE.arrays['U3_prepass_bank_vectors']=bank;base.ACTIVE.arrays['U3_query_vectors']=vectors
   base.ACTIVE.trace['U3_recovery_filter']=dict(reason='existing_acoustic_rules',original_regions=copy.deepcopy(regions),prepass_windows=windows,prepass_initial_labels=banklabels,query_indices=ids,query_spans=qs,query_labels=labels,bridges=decisions,blocked_indices=sorted(blocked))
  return [r for i,r in enumerate(regions) if i not in blocked]
 scope['U3_APPLY']=apply;code=baseline_code.replace('    merged = []','    regions = U3_APPLY(regions,vad_spans,speech,duration,audio,sample_rate)\n    merged = []',1)
 exec(compile(code,st.__file__,'exec'),scope);dia.candidate_regions=scope['candidate_regions']
