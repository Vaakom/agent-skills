"""Local-only secrets and read-only transport policy."""
import ctypes
from ctypes import wintypes
from importlib.metadata import version
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit

HOME = Path('C:/AI/Tools/yandex-books')
TOKEN = HOME / 'credentials' / 'account.dpapi'
VERSION = '2.1.0+local.1'


class Problem(Exception):
    """Only fixed, non-sensitive messages may be passed here."""


def protect(data, decrypt=False):
    if os.name != 'nt':
        raise Problem('Требуется Windows DPAPI.')
    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('ptr', ctypes.c_void_p)]
    buf = ctypes.create_string_buffer(data)
    src, dst = Blob(len(data), ctypes.addressof(buf)), Blob()
    crypt = ctypes.WinDLL('crypt32')
    free = ctypes.WinDLL('kernel32').LocalFree
    free.argtypes, free.restype = [ctypes.c_void_p], ctypes.c_void_p
    func = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    func.argtypes = [ctypes.POINTER(Blob)] + [ctypes.c_void_p]*4 + [wintypes.DWORD, ctypes.POINTER(Blob)]
    func.restype = wintypes.BOOL
    try:
        if not func(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
            raise Problem('DPAPI недоступен или данные принадлежат другому пользователю.')
        return ctypes.string_at(dst.ptr, dst.size)
    finally:
        ctypes.memset(src.ptr, 0, src.size)
        if dst.ptr:
            ctypes.memset(dst.ptr, 0, dst.size)
            free(dst.ptr)


def atomic(path, data, expected=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_bytes(data)
        if expected is not None and (path.read_bytes() if path.exists() else b'') != expected:
            raise Problem('Файл изменился. Повторите экспорт после сверки.')
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def allowed(method, url, payload=None):
    u = urlsplit(url)
    if u.scheme != 'https' or u.fragment or u.query:
        return False
    if method == 'GET' and u.netloc == 'api.bookmate.yandex.net':
        return bool(re.fullmatch(r'/api/v5/(profile(?:/library_cards|/bookshelves)?|(?:books|audiobooks|comicbooks)/[\w-]+(?:/emotion_ratings)?|series/[\w-]+(?:/parts)?|bookshelves/[\w-]+/books)', u.path, re.ASCII))
    if method != 'POST' or u.netloc != 'api-gateway.bookmate.yandex.net' or u.path != '/graphql':
        return False
    from yandex_book import _graphql_documents as documents
    name = (payload or {}).get('operationName')
    from yandex_book.client import _GQL_SEARCH
    queries = {k: getattr(documents, k) for k in ('TextBook', 'AudioBook', 'ComicBook')}
    queries['Search'] = _GQL_SEARCH
    return name in queries and payload.get('query') == queries[name]


def client(token=None):
    if version('yandex-book-api') != VERSION:
        raise Problem('Нужна проверенная версия клиента 2.1.0+local.1.')
    from yandex_book import YandexBookClient
    c = YandexBookClient(token=token, timeout=15)
    session = c._request._session
    session.trust_env = False
    request = session.request

    def guarded(method, url, **kwargs):
        if not allowed(method, url, kwargs.get('json')):
            raise Problem('Запрос вне разрешённого списка.')
        kwargs.update(allow_redirects=False, verify=True)
        response = request(method, url, **kwargs)
        if 300 <= response.status_code < 400:
            response.close()
            raise Problem('Перенаправление запрещено.')
        return response
    session.request = guarded
    return c


def personal():
    if not TOKEN.is_file():
        raise Problem('Сначала выполните локальный вход в Яндекс Книги.')
    return client(protect(TOKEN.read_bytes(), True).decode())


def login():
    import sys
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise Problem('Вход выполняется вручную в отдельном терминале.')
    if version('yandex-book-api') != VERSION:
        raise Problem('Неверная версия библиотеки.')
    from yandex_book.auth import authorize
    token = authorize(manual=True)
    with client(token) as c:
        profile = c.get_profile()
        owner = getattr(profile,'uuid',None) or getattr(profile,'id',None)
        if not owner:
            raise Problem('Яндекс не подтвердил профиль.')
        from library import SNAP, load
        if SNAP.exists() and load()['owner'] != str(owner):
            raise Problem('Снимок другого аккаунта. Данные входа не заменены.')
    atomic(TOKEN, protect(token.encode()))
    return {'login': 'ok', 'storage': 'DPAPI'}
