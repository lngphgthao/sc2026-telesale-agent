"""Evaluation only: references must never enter ASR inference."""
import argparse,collections,csv,hashlib,json,re,unicodedata
from pathlib import Path
from short_turn_metrics import boundary_score,compare_short_turns,cluster_bootstrap,self_test

def norm(text):
    return ' '.join(re.sub(r'[^\w\s]',' ',unicodedata.normalize('NFC',text.lower())).split())

def align(a,b):
    # Deterministic minimum edit alignment, preferring diagonal on ties.
    dp=[list(range(len(b)+1))]
    for i,x in enumerate(a,1):
        row=[i]
        for j,y in enumerate(b,1): row.append(min(dp[-1][j]+1,row[-1]+1,dp[-1][j-1]+(x!=y)))
        dp.append(row)
    i,j=len(a),len(b); pairs=[]
    while i or j:
        if i and j and dp[i][j]==dp[i-1][j-1]+(a[i-1]!=b[j-1]): pairs.append((i-1,j-1)); i-=1; j-=1
        elif j and dp[i][j]==dp[i][j-1]+1: pairs.append((None,j-1)); j-=1
        else: pairs.append((i-1,None)); i-=1
    return dp[-1][-1],pairs[::-1]

def gap_group(gap):
    if gap is None: return 'first_turn'
    if .35<=gap<=.5: return '0.35-0.5'
    if .5<gap<=.7: return '0.5-0.7'
    if .7<gap<=.9: return '0.7-0.9'
    return 'outside_range'

def load_hyp(path):
    if path.is_dir(): path=path/'hypotheses.json'
    h=json.loads(path.read_text(encoding='utf-8'))
    if 'transcript_id' in h: h={h['transcript_id']:h}
    return h

def entities(turn):
    return {(k,json.dumps(v,ensure_ascii=False,sort_keys=True)) for k,v in turn.get('entities',{}).items()}

def one(g,h,segments):
    try:
        from meeteval.io import SegLST
        from meeteval.wer import cpwer,tcpwer
    except ImportError:
        SegLST=None
    from pyannote.core import Annotation,Segment
    from pyannote.metrics.diarization import DiarizationErrorRate
    rt=g['turns']; ht=h.get('turns',h.get('speaker_segments',[]))
    ref=[dict(t,start=s['start'],end=s['end']) for t,s in zip(rt,segments)]
    assert len(rt)==len(segments)
    assert all(t['idx']==s['idx'] and t['speaker']==s['speaker'] for t,s in zip(rt,segments))
    for ts in (ref,ht):
        assert all(t['end']>=t['start'] and t['start']>=0 for t in ts)
    rw=[(w,i) for i,t in enumerate(ref) for w in norm(t['text']).split()]
    hw=[(w,i) for i,t in enumerate(ht) for w in norm(t['text']).split()]
    err,pairs=align([w for w,i in rw],[w for w,i in hw])
    owners=collections.defaultdict(list)
    for ri,hi in pairs:
        if hi is not None: owners[hw[hi][1]].append(rw[ri][1] if ri is not None else None)
    short=[]; boundaries=[]
    for i,t in enumerate(ref):
        gap=t['start']-ref[i-1]['end'] if i else None
        bucket=gap_group(gap)
        if i: boundaries.append(dict(idx=t['idx'],gap=gap,bucket=bucket))
        if t['end']-t['start']>1 and len(norm(t['text']).split())>3: continue
        candidates=[]
        for j,u in enumerate(ht):
            overlap=max(0,min(t['end'],u['end'])-max(t['start'],u['start']))/max(1e-9,t['end']-t['start'])
            own=owners[j]; extra=sum(x!=i for x in own); target=sum(x==i for x in own)
            kept=overlap>=.5 and extra<=2 and u.get('speaker')==t['speaker'] and target>0
            candidates.append(dict(hyp_idx=u.get('idx'),overlap=overlap,foreign_or_unaligned_words=extra,target_aligned_words=target,correct_role=u.get('speaker')==t['speaker'],kept=kept))
        short.append(dict(call_id=g['id'],idx=t['idx'],text=t['text'],bucket=bucket,kept=any(x['kept'] for x in candidates),candidates=[x for x in candidates if x['overlap']>0]))
    def seglst(ts):
        return SegLST([dict(session_id=g['id'],speaker=t.get('speaker') or 'UNKNOWN',start_time=t['start'],end_time=t['end'],words=norm(t['text'])) for t in ts if norm(t['text'])])
    cr=cpwer(seglst(ref),seglst(ht))[g['id']] if SegLST else None
    tr=tcpwer(seglst(ref),seglst(ht),collar=5)[g['id']] if SegLST else None
    def annotation(ts):
        a=Annotation(uri=g['id'])
        for i,t in enumerate(ts):
            if t['end']>t['start']: a[Segment(t['start'],t['end']),i]=t.get('speaker') or 'UNKNOWN'
        return a
    der=DiarizationErrorRate(collar=.25,skip_overlap=False)(annotation(ref),annotation(ht),detailed=True)
    # Entity F1 uses output idx, as in BTC turn-based comparison.
    lookup={t['idx']:t for t in ht}; tp=fp=fn=0
    for t in rt:
        a=entities(t); b=entities(lookup.get(t['idx'],{})); tp+=len(a&b); fp+=len(b-a); fn+=len(a-b)
    for t in ht:
        if t['idx'] not in {r['idx'] for r in rt}: fp+=len(entities(t))
    rc=''.join(w for w,i in rw); hc=''.join(w for w,i in hw)
    from kaldialign import edit_distance
    row=dict(call_id=g['id'],noisy=bool(g.get('noisy')),gt_turns=len(rt),hyp_turns=len(ht),extra_turns=max(0,len(ht)-len(rt)),missing_turns=max(0,len(rt)-len(ht)),short_total=len(short),short_kept=sum(x['kept'] for x in short),word_errors=err,words=len(rw),char_errors=edit_distance(rc,hc)['total'],chars=len(rc),cp_errors=cr.errors if cr else None,cp_length=cr.length if cr else None,tcp_errors=tr.errors if tr else None,tcp_length=tr.length if tr else None,der_total=der['total'],der_error=sum(der[k] for k in ['false alarm','missed detection','confusion']),entity_tp=tp,entity_fp=fp,entity_fn=fn,wall_seconds=h.get('benchmark_wall_seconds'))
    bs=boundary_score(ref,ht)
    row.update(boundary_tp=bs['tp'],boundary_fp=bs['fp'],boundary_fn=bs['fn'])
    loose=boundary_score(ref,ht,.5)
    row.update(boundary_unknown=bs['unknown'],boundary_wrong_or_missing=bs['wrong_or_missing'],boundary_unknown_predictions=bs['unknown_predictions'],boundary50_tp=loose['tp'],boundary50_fp=loose['fp'],boundary50_fn=loose['fn'])
    small=[r for r in bs['reference'] if .35<=r['gap']<=.5]
    row.update(short_gap_boundary_tp=sum(r['matched'] for r in small),short_gap_boundary_fn=sum(not r['matched'] for r in small))
    bs['sensitivity_0.5s']=loose
    for r in bs['reference']:
        r['bucket']=gap_group(r['gap'])
    boundaries=bs
    return row,short,boundaries

def aggregate(rows):
    totals={k:sum(r[k] for r in rows) for k in rows[0] if isinstance(rows[0][k],(int,float)) and k not in ('noisy','wall_seconds')}
    for k in ('cp_errors','cp_length','tcp_errors','tcp_length'): totals.setdefault(k,None)
    def ratio(a,b): return a/b if b else None
    return dict(calls=len(rows),boundary_recall=ratio(totals['boundary_tp'],totals['boundary_tp']+totals['boundary_fn']),boundary_precision=ratio(totals['boundary_tp'],totals['boundary_tp']+totals['boundary_fp']),short_turn_recall=ratio(totals['short_kept'],totals['short_total']),WER=ratio(totals['word_errors'],totals['words']),CER=ratio(totals['char_errors'],totals['chars']),cpWER=ratio(totals['cp_errors'],totals['cp_length']),tcpWER=ratio(totals['tcp_errors'],totals['tcp_length']),DER=ratio(totals['der_error'],totals['der_total']),entity_F1=ratio(2*totals['entity_tp'],2*totals['entity_tp']+totals['entity_fp']+totals['entity_fn']),totals=totals,wall_seconds=sum(r['wall_seconds'] for r in rows if r['wall_seconds'] is not None) if any(r['wall_seconds'] is not None for r in rows) else None)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--gt',type=Path,required=True); ap.add_argument('--hyp',type=Path); ap.add_argument('--out',type=Path,required=True); ap.add_argument('--self-test',action='store_true'); ap.add_argument('--compare-baseline',type=Path); args=ap.parse_args()
    gpath=args.gt/'ground_truth.json'; gt=json.loads(gpath.read_text(encoding='utf-8'))
    hyp={d['id']:d for d in gt['dialogues']} if args.self_test else load_hyp(args.hyp)
    assert set(hyp)=={d['id'] for d in gt['dialogues']},'Coverage must match exactly'
    rows=[]; shorts=[]; bounds={}
    for g in gt['dialogues']:
        s=json.loads((args.gt/'audio'/(g['id']+'.segments.json')).read_text(encoding='utf-8'))['segments']
        row,st,b=one(g,hyp[g['id']],s); rows.append(row); shorts+=st; bounds[g['id']]=b
    summary={'all':aggregate(rows)}
    for noisy in (False,True):
        rs=[r for r in rows if r['noisy']==noisy]
        if rs: summary['noisy' if noisy else 'clean']=aggregate(rs)
    for key in list(summary):
        totals=summary[key]['totals']; denom=totals['boundary_tp']+totals['boundary_fn']
        summary[key]['boundary_status_counts']={k:totals['boundary_'+v] for k,v in [('correct_direction','tp'),('unknown_role_candidate','unknown'),('wrong_or_missing','wrong_or_missing')]}
        summary[key]['boundary_recall_0.5s']=totals['boundary50_tp']/(totals['boundary50_tp']+totals['boundary50_fn']) if totals['boundary50_tp']+totals['boundary50_fn'] else None
        summary[key]['boundary_precision_0.5s']=totals['boundary50_tp']/(totals['boundary50_tp']+totals['boundary50_fp']) if totals['boundary50_tp']+totals['boundary50_fp'] else None
        summary[key]['boundary_unknown_predictions']=totals['boundary_unknown_predictions']
    summary['gap_groups']={}
    for bucket in ['0.35-0.5','0.5-0.7','0.7-0.9','first_turn','outside_range']:
        ss=[x for x in shorts if x['bucket']==bucket]; ids={cid for cid,bs in bounds.items() if any(b['bucket']==bucket for b in bs['reference'])}
        summary['gap_groups'][bucket]={'short_total':len(ss),'short_kept':sum(x['kept'] for x in ss),'short_turn_recall':sum(x['kept'] for x in ss)/len(ss) if ss else None,'calls_containing_boundary':aggregate([r for r in rows if r['call_id'] in ids]) if ids else None}
        br=[r for bs in bounds.values() for r in bs['reference'] if r['bucket']==bucket]
        summary['gap_groups'][bucket]['boundary_recall']=sum(r['matched'] for r in br)/len(br) if br else None
        summary['gap_groups'][bucket]['boundary_reference_count']=len(br)
    if args.self_test:
        self_test()
        a=summary['all']; assert a['short_turn_recall']==1 and all(a[k]==0 for k in ('WER','CER','DER')) and all(a[k] in (None,0) for k in ('cpWER','tcpWER')) and a['entity_F1']==1,a
        assert a['boundary_precision']==a['boundary_recall']==1
    args.out.mkdir(parents=True,exist_ok=False)
    for name,value in [('summary',summary),('short_turns',shorts),('boundaries',bounds)]: (args.out/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    if args.compare_baseline:
        result=compare_short_turns(args.compare_baseline,args.out)
        (args.out/'mcnemar.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    with (args.out/'calls.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    if args.compare_baseline:
        (args.out/'cluster_bootstrap.json').write_text(json.dumps(cluster_bootstrap(args.compare_baseline,args.out),indent=2),encoding='utf-8')
    import importlib.metadata as md
    versions={}
    for p in ['meeteval','pyannote.metrics']:
        try: versions[p]=md.version(p)
        except md.PackageNotFoundError: versions[p]=None
    (args.out/'scorer_manifest.json').write_text(json.dumps({'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'gt_sha256':hashlib.sha256(gpath.read_bytes()).hexdigest(),'versions':versions,'self_test':args.self_test},indent=2),encoding='utf-8')
    print(json.dumps(summary['all'],indent=2))

if __name__=='__main__': main()
