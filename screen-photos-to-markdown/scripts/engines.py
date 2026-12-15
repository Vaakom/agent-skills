"""Offline OCR adapters. Boxes are in working-image pixels."""
from pathlib import Path
import hashlib
import cv2 as cv
import numpy as np

def engine(name, models):
    if name == 'pp':
        from rapidocr import RapidOCR, LangRec, ModelType, OCRVersion
        import rapidocr
        path = models/'eslav_PP-OCRv5_rec_mobile.onnx'
        if hashlib.sha256(path.read_bytes()).hexdigest() != '08705d6721849b1347d26187f15a5e362c431963a2a62bfff4feac578c489aab':
            raise ValueError('Unexpected PP-OCR weights')
        det = Path(rapidocr.__file__).parent/'models/PP-OCRv6_det_small.onnx'
        ocr = RapidOCR(params={'Rec.model_path': str(path),
            'Det.model_path': str(det.resolve(strict=True)), 'Rec.lang_type': LangRec.ESLAV,
            'Rec.ocr_version': OCRVersion.PPOCRV5, 'Rec.model_type': ModelType.MOBILE,
            'Global.use_cls': False, 'Global.log_level':'error',
            'EngineConfig.onnxruntime.intra_op_num_threads':4,
            'EngineConfig.onnxruntime.inter_op_num_threads':1})
        def run(im):
            r = ocr(im)
            if r.boxes is None:
                return
            for box, text, score in zip(r.boxes,r.txts,r.scores):
                x,y,w,h = cv.boundingRect(np.float32(box))
                yield [x,y,x+w,y+h,text,round(float(score),3)]
        return run
    if name != 'tess':
        raise ValueError(name)
    import tesserocr as t
    from PIL import Image
    api = t.PyTessBaseAPI(path=str(models),lang='rus+eng',psm=t.PSM.AUTO)
    def run(im):
        api.SetImage(Image.fromarray(cv.cvtColor(im,cv.COLOR_BGR2GRAY)))
        api.Recognize()
        it = api.GetIterator()
        if it:
            for line in t.iterate_level(it,t.RIL.TEXTLINE):
                box = line.BoundingBox(t.RIL.TEXTLINE)
                if box:
                    text = (line.GetUTF8Text(t.RIL.TEXTLINE) or '').strip()
                    if text:
                        yield [*box,text,round(line.Confidence(t.RIL.TEXTLINE)/100,3)]
    return run
