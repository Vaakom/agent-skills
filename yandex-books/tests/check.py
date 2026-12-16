"""Synthetic tests. No account, external requests or existing notes."""
import sys
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import books
import catalog as cat
import library as lib
import secure


def source():
    return dict(uuid='card1',book=dict(uuid='b1',title='Тест [ссылка] | X',authors=[dict(name='Автор')]),
                progress=42,started_at=1704067200,state='reading',fragment='private text')


class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root/'books.md'
        self.snap = self.root/'test.dpapi'
        self.row = lib.normalize(source())

    def test_secret(self):
        secret = b'synthetic-only'
        b = secure.protect(secret)
        self.assertNotIn(secret,b)
        self.assertEqual(secure.protect(b,True),secret)
        with self.assertRaises(secure.Problem):
            secure.protect(b[:10],True)

    def test_login_synthetic(self):
        token = 'y0_SyntheticAuthFixture'
        credential = self.root/'mock.dpapi'
        current = 'testnonce'
        stream = io.StringIO()
        from yandex_book import auth
        url = f'https://{auth.CALLBACK_HOST}/#state={current}&access_token={token}'
        with contextlib.ExitStack() as stack:
            stack.enter_context(contextlib.redirect_stdout(stream))
            stack.enter_context(contextlib.redirect_stderr(stream))
            stack.enter_context(patch.object(stream,'isatty',return_value=True))
            stack.enter_context(patch.object(sys,'stdin',stream))
            stack.enter_context(patch.object(secure,'TOKEN',credential))
            stack.enter_context(patch.object(lib,'SNAP',self.snap))
            stack.enter_context(patch.object(auth.webbrowser,'open',return_value=True))
            stack.enter_context(patch.object(auth.secrets,'token_urlsafe',return_value=current))
            stack.enter_context(patch.object(auth.getpass,'getpass',return_value=url))
            client = stack.enter_context(patch.object(secure,'client'))
            check = client.return_value.__enter__.return_value.get_profile
            check.return_value = SimpleNamespace(uuid='owner')
            self.assertEqual(secure.login()['login'],'ok')
            before = credential.read_bytes()
            self.assertNotIn(token.encode(),before)
            self.assertEqual(secure.protect(before,True).decode(),token)
            check.return_value = None
            with self.assertRaises(secure.Problem):
                secure.login()
            self.assertEqual(credential.read_bytes(),before)
        self.assertNotIn(token,stream.getvalue())
        self.assertNotIn('access_token',stream.getvalue())

    def test_restricted(self):
        base = 'https://api.bookmate.yandex.net/api/v5'
        self.assertTrue(secure.allowed('GET',base+'/profile'))
        for method,url in [('DELETE',base+'/profile'),('POST',base+'/profile'),
                           ('GET',base.replace('https','http')+'/profile'),
                           ('GET',base.replace('.net','.net.example.org')+'/profile'),
                           ('GET',base+'/books/../profile'),('GET',base+'/profile?foo')]:
            self.assertFalse(secure.allowed(method,url))
        self.assertFalse(secure.allowed('POST','https://api-gateway.bookmate.yandex.net/graphql',
                                        {'operationName':'Search','query':'mutation { write }'}))

    def test_redirect(self):
        with patch('requests.Session.request') as send:
            send.return_value.status_code = 302
            with secure.client() as c, self.assertRaises(secure.Problem):
                c.get_book('test')
            self.assertEqual(send.call_count,1)
            self.assertFalse(send.call_args.kwargs['allow_redirects'])
            self.assertTrue(send.call_args.kwargs['verify'])
            self.assertNotIn('Auth-Token',send.call_args.kwargs['headers'])

    def test_cache(self):
        loader = Mock(return_value=[1])
        for refresh in (False,False,True):
            self.assertEqual(cat.cached('a',loader,refresh,self.root/'cache.sqlite'),[1])
        self.assertEqual(loader.call_count,2)

    def test_availability(self):
        c = Mock()
        item = {'availability':{'state':{'__typename':'Available'}}}
        error = {'path':['audioBook','document','currentPosition']}
        c.get_content_availability.return_value = {'data':{'audio_book':item},'errors':[error]}
        self.assertEqual(cat.availability(c,'audiobook','id')['scope'],'public')
        error['path'] = ['audioBook','availability']
        with self.assertRaises(secure.Problem):
            cat.availability(c,'audiobook','id')

    def test_export(self):
        self.assertNotIn('fragment',self.row)
        lib.export([self.row],self.path)
        text = self.path.read_text('utf8').replace('|  |  |  |  |\n','| А | 5 | Да | нет |\n')+'Заметка'
        self.assertIn('А | 5',text)
        self.path.write_bytes(text.encode())
        self.row['progress'] = 66
        lib.export([self.row],self.path)
        self.assertFalse(lib.export([self.row],self.path)['changed'])
        for word in ('| 66 |','А | 5 | Да','Заметка','&#124;'):
            self.assertIn(word,self.path.read_text('utf8'))
        self.assertEqual(lib.Known(self.root,None,self.path).status(self.row),'unknown')
        self.path.write_bytes(self.path.read_text('utf8').replace('| нет |','| да |').encode())
        self.assertEqual(lib.Known(self.root,None,self.path).status(self.row),'rejected')
        self.assertEqual(lib.export([],self.path)['retained'],1)

    def test_foreign_file(self):
        for text in ['мой список',lib.BEGIN+'\nизменения\n'+lib.END]:
            self.path.write_bytes(text.encode())
            with self.assertRaises(secure.Problem):
                lib.export([self.row],self.path)
            self.assertEqual(self.path.read_bytes(),text.encode())

    def test_local(self):
        (self.root/'Прочитанные и прослушанные книги.md').write_text(
            '| Автор | Всё | Завершено | |\nИванов — исключать из рекомендаций.',encoding='utf8')
        oz = self.root/'ozon-books'
        oz.mkdir()
        (oz/'Книги.md').write_text('1. Книга',encoding='utf8')
        known = lib.Known(self.root,None,self.path)
        for title,author,state in [('Все','Автор','finished'),('Книга','Автор','purchased'),
                                   ('Все','Другой','unknown'),('Иной','Иванов','excluded_author')]:
            self.assertEqual(known.status(dict(id='i',author=author,title=title)),state)

    def test_sync(self):
        c = Mock()
        c.get_profile.return_value.uuid = 'owner'
        c.base_url = 'https://example.invalid'
        page = {'library_cards':[source()]}
        c._request.get.side_effect = [page,{'library_cards':[]}]
        lib.sync(c,self.snap)
        old = self.snap.read_bytes()
        self.assertNotIn(b'card1',old)
        self.assertEqual(lib.load(self.snap)['items'],[self.row])
        for replies in [[page,page],[page,{}],[{'library_cards':[]}]]:
            c._request.get.side_effect = replies
            with self.assertRaises(secure.Problem):
                lib.sync(c,self.snap)
            self.assertEqual(self.snap.read_bytes(),old)
        c.get_profile.return_value.uuid = 'different'
        with self.assertRaises(secure.Problem):
            lib.sync(c,self.snap)

    def test_history(self):
        self.assertEqual(lib.statistics([self.row])['unfinished'],1)
        self.assertEqual(lib.history([self.row],2024),[self.row])
        self.assertFalse(lib.history([self.row],2025))
        self.assertFalse(lib.finished(dict(progress=99)))
        self.assertTrue(lib.finished(dict(state='finished')))

    def test_recommend(self):
        a = SimpleNamespace(op='recommend',query='Тест',age=10,kind='book',refresh=False,limit=5,offset=0)
        known = lib.Known(self.root,None,self.path)
        known.by_id['0']='rejected'
        rows = [dict(title=str(i),id=str(i),kind='book',age=age) for i,age in enumerate([6,12,None,6])]
        with patch.object(cat,'search',return_value=rows),patch.object(lib,'Known',return_value=known):
            self.assertEqual(books.public(a,None)['items'],rows[3:])


if __name__=='__main__':
    unittest.main()
