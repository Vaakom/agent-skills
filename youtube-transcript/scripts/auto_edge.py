"""Resumable Edge jobs. No browser or speech dependencies on cache hits."""
from contextlib import redirect_stdout, redirect_stderr, contextmanager
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import tempfile
import sys
import uuid
import wave

import yt_transcript as y


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def save(path, data):
    y.atomic(path, dict(data=data, checksum=digest(data)))


def read(path):
    try:
        item = y.load(y.checked_child(path.parent, path.name))
        if digest(item['data']) == item['checksum']:
            return item['data']
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return None


@contextmanager
def exclusive(work):
    # OS locks are released even if the worker dies.
    with y.checked_child(work, 'auto.lock').open('a+b') as lock:
        lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ValueError('Уже выполняется обработка этой записи') from None
        yield


def blocks(a, b, duration):
    # Assign every sample to exactly one core, retaining one second of context.
    start = a
    while start < b:
        left = max(0,start-1)
        right = min(duration,b+1,left+36)
        stop = b if right >= b else right-1
        yield start,stop,left,right
        start = stop


def fingerprint(path):
    stat = path.stat()
    if path.is_symlink() or stat.st_nlink != 1 or not path.is_file():
        raise ValueError('Недопустимый файл задания')
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns,
            hashlib.sha256(path.read_bytes()).hexdigest()]


def folder_for(job, name):
    if not re.fullmatch('part-[0-9a-f]{32}', name):
        raise ValueError('Некорректный каталог задания')
    return y.checked_child(job, name)


def valid_part(job, part, bounds, audio, visual):
    try:
        if not part or part['bounds'] != list(bounds) or part['rate'] not in (1, 2):
            return False
        folder = folder_for(job, part['folder'])
        if audio and fingerprint(y.checked_child(folder, 'sound.wav')) != part['sound']:
            return False
        if visual:
            frames = y.load(y.checked_child(folder, 'frames.json'))['frames']
            if y.frame_digest(folder, frames, *bounds[:2]) != part['visual']:
                return False
        return True
    except (ValueError, KeyError, TypeError, OSError):
        return False


def capture(tools, meta, job, bounds, speed, audio, visual, stats, show_edge=False):
    a,b,left,right = bounds
    if not audio:
        left,right = a,b
    for attempt,rate in enumerate((speed, 1)):
        try:
            with tempfile.TemporaryDirectory(dir=job) as tmp:
                folder = Path(tmp)
                stats['captures'] += 1
                info = y.edge(tools, meta['id'], folder, left, right, rate, audio, visual,
                              visualStart=a, visualEnd=b, showEdge=show_edge)
                if info['id'] != meta['id'] or math.ceil(info['duration']) != meta['duration']:
                    raise ValueError('Изменился источник записи')
                end = min(right, info['duration'])
                part = dict(bounds=list(bounds), rate=rate, retry=bool(attempt),
                            end=end, folder='part-'+uuid.uuid4().hex)
                if audio:
                    wav = folder/'sound.wav'
                    try:
                        y.restore(folder/'audio.pcm', wav, rate, end-left)
                    except ValueError as exc:
                        raise y.CaptureInterrupted('Неполный звук') from exc
                    with wave.open(str(wav)) as stream:
                        length = stream.getnframes()
                        if (stream.getparams()[:3] != (1,2,16000) or
                                length < round((min(b,end)-left)*16000)):
                            raise y.CaptureInterrupted('Неполный звук на границе')
                    part['sound'] = fingerprint(wav)
                if visual:
                    frames = info['frames']
                    part['images'] = {f['file']:fingerprint(folder/f['file']) for f in frames}
                    part['visual'] = y.frame_digest(folder, frames, a, b)
                    y.atomic(folder/'frames.json', dict(id=meta['id'],start=a,end=b,
                             speed=rate,version=y.FRAME_VERSION,frames=frames))
                dest = folder_for(job, part['folder'])
                dest.mkdir()
                if audio:
                    (folder/'sound.wav').rename(dest/'sound.wav')
                if visual:
                    for frame in frames:
                        (folder/frame['file']).rename(dest/frame['file'])
                    (folder/'frames.json').rename(dest/'frames.json')
                return part
        except y.CaptureInterrupted:
            if attempt:
                raise y.CaptureInterrupted(f'Прервана запись {y.stamp(a)}–{y.stamp(b)}') from None


def assemble(job, parts, target):
    # Cuts are made by source clock, never by deleting repeated words.
    with wave.open(str(target), 'wb') as out:
        out.setparams((1,2,16000,0,'NONE',''))
        for index,part in enumerate(parts):
            a,b,left,_ = part['bounds']
            with wave.open(str(folder_for(job,part['folder'])/'sound.wav')) as source:
                first = 0 if index == 0 else (a-left)*16000
                stop = source.getnframes() if index == len(parts)-1 else (b-left)*16000
                source.setpos(first)
                raw = source.readframes(stop-first)
                if len(raw) != (stop-first)*2:
                    raise ValueError('Разрыв аудио')
                out.writeframesraw(raw)


def rows_ok(rows, a, b):
    return (isinstance(rows,list) and bool(rows) and
            all(a <= t < e <= b and isinstance(txt,str) and txt.strip() for t,e,txt in rows)
            and all(x[0] <= z[0] for x,z in zip(rows,rows[1:])))


@contextmanager
def quiet_worker():
    # GigaAM's child process inherits fd 1 and prints one JSON record per chunk.
    # Redirect only during synchronous ASR, leaving stderr available for failures.
    sys.stdout.flush()
    with open(os.devnull,'w') as sink, redirect_stdout(sink):
        original = os.dup(1)
        try:
            os.dup2(sink.fileno(),1)
            yield
        finally:
            os.dup2(original,1)
            os.close(original)


def classify(job, part, tools, stats):
    folder = folder_for(job,part['folder'])
    manifest = folder/'frames.json'
    # Let the classifier verify the algorithm and model signature on each run.
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        ok = y.report_frames(manifest,tools)
    stats['classifications'] += 1
    data = y.load(y.checked_child(folder,'candidates.json')) if ok else {}
    priority = data.get('priority',{})
    frames = y.load(manifest)['frames']
    selected = []
    for f in frames:
        kinds = [k for k,names in priority.items() if f['file'] in names]
        if kinds or not ok:
            selected.append(dict(**f, kinds=kinds or ['review']))
    cached = dict(visual=part['visual'], incomplete=not ok, selected=selected)
    return dict(manifest=str(manifest), **cached)


def speech_identity(config):
    # A one-time migration can retain the previous opaque hash without retaining
    # unrelated client settings. Any change to the new settings invalidates it.
    current = dict(config)
    migration = current.pop('cache_migration', {})
    fingerprint = digest(current)
    if migration.get('settings') == fingerprint and migration.get('previous'):
        return migration['previous']
    return fingerprint


def interval(args, config, tools, work, meta, a, b, stats):
    identity = dict(version=1, id=meta['id'], duration=meta['duration'], start=a, end=b,
                    speed=args.speed, config=speech_identity(config), frames=y.FRAME_VERSION)
    # Only immutable speech is shared. Each output owns its disposable artifacts.
    owner = digest([identity,str(args.output.resolve()),args.illustrations])
    index = work/('auto-'+owner+'.json')
    shared = work/('speech-'+digest(identity)+'.json')
    name = read(index)
    if args.refresh or args.force_asr or not isinstance(name,str) or not re.fullmatch('job-[0-9a-f]{32}', name):
        name = 'job-'+uuid.uuid4().hex
        (work/name).mkdir()
        save(work/name/'owner.json',owner)
        save(index,name)
    job = y.checked_child(work,name)
    if read(job/'owner.json') != owner:
        raise ValueError('Не подтверждён владелец задания')
    speech = read(job/'speech.json')
    if not speech and not (args.refresh or args.force_asr):
        speech = read(shared)
    hit = (speech and speech['identity']==identity and rows_ok(speech['rows'],a,b))
    report = dict(job=name,owner=owner, start=a, end=b, speech_hit=bool(hit), review=[], visuals=[], blocks=[])
    if hit:
        save(job/'speech.json',speech)
        if not args.illustrations:
            report['blocks'] = [part for x in blocks(a,b,meta['duration'])
                                if (part := read(job/f'block-{x[0]}.json'))]
    if not hit:
        y.check_speech(config)
    if not hit or args.illustrations:
        plan = list(blocks(a,b,meta['duration']))
        parts = []
        for bounds in plan:
            path = job/f'block-{bounds[0]}.json'
            part = read(path)
            if not valid_part(job,part,bounds,not hit,args.illustrations):
                part = capture(tools,meta,job,bounds,args.speed,not hit,args.illustrations,stats,args.show_edge)
                save(path,part)
            parts.append(part)
            report['blocks'].append(part)
            if args.illustrations:
                report['visuals'].append(classify(job,part,tools,stats))
        if not hit:
            with tempfile.TemporaryDirectory(dir=job) as tmp:
                wav = Path(tmp)/'joined.wav'
                assemble(job,parts,wav)
                stats['asr'] += 1
                with quiet_worker():
                    rows = y.recognize(wav,a,b,meta['duration'],config,job,captured_start=plan[0][2])
            if not rows_ok(rows,a,b):
                raise ValueError('Не удалось проверить распознанную речь')
            rates = sorted(set(p['rate'] for p in parts))
            speech = dict(identity=identity, rows=rows, rates=rates,
                          retries=[p['bounds'][:2] for p in parts if p['retry']],
                          engine=y.engine_name(config)+' · Edge '+' / '.join(f'{r}×' for r in rates))
            save(job/'speech.json',speech)
            save(shared,speech)
    report['rates'] = speech['rates']
    report['review'].extend(['retry',*pair] for pair in speech['retries'])
    prev = a
    for start,end,_ in speech['rows']:
        if start-prev > 5:
            report['review'].append(['gap',prev,start])
        prev = end
    if b-prev > 5:
        report['review'].append(['gap',prev,b])
    return speech,report


def report_path(work, output):
    return work/('report-'+digest(str(output.resolve()))+'.json')


def artwork(text, output, key, expected):
    """The editor confirms completeness. Check all declared drawing dependencies."""
    hashes = set(re.findall(r'<!-- youtube-frame '+re.escape(key)+r' ([0-9a-f]{64}) -->',text))
    drawings = re.findall(r'!\[\[([^\]\n]+)\]\]',text)
    tables = re.findall(r'^\|.+\|[ \t]*\n\|[ :|-]*---[ :|-]*\|[ \t]*\n\|.+\|',text,re.M)
    if [len(tables),len(drawings)] != expected:
        raise ValueError('Не совпадает количество проверенных таблиц и схем')
    if not hashes or len(hashes) < len(drawings)+len(tables) or not (drawings or tables):
        raise ValueError('Проверьте иллюстрации и отметки исходных кадров')
    for name in drawings:
        if not re.fullmatch(r'[^/\\:|]+\.excalidraw',name):
            raise ValueError('Проверьте имена вложений Excalidraw')
        data = y.checked_child(output.parent,name+'.md').read_text(encoding='utf-8-sig')
        block = re.search(r'```json\s*(.*?)```',data,re.S)
        if not block or not json.loads(block[1])['elements']:
            raise ValueError('Проверьте содержимое Excalidraw')
    return hashes


def finish(work, output, key, report):
    text = output.read_text(encoding='utf-8-sig')
    keep = artwork(text,output,key,report.get('expected')) if report['illustrations'] else set()
    known = set()
    pending = []
    manifests = []
    for span in report['intervals']:
        if not re.fullmatch('job-[0-9a-f]{32}',span['job']):
            raise ValueError('Недопустимый идентификатор задания')
        job = y.checked_child(work,span['job'])
        speech = read(job/'speech.json')
        if (not speech or read(job/'owner.json') != span['owner'] or
                digest([speech['identity'],str(output.resolve()),report['illustrations']]) != span['owner'] or
                digest(speech) != span['speech_digest'] or
                speech['identity']['id'] != key):
            raise ValueError('Проверьте кеш распознавания')
        lines = iter(text.splitlines())
        for t,_,_ in speech['rows']:
            prefix = f'[{y.stamp(t)}](https://www.youtube.com/watch?v={key}&t={int(t)}s) '
            if not any(line.startswith(prefix) and line[len(prefix):].strip() for line in lines):
                raise ValueError('Проверьте таймкоды итогового документа')
        for part in span['blocks']:
            if not part or read(job/f"block-{part['bounds'][0]}.json") != part:
                raise ValueError('Нарушена целостность задания')
            folder = folder_for(job,part['folder'])
            if 'sound' in part:
                pending.append((folder,'sound.wav',part['sound']))
            if report['illustrations']:
                manifest = y.checked_child(folder,'frames.json')
                data = y.load(manifest)
                manifests.append((manifest,data,part))
                for name,expected in part['images'].items():
                    if not re.fullmatch(r'frame-[0-9]+\.png',name):
                        raise ValueError('Недопустимое имя кадра')
                    if expected[-1] in keep:
                        if fingerprint(y.checked_child(folder,name)) != expected:
                            raise ValueError('Изменился исходный кадр')
                        known.add(expected[-1])
                    else:
                        pending.append((folder,name,expected))
    if known != keep:
        raise ValueError('Не найдены исходники иллюстраций')
    # Only delete recorded artifacts, never traverse directories or trust supplied paths.
    path = report_path(work,output)
    if not re.fullmatch('[0-9a-f]{32}',report['run']):
        raise ValueError('Недопустимый номер запуска')
    ledger = work/('cleanup-'+report['run']+'.json')
    # Review candidates shrink after cleanup. Bind retries only to immutable inputs.
    token = digest([[(s['job'],s['blocks'],s['speech_digest']) for s in report['intervals']],
                    sorted(keep)])
    state = read(ledger)
    if state is None:
        if ledger.exists():
            raise ValueError('Повреждён журнал очистки')
        state = dict(token=token,files=0,bytes=0,attempt=None)
        save(ledger,state)
    if state['token'] != token:
        raise ValueError('Изменился набор зависимостей')
    # A durable intent precedes each unlink. Reconcile interrupted accounting.
    if state['attempt'] is not None:
        folder,name,expected = pending[state['attempt']]
        job = y.checked_child(work,folder.parent.name)
        file = y.checked_child(folder_for(job,folder.name),name)
        try:
            file.stat()
        except FileNotFoundError:
            state['files'] += 1
            state['bytes'] += expected[2]
        state['attempt'] = None
        save(ledger,state)
    report['retained'] = sorted(keep)
    save(path,report)
    result = dict(skipped=0,errors=0)
    for i,(folder,name,expected) in enumerate(pending):
        try:
            job = y.checked_child(work,folder.parent.name)
            file = y.checked_child(folder_for(job,folder.name),name)
            if fingerprint(file) != expected:
                result['skipped'] += 1
                continue
            state['attempt'] = i
            save(ledger,state)
            file.unlink()
        except FileNotFoundError:
            continue
        except ValueError:
            result['skipped'] += 1
        except OSError:
            result['errors'] += 1
        else:
            state['files'] += 1
            state['bytes'] += expected[2]
        state['attempt'] = None
        save(ledger,state)
    for manifest,data,part in manifests:
        job = y.checked_child(work,manifest.parent.parent.name)
        manifest = y.checked_child(folder_for(job,part['folder']),'frames.json')
        retained = [f for f in data['frames'] if f['sha256'] in keep]
        if len(retained) != len(data['frames']):
            data.update(frames=retained,complete=False)
            y.atomic(manifest,data)
            candidates = y.checked_child(manifest.parent,'candidates.json')
            if candidates.exists():
                hints = y.load(candidates)
                hints['frames'] = [f for f in hints['frames'] if f['sha256'] in keep]
                names = {f['file'] for f in retained}
                hints['priority'] = {k:[n for n in v if n in names] for k,v in hints['priority'].items()}
                y.atomic(candidates,hints)
    result.update(files=state['files'],bytes=state['bytes'])
    report['cleanup'] = result
    report['state'] = 'partial' if result['errors'] or result['skipped'] else 'complete'
    if report['illustrations']:
        for span in report['intervals']:
            for view in span['visuals']:
                view['selected'] = [f for f in view['selected'] if f['sha256'] in keep]
        write_review(path,report)
    save(path,report)
    return result


def finalize(work, output, key, expected):
    with exclusive(work):
        data = read(report_path(work,output))
        if not data or data['id'] != key or data['output'] != str(output.resolve()):
            raise ValueError('Не найден проверенный отчёт задания')
        if data['illustrations']:
            if None in expected or min(expected)<0 or not sum(expected):
                raise ValueError('Укажите проверенные количества --tables и --diagrams')
            if data.get('expected',expected) != expected:
                raise ValueError('Изменились условия завершения')
            data['expected'] = expected
        print(json.dumps(finish(work,output,key,data)))


def write_review(path,report):
    review = path.with_suffix('.review.json')
    unique = {}
    for span in report['intervals']:
        for view in span['visuals']:
            for f in view['selected']:
                item = unique.setdefault(f['sha256'], dict(path=str(Path(view['manifest']).parent/f['file']),
                                         sha256=f['sha256'], kinds=f['kinds'], times=[]))
                item['times'].extend([f['time'],*f.get('repeats',[])])
    y.atomic(review,dict(intervals=[r for s in report['intervals'] for r in s['review']],
                         frames=list(unique.values())))
    return review


def run(args,config,tools,work,meta,spans):
    stats = dict(captures=0,asr=0,classifications=0)
    output = args.output
    path = report_path(work,output)
    report = dict(id=meta['id'],run=uuid.uuid4().hex,output=str(output.resolve()),illustrations=args.illustrations,
                  intervals=[],stats=stats,state='awaiting_review')
    entries = []
    with exclusive(work):
        for a,b in spans:
            speech,detail = interval(args,config,tools,work,meta,a,b,stats)
            detail['speech_digest'] = digest(speech)
            entries.append((a,b,speech))
            report['intervals'].append(detail)
        y.render(meta,entries,output)
        save(path,report)
        review_file = write_review(path,report)
        if not args.illustrations:
            finish(work,output,meta['id'],report)
        review = [r for s in report['intervals'] for r in s['review']]
        visuals = [v for s in report['intervals'] for v in s['visuals']]
        print(json.dumps(dict(output=str(output),report=str(path),state=report['state'],
                         review_file=str(review_file),review_count=len(review),examples=review[:3],
                         candidates=len({f['sha256'] for v in visuals for f in v['selected']}),
                         incomplete=sum(v['incomplete'] for v in visuals),
                         cleanup=report.get('cleanup'),**stats),ensure_ascii=False))
