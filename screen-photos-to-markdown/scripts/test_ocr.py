import unittest, json
from assemble import audit,decide,stitch
from regions import cells,scene,grid
from prepare import np,cv,rectify,similar,features
from benchmark import score

class Checks(unittest.TestCase):
    def test_anchors(self):
        def row(t,y):
            return dict(text=t,box=[10,y,500,y+20])
        a=[row('Длинная общая строка таблицы',250),row('Окончание второго абзаца',320)]
        b=[row(r['text'],r['box'][1]-200) for r in a]
        self.assertEqual(stitch(a,b),200)
        self.assertIsNone(stitch(a[:1],b))
        self.assertIsNone(stitch(a,[b[0],b[0]]))

    def test_votes(self):
        r=dict(votes=[dict(text=str(v),score=.94,engine='pp') for v in [1,2,2]])
        decide(r)
        self.assertEqual(r['text'],'2')
        self.assertIn('digits',r['issues'])

    def test_notes(self):
        a=[dict(text=t,issues=[]) for t in ['1. Старт [1] [2]','3. Вывод','[2] источник']]
        self.assertEqual(audit(a),['1'])
        self.assertIn('sequence',a[1]['issues'])

    def test_grid(self):
        im=np.full((220,320,3),255,np.uint8)
        for x in [10,160,310]:
            cv.line(im,(x,10),(x,210),(0,0,0),2)
        for y in [10,110,210]:
            cv.line(im,(10,y),(310,y),(0,0,0),2)
        xs,ys=grid(im)
        self.assertEqual((len(xs),len(ys)),(3,3))
        self.assertEqual(len(list(cells(xs,ys,[[0,0,1,2]]))),3)
        with self.assertRaises(ValueError):
            list(cells(xs,ys,[[0,0,3,1]]))

    def test_scene(self):
        s=scene([dict(rect=[0,5,120,40],shape='rectangle',text='Старт')],
                [dict(points=[[60,45],[60,100]],style='dashed')])
        data=json.loads(s.split(chr(96)*3)[1][4:])
        self.assertEqual(data['elements'][-1]['points'][-1],[0,55])

    def test_select(self):
        im=np.random.default_rng(42).integers(0,255,(520,900,3),np.uint8)
        a=features(im)
        self.assertTrue(similar(a,a))
        self.assertFalse(similar(a,features(np.roll(im,90,axis=0))))
        self.assertEqual(rectify(im,[0,0,1,0,1,1,0,1],.5)[0].shape,im.shape)

    def test_metric(self):
        self.assertEqual(score(['А1','Б2'],['А1','Б3']),1)

if __name__=='__main__':
    unittest.main()
