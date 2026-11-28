"""N0 reporting only: frozen I geometric matcher, K1 outputs; zero model calls."""
import pathlib,json,sys,csv,collections,hashlib
R=pathlib.Path(__file__).resolve().parents[2];K=R/'experiments/asr_K_20261127';D=pathlib.Path(__file__).resolve().parent
sys.path.insert(0,str(K/'bundle'));import I_metrics as m
def rd(p):return json.loads(p.read_text(encoding='utf-8'))
def save(n,x):(D/n).write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')
spec=rd(K/'SPEC.json');P=pathlib.Path(spec['data_root']);gs=rd(P/'test/ground_truth.json')['dialogues'];hy={v:rd(K/'runs'/v/'test/hypotheses.json') for v in ['U1','U3']};assert len(gs)==152
save('N0_DEFINITION.json',dict(primary='Each GT turn: frozen I one-to-one geometry overlap>=50% of both intervals, role ignored. Lost->matched win, matched->lost loss; other same. Same matched status but changed counterpart separately flagged.',stop='losses*3 >= wins, or zero wins; no claim statistical significance from this operational threshold',boundary_supplement='Frozen I all-adjacent boundary midpoint one-to-one +/-0.25s; reporting only, not substituting primary denominator',classification='D04-family confirmed only when blocked recovery bridge has different confident query clusters; neighboring components dominated by different GT speakers; U1 candidate spans the bridge. Association to turn via neighboring dominant GT indices; downstream effects separate.',model_calls=0))
def pairs(gt,ht):
 edges=[]
 for i,t in enumerate(gt):
  for j,u in enumerate(ht):
   overlap=max(0,min(t['end'],u['end'])-max(t['start'],u['start']));a=t['end']-t['start'];b=u['end']-u['start']
   if a>0 and b>0 and overlap/a>=.5 and overlap/b>=.5:edges.append((i,j,1-overlap/(a+b-overlap)))
 return dict(m.match_one_to_one(len(gt),len(ht),edges))
def brief(t):return {k:t.get(k) for k in ['idx','start','end','speaker','speaker_id','text','raw_text']}
records=[];boundary_rows=[];bridges=[];counts={};false_positives=[]
for g in gs:
 cid=g['id'];rt=g['turns'];ht={v:hy[v][cid]['turns'] for v in hy};maps={v:pairs(rt,ts) for v,ts in ht.items()};tr={v:rd(K/'runs'/v/'test/traces'/cid/'trace.json') for v in hy};local=[]
 for q in tr['U3'].get('U3_recovery_filter',{}).get('bridges',[]):
  if not q['blocked']:continue
  def dominant(c):
   vals=[max(0,min(c['end'],t['end'])-max(c['start'],t['start'])) for t in rt];best=max(vals,default=0);return vals.index(best) if best>0 else None
  a,b=dominant(q['left']),dominant(q['right']);recovery=tr['U3']['U3_recovery_filter']['original_regions'];raw=[recovery[i] for i in q['recovery_indices']];u1_union=any(r['start']<=q['left']['end']+1e-9 and r['end']>=q['right']['start']-1e-9 for r in tr['U1']['candidate_regions'])
  kind='unknown'
  if a is not None and b is not None:
   kind='within_GT_turn' if a==b else 'same_GT_speaker_boundary' if rt[a]['speaker']==rt[b]['speaker'] else 'different_GT_speaker_boundary'
  confirmed=kind=='different_GT_speaker_boundary' and q['relation']=='different' and u1_union and all(x['boundary_reason']=='reverb_only_speech' for x in raw)
  row=dict(call_id=cid,left_GT=a,right_GT=b,left=q['left'],right=q['right'],left_cluster=q['left_label'],right_cluster=q['right_label'],kind=kind,D04_family_confirmed=confirmed,U1_union_confirmed=u1_union,recovery=raw);local.append(row);bridges.append(row)
 for i,t in enumerate(rt):
  a,b=i in maps['U1'],i in maps['U3'];status='U3_win' if b and not a else 'U3_loss' if a and not b else 'same';near=[q for q in local if i in [q['left_GT'],q['right_GT']]];family='D04_family_confirmed' if any(q['D04_family_confirmed'] for q in near) else 'other_direct_bridge' if near else 'downstream_or_other_no_direct_bridge'
  match={v:brief(ht[v][maps[v][i]]) if i in maps[v] else None for v in hy};overlapping={v:[brief(u) for u in ht[v] if min(u['end'],t['end'])>max(u['start'],t['start'])] for v in hy};different=match['U1']!=match['U3'] or overlapping['U1']!=overlapping['U3']
  records.append(dict(call_id=cid,GT_idx=t['idx'],start=t['start'],end=t['end'],GT_text=t['text'],GT_role=t['speaker'],status=status,U1_matched=a,U3_matched=b,counterpart_changed=different,mechanism=family if status=='U3_win' else None,matched=match,overlapping=overlapping,associated_bridges=near))
 for v in hy:
  r,_=m.score_call(g,hy[v][cid]);assert r['turn_tp']==len(maps[v]);counts[v]=counts.get(v,0)+len(maps[v])
  false_positives.append(dict(call_id=cid,mode=v,turn_fp=r['turn_fp'],turn_fn=r['turn_fn'],hyp_turns=r['hyp_turns']))
 bb={v:m.boundaries(ts) for v,ts in ht.items()};gg=m.boundaries(rt);bm={v:dict(m.match_one_to_one(len(gg),len(b),[(i,j,abs(x-y)/.25) for i,x in enumerate(gg) for j,y in enumerate(b) if abs(x-y)<=.25+1e-9])) for v,b in bb.items()}
 for i,t in enumerate(gg):
  a,b=i in bm['U1'],i in bm['U3'];nearest=min(bb['U3'],key=lambda x:abs(x-t)) if bb['U3'] else None
  boundary_rows.append(dict(call_id=cid,GT_boundary_after_idx=rt[i]['idx'],time=t,status='U3_win' if b and not a else 'U3_loss' if a and not b else 'same',GT_left_text=rt[i]['text'],GT_right_text=rt[i+1]['text'],GT_left_role=rt[i]['speaker'],GT_right_role=rt[i+1]['speaker'],U1_time=bb['U1'][bm['U1'][i]] if a else None,U3_time=bb['U3'][bm['U3'][i]] if b else None,nearest_U3_boundary=nearest,nearest_U3_delta=nearest-t if nearest is not None else None,adjacent_GT_turns_both_U3_matched=i in maps['U3'] and i+1 in maps['U3'],U1_examples=[brief(u) for u in ht['U1'] if u['start']<rt[i+1]['end'] and u['end']>rt[i]['start']],U3_examples=[brief(u) for u in ht['U3'] if u['start']<rt[i+1]['end'] and u['end']>rt[i]['start']]))
wins=[r for r in records if r['status']=='U3_win'];loss=[r for r in records if r['status']=='U3_loss'];assert len(wins)-len(loss)==counts['U3']-counts['U1']==22
summary=dict(calls=152,GT_turns=len(records),matched=counts,wins=len(wins),losses=len(loss),same=len(records)-len(wins)-len(loss),loss_win_ratio=len(loss)/len(wins) if wins else None,stop=not wins or len(loss)*3>=len(wins),win_mechanisms=dict(collections.Counter(r['mechanism'] for r in wins)),boundary_counts=dict(collections.Counter(r['status'] for r in boundary_rows)),model_calls=0,source='K1 saved Hynt offline ad6f873b',posthoc=True)
save('all_turns.json',records);save('changed_turns.json',[r for r in records if r['counterpart_changed'] or r['status']!='same']);save('wins.json',wins);save('losses.json',loss);save('bridges.json',bridges);save('boundaries.json',boundary_rows);save('false_positives.json',false_positives);save('N0_RESULT.json',summary)
save('boundary_losses.json',[r for r in boundary_rows if r['status']=='U3_loss'])
with (D/'turns.csv').open('w',encoding='utf-8-sig',newline='') as f:
 keys=['call_id','GT_idx','start','end','GT_text','GT_role','status','U1_matched','U3_matched','counterpart_changed','mechanism'];w=csv.DictWriter(f,fieldnames=keys);w.writeheader();w.writerows({k:r[k] for k in keys} for r in records)
print(json.dumps(summary,indent=2))
