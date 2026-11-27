"""Shared preview rendering; callers must authorize and resolve the file first."""

from pathlib import Path

from fastapi.responses import FileResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from models.exceptions import InvalidRequestException
from models.files.office_preview import UNSUPPORTED, office_preview
from models.files.preview_limits import read_text_preview

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).resolve().parents[2] / 'templates'))
MEDIA_TYPES = {'.pdf': 'application/pdf', '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp', '.bmp': 'image/bmp', '.mp4': 'video/mp4', '.m4v': 'video/mp4', '.webm': 'video/webm', '.ogv': 'video/ogg', '.mov': 'video/quicktime', '.mp3': 'audio/mpeg', '.wav': 'audio/wav', '.ogg': 'audio/ogg'}
OFFICE_EXTENSIONS = {'.xls', '.xlsx', '.xlsm', '.doc', '.docx', '.ppt', '.pptx'}


def file_preview_response(request, filename, path, download_url):
    suffix = Path(filename).suffix.lower()
    headers = {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
    if suffix == '.pdf':
        try:
            from pypdf import PdfReader
            with path.open('rb') as stream:
                reader = PdfReader(stream)
                if not reader.is_encrypted:
                    len(reader.pages)
        except Exception:
            return JSONResponse({'kind': 'unsupported', 'text': UNSUPPORTED}, headers=headers)
    if suffix in MEDIA_TYPES:
        return FileResponse(path, filename=filename, media_type=MEDIA_TYPES[suffix], content_disposition_type='inline', headers=headers)
    if suffix in OFFICE_EXTENSIONS:
        try:
            payload = office_preview(filename, path)
        except InvalidRequestException as exc:
            payload = {'kind': 'unsupported', 'text': str(exc)}
        except Exception:
            payload = {'kind': 'unsupported', 'text': UNSUPPORTED}
        if request.query_params.get('content') == 'json':
            return JSONResponse(payload, headers=headers)
        return TEMPLATES.TemplateResponse(request=request, name='manager/office-preview.html', context={'filename': filename, 'payload': payload, 'download_url': download_url}, headers={**headers, 'Content-Security-Policy': "default-src 'none'; style-src 'self'; base-uri 'none'; frame-ancestors 'self'"})
    return _text_preview_response(request, filename, path, download_url, headers)


def _text_preview_response(request, filename, path, download_url, headers):
    payload = read_text_preview(filename, path)
    if request.query_params.get('content') == 'json':
        return JSONResponse(payload, headers=headers)
    headers['Content-Security-Policy'] = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'self'"
    return TEMPLATES.TemplateResponse(request=request, name='manager/file-preview.html', context={'filename': filename, 'language': payload['language'], 'source': payload['text'], 'notice': payload.get('notice', ''), 'download_url': download_url}, headers=headers)
