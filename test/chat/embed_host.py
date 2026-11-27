"""Local third-party host that directly opens JXAI's shared chat in an iframe."""

import argparse
import os
import time
from html import escape
from urllib.parse import urlencode, urlsplit

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from utils.chat_embed_auth import APP_ID_PATTERN, PAGE_PREFIX
from utils.response_encryption import encrypt_response_data

USERS = {'a': '001023', 'b': '001024'}
THEMES = ('ocean', 'white', 'aurora', 'midnight')


def create_test_host(chat_origin, stamp_key, app_ids=('110017', '110018')):
    parsed = urlsplit(chat_origin)
    if (parsed.scheme != 'http' or parsed.hostname not in {'localhost', '127.0.0.1'}
            or parsed.path or parsed.query or parsed.fragment or parsed.username):
        raise ValueError('测试宿主只连接本机 HTTP 测试实例')
    if len(stamp_key.encode()) not in (16, 24, 32) or not all(APP_ID_PATTERN.fullmatch(app_id) for app_id in app_ids):
        raise ValueError('请设置隔离测试 BDA 密钥和合法的应用编号')
    app = FastAPI()

    @app.get('/', response_class=HTMLResponse)
    async def page(application: str = app_ids[0], person: str = 'a', theam: str = 'ocean', narrow: bool = False):
        if application not in app_ids or person not in USERS or theam not in THEMES:
            raise HTTPException(400)
        # Simulate the host resolving the employee number from its own login state.
        stamp = encrypt_response_data(str(time.time_ns() // 1_000_000).encode(), stamp_key.encode()).decode()
        query = urlencode({'namecode': USERS[person], 'theam': theam, 'bda-req-spell': stamp})
        src = escape(f'{chat_origin}{PAGE_PREFIX}/{application}?{query}', quote=True)
        link = lambda **changes: '/?' + escape(urlencode({
            **{'application': application, 'person': person, 'theam': theam}, **changes,
        }))
        switches = ' '.join(
            f'<a href="{link(application=app_id)}">应用 {app_id}</a>' for app_id in app_ids
        )
        people = ' '.join(f'<a href="{link(person=key)}">人员 {key.upper()}</a>' for key in USERS)
        themes = ' '.join(f'<a href="{link(theam=theme)}">{theme}</a>' for theme in THEMES)
        width = 'min(375px, 100%)' if narrow else '100%'
        return HTMLResponse(f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
          <meta name="viewport" content="width=device-width,initial-scale=1"><title>嵌入式智能对话测试宿主</title>
          <style>body{{font:14px system-ui;margin:12px;color:#172033}}nav{{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin:10px 0}}
          iframe{{display:block;width:{width};height:calc(100dvh - 100px);border:1px solid #d5e2e2;border-radius:12px}}</style>
          <h1>嵌入测试 · {escape(application)} · {USERS[person]}</h1>
          <nav>{switches} {people} {themes} <a href="{link(narrow=True)}">窄窗</a></nav>
          <iframe title="智能对话" src="{src}" referrerpolicy="no-referrer"
            sandbox="allow-scripts allow-same-origin allow-downloads"></iframe></html>''',
            headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})

    return app


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chat-origin', required=True)
    parser.add_argument('--port', required=True, type=int)
    parser.add_argument('--app-id', action='append')
    args = parser.parse_args()
    stamp_key = os.environ.get('JXAI_EMBED_TEST_BDA_KEY', '')
    uvicorn.run(create_test_host(args.chat_origin, stamp_key, tuple(args.app_id or ('110017', '110018'))),
                host='127.0.0.1', port=args.port, access_log=False)
