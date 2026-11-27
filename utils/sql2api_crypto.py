"""Transport key for an external SQL2API credential."""

import hashlib


def sql2api_crypto_key(credential):
    return hashlib.sha256(f'myai-sql2api-v1:{credential}'.encode()).hexdigest()[:32].encode('ascii')


def sql2api_request_key(scope):
    if not scope.get('path', '').startswith('/myai/apijson/sql2api/'):
        return None
    tokens = [value for name, value in scope.get('headers', []) if name.lower() == b'authorization']
    if len(tokens) != 1:
        return None
    scheme, _, credential = tokens[0].partition(b' ')
    if scheme.lower() != b'bearer' or not 0 < len(credential) <= 128:
        return None
    return sql2api_crypto_key(credential.decode('latin-1'))
