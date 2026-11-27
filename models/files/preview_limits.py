"""Small, bounded text previews, independent of document ingestion and OCR."""
import codecs
from pathlib import Path

MAX_TEXT_BYTES = 256 * 1024
MAX_PREVIEW_CHARS = 200000
MAX_PREVIEW_LINES = 2000
MAX_RICH_CHARS = 32768
TRUNCATED_NOTICE = '内容较多，预览已截取；请下载查看完整内容。'
UNSUPPORTED = '不支持预览，请下载后用专业软件打开！'
CODE_LANGUAGES = {'.py': 'python', '.sql': 'sql', '.js': 'javascript', '.jsx': 'javascript', '.mjs': 'javascript', '.cjs': 'javascript', '.ts': 'typescript', '.tsx': 'typescript', '.java': 'java', '.go': 'go', '.rs': 'rust', '.c': 'c', '.h': 'c', '.cc': 'cpp', '.cpp': 'cpp', '.hpp': 'cpp', '.sh': 'bash', '.bash': 'bash', '.zsh': 'bash', '.json': 'json', '.yaml': 'yaml', '.yml': 'yaml', '.html': 'xml', '.htm': 'xml', '.xml': 'xml', '.svg': 'xml', '.css': 'css'}
TEXT_EXTENSIONS = set(CODE_LANGUAGES) | {'.md', '.markdown', '.txt', '.csv', '.log', '.conf', '.ini', '.toml', '.vue'}


def text_preview_payload(filename, data, size_bytes=None):
    suffix = Path(filename).suffix.lower()
    if suffix not in TEXT_EXTENSIONS or b'\x00' in data[:MAX_TEXT_BYTES]:
        return {'kind': 'unsupported', 'text': UNSUPPORTED, 'language': 'plaintext'}
    truncated = (len(data) if size_bytes is None else size_bytes) > MAX_TEXT_BYTES
    decoder = codecs.getincrementaldecoder('utf-8-sig')(errors='replace')
    text = decoder.decode(data[:MAX_TEXT_BYTES], final=not truncated)
    if len(text) > MAX_PREVIEW_CHARS:
        text, truncated = text[:MAX_PREVIEW_CHARS], True
    lines = text.splitlines(keepends=True)
    if len(lines) > MAX_PREVIEW_LINES:
        text, truncated = ''.join(lines[:MAX_PREVIEW_LINES]), True
    language = CODE_LANGUAGES.get(suffix, 'markdown' if suffix in {'.md', '.markdown'} else 'plaintext')
    if truncated or len(text) > MAX_RICH_CHARS:
        language = 'plaintext'
    return {'kind': 'text', 'text': text or '文件没有可预览的文字内容', 'language': language,
            'truncated': truncated, 'notice': TRUNCATED_NOTICE if truncated else ''}


def read_text_preview(filename, path):
    with path.open('rb') as stream:
        data = stream.read(MAX_TEXT_BYTES + 1)
    return text_preview_payload(filename, data)
