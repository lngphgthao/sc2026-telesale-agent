"""Preregistered reporting-only metrics. No ASR/model imports."""
import json,pathlib,csv,collections
import numpy as np
from scipy.optimize import linear_sum_assignment
from short_turn_score import norm,align
def match_one_to_one(n,m,edges):
 if not n or not m:return []
 size=n+m;cost=np.zeros((size,size));cost[:n,:m]=1e6;cost[:n,m:]=1;cost[n:,:m]=1
 for i,j,tie in edges:cost[i,j]=tie/(size+1)
 rr,cc=linear_sum_assignment(cost)
 return [(int(i),int(j)) for i,j in zip(rr,cc) if i<n and j<m and cost[i,j]<1]
def boundaries(ts):
 ts=sorted(ts,key=lambda t:(t['start'],t['end']));return [(a['end']+b['start'])/2 for a,b in zip(ts,ts[1:])]
def boundary_counts(gt,hyp,tol):
 a,b=boundaries(gt),boundaries(hyp);pairs=match_one_to_one(len(a),len(b),[(i,j,abs(x-y)/tol) for i,x in enumerate(a) for j,y in enumerate(b) if abs(x-y)<=tol+1e-9]);return len(pairs),len(b)-len(pairs),len(a)-len(pairs)
def score_call(g,h):
 rt=g['turns'];ht=h.get('turns',h.get('speaker_segments',[]));edges=[]
 for i,t in enumerate(rt):
  for j,u in enumerate(ht):
   d=max(0,min(t['end'],u['end'])-max(t['start'],u['start']));a=t['end']-t['start'];b=u['end']-u['start']
   if a>0 and b>0 and d/a>=.5 and d/b>=.5:edges.append((i,j,1-d/(a+b-d)))
 pairs=match_one_to_one(len(rt),len(ht),edges);matched={i for i,j in pairs};b25=boundary_counts(rt,ht,.25);b50=boundary_counts(rt,ht,.5)
 rw=[(w,i) for i,t in enumerate(rt) for w in norm(t['text']).split()];hw=[(w,j) for j,t in enumerate(ht) for w in norm(t['text']).split()];err,ap=align([w for w,i in rw],[w for w,j in hw]);owners=collections.defaultdict(list);exact=collections.defaultdict(list)
 for i,j in ap:
  if j is not None:owners[hw[j][1]].append(rw[i][1] if i is not None else None)
  if i is not None and j is not None and rw[i][0]==hw[j][0]:exact[rw[i][1]].append(hw[j][1])
 st=[]
 for i,t in enumerate(rt):
  if t['end']-t['start']>1 and len(norm(t['text']).split())>3:continue
  keep=False
  for j,u in enumerate(ht):
   d=max(0,min(t['end'],u['end'])-max(t['start'],u['start']));a=t['end']-t['start'];oo=owners[j]
   if a>0 and d/a>=.5 and sum(x!=i for x in oo)<=2 and sum(x==i for x in oo)>0:keep=True
  xx=exact[i];tex=bool(xx and len(xx)==len(norm(t['text']).split()) and len(set(xx))==1 and norm(ht[xx[0]]['text'])==norm(t['text']))
  st.append(dict(call_id=g['id'],idx=t['idx'],text=t['text'],geometry_kept=i in matched,no_role_kept=keep,exact_text_no_role_time=tex))
 return dict(call_id=g['id'],noisy=bool(g.get('noisy')),gt_turns=len(rt),hyp_turns=len(ht),turn_tp=len(pairs),turn_fp=len(ht)-len(pairs),turn_fn=len(rt)-len(pairs),boundary_tp=b25[0],boundary_fp=b25[1],boundary_fn=b25[2],boundary50_tp=b50[0],boundary50_fp=b50[1],boundary50_fn=b50[2],short_total=len(st),short_geometry_kept=sum(s['geometry_kept'] for s in st),short_no_role_kept=sum(s['no_role_kept'] for s in st),short_exact_text_kept=sum(s['exact_text_no_role_time'] for s in st),word_errors=err,words=len(rw),extra_turns=max(0,len(ht)-len(rt)),missing_turns=max(0,len(rt)-len(ht))),st
def aggregate(rows):
 if not rows:return None
 sums={k:sum(r[k] for r in rows) for k in rows[0] if k not in ['call_id','noisy']};ratio=lambda n,d:sums[n]/sum(sums[x] for x in d) if sum(sums[x] for x in d) else None
 return dict(calls=len(rows),counts=sums,role_free_boundary_recall=ratio('boundary_tp',['boundary_tp','boundary_fn']),role_free_boundary_precision=ratio('boundary_tp',['boundary_tp','boundary_fp']),role_free_turn_recall=ratio('turn_tp',['turn_tp','turn_fn']),role_free_turn_precision=ratio('turn_tp',['turn_tp','turn_fp']),short_no_role_recall=ratio('short_no_role_kept',['short_total']),short_geometry_recall=ratio('short_geometry_kept',['short_total']),short_exact_text_recall=ratio('short_exact_text_kept',['short_total']),WER=ratio('word_errors',['words']),exact_turn_count_calls=sum(r['gt_turns']==r['hyp_turns'] for r in rows))
def self_test():
 g={'id':'fixture','turns':[dict(idx=1,start=0,end=1,speaker='A',text='ừ'),dict(idx=2,start=2,end=3,speaker='A',text='vâng')]};h={'turns':[dict(t,speaker=None,speaker_id=999) for t in g['turns']]};a,s=score_call(g,h);assert a['boundary_tp']==1 and a['turn_tp']==2 and a['short_no_role_kept']==2
 altered={'turns':[dict(t,speaker='C',speaker_id=0) for t in g['turns']]};assert score_call(g,altered)==(a,s)
 merge={'turns':[dict(idx=1,start=0,end=3,text='ừ vâng')]};z,_=score_call(g,merge);assert z['boundary_fn']==1 and z['turn_tp']==0
 assert boundary_counts(g['turns'],[dict(start=.251,end=1.251),dict(start=2.251,end=3.251)],.25)[0]==0
 return 'role invariance, same-speaker GT adjacency, merge and tolerance tests passed'
