"""Persist summary work and finalize only against the unchanged source."""
import datetime as dt
import hashlib,json,re,shutil
from pathlib import Path

def append_screens(body, note):
    """Resolve local image names only. A meeting may cross midnight."""
    stamp = re.match(r'^\d{4}-\d\d-\d\d_(\d\d-\d\d-\d\d)_[\w -]+$', note.stem)
    if not stamp:
        return body
    pattern = re.compile(re.escape(note.stem) + r' — экран ((?:[01]\d|2[0-3])-[0-5]\d-[0-5]\d)(?:-([1-9][0-9]{0,5}))?\.png')
    images = []
    for path in note.parent.iterdir():
        match = pattern.fullmatch(path.name)
        if not match or match[2] == '1':
            continue
        try:
            if path.is_symlink() or not path.is_file() or not path.stat().st_size:
                continue
        except FileNotFoundError:
            continue
        clock, number = match.groups()
        images.append((clock < stamp[1], clock, int(number or 1), path.name))
    if not images:
        return body
    heading = '## Демонстрация экрана'
    section = re.search('(?m)^' + heading + '$', body)
    if section:
        after = body[section.end():]
        boundary = re.search(r'(?m)^#{1,2} ', after)
        end = section.end() + (boundary.start() if boundary else len(after))
        end = len(body[:end].rstrip())
    else:
        end = len(body)
    for _, clock, _, name in sorted(images, reverse=True):
        label = '**' + clock.replace('-', ':') + '**'
        embed = re.search(r'!\[\[(?:[^\]\n|]*/)?' + re.escape(name) + r'(?:\|[^\]\n]*)?\]\]', body)
        if embed:
            if section and section.end() <= embed.start() < end:
                prefix = body[:embed.start()].rstrip()
                if prefix.endswith(label):
                    prefix = prefix[:-len(label)].rstrip()
                end = len(prefix)
            continue
        if not section:
            body += '\n\n' + heading
            section = re.search('(?m)^' + heading + '$', body)
            end = len(body)
        body = body[:end] + f'\n\n{label}\n\n![[{name}]]' + body[end:]
    return body

def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def prepare(transcript,target,title,created,session,provider='codex'):
    if provider not in ('codex','local'):raise ValueError('Unknown minutes provider')
    transcript=Path(transcript).resolve();target=Path(target).resolve()
    from transcript_links import anchor_transcript
    original=transcript.read_text('utf-8')
    anchored=anchor_transcript(original)
    if anchored != original:
        stamp=dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        shutil.copy2(transcript,transcript.with_name(transcript.name+'.'+stamp+'.bak'))
        temp=transcript.with_suffix('.anchors.tmp')
        temp.write_text(anchored,'utf-8');temp.replace(transcript)
    data={'state':'awaiting_'+provider,'provider':provider,'transcript':str(transcript),
        'source_sha256':digest(transcript),'protocol':str(target),'title':title,
        'created':created,'session':str(session)}
    path=Path(session)/'minutes-handoff.json'
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf-8')
    return path,data
def finalize(handoff,draft,linker, *, codex_usage=None, codex_model=None):
    handoff=Path(handoff)
    data=json.loads(handoff.read_text('utf-8'))
    if digest(data['transcript'])!=data['source_sha256']:raise RuntimeError('Transcript changed; prepare a fresh summary handoff.')
    body=Path(draft).read_text('utf-8').strip()
    if not body:raise ValueError('Empty summary; existing note retained.')
    from transcript_links import link_timestamps, mark_minutes_evidence
    transcript=Path(data['transcript'])
    source = transcript.read_text('utf-8')
    codex = data['provider'] == 'codex'
    if not codex and (codex_usage or codex_model):
        raise ValueError('Codex usage is only accepted for Codex minutes.')
    if codex:
        from token_usage import codex_report, save
        usage = codex_report(codex_usage, codex_model)
        body = mark_minutes_evidence(body, source)
    body = link_timestamps(body, source, transcript.name, exact_only=codex)
    completeness = next((line for line in source.splitlines() if line.startswith('> **Полнота записи.** ')), '')
    if completeness:
        body = completeness + '\n\n' + body
    note=Path(data['protocol']);note.parent.mkdir(parents=True,exist_ok=True)
    body = append_screens(body, note)
    header='# '+data['title']+'\n\nДата: '+data['created']+'\n\n'
    room = next((line for line in source.splitlines()[:3] if line.startswith('Комната Dion · ')), '')
    if room:
        header += room+'\n\n'
    if data['provider'] == 'local': header += 'Резюме: local\n\n'
    content=header+body+'\n\n[['+Path(data['transcript']).stem+']]\n\nИсходные файлы: '+data['session']+'\n'
    if note.exists():
        stamp=dt.datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        shutil.copy2(note,note.with_name(note.name+'.'+stamp+'.bak'))
    tmp=note.with_suffix('.tmp');tmp.write_text(content,'utf-8');tmp.replace(note)
    link=linker(note,data['title'])
    data.update(state='complete',meeting_link=link)
    if codex:
        data['token_usage'] = save(data['session'], usage)
    handoff.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf-8')
    return data
