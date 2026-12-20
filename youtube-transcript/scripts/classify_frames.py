"""Local-only layout hints for the selected PNGs. No browser or speech dependencies."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile

import cv2 as cv
import numpy as np
import tesserocr as tess

VERSION = 2
LABELS = {'table', 'diagram', 'review', 'skip'}
FIELDS = {'label','reason','boxes','links','joints','aligned_rows','words','edge_density','kinds'}


def write_json(path, data):
    with tempfile.NamedTemporaryFile('w', dir=path.parent, encoding='utf8', delete=False) as out:
        json.dump(data, out, ensure_ascii=False, allow_nan=False)
    Path(out.name).replace(path)


def read_words(gray, api):
    h,w = gray.shape
    scale = min(2, 1800/max(h,w))
    a = cv.resize(gray, None, fx=scale, fy=scale, interpolation=cv.INTER_CUBIC)
    api.SetImageBytes(a.tobytes(), a.shape[1], a.shape[0], 1, a.shape[1])
    words = []
    for line in api.GetTSVText(0).splitlines():
        fields = line.split('\t', 11)
        if len(fields)!=12 or fields[0]!='5' or float(fields[10])<40:
            continue
        x,y,b,d = (round(int(v)/scale) for v in fields[6:10])
        if b and d and fields[11].strip():
            words.append((x,y,b,d,fields[11]))
    return words


def columns(words,w,h):
    # Repeated left edges after gaps on the same baseline, not just indented lines.
    rows = []
    for x,y,b,d,s in sorted(words,key=lambda a:a[1]+a[3]/2):
        mid = y+d/2
        if not rows or mid-rows[-1][0]>max(3,d*.45):
            rows.append((mid,[]))
        rows[-1][1].append((x,b))
    starts = []
    for y, items in rows:
        items.sort()
        for (x,b),(u,_) in zip(items,items[1:]):
            if u-x-b>w*.028 and u-items[0][0]>w*.11:
                starts.append((u,y,items[0][0]))
    return max((len({y for x,y,l in starts if abs(x-u)<w*.023 and abs(l-left)<w*.04})
                for u,_,left in starts),default=0)


def geometry(gray):
    h,w = gray.shape
    edges = cv.Canny(gray,35,110)
    horizontal = cv.morphologyEx(edges,cv.MORPH_OPEN,np.ones((1,max(15,w//18)),np.uint8))
    vertical = cv.morphologyEx(edges,cv.MORPH_OPEN,np.ones((max(12,h//15),1),np.uint8))
    kernel = np.ones((7,7),np.uint8)
    joints = cv.bitwise_and(cv.dilate(horizontal,kernel),cv.dilate(vertical,kernel))
    intersections = cv.connectedComponents(joints)[0]-1
    boxes = []
    for contour in cv.findContours(edges,cv.RETR_LIST,cv.CHAIN_APPROX_SIMPLE)[0]:
        x,y,b,d = cv.boundingRect(contour)
        if not (w*.052<b<w*.48 and h*.043<d<h*.42 and .85<b/d<7):
            continue
        if cv.contourArea(contour)<.72*b*d:
            continue
        if any(abs(x-X)+abs(y-Y)+abs(b-B)+abs(d-D)<18 for X,Y,B,D in boxes):
            continue
        boxes.append((x,y,b,d))
        if len(boxes)>=80:
            break
    connections = []
    for x,y,b,d in boxes:
        for X,Y,B,D in boxes:
            gap = X-x-b
            lo,hi = max(y,Y)+3,min(y+d,Y+D)-3
            if 5<=gap<w*.22 and hi-lo>5:
                strip = edges[lo:hi,x+b:X]
                if (strip>0).sum(axis=1).max()>=gap*.48:
                    connections.append(((x,y,b,d),(X,Y,B,D)))
            gap = Y-y-d
            lo,hi = max(x,X)+3,min(x+b,X+B)-3
            if 5<=gap<h*.24 and hi-lo>5:
                strip = edges[y+d:Y,lo:hi]
                if (strip>0).sum(axis=0).max()>=gap*.48:
                    connections.append(((x,y,b,d),(X,Y,B,D)))
    return len(boxes),connections,intersections,float((edges>0).mean())


def classify(gray,api):
    h,w = gray.shape
    boxes,connections,joints,density = geometry(gray)
    links=len(connections)
    words = read_words(gray,api) if gray.max()!=gray.min() else []
    if joints>=9 and boxes>=3 and len(words)<5:
        # Grid lines can cause sparse-text segmentation to return no cells.
        ink = cv.threshold(gray,0,255,cv.THRESH_BINARY_INV|cv.THRESH_OTSU)[1]
        a = cv.morphologyEx(ink,cv.MORPH_OPEN,np.ones((1,max(24,w//10)),np.uint8))
        b = cv.morphologyEx(ink,cv.MORPH_OPEN,np.ones((max(24,h//10),1),np.uint8))
        clean = gray.copy()
        clean[cv.dilate(a|b,np.ones((3,3),np.uint8))>0]=255
        words = max(words,read_words(clean,api),key=len)
    # Labels inside connected flowchart nodes often line up like table cells.
    nodes={box for pair in connections for box in pair}
    outside=[word for word in words if not any(
        x<=word[0]+word[2]/2<=x+b and y<=word[1]+word[3]/2<=y+d
        for x,y,b,d in nodes)]
    aligned = columns(outside,w,h)
    text = ' '.join(v[-1] for v in words)
    code = bool(re.search(r'\b(def|import|return|function|const|class|public|void)\b|[{};]{2}',text))
    kinds = []
    if not code and len(words)>=6 and aligned>=3:
        kinds.append('table')
    if boxes>=2 and links and (len(words)>=2 or links>=2):
        kinds.append('diagram')
        label,reason = 'diagram','linked_boxes'
    elif 'table' in kinds:
        label,reason = 'table','aligned_columns'
    elif not code and len(words)>=5 and joints>=9 and boxes>=3:
        kinds.append('table')
        label,reason = 'table','grid_and_text'
    elif density==0 and not words and int(gray.max())-int(gray.min())<10:
        label,reason = 'skip','blank'
    elif not boxes and joints<3 and not links and aligned<2 and len(words)<=4 and density<.045:
        label,reason = 'skip','sparse_scene'
    else:
        label,reason = 'review','code_or_uncertain' if code else 'uncertain_layout'
    return dict(label=label,reason=reason,kinds=kinds,boxes=boxes,links=links,joints=joints,
                aligned_rows=aligned,words=len(words),edge_density=round(density,4))


def signature(models):
    digest=hashlib.sha256()
    digest.update(f'{VERSION}:{cv.__version__}:{tess.tesseract_version()}:rus+eng:sparse'.encode())
    for lang in ('rus','eng'):
        digest.update((models/(lang+'.traineddata')).read_bytes())
    return digest.hexdigest()


def valid(hints):
    if not isinstance(hints,dict) or set(hints)!=FIELDS:
        return False
    label=hints['label']
    if not isinstance(label,str) or label not in LABELS or not isinstance(hints['reason'],str):
        return False
    for key in ('boxes','links','joints','aligned_rows','words'):
        if type(hints[key]) is not int or hints[key]<0:
            return False
    density=hints['edge_density']
    if type(density) not in (int,float) or not 0<=density<=1:
        return False
    expected={'table':[['table']], 'diagram':[['diagram'],['table','diagram']],
              'skip':[[]], 'review':[[]]}
    return hints['kinds'] in expected[label]


def run(manifest,models):
    directory=manifest.parent.resolve()
    if (manifest.is_symlink() or manifest.resolve().parent!=directory or
            directory!=manifest.parent.parent.resolve()/manifest.parent.name):
        raise ValueError('manifest location')
    data=json.loads(manifest.read_text('utf8'))
    cache=directory.parent/'classification'
    if cache.is_symlink() or cache.resolve().parent!=directory.parent:
        raise ValueError('cache location')
    cache.mkdir(exist_ok=True)
    engine=signature(models)
    report=dict(id=data['id'],start=data['start'],end=data['end'],engine=engine,
                version=VERSION,frames=[],processed=0,reused=0,errors=0)
    api=None
    try:
        for frame in data['frames']:
            row={k:frame[k] for k in ('time','file','sha256','repeats') if k in frame}
            report['frames'].append(row)
            try:
                name=frame['file']
                if not re.fullmatch(r'frame-[0-9]+\.png',name):
                    raise ValueError('path')
                path=directory/name
                if path.is_symlink() or path.resolve().parent!=directory:
                    raise ValueError('path')
                raw=path.read_bytes()
                sha=hashlib.sha256(raw).hexdigest()
                if sha!=frame['sha256'] or not raw.startswith(b'\x89PNG\r\n\x1a\n'):
                    raise ValueError('digest')
                entry=cache/f'{sha}.json'
                if entry.is_symlink():
                    raise ValueError('path')
                try:
                    saved=json.loads(entry.read_text('utf8'))
                    hints=saved['hints']
                    if saved['sha256']!=sha or saved['engine']!=engine or not valid(hints):
                        raise ValueError('cache')
                    row.update(hints)
                    report['reused']+=1
                    continue
                except (ValueError,TypeError,KeyError,OSError):
                    pass
                gray=cv.imdecode(np.frombuffer(raw,np.uint8),cv.IMREAD_GRAYSCALE)
                if gray is None:
                    raise ValueError('decode')
                if api is None:
                    api=tess.PyTessBaseAPI(path=str(models),lang='rus+eng',psm=tess.PSM.SPARSE_TEXT)
                hints=classify(gray,api)
                write_json(entry,dict(engine=engine,sha256=sha,hints=hints))
                row.update(hints)
                report['processed']+=1
            except Exception as exc:
                row.update(label='review',reason='error',error=type(exc).__name__)
                report['errors']+=1
    finally:
        if api is not None:
            api.End()
    report['priority']={kind:[r['file'] for r in sorted(
        (r for r in report['frames'] if kind in r.get('kinds',[])),
        key=lambda r:(r[field],r['words']),reverse=True)]
        for kind,field in [('table','aligned_rows'),('diagram','links')]}
    report['priority']['review']=[r.get('file') for r in report['frames'] if r['label']=='review']
    write_json(directory/'candidates.json',report)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest',type=Path)
    parser.add_argument('--models',type=Path,required=True)
    args=parser.parse_args()
    result=run(args.manifest,args.models)
    print(args.manifest.with_name('candidates.json'))
    sys.exit(1 if result['errors'] else 0)
