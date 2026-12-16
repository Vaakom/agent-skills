"""Public catalog adapter and short-lived SQLite cache."""
import json
import re
import sqlite3
import time
from contextlib import closing
from secure import HOME, Problem

KINDS = {'AudioBook': 'audiobook', 'TextBook': 'book', 'ComicBook': 'comicbook',
         'Series': 'series', 'Person': 'author'}
ROUTES = {'audiobook':'audiobooks', 'book':'books', 'comicbook':'comicbooks',
          'series':'series', 'author':'authors'}


def norm(value):
    return ' '.join(re.findall(r'\w+', str(value or '').casefold().replace('ё','е')))


def ident(value):
    if not isinstance(value, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,100}', value):
        raise Problem('Неверный идентификатор издания.')
    return value


def cached(key, fetch, refresh=False, path=HOME/'cache'/'public.sqlite'):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS cache(k TEXT PRIMARY KEY, ts INTEGER, data TEXT)')
        row = db.execute('SELECT ts,data FROM cache WHERE k=?', (key,)).fetchone()
        if not refresh and row and time.time()-row[0] < 21600:
            return json.loads(row[1])
        data = fetch()
        db.execute('INSERT OR REPLACE INTO cache VALUES(?,?,?)', (key, int(time.time()), json.dumps(data)))
        return data


def names(items):
    return ', '.join(str(x.get('name') or '') if isinstance(x,dict) else str(x) for x in items or [])


def compact(kind, b, extra=None):
    if kind not in ROUTES:
        raise Problem('Неизвестный формат.')
    uid = ident(b.get('uuid'))
    title = b.get('title') or b.get('name')
    if not title:
        raise Problem('В выдаче нет названия.')
    row = dict(id=uid, kind=kind, title=title, author=names(b.get('authors')) or b.get('authors_text',''),
               url='https://books.yandex.ru/'+ROUTES[kind]+'/'+uid)
    age = re.match(r'\d+',str(b.get('age_restriction')))
    if age:
        row['age'] = int(age[0])
    for key in ('duration','rating','publication_date','language'):
        if b.get(key) is not None:
            row[key] = b[key]
    if b.get('annotation'):
        row['description'] = ' '.join(b['annotation'].split())[:320]
    narrator = names(b.get('narrators') or (extra or {}).get('narrators'))
    if narrator:
        row['narrator'] = narrator
    return row


def data(response):
    if response.get('errors') or not response.get('data'):
        raise Problem('Яндекс не вернул полные данные GraphQL.')
    return response['data']


def search(c, query, refresh=False):
    def fetch():
        page = data(c.search(query))['search']['page']
        rows = []
        for x in page:
            k = KINDS.get(x.get('__typename'))
            if k:
                rows.append(compact(k, x.get('book') or x, x))
        return rows
    return cached('query:'+query, fetch, refresh)


def pages(fetch, key):
    seen = set()
    for page in range(1,501):
        rows = fetch(page)
        if not isinstance(rows,list):
            raise Problem('Неизвестный формат страницы.')
        if not rows:
            return
        for row in rows:
            uid = key(row)
            if not uid or uid in seen:
                raise Problem('Повтор или пропуск идентификатора на странице. Снимок не обновлён.')
            seen.add(uid)
            yield row
    raise Problem('Достигнут предел пагинации.')


def series(c, uid, refresh=False):
    def fetch():
        result = []
        def page(i):
            return c.get_series_parts(ident(uid),page=i,per_page=50)
        for part in pages(page,lambda x:x.get('uuid') or x['resource'].get('uuid')):
            book = compact(part['resource_type'].lower(),part['resource'])
            book['position'] = part.get('position_label') or str(part['position']+1)
            result.append(book)
        return result
    return cached('series:'+uid,fetch,refresh)


def card(c, kind, uid, refresh=False):
    def fetch():
        item = getattr(c,'get_'+kind)(ident(uid))
        if not item:
            raise Problem('Издание не найдено.')
        row = compact(kind,item.to_dict())
        try:
            ratings = c.get_content_emotion_ratings(uid,kind)
            row['reactions'] = {x['emotion']['label']:x['count'] for x in ratings[:6]}
        except (KeyError,ValueError,TypeError):
            row['reactions'] = None
        return row
    return cached(kind+':'+uid,fetch,refresh)


def access_info(item,kind,uid,personal):
    av = item.get('availability') or {}
    state = av.get('state') or {}
    return dict(id=uid, kind=kind, url='https://books.yandex.ru/'+ROUTES[kind]+'/'+uid,
                scope='account' if personal else 'public',
                state=state.get('__typename') or 'unknown', access=(state.get('access_info') or {}).get('type'),
                plans=(av.get('subscriptions') or {}).get('types'), age=(av.get('age_restriction') or {}).get('value'))


def availability(c, kind, uid, personal=False):
    response = c.get_content_availability(ident(uid),kind)
    key = {'book':'text_book','audiobook':'audio_book','comicbook':'comic_book'}[kind]
    for error in response.get('errors') or []:
        # Anonymous GraphQL requests may omit the personal reading position.
        if (error.get('path') or [])[1:] != ['document','currentPosition']:
            raise Problem('Яндекс не подтвердил условия доступа.')
    item = (response.get('data') or {}).get(key) or {}
    if (item.get('book') or {}).get('uuid',uid)!=uid or not item.get('availability'):
        raise Problem('Нет данных о доступности этого издания.')
    row = access_info(item,kind,uid,personal)
    row['linked'] = []
    for field,other in [('linked_audiobooks','audiobook'),('linked_textbooks','book')]:
        for obj in item.get(field) or []:
            row['linked'].append(access_info(obj,other,ident(obj['book']['uuid']),personal))
    return row
