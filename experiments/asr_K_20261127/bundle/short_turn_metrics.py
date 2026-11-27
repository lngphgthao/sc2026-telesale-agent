"""Reference-only evaluation utilities; never imported by ASR inference."""
import json
from pathlib import Path
import numpy as np
from scipy.optimize import linear_sum_assignment
from scipy.stats import binomtest

def speaker_boundaries(turns, include_unknown=False):
    result=[]
    turns=sorted(turns,key=lambda t:(t['start'],t['end']))
    for left,right in zip(turns,turns[1:]):
        known=left.get('speaker') in ('A','C') and right.get('speaker') in ('A','C')
        uncertain=not known and (left.get('speaker_id') is None or right.get('speaker_id') is None or left.get('speaker_id')!=right.get('speaker_id'))
        if (known and left['speaker']!=right['speaker']) or (include_unknown and uncertain):
            result.append({'time':(left['end']+right['start'])/2,'direction':str(left.get('speaker'))+'>'+str(right.get('speaker')),'unknown':not known,'gap':right['start']-left['end'],'left_idx':left.get('idx'),'right_idx':right.get('idx')})
    return result

def boundary_score(reference,hypothesis,tolerance=.25):
    refs=speaker_boundaries(reference); hyps=speaker_boundaries(hypothesis)
    n,m=len(refs),len(hyps); size=n+m
    cost=np.zeros((size,size)); cost[:n,:m]=1e6
    cost[:n,m:]=1; cost[n:,:m]=1
    for i,r in enumerate(refs):
        for j,h in enumerate(hyps):
            distance=abs(r['time']-h['time'])
            if r['direction']==h['direction'] and distance<=tolerance+1e-9:
                cost[i,j]=distance/max(tolerance,1e-9)/(size+1)
    rr,cc=linear_sum_assignment(cost)
    matches=[(int(i),int(j)) for i,j in zip(rr,cc) if i<n and j<m and cost[i,j]<1]
    found={i:j for i,j in matches}
    for i,r in enumerate(refs):
        r['matched']=i in found
        r['hyp_boundary']=found.get(i)
        r['status']='correct_direction' if i in found else 'wrong_or_missing'
    uncertain=[h for h in speaker_boundaries(hypothesis,True) if h['unknown']]
    unused=[i for i in range(n) if i not in found]
    if unused and uncertain:
        # Secondary one-to-one matching cannot steal primary known-direction matches.
        cost=np.full((len(unused),len(uncertain)+len(unused)),2.)
        for x,i in enumerate(unused):
            for j,h in enumerate(uncertain):
                distance=abs(refs[i]['time']-h['time'])
                if distance<=tolerance+1e-9: cost[x,j]=distance/max(tolerance,1e-9)/(n+m+1)
        rr,cc=linear_sum_assignment(cost)
        for x,j in zip(rr,cc):
            if j<len(uncertain) and cost[x,j]<1: refs[unused[x]]['status']='unknown_role_candidate'
    return {'tp':len(matches),'fp':m-len(matches),'fn':n-len(matches),'unknown':sum(r['status']=='unknown_role_candidate' for r in refs),'wrong_or_missing':sum(r['status']=='wrong_or_missing' for r in refs),'unknown_predictions':len(uncertain),'reference':refs,'hypothesis':hyps,'matches':matches,'tolerance_seconds':tolerance,'timestamp_policy':'midpoint between previous speech end and next speech start; semantic A/C directions, no permutation'}

def cluster_bootstrap(baseline,candidate,repetitions=2000,seed=2026):
    import csv
    def read(p):
        with (Path(p)/'calls.csv').open(encoding='utf-8-sig') as f: return {r['call_id']:r for r in csv.DictReader(f)}
    a,b=read(baseline),read(candidate)
    if set(a)!=set(b): raise ValueError('Call cohorts differ')
    ids=sorted(a); rng=np.random.default_rng(seed); result={}
    for metric,bucket in [('boundary_recall',None),('boundary_precision',None),('boundary_recall_short_gap','short_gap')]:
        def counts(rows):
            prefix='boundary_' if bucket is None else 'short_gap_boundary_'
            tp=sum(int(r[prefix+'tp']) for r in rows)
            other=sum(int(r[prefix+('fp' if metric=='boundary_precision' else 'fn')]) for r in rows)
            return tp/(tp+other) if tp+other else None
        diffs=[]
        for _ in range(repetitions):
            selected=rng.choice(ids,len(ids),replace=True)
            x,y=counts([a[i] for i in selected]),counts([b[i] for i in selected])
            if x is not None and y is not None: diffs.append(y-x)
        x,y=counts(list(a.values())),counts(list(b.values()))
        result[metric]={'difference':y-x if x is not None and y is not None else None,'ci95':np.quantile(diffs,[.025,.975]).tolist() if diffs else None,'valid_replicates':len(diffs)}
    return {'seed':seed,'repetitions':repetitions,'resampling_unit':'paired call','metrics':result}

def compare_short_turns(baseline,candidate):
    def read(path):
        path=Path(path); path=path/'short_turns.json' if path.is_dir() else path
        rows=json.loads(path.read_text(encoding='utf-8')); lookup={(r['call_id'],r['idx']):r for r in rows}
        if len(rows)!=len(lookup): raise ValueError('Duplicate short-turn identifiers')
        return lookup
    a,b=read(baseline),read(candidate)
    if set(a)!=set(b): raise ValueError('Paired short-turn reference sets differ')
    if any((a[k]['text'],a[k]['bucket'])!=(b[k]['text'],b[k]['bucket']) for k in a): raise ValueError('Reference text or gap tags differ')
    rescued=sum(not a[k]['kept'] and b[k]['kept'] for k in a)
    harmed=sum(a[k]['kept'] and not b[k]['kept'] for k in a)
    discordant=rescued+harmed
    p=float(binomtest(rescued,discordant,.5,alternative='two-sided').pvalue) if discordant else 1.
    return {'n':len(a),'rescued':rescued,'harmed':harmed,'both_kept':sum(a[k]['kept'] and b[k]['kept'] for k in a),'both_lost':sum(not a[k]['kept'] and not b[k]['kept'] for k in a),'mcnemar_exact_two_sided_p':p,'recall_difference':(rescued-harmed)/len(a) if a else None,'caution':'Exploratory turn-level test. Turns within a call are correlated; do not claim significance without call-cluster sensitivity analysis.'}

def self_test():
    def turns(labels=('A','C','A'),shift=0):
        return [dict(idx=i+1,start=i*2+shift,end=i*2+1+shift,speaker=s) for i,s in enumerate(labels)]
    a=turns(); s=boundary_score(a,a); assert (s['tp'],s['fp'],s['fn'])==(2,0,0)
    s=boundary_score(a,turns(('C','A','C'))); assert s['tp']==0
    assert boundary_score(a,turns(shift=.25))['tp']==2
    assert boundary_score(a,turns(shift=.251))['tp']==0
    assert boundary_score(a,turns(('A','A','A')))['fn']==2
    u=turns(('A',None,'A')); s=boundary_score(a,u); assert s['unknown']==2 and s['tp']==0
    assert boundary_score(a,turns(shift=.4),tolerance=.5)['tp']==2
    refs=[dict(idx=1,start=0,end=.1,speaker='A'),dict(idx=2,start=.2,end=.3,speaker='C'),dict(idx=3,start=.4,end=.5,speaker='A'),dict(idx=4,start=.6,end=.7,speaker='C')]
    hyp=[dict(idx=1,start=0,end=.3,speaker='A'),dict(idx=2,start=.4,end=.7,speaker='C')]
    s=boundary_score(refs,hyp); assert s['tp']==1 and s['fn']==2
    assert binomtest(6,6,.5).pvalue==.03125
    return 'boundary matching and exact-binomial sanity tests passed'
