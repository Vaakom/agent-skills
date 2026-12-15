"""Index full frames for uncertain joins, pack other crops on numbered sheets."""
from functools import lru_cache
from prepare import Path,load,save,read,np,cv
import argparse

def pack(work):
    index=load(work/'selection.json')
    report=load(work/'review.json')
    full=set(report['inspect_frames'])
    gaps=load(work/'gaps.json')
    tasks=[(q['file'],q['box'],q['line'],True) for q in report['lines']]
    tasks.extend((q['frame'],q['box'],'alt',True) for q in report['unmatched'])
    tasks.extend((q['file'],q['box'],'gap',False) for q in gaps['candidates'])
    rows={f['file']:f for f in index['frames']}
    @lru_cache(maxsize=3)
    def get(file,corrected):
        path=work/(rows[file]['key']+'.png') if corrected else work.parent/file
        return read(path)
    sheets=[]
    items=[]
    y=0
    canvas=np.full((1500,2048,3),255,np.uint8)
    def flush():
        nonlocal y
        if not y:
            return
        name='sheet-%03d.png'%(len(sheets)+1)
        cv.imencode('.png',canvas[:y])[1].tofile(work/name)
        sheets.append(dict(name=name,pixels=canvas.shape[1]*y,items=items.copy()))
        items.clear()
        canvas.fill(255)
        y=0
    for file,box,label,corrected in sorted(tasks,key=lambda x:(x[0],x[1][1])):
        if file in full:
            continue
        x,t,r,b=box
        clip=get(file,corrected)[max(0,t-14):b+14,max(0,x-25):r+25]
        h,w=clip.shape[:2]
        if h>1490 or w>1930 or not w or not h:
            full.add(file)
            continue
        if y+h+6>len(canvas):
            flush()
        cv.putText(canvas,str(label),(4,y+min(h,24)),cv.FONT_HERSHEY_SIMPLEX,.57,(120,55,0),1,cv.LINE_AA)
        canvas[y:y+h,105:105+w]=clip
        items.append(dict(file=file,seconds=rows[file]['seconds'],box=box,label=label,y=y,corrected=corrected))
        y+=h+6
    flush()
    from PIL import Image
    def pixels(file):
        with Image.open(work.parent/file) as im:
            return im.width*im.height
    before=sum(map(pixels,rows))
    after=sum(map(pixels,full))+sum(s['pixels'] for s in sheets)
    save(work/'pack.json',dict(full_frames=sorted(full),sheets=sheets,raw_pixels=before,review_pixels=after,
                               unavailable=gaps['unavailable']))
    print(len(full),'full frames,',len(sheets),'sheets,',before,'->',after,'pixels')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('work',type=Path)
    pack(parser.parse_args().work)
