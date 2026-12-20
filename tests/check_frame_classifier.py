"""Run with the offline screen OCR interpreter and the tessdata directory."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2 as cv
import numpy as np
import tesserocr as tess

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'youtube-transcript/scripts'))
import classify_frames as cf

MODELS=Path(sys.argv.pop(1))


def canvas():
    return np.full((480,854),255,np.uint8)


def text(a,x,y,value):
    cv.putText(a,value,(x,y),cv.FONT_HERSHEY_SIMPLEX,.7,0,2,cv.LINE_AA)


def table(grid=False):
    a=canvas()
    for i in range(5):
        for j,s in enumerate(['Project','Status','Budget']):
            text(a,80+230*j,100+i*70,s+str(i))
    if grid:
        for i in range(6):
            cv.line(a,(55,60+70*i),(745,60+70*i),0,2)
        for j in range(4):
            cv.line(a,(55+230*j,60),(55+230*j,410),0,2)
    return a


def flow():
    a=canvas()
    for i,s in enumerate(['Planning','Review','Release']):
        x=45+i*265
        cv.rectangle(a,(x,180),(x+180,260),0,2)
        text(a,x+27,226,s)
        if i:
            cv.arrowedLine(a,(x-85,220),(x,220),0,2)
    return a


class Layout(unittest.TestCase):
    def setUp(self):
        self.api=tess.PyTessBaseAPI(path=str(MODELS),lang='rus+eng',psm=tess.PSM.SPARSE_TEXT)
        self.addCleanup(self.api.End)

    def test_examples(self):
        title=canvas()
        text(title,160,240,'Welcome')
        for sample,expected in [(canvas(),'skip'),(title,'skip'),(flow(),'diagram'),
                                (table(),'table'),(table(True),'table')]:
            with self.subTest(expected=expected):
                info=cf.classify(sample,self.api)
                self.assertEqual(info['label'],expected,info)

    def test_uncertain(self):
        tile=canvas()
        for y in (100,180):
            for x in (100,310):
                text(tile,x,y,'Data')
        self.assertNotEqual(cf.classify(tile,self.api)['label'],'skip')
        # A video-call grid with no text is not enough to assert a table.
        grid=canvas()
        for x in (10,290,570):
            for y in (10,170,330):
                cv.rectangle(grid,(x,y),(x+270,y+140),70,2)
        self.assertEqual(cf.classify(grid,self.api)['label'],'review')
        for s in ['* First item','return a + b;']:
            a=canvas()
            for y in range(100,400,55):
                text(a,80,y,s)
            self.assertEqual(cf.classify(a,self.api)['label'],'review')
        for a in [table()[50:350,100:],table()[:,240:],cv.resize(flow(),(1100,660)),flow()[:,200:]]:
            info=cf.classify(a,self.api)
            self.assertNotEqual(info['label'],'skip',info)

    def test_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)/'frames'
            d.mkdir()
            path=d/'frames.json'
            frame=d/'frame-0.png'
            def put(a,t=4):
                raw=cv.imencode('.png',a)[1].tobytes()
                frame.write_bytes(raw)
                row=dict(file=frame.name,sha256=hashlib.sha256(raw).hexdigest(),time=t,repeats=[t+1])
                cf.write_json(path,dict(id='abcDEfgHI_1',start=0,end=20,frames=[row]))
            put(table())
            original=path.read_bytes(),frame.read_bytes()
            r=cf.run(path,MODELS)
            self.assertEqual(r['processed'],1,r)
            self.assertEqual(original,(path.read_bytes(),frame.read_bytes()))
            entry=next((d.parent/'classification').glob('*.json'))
            bad=json.loads(entry.read_text())
            bad['hints']['aligned_rows']=None
            cf.write_json(entry,bad)
            self.assertEqual(cf.run(path,MODELS)['processed'],1)
            put(table(),8)
            with patch.object(cf,'read_words',side_effect=AssertionError):
                r=cf.run(path,MODELS)
                self.assertEqual(r['reused'],1)
                self.assertEqual(r['frames'][0]['repeats'],[9])
            a=table()
            text(a,700,110,'1')
            put(a)
            with patch.object(cf,'read_words',side_effect=RuntimeError):
                self.assertEqual(cf.run(path,MODELS)['errors'],1)
            self.assertEqual(cf.run(path,MODELS)['processed'],1)
            with patch.object(cf,'VERSION',900):
                self.assertEqual(cf.run(path,MODELS)['processed'],1)
            frame.write_bytes(b'bad')
            self.assertEqual(cf.run(path,MODELS)['errors'],1)
            data=json.loads(path.read_text())
            (d.parent/'outside.png').write_bytes(cv.imencode('.png',a)[1].tobytes())
            data['frames'][0]['file']='../outside.png'
            cf.write_json(path,data)
            self.assertEqual(cf.run(path,MODELS)['frames'][0]['label'],'review')
            del data['frames'][0]['file']
            cf.write_json(path,data)
            self.assertEqual(cf.run(path,MODELS)['errors'],1)


if __name__=='__main__':
    unittest.main()
