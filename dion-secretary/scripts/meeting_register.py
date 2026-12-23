"""Local meeting inventory. Match session basenames, never search note contents."""
import json
from pathlib import Path
import re
import tempfile

from meeting_autostop import room_name
from recording_health import readable_wavs

TITLE = 'Реестр записей Dion'
MARKER = '<!-- dion-secretary:meeting-register-v1 -->'
STAMP = re.compile(r'^\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_.+')
SUFFIX = ' — стенограмма'


def read(path):
    try:
        value = json.loads(path.read_text('utf-8-sig'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def room_for(folder, meta):
    binding = meta.get('meeting_watch_binding') or {}
    room = room_name(meta.get('room')) or room_name(binding.get('room'))
    if room:
        return room
    evidence = read(folder/'speaker-journal-source.json')
    selected = set(evidence.get('selected') or [])
    if evidence.get('state') != 'imported' or not selected:
        return None
    matches = [item for item in evidence.get('candidates', []) if selected.intersection(item.get('paths', []))]
    if len(matches) == 1 and (not binding or
            all(binding.get(k) == matches[0].get(k) for k in ('tab','meeting_id'))):
        return room_name(matches[0].get('title'))
    return None


def exists(path):
    return path.is_file() and not path.is_symlink() and path.stat().st_size > 0


def inventory(sessions, notes):
    local = {p.name for p in (sessions.iterdir() if sessions.is_dir() else ()) if STAMP.match(p.name) and p.is_dir()
             and not p.is_symlink() and not getattr(p, 'is_junction', lambda: False)()}
    archived = {p.stem[:-len(SUFFIX)] for p in notes.glob('*'+SUFFIX+'.md')
                if STAMP.match(p.name) and exists(p)}
    rows = []
    for key in sorted(local | archived, reverse=True):
        folder = sessions/key
        item = dict(key=key, title=key[20:], room=None, transcript=key in archived,
                    minutes=exists(notes/(key+'.md')), pending=False, audio=False,
                    stage='archive', warning='')
        if key in local:
            try:
                meta = read(folder/'meta.json')
                state = read(folder/'status.json')
                item['title'] = meta.get('title') or item['title']
                item['room'] = room_for(folder, meta)
                report = state.get('recording_report') or {}
                if report.get('capture_gaps') or report.get('complete_remote') is False:
                    item['warning'] = 'Неполный звук'
                status = state.get('state')
                if status == 'recording':
                    item['stage'] = 'recording'
                else:
                    tracks = [(name,folder/name) for name in ('remote.wav','microphone.wav')
                              if not (folder/name).is_symlink()]
                    item['audio'] = bool(readable_wavs(tracks))
                    if item['transcript']:
                        item['stage'] = 'transcribed'
                    elif any(exists(folder/name) for name in ('transcript.md','transcript.json','minutes-handoff.json')):
                        item['stage'] = 'check_export'
                    elif status == 'stopped' and item['audio'] and meta.get('created') and not item['minutes']:
                        item.update(stage='recorded', pending=True)
                    elif status == 'error':
                        item['stage'] = 'failed'
                    else:
                        item['stage'] = 'check'
                if item['pending'] and (notes/(key+SUFFIX+'.md')).exists():
                    item.update(pending=False, stage='check_export')
            except (OSError, TypeError, ValueError, AttributeError):
                item.update(stage='check',pending=False)
        rows.append(item)
    return rows


def clean(text):
    return re.sub(r'[\x00-\x1f|<>\[\]]', ' ', str(text or '—')).strip()


def render(rows):
    pending = [row for row in rows if row['pending']]
    missing = [row for row in rows if row['transcript'] and not row['minutes']]
    output = [MARKER, '# '+TITLE, '',
              f'К расшифровке **{len(pending)}** · Стенограмма без протокола **{len(missing)}** · Всего **{len(rows)}**',
              '', 'Реестр обновляется автоматически. Время местное. Прочерк в графе комнаты означает, что журнал не подтвердил её название.',
              '', '## К расшифровке', '']
    def line(row):
        key = row['key']
        return key[:10]+' '+key[11:19].replace('-',':')+' · '+clean(row['title'])
    output.extend(['- '+line(r)+(' · '+r['warning'] if r['warning'] else '') for r in pending] or ['Очередь пуста.'])
    output.extend(['','## Стенограмма без протокола',''])
    output.extend(['- [['+r['key']+SUFFIX+'|'+line(r)+']]' for r in missing] or ['Нет таких встреч.'])
    output.extend(['','## Все встречи','',
                   '| Начало | Встреча | Комната | Состояние | Материалы |',
                   '|---|---|---|---|---|'])
    labels = {'recorded':'Только запись','recording':'Запись или незавершённая сессия',
              'failed':'Ошибка записи','check':'Проверить запись','check_export':'Проверить экспорт'}
    for r in rows:
        key = r['key']
        label = labels.get(r['stage'], 'Протокол готов' if r['minutes'] else 'Расшифрована')
        if r['warning']:
            label += ' · '+r['warning']
        links = []
        if r['transcript']:
            links.append('[['+key+SUFFIX+r'\|Текст]]')
        if r['minutes']:
            links.append('[['+key+r'\|Протокол]]')
        if r['audio']:
            links.append('WAV')
        output.append('| '+' | '.join([key[:10]+' '+key[11:19].replace('-',':'),clean(r['title']),
                                      clean(r['room']),label,' · '.join(links) or '—'])+' |')
    return '\n'.join(output)+'\n'


def refresh(sessions, notes):
    notes = Path(notes)
    notes.mkdir(parents=True, exist_ok=True)
    rows = inventory(Path(sessions), notes)
    target = notes/(TITLE+'.md')
    content = render(rows)
    if target.exists():
        previous = target.read_text('utf-8')
        if not previous.startswith(MARKER):
            raise ValueError('Existing non-generated register preserved')
        if content == previous:
            return rows
    with tempfile.NamedTemporaryFile(dir=notes, delete=False, suffix='.tmp', mode='w', encoding='utf-8') as f:
        tmp = Path(f.name)
        f.write(content)
    try:
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    return rows
