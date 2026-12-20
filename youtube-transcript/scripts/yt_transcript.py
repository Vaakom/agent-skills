"""Range-based Russian transcripts. Network and ASR dependencies are lazy."""
import argparse
import html
import hashlib
import json
import math
import os
import re
import sys
import subprocess
import uuid
import tempfile
import wave
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

CLOCK = r'(?:\d+:)?\d{1,2}:[0-5]\d'
LINE = re.compile(r'^\s*[-•\[]?\s*(' + CLOCK + r')(?:\s*[-–—]\s*(' + CLOCK + r'))?[\]\s:–—-]+(.+)$')


def ident(value):
    u = urlsplit(value)
    key = value
    if u.scheme == 'https' and u.hostname in ('youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be'):
        if u.hostname == 'youtu.be' or u.path.startswith(('/live/', '/shorts/', '/embed/')):
            key = u.path.rstrip('/').split('/')[-1]
        elif u.path == '/watch':
            key = parse_qs(u.query).get('v', [''])[0]
    if not re.fullmatch('[a-zA-Z0-9_-]{11}', key):
        raise ValueError('Нужна ссылка YouTube на одно видео или его ID')
    return key


def seconds(s):
    if not re.fullmatch(CLOCK, s):
        raise ValueError('Ожидается ММ:СС или ЧЧ:ММ:СС')
    parts = list(map(int, s.split(':')))
    if len(parts) == 3 and parts[1] >= 60:
        raise ValueError('Некорректные минуты')
    return sum(v * 60**i for i, v in enumerate(reversed(parts)))


def stamp(t):
    m, s = divmod(int(t), 60)
    return f'{m//60:02}:{m%60:02}:{s:02}'


def outline(info):
    duration = info['duration']
    lines = []
    for line in (info.get('description') or '').splitlines():
        match = LINE.match(line)
        if match:
            a, b, title = match.groups()
            try:
                lines.append((seconds(a), seconds(b) if b else None, title.strip()))
            except ValueError:
                continue
    chapters = {}
    for c in info.get('chapters') or []:
        if c.get('title') and isinstance(c.get('start_time'), (int, float)):
            end = c.get('end_time')
            chapters[int(c['start_time'])] = (
                int(end) if isinstance(end, (int,float)) else None, c['title'], 'глава YouTube')
    for a, b, title in lines:
        if a not in chapters:
            chapters[a] = (b, title, 'описание')
        elif chapters[a][2] == 'глава YouTube':
            end, name, _ = chapters[a]
            if title.casefold() != name.casefold():
                name += ' / '+title
            chapters[a] = (b if b and a < b <= duration else end, name, 'глава YouTube + описание')
    starts = sorted(a for a in chapters if 0 <= a < duration)
    result = []
    for a, following in zip(starts, starts[1:] + [duration]):
        b, title, source = chapters[a]
        # YouTube may infer chapter ends from the next chapter or video length.
        exact = b is not None and a < b <= duration and (
            source == 'описание' or b != following or
            any(x == a and y == b for x,y,_ in lines))
        result.append(dict(start=a, end=b if exact else following, estimated=not exact,
                           title=title, source=source))
    return result


def selection(meta, ranges, topics):
    spans = []
    for interval in ranges:
        ends = re.split(r'\s*[-–—]\s*', interval.strip())
        if len(ends) != 2:
            raise ValueError('Нужен диапазон начало-конец')
        spans.append(tuple(map(seconds, ends)))
    if not spans:
        terms = [v.strip().casefold() for v in topics if v.strip()]
        for term in terms:
            if not any(term in c['title'].casefold() for c in meta['outline']):
                print('Не найдена тема:',term,file=sys.stderr)
        spans = [(c['start'], c['end']) for c in meta['outline']
                 if any(t in c['title'].casefold() for t in terms)]
    if not spans:
        raise ValueError('Нет подходящих глав. Укажите диапазон или другое название.')
    result = []
    for a, b in sorted(spans):
        if not 0 <= a < b <= meta['duration']:
            raise ValueError('Интервал за границами видео или пуст')
        if result and a < result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], b))
        else:
            result.append((a, b))
    return result


def subtitles(data):
    rows = []
    for ev in data.get('events', []):
        if not ev.get('segs') or not ev.get('dDurationMs'):
            continue
        t = ev['tStartMs']/1000
        text = ' '.join(''.join(x.get('utf8', '') for x in ev['segs']).split())
        if text:
            rows.append((t, t + ev['dDurationMs']/1000, text))
    return sorted(rows)


def credible(rows, a, b):
    # Reject dubious tracks conservatively. Check each third separately.
    if not rows or rows[0][0] < a or rows[-1][1] > b:
        return False
    phrases = [' '.join(re.findall('[а-яё]+', t.casefold())) for _,_,t in rows]
    if len(set(phrases)) < 0.6*len(phrases):
        return False
    if any(x[1] > y[0]+0.25 for x,y in zip(rows,rows[1:])):
        return False
    for i in range(3):
        x, y = a + (b-a)*i/3, a + (b-a)*(i+1)/3
        part = [(s,e,t) for s,e,t in rows if s < y and e > x]
        text = ' '.join(t for _,_,t in part)
        words = re.findall('[а-яё]{2,}', text.casefold())
        if len(words) < 4 or len(set(words)) < 0.35*min(80,len(words)):
            return False
        if len(words) < (y-x)*0.6 or any(len(w) > 40 for w in words):
            return False
        if sum(map(len, words)) < 0.60*sum(map(str.isalpha, text)):
            return False
        end, covered = x, 0
        for s,e,_ in part:
            if e-s > 20 or s-end > 15:
                return False
            covered += max(0, min(e,y)-max(end,s))
            end = max(end,e)
        if covered < (y-x)*0.55 or y-end > 15:
            return False
    return True


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False)
    os.replace(f.name, path)


def load(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


LOCAL_CONFIG = Path(__file__).resolve().parents[1] / 'config.local.json'


def settings():
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.local/share')/'YouTubeTranscript'
    override = os.environ.get('YT_TRANSCRIPT_CONFIG')
    default = LOCAL_CONFIG if LOCAL_CONFIG.is_file() else base/'config.json'
    path = Path(override).expanduser() if override else default
    if override and not path.is_file():
        raise ValueError('Проверьте путь YT_TRANSCRIPT_CONFIG.')
    cfg = load(path) if path.is_file() else {}
    runtime = Path(os.environ.get('YT_TRANSCRIPT_RUNTIME') or cfg.get('runtime', str(base)))
    if not runtime.is_absolute():
        raise ValueError('Укажите абсолютный путь runtime в конфигурации YouTube.')
    return cfg, runtime


def engine_name(config):
    return {'gigaam-v4': 'GigaAM v4', 'whisper': 'Whisper'}.get(config.get('speech_engine', 'gigaam-v4'), 'ASR')


def speech_api(config):
    try:
        from vaakom_speech import ready, transcribe_tracks
        import av
    except ImportError:
        raise ValueError('Для распознавания нужны vaakom-speech и PyAV. См. SETUP.md.') from None
    speech = dict(config)
    speech.setdefault('speech_engine', 'gigaam-v4')
    if not ready(speech):
        raise ValueError('Настройте локальную модель для распознавания в YT_TRANSCRIPT_CONFIG. См. SETUP.md.')
    return transcribe_tracks, speech


def check_speech(config):
    # Check before capturing audio or requesting a signed stream URL.
    speech_api(config)


def youtube(key, tools):
    if (tools/'yt-dlp'/'yt_dlp').is_dir():
        sys.path.insert(0, str(tools/'yt-dlp'))
    try:
        import yt_dlp
    except ImportError:
        raise ValueError('Для загрузки метаданных установите yt-dlp. См. SETUP.md.') from None
    log = Silent()
    opts = dict(quiet=True, cachedir=False, noplaylist=True,
                skip_download=True, getcomments=False, socket_timeout=15, retries=1,
                ignore_no_formats_error=True, logger=log)
    if os.getenv('YT_TRANSCRIPT_NODE'):
        opts['js_runtimes'] = {'node': {'path': os.environ['YT_TRANSCRIPT_NODE']}}
    with yt_dlp.YoutubeDL(opts) as y:
        info = y.extract_info('https://www.youtube.com/watch?v='+key, download=False)
    if log.auth and not (info or {}).get('formats'):
        raise ValueError('Для получения данных YouTube запрашивает вход. Используйте доступную локальную запись через --audio.')
    if not info or info.get('id') != key or info.get('is_live') or not info.get('duration'):
        raise ValueError('Нужна доступная завершённая запись с длительностью')
    return info


class Silent:
    auth = False
    def debug(self, *args, **kw): pass
    def warning(self, message):
        self.auth |= 'sign in' in message.lower()
    error = warning


def fetch_captions(info):
    for track in ('subtitles', 'automatic_captions'):
        for lang, formats in (info.get(track) or {}).items():
            if lang not in ('ru', 'ru-orig'):
                continue
            for f in formats:
                u = urlsplit(f.get('url', ''))
                if f.get('ext') != 'json3' or u.scheme != 'https' or u.hostname not in ('www.youtube.com','youtube.com') or 'tlang' in parse_qs(u.query):
                    continue
                try:
                    with urlopen(u.geturl(), timeout=12) as res:
                        rows = subtitles(json.loads(res.read(16_000_000)))
                    if rows:
                        return rows
                except (OSError, ValueError, TypeError, KeyError):
                    continue
    return []


def remote_audio(info):
    for f in reversed(info.get('formats', [])):
        u = urlsplit(f.get('url',''))
        if (f.get('vcodec') == 'none' and f.get('protocol') == 'https'
                and u.scheme == 'https' and (u.hostname or '').endswith('.googlevideo.com')):
            return f['url']
    raise ValueError('Нет доступной прямой аудиодорожки. Можно передать локальный файл.')


def clip(source, start, end, target):
    # FFmpeg via PyAV. Align by source PTS, never silently shift a short stream.
    import av
    rate = 16000
    allowed = 'file' if isinstance(source, Path) else 'https,tls,tcp'
    opts = {'protocol_whitelist': allowed}
    with av.open(str(source), options=opts, timeout=(15, 30)) as media:
        track = media.streams.audio[0]
        origin = track.start_time or 0
        if start:
            media.seek(origin + int(max(0,start-1)/track.time_base), stream=track)
        rs = av.AudioResampler(format='s16', layout='mono', rate=rate)
        count = (end-start)*rate
        written = 0
        with wave.open(str(target),'wb') as out:
            out.setparams((1,2,rate,0,'NONE',''))
            for frame in media.decode(track):
                for block in rs.resample(frame):
                    pos = round((block.pts*block.time_base - origin*track.time_base - start)*rate)
                    if pos-written > rate//4:
                        raise ValueError('Разрыв аудиопотока')
                    if pos > written:
                        out.writeframesraw(bytes(2*(pos-written)))
                        written = pos
                    left, right = max(0,written-pos), min(block.samples,count-pos)
                    if right > left:
                        out.writeframesraw(bytes(block.planes[0])[2*left:2*right])
                        written += right-left
                if written >= count:
                    break
        if written < count - min(rate//2,count//10):
            raise ValueError('Получен неполный фрагмент аудио')


def restore(pcm, wav, rate, length):
    import av
    expected = round(length*16000)
    if abs(pcm.stat().st_size*rate/2-expected) > 4000*rate:
        raise ValueError('Неполная запись Edge')
    with wave.open(str(wav),'wb') as out, av.open(str(pcm),format='s16le',
            options={'sample_rate':'16000','ch_layout':'mono'}) as media:
        out.setparams((1,2,16000,0,'NONE',''))
        graph = av.filter.Graph()
        src = graph.add_abuffer(format='s16',sample_rate=16000,layout='mono')
        sink = graph.add('abuffersink')
        if rate == 2:
            tempo = graph.add('atempo','0.5')
            src.link_to(tempo)
            tempo.link_to(sink)
        else:
            src.link_to(sink)
        graph.configure()
        def feed(frame):
            src.push(frame)
            while True:
                try:
                    block = sink.pull()
                except (av.error.BlockingIOError,av.error.EOFError):
                    return
                n = min(block.samples,expected-out.tell())
                out.writeframesraw(bytes(block.planes[0])[:2*n])
        for frame in media.decode(audio=0):
            feed(frame)
        feed(None)
        if out.tell() < expected-3200*rate:
            raise ValueError('Неполное восстановление звука Edge')


class CaptureInterrupted(ValueError):
    """Only explicit recoverable recorder errors may trigger a retry."""


def edge(tools,key,folder,start=0,end=None,rate=1,audio=False,frames=False,**visual):
    opts = dict(tools=str(tools.resolve()),dir=str(folder.resolve()),id=key,start=start,
                end=end,rate=rate,audio=audio,frames=frames,**visual)
    node = os.environ.get('YT_TRANSCRIPT_NODE') or 'node'
    try:
        result = subprocess.run([node,str(Path(__file__).with_name('edge.cjs')),json.dumps(opts)],
            capture_output=True,encoding='utf-8',errors='replace',timeout=90+1.15*((end or 0)-start)/rate)
    except subprocess.TimeoutExpired:
        raise ValueError('Превышено время записи Edge') from None
    if result.returncode:
        reason = {'GATE':'Требуется вход, проверка или подтверждение',
                  'PIXELS':'Недоступно чтение кадров видео',
                  'AD':'Обнаружена реклама','TRACK':'Потерян звук или синхронизация',
                  'SOURCE':'Источник не подтверждён','SEEK':'Не удалось перейти к началу',
                  'INTERRUPTED':'Воспроизведение прервано'}
        code = result.stderr.strip()
        if code in ('TRACK','INTERRUPTED'):
            raise CaptureInterrupted(reason[code])
        raise ValueError(reason.get(code,'Ошибка Edge InPrivate'))
    info = json.loads(result.stdout)
    if info['id'] != key:
        raise ValueError('Не совпадает ID записи')
    return info


def recognize(source, a, b, duration, config, work, captured_start=None):
    start, end = max(0,a-3), min(duration,b+3)
    transcribe_tracks, config = speech_api(config)
    with tempfile.TemporaryDirectory(dir=work) as folder:
        folder = Path(folder)
        wav = folder/'part.wav'
        if captured_start is not None:
            start = captured_start
            wav = source
        else:
            clip(source,start,end,wav)
        words = transcribe_tracks([('audio',wav)],folder,config)
    rows = []
    for w in words:
        t, e = start+w['start'], start+w['end']
        if not a <= (t+e)/2 < b:
            continue
        if not rows or t-rows[-1][0] >= 9 or t-rows[-1][1] > 1.2:
            rows.append([max(a,t),min(b,e),w['text']])
        else:
            rows[-1][1] = min(b,e)
            rows[-1][2] += ' '+w['text']
    return rows


def clean(text):
    return re.sub(r'([\\\[\]!*_~|#])', r'\\\1', html.escape(' '.join(text.split())))


def render(meta, entries, dest):
    url = 'https://www.youtube.com/watch?v='+meta['id']
    def link(t):
        return f'[{stamp(t)}]({url}&t={int(t)}s)'
    lines = ['# '+clean(meta['title']), '', f'[YouTube]({url}) · '+stamp(meta['duration']),
             '', '## Оглавление записи', '']
    if not meta['outline']:
        lines.append('Разметка автора не найдена.')
    for c in meta['outline']:
        mark = '≈' if c['estimated'] else ''
        lines.append(f"- {link(c['start'])}–{mark}{stamp(c['end'])} {clean(c['title'])} ({c['source']})")
    for a,b,entry in entries:
        lines.extend(['',f'## {stamp(a)}–{stamp(b)} · '+entry['engine'],''])
        for t,_,txt in entry['rows']:
            lines.extend([link(t)+' '+clean(txt),''])
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open('x',encoding='utf-8') as file:
        file.write('\n'.join(lines)+'\n')


FRAME_VERSION = 1


def checked_child(folder,name):
    path=folder/name
    if path.is_symlink() or path.resolve()!=folder.resolve()/name:
        raise ValueError('Недопустимая ссылка в кеше кадров')
    return path


def frame_digest(folder, frames, a, b):
    if not isinstance(frames,list) or not frames:
        raise ValueError('Нет кадров')
    digest = hashlib.sha256()
    previous = None
    for i, frame in enumerate(frames):
        t = frame['time']
        if (frame['file'] != f'frame-{i}.png' or not a <= t < b or
                (previous is not None and t <= previous)):
            raise ValueError('Некорректный кадр')
        previous = t
        image = checked_child(folder,frame['file']).read_bytes()
        if not image.startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('Повреждённый кадр')
        times = frame.get('repeats',[])
        if not isinstance(times,list) or any(not x < y < b for x,y in zip([t]+times,times)):
            raise ValueError('Некорректные таймкоды повторов')
        digest.update(json.dumps([t,times]).encode())
        actual = hashlib.sha256(image)
        if frame.get('sha256') != actual.hexdigest():
            raise ValueError('Не совпадает контрольная сумма кадра')
        digest.update(actual.digest())
    return digest.hexdigest()


def frame_cache(work, key, a, b, speed, folder=None, frames=None):
    # Publish a pointer last, so a failed refresh cannot replace a usable pass.
    index = work/f'visual-{a}-{b}-{speed}.json'
    identity = dict(id=key,start=a,end=b,speed=speed,version=FRAME_VERSION)
    if folder is None:
        try:
            pointer = load(checked_child(work,index.name))
            name = pointer['folder']
            if not re.fullmatch(f'frames-{a}-{b}-[0-9a-f]{{32}}',name):
                return None
            dest = checked_child(work,name)
            data = load(checked_child(dest,'frames.json'))
            if (all(data[k]==v for k,v in identity.items()) and
                    pointer['digest']==frame_digest(dest,data['frames'],a,b)):
                return dest/'frames.json'
        except (OSError,ValueError,TypeError,KeyError):
            pass
        return None
    digest = frame_digest(folder,frames,a,b)
    dest = work/f'frames-{a}-{b}-{uuid.uuid4().hex}'
    dest.mkdir()
    for frame in frames:
        (folder/frame['file']).rename(dest/frame['file'])
    atomic(dest/'frames.json',dict(**identity,frames=frames))
    atomic(index,dict(folder=dest.name,digest=digest))
    return dest/'frames.json'


def report_frames(manifest,tools):
    # Keep stdout compatible with callers reading the raw manifest path.
    print(manifest)
    python = Path(os.environ.get('YT_OCR_PYTHON') or tools.parent/'screen-ocr/Scripts/python.exe')
    models = Path(os.environ.get('YT_OCR_MODELS') or tools.parent.parent/'Downloads/screen-ocr/models')
    if python.is_absolute() and python.is_file() and models.is_dir():
        try:
            worker = Path(__file__).with_name('classify_frames.py')
            count = len(load(manifest)['frames'])
            job = subprocess.run([str(python),'-X','utf8','-B',str(worker),str(manifest),
                                  '--models',str(models)],capture_output=True,timeout=30+10*count)
            if not job.returncode:
                print('Отбор кадров',manifest.with_name('candidates.json'),file=sys.stderr)
                return True
        except (OSError,subprocess.TimeoutExpired):
            pass
    print('Автоотбор недоступен или неполон. Проверьте все кадры из frames.json.',file=sys.stderr)


def process(args, config, tools):
    key = ident(args.video)
    if args.show_edge and (not args.edge or args.finalize):
        raise ValueError('Для видимого окна требуется запуск с --edge')
    if args.finalize:
        if (not args.output or args.output.is_symlink() or not args.output.is_file()
                or args.ranges or args.topic or args.audio or args.auto or args.frames_only
                or args.inspect or args.refresh or args.force_asr or args.illustrations):
            raise ValueError('Для завершения укажите только ID и --finalize --output файл.md')
        import auto_edge
        return auto_edge.finalize(checked_child(checked_child(tools,'cache'),key),args.output,key,
                                  [args.tables,args.diagrams])
    if args.tables is not None or args.diagrams is not None:
        raise ValueError('Количество материалов указывают при завершении')
    if args.auto and (not args.edge or args.frames_only or args.inspect or args.audio
                      or args.duration or args.description):
        raise ValueError('Автономная обработка требует --edge и запрос стенограммы')
    if (args.edge and args.audio) or (not args.edge and (args.illustrations or args.speed != 1)):
        raise ValueError('Проверьте совместимость параметров Edge')
    work = tools/'cache'/key
    if args.frames_only or args.illustrations or args.auto:
        checked_child(checked_child(tools,'cache'),key)
    work.mkdir(parents=True,exist_ok=True)
    if args.frames_only:
        if (not args.edge or not args.ranges or args.topic or args.inspect or args.output
                or args.force_asr or args.duration or args.description):
            raise ValueError('Для кадров нужны --edge --frames-only и явные --range без параметров текста')
        for a,b in selection({'duration':math.inf},args.ranges,[]):
            cached = None if args.refresh else frame_cache(work,key,a,b,args.speed)
            if cached:
                report_frames(cached,tools)
                continue
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                folder = Path(tmp)
                result = edge(tools,key,folder,a,b,args.speed,False,True,showEdge=args.show_edge)
                report_frames(frame_cache(work,key,a,b,args.speed,folder,result['frames']),tools)
        return
    index = work/'metadata.json'
    if args.edge and (args.auto or args.refresh or not index.exists()):
        index = work/'edge-metadata.json'
    live, caps = None, None
    def online():
        nonlocal live
        if live is None:
            live = edge(tools,key,work,showEdge=args.show_edge) if args.edge else youtube(key, tools)
        return live
    if args.audio:
        if not args.audio.is_file() or not args.duration:
            raise ValueError('Для локальной записи нужны файл и --duration')
        info = dict(id=key,title=key,duration=seconds(args.duration),
                    description=args.description.read_text('utf-8-sig') if args.description else '')
    elif index.exists() and not args.refresh:
        info = None
    else:
        info = online()
    if info is not None:
        meta = dict(id=key,title=info.get('title') or key, duration=math.ceil(info['duration']),
                    outline=outline(dict(info,duration=math.ceil(info['duration']))))
        if not args.audio:
            atomic(index, meta)
    else:
        meta = load(checked_child(work,index.name) if args.auto else index)
        if args.auto and meta.get('id') != key:
            raise ValueError('Не совпадает ID записи в кеше')
    if args.inspect:
        print(json.dumps(meta,ensure_ascii=False))
        return
    spans = selection(meta,args.ranges,args.topic)
    if not args.output or args.output.suffix.lower() != '.md' or args.output.exists():
        raise ValueError('Укажите свободный путь .md через --output')
    if args.auto:
        import auto_edge
        return auto_edge.run(args,config,tools,work,meta,spans)
    entries = []
    for a,b in spans:
        path = work/f'{a}-{b}.json'
        hit = path.exists() and not args.refresh and not args.force_asr
        cached = None
        if args.edge and args.illustrations and not args.refresh:
            cached = frame_cache(work,key,a,b,args.speed)
            if cached:
                report_frames(cached,tools)
        if args.edge and not hit:
            check_speech(config)
        if args.edge and (not hit or (args.illustrations and not cached)):
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                folder = Path(tmp)
                # Keep the audio buffer and tempo filter tails outside the requested words.
                left,right = (a,b) if hit else (max(0,a-1),min(meta['duration'],b+1))
                result = edge(tools,key,folder,left,right,args.speed,not hit,args.illustrations and not cached,
                              visualStart=a,visualEnd=b,showEdge=args.show_edge)
                if math.ceil(result['duration']) != meta['duration']:
                    raise ValueError('Изменилась длительность видео')
                if not hit:
                    wav = folder/'part.wav'
                    restore(folder/'audio.pcm',wav,args.speed,min(right,result['duration'])-left)
                    rows = recognize(wav,a,b,meta['duration'],config,work,captured_start=left)
                    if not rows:
                        raise ValueError('Речь не распознана в диапазоне '+stamp(a)+'–'+stamp(b))
                    entry = dict(rows=rows,engine=f'{engine_name(config)} · Edge {args.speed}×',speed=args.speed)
                    atomic(path,entry)
                else:
                    entry = load(path)
                if args.illustrations and not cached:
                    report_frames(frame_cache(work,key,a,b,args.speed,folder,result['frames']),tools)
        elif hit:
            entry = load(path)
            print('cache hit',stamp(a),stamp(b))
        else:
            rows = []
            if not args.audio and not args.force_asr:
                if caps is None:
                    caps = fetch_captions(online())
                rows = [r for r in caps if r[0] < b and r[1] > a]
            if credible(rows,a,b):
                engine = 'YouTube'
            else:
                check_speech(config)
                engine = engine_name(config)
                rows = recognize(args.audio or remote_audio(online()),a,b,meta['duration'],config,work)
            if not rows:
                raise ValueError('Речь не распознана в диапазоне '+stamp(a)+'–'+stamp(b))
            entry = dict(rows=rows,engine=engine)
            atomic(path,entry)
        entries.append((a,b,entry))
    render(meta,entries,args.output)
    print(args.output)


def parser():
    p = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument('video')
    p.add_argument('--range',dest='ranges',action='append',default=[])
    p.add_argument('--topic',action='append',default=[])
    p.add_argument('--output',type=Path)
    p.add_argument('--inspect',action='store_true')
    p.add_argument('--audio',type=Path)
    p.add_argument('--edge',action='store_true')
    p.add_argument('--show-edge',action='store_true',help='Показать служебное окно Edge для диагностики')
    p.add_argument('--auto',action='store_true',help='Edge с возобновлением и локальным отчётом')
    p.add_argument('--finalize',action='store_true',help='Подтвердить готовность иллюстраций и завершить очистку')
    p.add_argument('--tables',type=int)
    p.add_argument('--diagrams',type=int)
    p.add_argument('--speed',type=int,choices=(1,2),default=1)
    p.add_argument('--illustrations',action='store_true')
    p.add_argument('--frames-only',action='store_true')
    p.add_argument('--description',type=Path)
    p.add_argument('--duration')
    p.add_argument('--refresh',action='store_true')
    p.add_argument('--force-asr',action='store_true')
    return p


if __name__ == '__main__':
    args = parser().parse_args()
    try:
        cfg, runtime = settings()
        process(args,cfg,runtime)
    except ValueError as exc:
        # Never print signed stream URLs or third-party exception contents.
        msg = str(exc)
        print(msg if re.match('^[А-Я]',msg) and '://' not in msg else 'Неверные данные',file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(type(exc).__name__ + ': проверьте доступность видео, локальные зависимости и пути.',file=sys.stderr)
        sys.exit(1)
