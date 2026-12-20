"""Offline acceptance checks. No external accounts, downloads or model calls."""
import tempfile
import io
from contextlib import redirect_stderr
import unittest
from pathlib import Path
from unittest.mock import patch
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'youtube-transcript/scripts'))
import yt_transcript as y

KEY = 'abcDEfgHI_1'
INFO = dict(id=KEY,title='Тема [ссылка](test)',duration=5421,
            description='07:09 - 13:07 Роли\n14:49 — 28:13 Оркестратор\n1:03:16–1:14:30 Оркестрация',
            comments=[{'text':'08:05 другая тема'}])


class Transcript(unittest.TestCase):
    def test_config_resolution(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(y.os.environ, {
                'LOCALAPPDATA': tmp, 'DION_SECRETARY_CONFIG': 'missing.json'}, clear=True):
            with patch.object(y, 'LOCAL_CONFIG', Path(tmp)/'config.local.json'):
                self.assertEqual(y.settings(), ({}, Path(tmp)/'YouTubeTranscript'))
                y.LOCAL_CONFIG.write_text(y.json.dumps({'runtime':tmp}), 'utf8')
                self.assertEqual(y.settings()[1], Path(tmp))
            path = Path(tmp)/'custom.json'
            y.os.environ['YT_TRANSCRIPT_CONFIG'] = str(path)
            with self.assertRaisesRegex(ValueError, 'YT_TRANSCRIPT_CONFIG'):
                y.settings()
            path.write_text(y.json.dumps({'runtime': tmp, 'speech_engine':'whisper'}), 'utf8')
            cfg, runtime = y.settings()
            self.assertEqual(y.engine_name(cfg), 'Whisper')
            self.assertEqual(runtime, Path(tmp))
            path.write_text('{"runtime":"relative"}', 'utf8')
            with self.assertRaisesRegex(ValueError, 'runtime'):
                y.settings()

    def test_optional_speech(self):
        with patch.dict(sys.modules, {'vaakom_speech': None, 'av': None}):
            with self.assertRaisesRegex(ValueError, 'vaakom-speech'):
                y.speech_api({})

    def test_migrated_cache_identity(self):
        import auto_edge
        cfg = {'speech_engine': 'whisper'}
        fingerprint = auto_edge.digest(cfg)
        cfg['cache_migration'] = {'settings': fingerprint, 'previous': 'old'}
        self.assertEqual(auto_edge.speech_identity(cfg), 'old')
        cfg['speech_engine'] = 'gigaam-v4'
        self.assertNotEqual(auto_edge.speech_identity(cfg), 'old')

    def test_captions_without_speech(self):
        with patch.dict(sys.modules, {'vaakom_speech': None, 'av': None}), \
                patch.object(y, 'youtube', return_value=INFO), \
                patch.object(y, 'fetch_captions', return_value=[[i,i+2,'Слово'+chr(1072+i//2)+' пример'+chr(1072+i//2)] for i in range(10,50,2)]):
            y.process(y.parser().parse_args([KEY, '--inspect']), {}, self.root)
            self.invoke('subtitles.md','00:10-00:50')
            self.invoke('cached.md','00:10-00:50')
            self.preflight.assert_not_called()
            self.assertIn('Слово', (self.root/'cached.md').read_text('utf8'))

    def test_auth_message(self):
        import types
        class Fake:
            def __init__(self,opts):
                self.log = opts['logger']
            def __enter__(self):
                return self
            def __exit__(self,*args):
                pass
            def extract_info(self,*args,**kwargs):
                self.log.warning('Sign in to confirm')
                return {'id':KEY, 'formats':[]}
        with patch.dict(sys.modules,{'yt_dlp':types.SimpleNamespace(YoutubeDL=Fake)}):
            with self.assertRaisesRegex(ValueError,'^Для получения данных YouTube запрашивает вход'):
                y.youtube(KEY,self.root)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.preflight = self.enterContext(patch.object(y, "check_speech"))
        self.meta = dict(INFO,outline=y.outline(INFO))

    def test_select(self):
        self.assertEqual(len(self.meta['outline']),3)
        self.assertEqual(y.selection(self.meta,[],['оркестр']),[(889,1693),(3796,4470)])
        self.assertEqual(y.selection(self.meta,['07:09–28:13','08:00-11:00'],['роли']),[(429,1693)])
        self.assertRaises(ValueError,y.selection,self.meta,[],['другая'])
        for bad in ['12:00-12:00','60:78-61:00','00:01-1:30:22']:
            self.assertRaises(ValueError,y.selection,self.meta,[bad],[])

    def test_chapters(self):
        rows=y.outline(dict(INFO,chapters=[{'start_time':0,'title':'Старт'},
                                           {'start_time':429,'title':'Глава'}]))
        self.assertEqual(rows[0]['end'],429)
        self.assertTrue(rows[0]['estimated'])
        self.assertEqual(rows[1]['title'],'Глава / Роли')
        self.assertFalse(rows[1]['estimated'])
        self.assertFalse(y.outline(dict(INFO,description='')))

    def test_explicit_end_and_missing_topic(self):
        info=dict(INFO,description='00:00 Роли\n01:00 Тесты',
                  chapters=[dict(start_time=0,end_time=45,title='Введение')])
        meta={'outline':y.outline(info),'duration':100}
        self.assertFalse(meta['outline'][0]['estimated'])
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(y.selection(meta,[],['роли','релиз']),[(0,45)])
        self.assertIn('релиз',err.getvalue())

    def test_id(self):
        for url in ['https://youtu.be/'+KEY+'?t=25','https://www.youtube.com/watch?v='+KEY]:
            self.assertEqual(y.ident(url),KEY)
        for url in ['../bad-path','https://fake.com/watch?v='+KEY]:
            self.assertRaises(ValueError,y.ident,url)

    def test_caption_quality(self):
        good=[(i*5,i*5+5,t) for i,t in enumerate([
            'Сегодня разбираем несколько способов разработки','Сначала оцениваем сложность этой задачи',
            'Далее выбираем исполнителя по опыту','Затем обсуждаем принятые архитектурные решения',
            'Перед выпуском прогоняем все тесты','После этого сверяем итоговые результаты'])]
        self.assertTrue(y.credible(good,0,30))
        self.assertFalse(y.credible([(s,e,good[0][2]) for s,e,t in good],0,30))
        self.assertFalse(y.credible(good[:3],0,30))
        self.assertFalse(y.credible([(s,e,'Yes the oh.') for s,e,t in good],0,30))
        self.assertFalse(y.credible([(s,e,'тест '*8) for s,e,t in good],0,30))
        self.assertFalse(y.credible(good,1,29))

    def invoke(self, dest, interval='07:09-28:13', extra=()):
        args=y.parser().parse_args([KEY,'--range',interval,'--output',str(self.root/dest),*extra])
        y.process(args,{},self.root)

    @patch.object(y,'remote_audio',return_value='mock')
    @patch.object(y,'recognize',return_value=[[430,431,'Результат']])
    @patch.object(y,'youtube',return_value=INFO)
    def test_repeat(self, yt, asr, remote):
        self.invoke('first.md')
        self.assertEqual(asr.call_args.args[1:3],(429,1693))
        self.invoke('second.md')
        self.assertEqual([x.call_count for x in (yt,asr,remote)],[1,1,1])
        self.assertEqual((self.root/'first.md').read_bytes(),(self.root/'second.md').read_bytes())
        text=(self.root/'first.md').read_text('utf-8')
        self.assertIn('&t=430s',text)
        self.assertIn('&t=3796s',text)
        self.assertNotIn('другая тема',text)
        self.assertRaises(ValueError,self.invoke,'first.md')
        self.invoke('force.md',extra=['--force-asr'])
        self.invoke('overlap.md','07:10-29:00')
        self.assertEqual(asr.call_count,3)
        self.assertEqual(asr.call_args.args[1:3],(430,1740))

    @patch.object(y,'fetch_captions',return_value=[(0,5,'No.')])
    @patch.object(y,'remote_audio',return_value='mock')
    @patch.object(y,'recognize',return_value=[])
    @patch.object(y,'youtube',return_value=INFO)
    def test_failure(self,*unused):
        self.assertRaises(ValueError,self.invoke,'empty.md','00:00-00:05')
        self.assertFalse((self.root/'empty.md').exists())
        self.assertFalse((self.root/'cache'/KEY/'0-5.json').exists())

    @patch.object(y,'remote_audio',return_value='mock')
    @patch.object(y,'recognize',return_value=[[430,431,'Результат']])
    @patch.object(y,'youtube',return_value=INFO)
    def test_failed_refresh(self, yt, asr, remote):
        self.invoke('first.md')
        asr.side_effect=RuntimeError('worker stopped')
        with self.assertRaises(RuntimeError):
            self.invoke('second.md', extra=['--refresh'])
        self.assertFalse((self.root/'second.md').exists())
        self.invoke('third.md')
        self.assertEqual(yt.call_count,2)
        self.assertEqual(asr.call_count,2)
        self.assertEqual((self.root/'first.md').read_bytes(),(self.root/'third.md').read_bytes())

    @patch.object(y,'recognize',side_effect=AssertionError)
    @patch.object(y,'edge')
    def test_cached_pictures(self,edge,asr):
        work=self.root/'cache'/KEY
        work.mkdir(parents=True)
        y.atomic(work/'metadata.json',self.meta)
        y.atomic(work/'429-1693.json',dict(engine='YouTube',rows=[[430,431,'Текст']]))
        edge.side_effect=self.mock_frame
        self.invoke('pictures.md',extra=['--edge','--illustrations'])
        self.assertEqual(edge.call_args.args[3:],(429,1693,1,False,True))
        self.assertTrue(list(work.glob('frames-*/frames.json')))

    @staticmethod
    def mock_frame(tools,key,folder,a,b,rate,audio,frames,**kwargs):
        (folder/'frame-0.png').write_bytes(b'\x89PNG\r\n\x1a\nfixture')
        sha=y.hashlib.sha256((folder/'frame-0.png').read_bytes()).hexdigest()
        return dict(INFO,frames=[dict(time=a,file='frame-0.png',sha256=sha,repeats=[a+1])])

    @patch.object(y,'recognize',side_effect=AssertionError)
    @patch.object(y,'edge',side_effect=mock_frame.__func__)
    def test_only_frames(self,edge,recognize):
        def run(*extra):
            args=y.parser().parse_args([KEY,'--edge','--frames-only','--range','21:00-23:00',*extra])
            y.process(args,{},self.root)
        run()
        run()
        self.assertEqual(edge.call_count,1)
        self.assertEqual(edge.call_args.args[3:],(1260,1380,1,False,True))
        work=self.root/'cache'/KEY
        self.assertFalse((work/'1260-1380.json').exists())
        path=y.frame_cache(work,KEY,1260,1380,1)
        self.assertIsNone(y.frame_cache(work,'different',1260,1380,1))
        with patch.object(y,'FRAME_VERSION',999):
            self.assertIsNone(y.frame_cache(work,KEY,1260,1380,1))
        with patch.object(y,'edge',side_effect=ValueError('Ошибка')):
            self.assertRaises(ValueError,run,'--refresh')
        self.assertEqual(y.frame_cache(work,KEY,1260,1380,1),path)
        (path.parent/'frame-0.png').write_bytes(b'broken')
        run()
        run('--speed','2')
        run('--refresh')
        self.assertEqual(edge.call_count,4)
        self.assertRaises(ValueError,run,'--inspect')

    @patch.object(y,'edge',side_effect=[INFO,ValueError('Реклама')])
    def test_failed_edge(self,edge):
        with self.assertRaises(ValueError):
            self.invoke('failed.md',extra=['--edge'])
        self.assertFalse((self.root/'cache'/KEY/'429-1693.json').exists())
        self.assertFalse((self.root/'failed.md').exists())

    @patch.object(y,'edge')
    def test_metadata_separate(self,edge):
        work=self.root/'cache'/KEY
        work.mkdir(parents=True)
        y.atomic(work/'metadata.json',self.meta)
        edge.return_value=dict(INFO,description='')
        y.process(y.parser().parse_args([KEY,'--edge','--refresh','--inspect']),{},self.root)
        self.assertEqual(y.load(work/'metadata.json'),self.meta)
        self.assertEqual(y.load(work/'edge-metadata.json')['outline'],[])

    @patch.object(y,'restore')
    @patch.object(y,'edge',side_effect=[INFO,INFO])
    def test_edge_offset(self,edge,restore):
        import types
        def fake(*args):
            return [dict(start=i,end=i+.25,text=str(i)) for i in (.1,1,4,5)]
        with patch.object(y, 'speech_api', return_value=(fake, {})):
            self.invoke('offset.md','00:10-00:14',['--edge','--speed','2'])
        entry=y.load(self.root/'cache'/KEY/'10-14.json')
        self.assertEqual(entry['speed'],2)
        self.assertEqual([r[0] for r in entry['rows']],[10,13])
        self.assertEqual(edge.call_args.args[3:],(9,15,2,True,False))

    def test_tempo(self):
        try:
            import av
        except ImportError:
            self.skipTest('PyAV required')
        import wave, math, array
        pcm=self.root/'tone.pcm'
        wav=self.root/'tone.wav'
        pcm.write_bytes(array.array('h',(int(8000*math.sin(i*math.pi*.055)) for i in range(32000))).tobytes())
        for rate in (1,2):
            y.restore(pcm,wav,rate,2*rate)
            with wave.open(str(wav)) as f:
                self.assertAlmostEqual(f.getnframes()/16000,2*rate,delta=.06)
                signal=array.array('h',f.readframes(16000))
                self.assertAlmostEqual(sum(a<0<=b for a,b in zip(signal,signal[1:])),440,delta=4)
        self.assertRaises(ValueError,y.restore,pcm,wav,2,7)

    def test_json3(self):
        source={'events':[{},dict(tStartMs=250,dDurationMs=2000,segs=[{'utf8':'Два '},{'utf8':'слова'}])]}
        self.assertEqual(y.subtitles(source),[(.25,2.25,'Два слова')])

    @patch.object(y,'fetch_captions',return_value=[(0,5,'Обработка речи на русском языке выполнена'),
        (5,10,'Проверяем названия и термины проекта'),(10,15,'Далее подготовим результаты для команды')])
    @patch.object(y,'recognize',side_effect=AssertionError)
    @patch.object(y,'youtube',return_value=INFO)
    def test_captions(self,*unused):
        self.invoke('caps.md','00:00-00:15')
        self.assertIn('· YouTube',(self.root/'caps.md').read_text('utf-8'))

    @patch.object(y,'clip')
    def test_trim(self, clip):
        import types
        def fake(*args):
            return [dict(start=i,end=i+0.5,text=str(i)) for i in (2,3,7,8)]
        with patch.object(y, 'speech_api', return_value=(fake, {})):
            rows=y.recognize(None,10,15,50,{},self.root)
        self.assertEqual(clip.call_args.args[1:3],(7,18))
        self.assertEqual([r[2] for r in rows],['3','7'])


class Automatic(unittest.TestCase):
    def setUp(self):
        import auto_edge
        self.auto = auto_edge
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.preflight = self.enterContext(patch.object(y, "check_speech"))
        self.work = self.root/'cache'/KEY
        self.calls = []
        self.failure = []
        self.visibility = []
        self.asr = []
        for name,fn in [('edge',self.edge),('restore',self.restore),('recognize',self.recognize),
                        ('report_frames',lambda *args: False)]:
            p = patch.object(y,name,fn)
            p.start()
            self.addCleanup(p.stop)

    def edge(self,tools,key,folder,start=0,end=None,rate=1,audio=False,frames=False,**kw):
        self.visibility.append(kw['showEdge'])
        info = dict(INFO,duration=90)
        if end is None:
            return info
        self.calls.append((start,end,rate))
        if self.failure:
            fail = self.failure.pop(0)
            if fail:
                raise fail
        if audio:
            (folder/'audio.pcm').write_bytes(b''.join(
                i.to_bytes(2,'little')*16000 for i in range(start,end)))
        if frames:
            file = folder/'frame-0.png'
            file.write_bytes(b'\x89PNG\r\n\x1a\n'+bytes([start]))
            info['frames'] = [dict(time=kw['visualStart'],file=file.name,
                                   sha256=y.hashlib.sha256(file.read_bytes()).hexdigest())]
        return info

    def restore(self,pcm,wav,speed,length):
        with y.wave.open(str(wav),'wb') as f:
            f.setparams((1,2,16000,0,'NONE',''))
            f.writeframes(pcm.read_bytes())

    def recognize(self,wav,a,b,*args,**kw):
        with y.wave.open(str(wav)) as src:
            self.assertEqual(src.readframes(16000*91),b''.join(
                i.to_bytes(2,'little')*16000 for i in range(90)))
        self.asr.append(1)
        return [[0,3,'да да'],[88,90,'конец']]

    def execute(self,name,*extra):
        from contextlib import redirect_stdout
        dest = self.root/(name+'.md')
        flags = [] if '--finalize' in extra else ['--edge','--auto','--range','00:00-01:30']
        args = y.parser().parse_args([KEY,*flags,'--output',str(dest),*extra])
        with redirect_stdout(io.StringIO()) as out:
            y.process(args,{},self.root)
        return y.json.loads(out.getvalue())

    def test_resume_and_reuse(self):
        self.failure = [None,y.CaptureInterrupted(),y.CaptureInterrupted()]
        with self.assertRaises(y.CaptureInterrupted):
            self.execute('a')
        self.assertEqual(len(list(self.work.rglob('sound.wav'))),1)
        self.calls.clear()
        report = self.execute('a')
        self.assertEqual(self.calls,[(34,70,1),(68,90,1)])
        self.assertEqual(report['cleanup']['files'],3)
        self.assertFalse(list(self.work.rglob('sound.wav')))
        with patch.object(y,'edge',side_effect=AssertionError):
            self.assertEqual(self.execute('b')['captures'],0)
        self.assertEqual(len(self.asr),1)
        self.assertEqual(self.execute('c','--speed','2')['captures'],3)

    def test_no_retry_and_corrupt_part(self):
        self.failure = [None,ValueError('GATE')]
        with self.assertRaisesRegex(ValueError,'GATE'):
            self.execute('a')
        self.assertEqual(len(self.calls),2)
        next(self.work.rglob('sound.wav')).write_bytes(b'bad')
        self.assertEqual(self.execute('a')['captures'],3)

    def test_fallback(self):
        self.failure = [None,y.CaptureInterrupted()]
        report = self.execute('a','--speed','2')
        self.assertEqual(self.calls,[(0,36,2),(34,70,2),(34,70,1),(68,90,2)])
        self.assertIn(['retry',35,69],report['examples'])
        self.assertEqual(self.visibility,[False]*5)
        self.assertIn('1× / 2×',(self.root/'a.md').read_text('utf8'))

    def test_visual_finalize(self):
        report = self.execute('a','--illustrations')
        self.assertEqual(report['state'],'awaiting_review')
        with self.assertRaises(ValueError):
            self.execute('a','--finalize')
        frames = sorted(self.work.rglob('*.png'))
        self.assertEqual(len(frames),3)
        sha = y.hashlib.sha256(frames[0].read_bytes()).hexdigest()
        with (self.root/'a.md').open('a',encoding='utf8') as f:
            f.write(f'\n<!-- youtube-frame {KEY} {sha} -->\n| A |\n| --- |\n| B |\n')
        flags = ['--finalize','--tables','1','--diagrams','0']
        result = self.execute('a',*flags)
        self.assertEqual(result['files'],5)
        self.assertEqual(list(self.work.rglob('*.png')),[frames[0]])
        self.assertEqual(self.execute('a',*flags),result)

    def test_explicit_visible_retry(self):
        with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
            y.parser().parse_args([KEY,'--edge','--show'])
        self.failure = [y.CaptureInterrupted()]
        self.execute('visible','--show-edge')
        self.assertEqual(self.visibility,[True]*5)

    def test_tampered_manifest(self):
        report = self.execute('a','--illustrations')
        Path(report['report']).write_text('{}')
        with self.assertRaises(ValueError):
            self.execute('a','--finalize')
        self.assertEqual(len(list(self.work.rglob('sound.wav'))),3)

    def test_isolated_outputs_and_partial_cleanup(self):
        self.execute('a','--illustrations')
        original = set(self.work.rglob('*.png'))
        wavs = set(self.work.rglob('sound.wav'))
        self.assertEqual(self.execute('text')['asr'],0)
        self.assertEqual(set(self.work.rglob('sound.wav')),wavs)
        self.assertEqual(self.execute('b','--illustrations')['asr'],0)
        others = set(self.work.rglob('*.png'))-original
        self.assertEqual(len(others),3)
        sha = y.hashlib.sha256(next(iter(original)).read_bytes()).hexdigest()
        flags = ['--finalize','--tables','1','--diagrams','0']
        output = self.root/'a.md'
        final = output.read_text('utf8')+f'\n<!-- youtube-frame {KEY} {sha} -->\n| A |\n| --- |\n| B |\n'
        output.write_text(final.replace('да да',''),encoding='utf8')
        with self.assertRaises(ValueError):
            self.execute('a',*flags)
        output.write_text(final,encoding='utf8')
        with self.assertRaises(ValueError):
            self.execute('a',*flags[:-1],'1')
        changed,denied,_ = list(wavs)
        changed.write_bytes(b'changed')
        unlink = Path.unlink
        def guarded(file,*a,**kw):
            if file == denied:
                raise PermissionError()
            return unlink(file,*a,**kw)
        with patch.object(Path,'unlink',guarded):
            result = self.execute('a',*flags)
        self.assertEqual((result['skipped'],result['errors'],result['files']),(1,1,3))
        self.assertEqual(self.execute('a',*flags)['files'],4)
        self.assertEqual(changed.read_bytes(),b'changed')
        self.assertTrue(all(f.exists() for f in others))
        for manifest in self.work.rglob('frames.json'):
            for f in y.load(manifest)['frames']:
                self.assertTrue((manifest.parent/f['file']).is_file())

    def test_interrupted_accounting(self):
        unlink = Path.unlink
        def interrupted(file,*a,**kw):
            unlink(file,*a,**kw)
            if file.name == 'sound.wav':
                raise KeyboardInterrupt()
        with patch.object(Path,'unlink',interrupted),self.assertRaises(KeyboardInterrupt):
            self.execute('a')
        self.assertEqual(self.execute('a','--finalize')['files'],3)
        self.assertEqual(self.execute('a','--finalize')['files'],3)

    def test_drawing_and_review(self):
        summary = self.execute('a','--illustrations')
        review = Path(summary['review_file'])
        frames = y.load(review)['frames']
        self.assertEqual(len(frames),3)
        flags = ['--finalize','--tables','0','--diagrams','1']
        with (self.root/'a.md').open('a',encoding='utf8') as f:
            f.write(f"\n<!-- youtube-frame {KEY} {frames[1]['sha256']} -->\n![[map.excalidraw]]\n")
        drawing = self.root/'map.excalidraw.md'
        drawing.write_text('broken')
        with self.assertRaises(ValueError):
            self.execute('a',*flags)
        self.assertEqual(len(list(self.work.rglob('*.png'))),3)
        drawing.write_text('```json\n{"elements":[{"type":"rectangle"}]}\n```')
        self.assertEqual(self.execute('a',*flags)['files'],5)
        self.assertEqual(y.load(review)['frames'],[frames[1]])
        self.assertTrue(Path(frames[1]['path']).is_file())
        self.assertTrue(drawing.is_file())

    def test_speed_restore_failure(self):
        def incomplete(pcm,wav,rate,length):
            if rate == 2:
                raise ValueError('Неполный звук')
            self.restore(pcm,wav,rate,length)
        with patch.object(y,'restore',incomplete):
            result = self.execute('a','--speed','2')
        self.assertEqual(result['captures'],6)
        self.assertEqual([x[-1] for x in self.calls],[2,1]*3)


if __name__ == '__main__':
    unittest.main()
