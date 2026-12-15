"""Build a traceable draft and a review queue. Never write into a vault."""
from collections import Counter
import re, statistics
from rapidfuzz.fuzz import ratio,partial_ratio
from prepare import options,prepare,save,read,load,cv
from pathlib import Path

def norm(t):
    return re.sub(r'\W','',t.casefold())

def windows(path):
    if path.exists():
        for line in path.read_text('utf-8-sig').splitlines():
            if line:
                x,y,r,h,t=line.split('\t',4)
                yield [int(x),int(y),int(r),int(y)+int(h),t,None]

def overlap(a,b):
    return max(0,min(a[2],b[2])-max(a[0],b[0]))

def same(a,b):
    return (abs((a[1]+a[3]-b[1]-b[3])/2)<max(7,.5*max(a[3]-a[1],b[3]-b[1]))
            and overlap(a,b)>.62*max(a[2]-a[0],b[2]-b[0]))

def rows_for(out,row,names,lang,extras):
    base=out/row['key']
    all_rows={}
    for name in names:
        if name=='win':
            path=base.with_suffix('.png.'+lang+'.layout')
            all_rows[name]=list(windows(path.resolve(strict=True)))
        else:
            all_rows[name]=load(base.with_suffix('.'+name+'.json'))
    primary=next((k for k,v in all_rows.items() if v),names[0])
    rows=[]
    for name,boxes in all_rows.items():
        for box in boxes:
            if not norm(box[4]):
                continue
            match=next((x for x in rows if same(box,x['box'])),None)
            if not match:
                if name!=primary:
                    if len(norm(box[4]))>=8 and not any(overlap(x['box'],box)>0 and abs(x['box'][1]-box[1])<24 for x in rows):
                        extras.append(dict(frame=row['file'],engine=name,box=box[:4],text=box[4]))
                    continue
                match=dict(box=box[:4],votes=[])
                rows.append(match)
            match['votes'].append(dict(engine=name,frame=row['file'],seconds=row['seconds'],
                                       key=row['key'],text=box[4],score=box[5],box=box[:4]))
    for x in rows:
        x['text']=x['votes'][0]['text']
    return sorted(rows,key=lambda x:(x['box'][1]//12,x['box'][0]))

def stitch(prev,curr):
    # Only unique long anchors count. Keep both sides when alignment fails.
    matches=[]
    for a in prev:
        t=norm(a['text'])
        if len(t)<14 or sum(norm(b['text'])==t for b in prev)>1:
            continue
        hits=[b for b in curr if ratio(t,norm(b['text']))>=88 and abs(a['box'][0]-b['box'][0])<130]
        if len(hits)==1:
            matches.append((a['box'][1]-hits[0]['box'][1],len(t)))
    if not matches:
        return None
    d=max(matches,key=lambda m:sum(min(n,60) for delta,n in matches if abs(delta-m[0])<24))[0]
    anchors=[v for v,n in matches if abs(v-d)<24]
    if len(anchors)<2 or d < -45:
        return None
    return round(statistics.median(anchors))

def decide(row):
    vs=row['votes']
    # Preserve punctuation and digit differences even if normalized text agrees.
    counts=Counter(re.sub(r'\s','',v['text']) for v in vs)
    best=max(vs,key=lambda v:(counts[re.sub(r'\s','',v['text'])],v['engine']==vs[0]['engine'],v['score'] or 0))
    # Prefer Windows' script handling for full bilingual lines when no majority exists.
    if len(norm(best['text']))>=45 and max(counts.values())*2<=len(vs):
        long=[v for v in vs if v['engine']=='win' and ratio(norm(v['text']),norm(best['text']))>=85]
        if long:
            best=max(long,key=lambda v:sum(ratio(norm(v['text']),norm(w['text'])) for w in vs))
    t=best['text']
    issues=[]
    if len(vs)==1 and (best['score'] or 0)<.94:
        issues.append('single')
    if any(ratio(norm(t),norm(v['text']))<90 for v in vs) and counts.most_common(1)[0][1]*2<=len(vs):
        issues.append('disagreement')
    if len({tuple(re.findall(r'\d+',v['text'])) for v in vs})>1:
        issues.append('digits')
    if re.search('[а-яё][a-z]|[a-z][а-яё]|[�¦]',t,re.I):
        issues.append('mixed')
    if re.search(r'^\s*\d+([.]\d+)*[.)]|\[\d+\]|^\s*\d+\s*$',t) and len(vs)<2:
        issues.append('number')
    row.update(text=t,source=best,issues=issues)

def audit(rows):
    seen=set()
    last={}
    refs=set()
    notes=set()
    for row in rows:
        t=row['text'].strip()
        n=norm(t)
        if len(n)>45 and n in seen:
            row['issues'].append('repeat')
        seen.add(n)
        m=re.match(r'^(\d+(?:\.\d+)*)\.\s*[^\d]',t)
        if m:
            parts=m[1].split('.')
            key='.'.join(parts[:-1])
            num=int(parts[-1])
            if key in last and num!=last[key]+1:
                row['issues'].append('sequence')
            last[key]=num
        refs.update(re.findall(r'\[(\d+)\]',t))
        notes.update(re.findall(r'^\[(\d+)\]',t))
    return sorted(refs-notes)

def hints(out,frames,doc):
    # Suggest a crop only. Static bars can also contain a real document heading.
    seen=Counter()
    for frame in frames:
        src=out.parent/frame['file']
        path=Path(str(src)+'.ru.layout')
        if not path.exists():
            path=Path(str(src)+'.layout')
        seen.update({(norm(t),round(y/40)*40) for x,y,r,b,t,_ in windows(path)
                     if len(norm(t))>6})
    bars=[dict(token=t,y=y,count=k) for (t,y),k in seen.most_common()
          if k>=max(3,len(frames)*.55)]
    save(out/'fixed.json',bars)
    glossary=out/'terms.txt'
    if glossary.exists():
        from rapidfuzz.process import extractOne
        terms=glossary.read_text('utf-8-sig').split()
        for row in doc:
            for word in re.findall(r'[\w.-]{4,}',row['text']):
                hit=extractOne(word.strip('.'),terms,scorer=ratio,score_cutoff=78)
                if hit and hit[1]<100:
                    row['issues'].append('term')
                    row.setdefault('suggestions',[]).append(hit[0])

def coverage(out,frames,doc,lang):
    missing=[]
    unavailable=[]
    known=[norm(row['text']) for row in doc]
    from rapidfuzz.process import extractOne
    for frame in frames:
        path=out.parent/frame['file']
        src=Path(str(path)+'.'+lang+'.layout')
        legacy=Path(str(path)+'.layout')
        if not src.exists() and lang=='ru':
            src=legacy
        if not src.exists() or src.stat().st_mtime<path.stat().st_mtime:
            unavailable.append(frame['file'])
            continue
        for x,y,r,b,text,_ in windows(src):
            token=norm(text)
            if len(token)<18 or extractOne(token,known,scorer=ratio,score_cutoff=84):
                continue
            if any(len(s)>len(token) and partial_ratio(token,s,score_cutoff=92) for s in known):
                continue
            missing.append(dict(file=frame['file'],seconds=frame['seconds'],box=[x,y,r,b],text=text))
            known.append(token)
    save(out/'gaps.json',dict(unavailable=unavailable,candidates=missing))

def assemble(out,frames,groups,names,lang='ru'):
    doc=[]
    prev=[]
    joins=[]
    special=[]
    extras=[]
    for g in groups:
        row=frames[g['best']]
        curr=rows_for(out,row,names,lang,extras)
        if len(curr)<6 or sum(len(a['text'])<18 for a in curr)>.5*len(curr):
            special.append(row['file'])
        delta=stitch(prev,curr) if prev and curr else None
        if joins and delta is None:
            special.extend([joins[-1]['file'],row['file']])
        joins.append(dict(file=row['file'],offset=delta))
        carry=[]
        used=set()
        for item in curr:
            hit=None
            if delta is not None:
                x,y,r,b=item['box']
                candidates=[a for a in prev if id(a) not in used
                            and (same([x,y+delta,r,b+delta],a['box']) or
                                 (len(norm(item['text']))>=9 and abs(a['box'][1]-y-delta)<38
                                  and abs(a['box'][0]-x)<100 and ratio(norm(a['text']),norm(item['text']))>=90))
                            and ratio(norm(a['text']),norm(item['text']))>=75]
                if len(candidates)==1:
                    hit=candidates[0]
                    used.add(id(hit))
            if hit:
                hit['votes'].extend(item['votes'])
                item['votes']=hit['votes']
            else:
                doc.append(item)
            carry.append(item)
        prev=carry
    for row in doc:
        decide(row)
    notes=audit(doc)
    hints(out,frames,doc)
    coverage(out,frames,doc,lang)
    queue=[]
    for i,r in enumerate(doc):
        if r['issues']:
            v=r['source']
            queue.append(dict(line=i+1,file=v['frame'],seconds=v['seconds'],key=v['key'],
                              box=v['box'],issues=r['issues'],text=r['text']))
    save(out/'evidence.json',doc)
    save(out/'review.json',dict(joins=joins,inspect_frames=sorted(set(special)),missing_notes=notes,lines=queue,unmatched=extras))
    (out/'draft.md').write_text('\n\n'.join(r['text'] for r in doc)+'\n','utf8')
    print(len(doc),'lines,',len(queue),'flagged,',max(0,sum(j['offset'] is None for j in joins)-1),'uncertain joins')
    return doc

def crops(out,ids):
    for line in load(out/'review.json')['lines']:
        if line['line'] in ids:
            x,y,r,b=line['box']
            im=read(out/(line['key']+'.png'))
            clip=im[max(0,y-18):b+18,max(0,x-30):r+30]
            cv.imencode('.png',clip)[1].tofile(out/('review-%05d.png'%line['line']))

if __name__=='__main__':
    parser=options()
    parser.add_argument('--crops',type=int,nargs='+')
    parser.add_argument('--cached',action='store_true')
    args=parser.parse_args()
    out=args.folder/'ocr-work'
    if args.crops:
        crops(out,args.crops)
    else:
        if args.cached:
            index=load(out/'selection.json')
            frames,groups=index['frames'],index['groups']
        else:
            out,frames,groups=prepare(args)
        assemble(out,frames,groups,args.engines,args.language)
