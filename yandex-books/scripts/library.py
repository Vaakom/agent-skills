"""Read local source lists, synchronise an encrypted account snapshot and render Obsidian."""
from datetime import datetime, timezone
from pathlib import Path
import json
import re
from collections import Counter
import html

from catalog import compact, norm, pages, ident
from secure import HOME, atomic, protect, Problem

ROOT = Path(__file__).resolve().parents[3]
OUTPUT = ROOT / 'output'
SNAP = HOME / 'cache' / 'library.dpapi'
NOTE = OUTPUT / 'Яндекс Книги.md'


def date(value):
    if not value:
        return None
    if isinstance(value, (int,float)):
        return datetime.fromtimestamp(value/(1000 if value>1e11 else 1),timezone.utc).date().isoformat()
    return datetime.fromisoformat(value).date().isoformat()


def normalize(row):
    d = row.to_dict() if hasattr(row,'to_dict') else row
    kind = next((k for k in ('audiobook','book','comicbook') if d.get(k)),None)
    if kind:
        b = compact(kind,d[kind])
    else:
        b = dict(id=ident(d['uuid']),kind='card',title=d.get('title') or 'Без названия',author='')
    b.pop('description',None)
    b.update(card=ident(d['uuid']),state=d.get('state'),progress=d.get('progress') if d.get('progress') is not None else d.get('reading_progress'))
    for field in ('started_at','finished_at','accessed_at'):
        b[field] = date(d.get(field))
    return b


def load(path=SNAP):
    if not path.exists():
        raise Problem('Нет локального снимка. Сначала выполните sync.')
    return json.loads(protect(path.read_bytes(),True))


def sync(c, path=SNAP):
    profile = c.get_profile()
    owner = getattr(profile,'uuid',None) or getattr(profile,'id',None)
    if not owner:
        raise Problem('Профиль не подтверждён.')
    old = load(path) if path.exists() else {}
    if old and old['owner'] != str(owner):
        raise Problem('Обнаружен другой аккаунт. Снимок оставлен без изменений.')
    def read(i):
        # The client helper defaults missing library_cards to []. Fail closed instead.
        response = c._request.get(c.base_url+'/profile/library_cards',params={'page':i,'per_page':50})
        if response.get('errors') or 'library_cards' not in response:
            raise Problem('Не получена страница личной библиотеки.')
        return response['library_cards']
    rows = [normalize(x) for x in pages(read,lambda x:x.get('uuid'))]
    if not rows and old.get('items'):
        raise Problem('Получен пустой ответ. Сохранён предыдущий снимок.')
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    atomic(path,protect(json.dumps(dict(owner=str(owner),at=stamp,items=rows),ensure_ascii=False).encode()))
    return dict(count=len(rows), at=stamp, missing_details=sum(x['kind']=='card' for x in rows))


def finished(row):
    return bool(row.get('finished_at') or row.get('state') in ('finished','read','completed'))


def started(row):
    return bool(finished(row) or row.get('started_at') or row.get('progress') or row.get('state')=='reading')


def history(rows, year=None):
    rows = [x for x in rows if started(x) and (not year or any(
        str(x.get(k)).startswith(str(year)+'-') for k in ('finished_at','accessed_at','started_at')))]
    return sorted(rows,key=lambda x:max(x.get(k) or '' for k in ('accessed_at','finished_at','started_at')),reverse=True)


def statistics(rows):
    return dict(editions=len(rows),finished=sum(map(finished,rows)),
                unfinished=sum(started(x) and not finished(x) for x in rows),
                formats=dict(Counter(x['kind'] for x in rows)))


class Known:
    def __init__(self, output=OUTPUT, snapshot=SNAP, note=NOTE):
        self.by_id, self.works, self.unattributed, self.excluded = {}, {}, {}, set()
        self.sources = []
        library = output / 'Прочитанные и прослушанные книги.md'
        ozon = output / 'ozon-books' / 'Книги.md'
        if library.exists():
            self.sources.append('Markdown')
            for line in library.read_text('utf-8-sig').splitlines():
                if not line.startswith('|'):
                    if re.search('исключать из рекомендаций|прочитаны все книги',line,re.I):
                        self.excluded.add(norm(line.split(' — ')[0]))
                    continue
                cols = line.strip('|').split('|')
                if len(cols)<3 or cols[0].strip()=='---' or cols[1].strip()=='Название':
                    continue
                author,title,info = [v.strip() for v in cols[:3]]
                state = 'finished' if re.search(r'завершено|100%',info,re.I) else 'listed'
                if len(cols)>3 and norm(cols[3]) in ('нет','не понравилось'):
                    state = 'rejected'
                for uid in re.findall(r'books\.yandex\.ru/(?:audio|comic)?books/([\w-]+)',info):
                    self.by_id[uid.split('-')[-1]] = state
                self.add(title,author,state)
        if ozon.exists():
            self.sources.append('Ozon')
            for line in ozon.read_text('utf-8-sig').splitlines():
                m = re.match(r'^\d+\.\s+(.+)$',line)
                if m:
                    self.unattributed[norm(m[1])] = 'purchased'
        if snapshot is not None and snapshot.exists():
            self.sources.append('snapshot')
            for x in load(snapshot)['items']:
                state = 'finished' if finished(x) else 'started' if started(x) else 'saved'
                if self.by_id.get(x['id']) not in ('rejected','finished'):
                    self.by_id[x['id']] = state
                self.add(x['title'],x['author'],state)
        if note.exists():
            for line in note.read_text('utf-8-sig').splitlines():
                cells = split_row(line)
                if cells and norm(cells[-1]) in ('да','отклонено','исключить'):
                    self.by_id[cells[0].split(':')[-1]] = 'rejected'

    def add(self,title,author,state):
        key = (norm(title),norm(author))
        if not key[1]:
            self.unattributed[key[0]] = state
        elif self.works.get(key) not in ('finished','rejected'):
            self.works[key] = state

    def status(self,b):
        author = norm(b.get('author'))
        title = norm(b['title'])
        if author and author in self.excluded:
            return 'excluded_author'
        return (self.by_id.get(b['id']) or self.works.get((title,author))
                or self.unattributed.get(title) or 'unknown')


BEGIN = '<!-- yandex-books:begin -->'
END = '<!-- yandex-books:end -->'
HEADER = '| ID | Автор | Издание | Статус | Прогресс API | Начало | Завершено | Читатель | Оценка | Отзыв | Исключить |'


def split_row(line):
    if not re.match(r'^\|\s*(?:book|audiobook|comicbook|card):',line):
        return None
    cells = [x.strip() for x in re.split(r'(?<!\\)\|',line.strip()[1:-1])]
    if len(cells)!=11 or not line.rstrip().endswith('|'):
        raise Problem('Проверьте структуру таблицы перед экспортом.')
    return cells


def safe(x):
    return html.escape(' '.join(str(x if x is not None else '').split())).translate(
        {ord(c):f'&#{ord(c)};' for c in '|[]*!_\\' + chr(96)})


def export(rows, path=NOTE):
    old = path.read_bytes() if path.exists() else b''
    raw = old.decode('utf-8')
    prev = {}
    if path.exists():
        if raw.count(BEGIN)!=1 or raw.count(END)!=1 or raw.index(END)<raw.index(BEGIN):
            raise Problem('Нет однозначной экспортной области. Существующая заметка не изменена.')
        head,tail = raw.split(BEGIN)
        block,foot = tail.split(END)
        for line in block.splitlines():
            if not line.strip() or line==HEADER or line=='|'+' --- |'*11:
                continue
            cells = split_row(line)
            if not cells or cells[0] in prev:
                raise Problem('Неоднозначная строка. Проверьте таблицу.')
            prev[cells[0]] = cells
    else:
        head = '# Яндекс Книги\n\nРедактируйте последние четыре колонки. Прогресс приведён в единицах API. Даты в UTC.\n\n'
        foot = '\n\n## Мои заметки\n'
    lines = [BEGIN,HEADER,'|'+' --- |'*11]
    seen = set()
    for b in rows:
        key = b['kind']+':'+ident(b['id'])
        if key in seen:
            raise Problem('Дублирующийся ID. Экспорт отменён.')
        seen.add(key)
        manual = prev.pop(key,['']*4)[-4:]
        title = safe(b['title'])
        if b.get('url'):
            title = '['+title+']('+b['url']+')'
        values = [key,safe(b.get('author')),title,safe(b.get('state')),safe(b.get('progress')),
                  safe(b.get('started_at')),safe(b.get('finished_at'))]+manual
        lines.append('| '+' | '.join(values)+' |')
    for cells in prev.values():
        cells[3] = 'Нет в последнем снимке'
        lines.append('| '+' | '.join(cells)+' |')
    data = (head+'\n'.join(lines+[END])+foot).encode()
    if data!=old:
        atomic(path,data,old)
    return dict(path=path.as_posix(),count=len(rows),retained=len(prev),changed=data!=old)
