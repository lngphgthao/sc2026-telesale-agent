"""Pure interval eligibility policy. No GT, text, call ids, roles or noise labels."""
NEARBY_GAP = 0.05  # Existing union threshold, not a newly selected constant.
def filter_bridges(regions):
    vad=sorted([(i,r) for i,r in enumerate(regions) if r.get('boundary_reason')!='reverb_only_speech'],key=lambda x:x[1]['start'])
    components=[]
    for i,r in vad:
        if components and r['start']<=components[-1]['end']+NEARBY_GAP:
            components[-1]['end']=max(components[-1]['end'],r['end']);components[-1]['indices'].append(i)
        else:components.append(dict(start=r['start'],end=r['end'],indices=[i]))
    recovery=sorted([(i,r) for i,r in enumerate(regions) if r.get('boundary_reason')=='reverb_only_speech'],key=lambda x:x[1]['start'])
    blocked=set();bridges=[]
    for left,right in zip(components,components[1:]):
        reach=left['end'];path=[]
        for i,r in recovery:
            if r['end']<=left['end'] or r['start']>=right['start']:continue
            if r['start']>reach+NEARBY_GAP:break
            if r['end']>reach:reach=r['end'];path.append(i)
        if path and right['start']<=reach+NEARBY_GAP:
            blocked.update(path);bridges.append(dict(left=left,right=right,recovery_indices=path,reason='recovery_chain_erases_original_Silero_gap_via_existing_50ms_union'))
    return [r for i,r in enumerate(regions) if i not in blocked],dict(components=components,bridges=bridges,blocked_indices=sorted(blocked),blocked_regions=[regions[i] for i in sorted(blocked)])
