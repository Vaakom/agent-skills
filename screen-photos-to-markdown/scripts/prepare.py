"""Group nearby views, deskew, cache each OCR pass independently."""
import csv, json, hashlib, time
from pathlib import Path
import cv2 as cv
import numpy as np
from engines import engine

def save(path,data):
    temp=path.with_suffix('.partial')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=1),'utf8')
    temp.replace(path)

def load(path):
    return json.loads(path.read_text('utf8'))

def read(path):
    im=cv.imdecode(np.fromfile(path,np.uint8),1)
    if im is None:
        raise ValueError(path)
    return im

def features(im):
    g=cv.cvtColor(cv.resize(im,(900,520)),cv.COLOR_BGR2GRAY)
    pts,desc=cv.ORB_create(1200).detectAndCompute(g,None)
    return np.float32([p.pt for p in pts]),desc,cv.Laplacian(g,cv.CV_32F).var()

def similar(a,b):
    if a[1] is None or b[1] is None:
        return False
    pairs=cv.BFMatcher(cv.NORM_HAMMING,crossCheck=True).match(a[1],b[1])
    moves=np.array([a[0][m.queryIdx]-b[0][m.trainIdx] for m in pairs if m.distance<52])
    if len(moves)<35:
        return False
    return np.mean(np.linalg.norm(moves,axis=1)<17)>.68

def rectify(im,corners,smooth):
    h,w=im.shape[:2]
    if corners:
        pts=np.float32(corners).reshape(4,2)*np.float32([w,h])
        mat=cv.getPerspectiveTransform(pts,np.float32([[0,0],[w-1,0],[w-1,h-1],[0,h-1]]))
        im=cv.warpPerspective(im,mat,(w,h),borderMode=cv.BORDER_REPLICATE)
    # Detect baselines by joining letters horizontally.
    g=cv.cvtColor(im,cv.COLOR_BGR2GRAY)
    mask=cv.morphologyEx(cv.adaptiveThreshold(g,255,cv.ADAPTIVE_THRESH_MEAN_C,cv.THRESH_BINARY_INV,31,14),
                         cv.MORPH_CLOSE,np.ones((3,max(8,w//85)),np.uint8))
    angles=[]
    for c in cv.findContours(mask,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)[0]:
        _,(a,b),theta=cv.minAreaRect(c)
        if max(a,b)>w*.08 and min(a,b)<h*.07:
            theta=(theta+45)%90-45
            if abs(theta)<10:
                angles.append(theta)
    angle=float(np.median(angles)) if len(angles)>=3 else 0
    rot=cv.getRotationMatrix2D((w/2,h/2),angle,1)
    if abs(angle)>.1:
        rot[:,2]+=np.abs(rot[:,:2])@[w/2,h/2]-[w/2,h/2]
        size=tuple(map(int,np.ceil(np.abs(rot[:,:2])@[w,h])))
        im=cv.warpAffine(im,rot,size,borderValue=(255,255,255))
    if smooth:
        im=cv.GaussianBlur(im,(3,3),smooth)
    return im,round(angle,3)

def prepare(args):
    import subprocess
    l,t,r,b=args.region
    if not (0<=l<r<=1 and 0<=t<b<=1) or args.smooth<0:
        raise ValueError('Check region and smoothing')
    if args.corners and (min(args.corners)<0 or max(args.corners)>1):
        raise ValueError('Corners must be fractions')
    cv.setNumThreads(3)
    root=args.folder.resolve()
    out=root/'ocr-work'
    out.mkdir(exist_ok=True)
    manifest=root/'frames.csv'
    if manifest.exists():
        with manifest.open(encoding='utf-8-sig',newline='') as f:
            frames=list(csv.DictReader(f))
    else:
        frames=[dict(file=p.name,seconds=None) for p in sorted(root.iterdir())
                if p.suffix.lower() in ('.png','.jpg','.jpeg','.webp')]
    if not frames:
        raise ValueError('No frames')
    groups=[]
    for row in frames:
        p=root/row['file']
        if p.resolve().parent!=root:
            raise ValueError(p)
        key=hashlib.sha256(p.read_bytes()+repr((args.region,args.corners,args.smooth,2)).encode()).hexdigest()[:20]
        row.update(key=key)
    index=out/'selection.json'
    if index.exists() and load(index)['frames']==frames:
        groups=load(index)['groups']
    else:
        for i,row in enumerate(frames):
            im=read(root/row['file'])
            h,w=im.shape[:2]
            l,t,r,b=map(int,np.array(args.region)*[w,h,w,h])
            crop=im[t:b,l:r]
            feat=features(crop)
            if not groups or not similar(anchor,feat):
                anchor=feat
                groups.append(dict(best=i,members=[],sharp=-1))
            group=groups[-1]
            group['members'].append(i)
            if feat[2]>group['sharp']:
                group.update(best=i,sharp=float(feat[2]))
        save(index,dict(frames=frames,groups=groups))
    print(root.name,len(frames),'->',len(groups),flush=True)
    for group in groups:
        row=frames[group['best']]
        base=out/row['key']
        path=base.with_suffix('.png')
        if not path.exists() or not base.with_suffix('.json').exists():
            im=read(root/row['file'])
            h,w=im.shape[:2]
            l,t,r,b=map(int,np.array(args.region)*[w,h,w,h])
            im,angle=rectify(im[t:b,l:r],args.corners,args.smooth)
            cv.imencode('.png',im)[1].tofile(path)
            save(base.with_suffix('.json'),dict(angle=angle,crop=[l,t,r,b],corners=args.corners))
    for name in args.engines:
        if name=='win':
            if any(not (out/(frames[g['best']]['key']+'.png.'+args.language+'.layout')).exists() for g in groups):
                subprocess.run(['powershell.exe','-NoProfile','-ExecutionPolicy','RemoteSigned','-File',
                                str(Path(__file__).with_name('windows.ps1')),'-Folder',str(out),
                                '-Language',args.language],check=True)
            continue
        run=None
        start=time.monotonic()
        count=0
        for group in groups:
            row=frames[group['best']]
            base=out/row['key']
            dest=base.with_suffix('.'+name+'.json')
            if dest.exists():
                continue
            if not run:
                run=engine(name,args.models)
            rows=list(run(read(base.with_suffix('.png'))))
            save(dest,rows)
            count+=1
        print(name,count,round(time.monotonic()-start,2),'seconds',flush=True)
    return out,frames,groups

def options():
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--region',nargs=4,type=float,default=[0,0,1,1],help='left top right bottom, fractions')
    parser.add_argument('--corners',nargs=8,type=float,help='TL TR BR BL relative to crop')
    parser.add_argument('--smooth',type=float,default=0)
    parser.add_argument('--models',type=Path,default=Path('C:/AI/Downloads/screen-ocr/models'))
    parser.add_argument('--language',default='ru')
    parser.add_argument('--engines',nargs='+',choices=['win','pp','tess'],default=['pp'])
    return parser

if __name__=='__main__':
    prepare(options().parse_args())
