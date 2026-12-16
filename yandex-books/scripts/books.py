"""Read-only Yandex Books assistant. Output is bounded JSON."""
import argparse
import json
import sys
import re
from importlib.metadata import version
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import catalog as cat
import library as lib
import secure


def parse():
    parser = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    sub = parser.add_subparsers(dest='op',required=True)
    for name in ('doctor','login','sync','export','library','history','statistics','unfinished',
                 'shelves','shelf','search','author','series','card','availability','recommend'):
        p = sub.add_parser(name,allow_abbrev=False)
        if name in ('search','author','series','availability','recommend','card','shelf'):
            p.add_argument('query')
            p.add_argument('--refresh',action='store_true')
        if name in ('search','recommend','series','author','availability','card'):
            p.add_argument('--kind',choices=['audiobook','book','comicbook'])
        if name in ('card','availability','series'):
            p.add_argument('--id',action='store_true',help='Use an edition or series ID')
        if name=='availability':
            p.add_argument('--personal',action='store_true')
        if name=='recommend':
            p.add_argument('--age',type=int)
        if name in ('history','statistics'):
            p.add_argument('--year',type=int)
        if name not in ('doctor','login','sync','export','statistics'):
            p.add_argument('--limit',type=int,default=10)
            p.add_argument('--offset',type=int,default=0)
    args = parser.parse_args()
    if not 1<=getattr(args,'limit',1)<=100 or getattr(args,'offset',0)<0:
        parser.error('limit 1–100, offset >= 0')
    return args


def result(rows,a,**extra):
    return dict(total=len(rows),items=rows[a.offset:a.offset+a.limit],**extra)


def short(row):
    return {k:v for k,v in row.items() if k!='description' and v is not None}


def candidates(a,c):
    if getattr(a,'id',False):
        if a.op!='series' and not a.kind:
            raise secure.Problem('Для ID укажите --kind.')
        return [dict(id=cat.ident(a.query),kind=a.kind)]
    found = cat.search(c,a.query,a.refresh)
    if a.op=='series':
        return [b for b in found if b['kind']=='series']
    if a.op=='author':
        people = [x for x in found if x['kind']=='author']
        return people+[x for x in found if x['kind'] in ('book','audiobook','comicbook')
                       and cat.norm(a.query) in cat.norm(x.get('author')) and (not a.kind or x['kind']==a.kind)]
    return [b for b in found if b['kind'] in ('book','audiobook','comicbook') and (not a.kind or b['kind']==a.kind)]


def public(a,c):
    rows = candidates(a,c)
    if a.op in ('author','search'):
        return result(list(map(short,rows)),a,coverage='search_page')
    if a.op=='recommend':
        known = lib.Known()
        items = []
        seen = set()
        for b in rows:
            key = cat.norm(b['title']),cat.norm(b.get('author'))
            if key in seen or known.status(b)!='unknown':
                continue
            if a.age is not None and (b.get('age') is None or b['age']>a.age):
                continue
            seen.add(key)
            items.append(b)
        return result(items,a,sources=known.sources,coverage='search_page')
    if not a.id:
        exact = [b for b in rows if cat.norm(b['title'])==cat.norm(a.query)]
        if not exact:
            return dict(status='no_exact_match',choices=list(map(short,rows[:6])))
        rows = exact
    if a.op=='series':
        if len(rows)!=1:
            return dict(status='choose_series_id',choices=list(map(short,rows[:8])))
        parts = cat.series(c,rows[0]['id'],a.refresh)
        known = lib.Known()
        for b in parts:
            b['local'] = known.status(b)
        return result([short(b) for b in parts if not a.kind or b['kind']==a.kind],a,sources=known.sources)
    if a.op=='card':
        return result([cat.card(c,b['kind'],b['id'],a.refresh) for b in rows[:8]],a)
    items = []
    def check(api):
        for b in rows[:8]:
            items.append({**short(b),**cat.availability(api,b['kind'],b['id'],a.personal)})
    if a.personal:
        with secure.personal() as api:
            check(api)
    else:
        check(c)
    return result(items,a)


def main(a):
    op = a.op
    if op=='doctor':
        return dict(version=version('yandex-book-api'),version_ok=version('yandex-book-api')==secure.VERSION,
                    credential_present=secure.TOKEN.is_file(),snapshot_present=lib.SNAP.is_file(),
                    sources=lib.Known(snapshot=None).sources)
    if op=='login':
        return secure.login()
    if op in ('sync','shelves','shelf'):
        with secure.personal() as c:
            if op=='sync':
                return lib.sync(c)
            if op=='shelves':
                rows = cat.pages(lambda i:c.get_my_bookshelves(page=i,per_page=50),lambda x:x.uuid)
                return result([dict(id=x.uuid,title=x.title) for x in rows],a)
            return result([short(cat.compact('book',x.to_dict())) for x in c.get_bookshelf_books(cat.ident(a.query))],a)
    if op in ('export','history','statistics','library','unfinished'):
        snapshot = lib.load()
        rows = snapshot['items']
        if op=='export':
            return lib.export(rows)
        if op=='history' or getattr(a,'year',None):
            rows = lib.history(rows,a.year)
        if op=='statistics':
            return dict(at=snapshot['at'],**lib.statistics(rows))
        if op=='unfinished':
            rows = [b for b in lib.history(rows) if not lib.finished(b)]
        return result(rows,a,at=snapshot['at'])
    with secure.client() as c:
        return public(a,c)


if __name__=='__main__':
    args = parse()
    try:
        output = main(args)
        serialized = json.dumps(output,ensure_ascii=False)
        if re.search(r'y0_[A-Za-z0-9._~-]+|access_token=|auth-token:',serialized,re.I):
            raise secure.Problem('Вывод скрыт из-за возможного секрета.')
        print(serialized)
    except secure.Problem as error:
        print(json.dumps({'error':str(error)},ensure_ascii=False),file=sys.stderr)
        sys.exit(1)
    except (Exception,KeyboardInterrupt) as error:
        print(json.dumps({'error':type(error).__name__,'operation':args.op}),file=sys.stderr)
        sys.exit(1)
