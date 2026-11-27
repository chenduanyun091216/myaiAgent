"""Issue short-lived embedded chat access and serve the iframe."""

import secrets
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from config import config
from models.chat.embed_applications import DEFAULT_CHAT_MODE
from models.manager.async_config import get_app_config
from models.chat.embed_credentials import issue_ticket, valid_ticket
from utils.chat_embed_auth import NAMECODE_PATTERN, PAGE_PREFIX, TICKET_PARAMETER, load_embed_application
from utils.async_boundary import call_service
from models.manager.connections import list_connections

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=f'{config.BASE_DIR}/templates')
_THEMES = frozenset({'ocean', 'white', 'aurora', 'midnight'})


@router.post('/myai/apijson/chat-embed/{app_id}/access')
async def mint_embed_ticket(request: Request, app_id: str):
    authorization = request.headers.getlist('authorization')
    if len(authorization) != 1 or not authorization[0].startswith('Bearer ') or len(authorization[0]) > 512:
        raise HTTPException(401, '需要嵌入应用服务端凭据')
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(400, '请求体必须是 JSON') from None
    namecode = data.get('namecode') if isinstance(data, dict) else None
    if not isinstance(namecode, str) or not NAMECODE_PATTERN.fullmatch(namecode):
        raise HTTPException(400, '人员编号格式无效')
    app = await load_embed_application(app_id)
    if data.get('origin') != app['origin']:
        raise HTTPException(403, '宿主来源不匹配')
    try:
        ticket, expires = issue_ticket(app, namecode, authorization[0][7:])
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from None
    url = f'{PAGE_PREFIX}/{app_id}?' + urlencode({'namecode': namecode, TICKET_PARAMETER: ticket})
    return JSONResponse({'url': url, 'expires_at': expires}, headers={'Cache-Control': 'no-store'})


def _parent_origin(request):
    origin = request.headers.get('origin')
    if origin:
        return origin
    referer = urlsplit(request.headers.get('referer', ''))
    return f'{referer.scheme}://{referer.netloc}' if referer.netloc else ''


@router.get(PAGE_PREFIX + '/{app_id}', response_class=HTMLResponse)
async def embed_page(request: Request, app_id: str):
    codes = request.query_params.getlist('namecode')
    stamps = request.query_params.getlist(TICKET_PARAMETER)
    theme = request.query_params.get('theam', 'ocean')
    # Keep the credential out of ASGI access logs. The browser URL is cleared at bootstrap.
    request.scope['query_string'] = urlencode({
        key: value for key, value in request.query_params.items() if key not in {TICKET_PARAMETER, 'namecode'}
    }).encode('ascii')
    if len(codes) != 1 or not NAMECODE_PATTERN.fullmatch(codes[0]):
        raise HTTPException(400, '人员编号格式无效')
    application = await load_embed_application(app_id)
    if _parent_origin(request) != application['origin']:
        raise HTTPException(403, '宿主来源不匹配')
    if len(stamps) != 1 or not valid_ticket(stamps[0], application, codes[0]):
        return HTMLResponse(
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>智能对话</title>'
            '<p>访问凭证无效或已过期，请从宿主重新打开智能对话。</p></html>',
            status_code=401, headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'},
        )
    models = await call_service(list_connections, 'model')
    settings = await get_app_config()
    nonce = secrets.token_urlsafe(24)
    origin = application.get('origin')
    frame_policy = f"frame-ancestors {origin}; " if origin else ''
    return templates.TemplateResponse(request, 'chat_embed.html', {
        'embedded_chat': True, 'app_id': app_id, 'namecode': codes[0],
        'script_nonce': nonce,
        'chat_theme': theme if theme in _THEMES else 'ocean',
        'default_chat_mode': application.get('default_chat_mode', DEFAULT_CHAT_MODE),
        'manager_chat_models': {}, 'manager_chat_default_model': models['defaults'].get('chat'),
        'manager_chat_tokens_per_second': settings['manager_chat_tokens_per_second'],
        'manager_chat_rewrite_enabled': settings['manager_chat_rewrite_enabled'],
        'manager_chat_sql_mode': 'agent_nl2sql',
    }, headers={
        'Content-Security-Policy': f"default-src 'none'; script-src 'self' 'nonce-{nonce}'; style-src 'self' 'unsafe-inline'; "
                                   f"img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
                                   f"{frame_policy}base-uri 'none'; form-action 'none'",
        'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer', 'X-Content-Type-Options': 'nosniff',
    })
