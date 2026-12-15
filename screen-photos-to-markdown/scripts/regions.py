"""Human-guided grid / diagram extraction on rectified frames."""
from pathlib import Path
import argparse, html, json
from prepare import load,save,read,cv,np


def grid(im):
    h,w=im.shape[:2]
    inv=cv.adaptiveThreshold(cv.cvtColor(im,cv.COLOR_BGR2GRAY),255,0,1,31,9)
    axes=[]
    for n,axis,kernel in [(w,0,(h//5,1)),(h,1,(1,w//5))]:
        mask=cv.morphologyEx(inv,cv.MORPH_OPEN,np.ones(np.maximum(kernel,1),np.uint8))
        hits=np.where(mask.mean(axis=axis)>65)[0]
        axes.append([int(np.mean(g)) for g in np.split(hits,np.where(np.diff(hits)>3)[0]+1) if len(g)])
    return axes

def cells(xs,ys,spans):
    if any(len(v)<2 or sorted(set(v))!=v for v in [xs,ys]):
        raise ValueError('Check grid lines')
    occupied=set()
    merged={(r,c):(h,w) for r,c,h,w in spans}
    for r,c in merged:
        h,w=merged[r,c]
        sub={(i,j) for i in range(r,r+h) for j in range(c,c+w)}
        if not sub or min(r,c)<0 or r+h>=len(ys) or c+w>=len(xs) or occupied & sub:
            raise ValueError('Invalid span')
        occupied.update(sub)
    for r in range(len(ys)-1):
        for c in range(len(xs)-1):
            if (r,c) in occupied and (r,c) not in merged:
                continue
            h,w=merged.get((r,c),(1,1))
            yield r,c,h,w,[xs[c],ys[r],xs[c+w],ys[r+h]]

def scene(nodes,edges):
    elements=[]
    texts=[]
    def add(kind,x,y,w,h,**props):
        i=len(elements)+1
        e=dict(id=f'shape{i:05}',type=kind,x=x,y=y,width=w,height=h,angle=0,
               strokeColor='#243447',backgroundColor='transparent',fillStyle='solid',
               strokeWidth=1,strokeStyle='solid',roughness=0,opacity=100,groupIds=[],
               frameId=None,roundness=None,seed=i,version=1,versionNonce=1000+i,
               isDeleted=False,boundElements=[],updated=1,link=None,locked=False)
        e.update(props)
        elements.append(e)
        return e['id']
    for node in nodes:
        x,y,w,h=node['rect']
        if node.get('shape'):
            add(node['shape'],x,y,w,h,backgroundColor=node.get('fill','transparent'))
        t=node['text']
        size=node.get('size',16)
        uid=add('text',x,y+(h-1.25*size*len(t.splitlines()))/2,w,1.25*size*len(t.splitlines()),
                text=t,originalText=t,fontSize=size,fontFamily=2,textAlign='center',
                verticalAlign='middle',containerId=None,autoResize=False,lineHeight=1.25)
        texts.append(t+' ^'+uid)
    for edge in edges:
        pts=edge['points']
        if len(pts)<2:
            raise ValueError('Missing endpoint')
        x,y=pts[0]
        w,h=np.ptp(pts,axis=0).tolist()
        add('arrow',x,y,w,h,points=[[a-x,b-y] for a,b in pts],startBinding=None,endBinding=None,
            startArrowhead=None,endArrowhead=edge.get('end','arrow'),lastCommittedPoint=None,
            strokeStyle=edge.get('style','solid'),elbowed=False)
    data=dict(type='excalidraw',version=2,elements=elements,appState={'viewBackgroundColor':'#ffffff'},files={})
    return ('---\nexcalidraw-plugin: parsed\ntags: [excalidraw]\n---\n\n# Excalidraw Data\n\n## Text Elements\n'
            +'\n\n'.join(texts)+'\n\n%%\n## Drawing\n'+'~~~json\n'+json.dumps(data,ensure_ascii=False)+'\n~~~\n%%\n').replace('~~~',chr(96)*3)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('spec',type=Path)
    parser.add_argument('--models',type=Path,default=Path('C:/AI/Downloads/screen-ocr/models'))
    args=parser.parse_args()
    base=args.spec
    s=load(base)
    work=base.parent
    if work.name!='ocr-work':
        parser.error('Put the region spec in ocr-work')
    index=load(work/'selection.json')
    key=next(f['key'] for f in index['frames'] if f['file']==s['frame'])
    x,y,r,b=s['box']
    im=read(work/(key+'.png'))[y:b,x:r]
    cv.imencode('.png',im)[1].tofile(base.with_suffix('.preview.png'))
    labels=[dict(rect=[l-x,t-y,u-l,v-t],text=a) for l,t,u,v,a,_ in load(work/(key+'.pp.json'))
            if x<=(l+u)/2<r and y<=(t+v)/2<b]
    if s['kind']=='diagram':
        save(base.with_suffix('.labels.json'),labels)
        base.with_suffix('.excalidraw.md').write_text(scene(s.get('nodes',labels),s.get('edges',[])),'utf8')
        return
    xs,ys=grid(im)
    if 'xs' not in s or 'ys' not in s:
        save(base.with_suffix('.grid.json'),dict(xs=xs,ys=ys))
        return
    xs,ys=s['xs'],s['ys']
    rows=[[] for _ in ys[:-1]]
    audit=[]
    from PIL import Image
    import tesserocr as tess
    run=tess.PyTessBaseAPI(path=str(args.models),lang='rus+eng',psm=tess.PSM.SINGLE_BLOCK)
    for i,j,h,w,box in cells(xs,ys,s.get('spans',[])):
        l,t,u,v=box
        sub=im[t+2:v-2,l+2:u-2]
        if not sub.size or min(l,t)<0 or v>len(im) or u>im.shape[1]:
            raise ValueError(box)
        color='#%02x%02x%02x'%tuple(np.median(sub,axis=(0,1)).astype(int)[::-1])
        words=[]
        for a in labels:
            xx,yy,ww,hh=a['rect']
            if l<=xx+ww/2<u and t<=yy+hh/2<v:
                words.append(a['text'])
        val=' '.join(words)
        run.SetImage(Image.fromarray(cv.resize(cv.cvtColor(sub,cv.COLOR_BGR2GRAY),None,fx=2,fy=2)))
        alt=run.GetUTF8Text().strip()
        audit.append(dict(row=i,col=j,box=box,text=val,second=alt,check=not val or val!=alt,background=color))
        rows[i].append(f'<td rowspan="{h}" colspan="{w}" style="background-color:{color}">{html.escape(val)}</td>')
    save(base.with_suffix('.cells.json'),audit)
    base.with_suffix('.table.html').write_text('<table>\n'+''.join('<tr>'+''.join(r)+'</tr>\n' for r in rows)+'</table>','utf8')

if __name__=='__main__':
    main()
