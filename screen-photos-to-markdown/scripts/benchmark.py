"""Evaluate local, verified line samples and frame coverage without sending inputs."""
from assemble import windows,load,save,Path,norm
from rapidfuzz.distance import Levenshtein
import argparse

def score(ref,lines):
    # Nearest single detected line. Splits/missing lines are penalized.
    options=[norm(t) for t in lines]+['']
    return sum(min(Levenshtein.distance(norm(t),a) for a in options) for t in ref)

def grams(s):
    v=norm(s)
    return {v[i:i+8] for i in range(len(v)-7)}

def measure(work):
    index=load(work/'selection.json')
    ref=load(work/'sample-reference.json')
    frames=index['frames']
    base=work/next(f['key'] for f in frames if f['file']==ref['file'])
    src=work.parent/(ref['file']+'.layout')
    cases={'original':[v[4] for v in windows(src.resolve(strict=True))],
           'win':[v[4] for v in windows(base.with_suffix('.png.ru.layout').resolve(strict=True))]}
    for name in ['pp','tess']:
        cases[name]=[v[4] for v in load(base.with_suffix('.'+name+'.json'))]
    doc=load(work/'evidence.json')
    cases['draft']=[r['text'] for r in doc if any(v['frame']==ref['file'] for v in r['votes'])]
    review=load(work/'review.json')
    result={'frames':len(frames),'selected':len(index['groups']),
            'reference_lines':len(ref['lines']),'characters':sum(len(norm(t)) for t in ref['lines']),
            'errors':{k:score(ref['lines'],lines) for k,lines in cases.items()},
            'lines':len(doc),'flags':len(review['lines']),
            'unconfirmed':sum(j['offset'] is None for j in review['joins'][1:])}
    # Independent proxy against a previous transcription, never used to correct the draft.

    save(work/'metrics.json',result)
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('work',type=Path)
    parser.add_argument('--reference',type=Path)
    args=parser.parse_args()
    result=measure(args.work)
    if args.reference:
        import re
        ref=grams(re.sub(r'<[^>]+>|\[\[.*?\]\]',' ',args.reference.read_text('utf-8-sig')))
        index=load(args.work/'selection.json')
        frames=index['frames']
        old=set()
        for f in frames:
            old.update(grams(' '.join(r[4] for r in windows((args.work.parent/(f['file']+'.layout')).resolve(strict=True)))))
        new=grams((args.work/'draft.md').read_text('utf8'))
        pool=set()
        for g in index['groups']:
            base=args.work/frames[g['best']]['key']
            for name in ['pp','tess','win']:
                rows=(windows(base.with_suffix('.png.ru.layout').resolve(strict=True)) if name=='win'
                      else load(base.with_suffix('.'+name+'.json')))
                pool.update(grams(' '.join(t[4] for t in rows)))
        result['pool_8grams_pct']=round(len(pool&ref)*100/max(1,len(ref)),1)
        result['reference_8grams_pct']=[round(len(s&ref)*100/max(1,len(ref)),1) for s in [old,new]]
        save(args.work/'metrics.json',result)
    print(result)
