import base64
import hashlib
import hmac
import json
import time
import uuid
from functools import lru_cache

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.asymmetric import padding as asymmetric_padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from config import config
from utils.workflow_internal import workflow_internal_user


_MANAGER_LOGIN_KEY_SETTING = 'myai:manager:login_private_key'


def _generate_manager_login_private_key():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return {'private_key': private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode('ascii')}


@lru_cache(maxsize=1)
def _manager_login_private_key():
    configured = str(config.MANAGER_LOGIN_PRIVATE_KEY or '').replace('\\n', '\n').strip()
    if configured:
        value = configured
    else:
        from models.manager.settings import get_or_create_setting
        value = get_or_create_setting(_MANAGER_LOGIN_KEY_SETTING, _generate_manager_login_private_key)['private_key']
    private_key = serialization.load_pem_private_key(value.encode('ascii'), password=None)
    if not isinstance(private_key, rsa.RSAPrivateKey) or private_key.key_size < 2048:
        raise ValueError('MANAGER_LOGIN_PRIVATE_KEY 必须是至少 2048 位的 RSA 私钥')
    return private_key


def get_manager_login_public_key():
    public_key = _manager_login_private_key().public_key()
    return public_key.public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode('ascii')


def decrypt_manager_payload(value):
    if not isinstance(value, dict) or value.get('version') not in (1, 2) or 'key' not in value:
        return None
    try:
        encrypted_key = base64.b64decode(value['key'], validate=True)
        iv = base64.b64decode(value['iv'], validate=True)
        encrypted_data = base64.b64decode(value['data'], validate=True)
        wrapped_key = _manager_login_private_key().decrypt(
            encrypted_key,
            asymmetric_padding.OAEP(
                mgf=asymmetric_padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None,
            ),
        )
        if value.get('version') == 2 and 'mac' in value:
            wrapped_key = base64.b64decode(wrapped_key, validate=True)
        if value.get('version') == 1:
            plaintext = AESGCM(wrapped_key).decrypt(iv, encrypted_data, None)
        else:
            if len(wrapped_key) == 32 and len(iv) == 12 and 'mac' not in value:
                # Keep compatibility with the earlier Web Crypto v2 payload.
                plaintext = AESGCM(wrapped_key).decrypt(iv, encrypted_data, b'myai-manager-credentials-v2')
            elif len(wrapped_key) == 64 and len(iv) == 16 and isinstance(value.get('mac'), str):
                mac = base64.b64decode(value['mac'], validate=True)
                message = f"myai-manager-credentials-v2:{value['iv']}:{value['data']}".encode('ascii')
                expected_mac = hmac.new(wrapped_key[32:], message, hashlib.sha256).digest()
                if not hmac.compare_digest(mac, expected_mac):
                    return None
                decryptor = Cipher(algorithms.AES(wrapped_key[:32]), modes.CBC(iv)).decryptor()
                padded = decryptor.update(encrypted_data) + decryptor.finalize()
                unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
                plaintext = unpadder.update(padded) + unpadder.finalize()
            else:
                return None
        payload = json.loads(plaintext.decode('utf-8'))
    except Exception:
        return None
    return payload if isinstance(payload, dict) else None


def decrypt_manager_credentials(value):
    if not isinstance(value, dict):
        return None
    if 'key' in value:
        payload = decrypt_manager_payload(value)
        if not payload:
            return None
        username = str(payload.get('username', '')).strip()
        password = str(payload.get('password', ''))
        if not username or not password:
            return None
        result = {'username': username, 'password': password}
        if 'password_confirm' in payload:
            result['password_confirm'] = str(payload.get('password_confirm', ''))
        return result
    if value.get('version') != 1:
        return None
    try:
        iv = base64.b64decode(value['iv'], validate=True)
        encrypted_data = base64.b64decode(value['data'], validate=True)
        if len(iv) != 16 or not encrypted_data or len(encrypted_data) % 16:
            return None
        from models.manager.config import get_app_config

        cookie_aes_key = get_app_config().get('cookie_aes_key', config.COOKIE_AES_KEY)
        aes_key = hashlib.sha256(cookie_aes_key.encode('utf-8')).digest()
        decryptor = Cipher(algorithms.AES(aes_key), modes.CBC(iv)).decryptor()
        padded_payload = decryptor.update(encrypted_data) + decryptor.finalize()
        unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
        payload = json.loads((unpadder.update(padded_payload) + unpadder.finalize()).decode('utf-8'))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    username = str(payload.get('username', '')).strip()
    password = str(payload.get('password', ''))
    if not username or not password:
        return None
    result = {'username': username, 'password': password}
    if 'password_confirm' in payload:
        result['password_confirm'] = str(payload.get('password_confirm', ''))
    return result


def create_manager_session(username, now=None, session_id=None):
    now = int(time.time()) if now is None else int(now)
    expires_at = now + config.MANAGER_SESSION_MAX_AGE_SECONDS
    payload = f"{username}|{expires_at}|{session_id or uuid.uuid4().hex}".encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    signature = hmac.new(config.MANAGER_SESSION_SECRET.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).digest()
    return f"{encoded}.{base64.urlsafe_b64encode(signature).decode('ascii').rstrip('=')}"


def _manager_session_claims(value, now=None):
    if not value or "." not in value:
        return None, "MANAGER_SESSION_REQUIRED" if not value else "MANAGER_SESSION_INVALID"
    encoded, encoded_signature = value.split(".", 1)
    try:
        expected = hmac.new(
            config.MANAGER_SESSION_SECRET.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256
        ).digest()
        signature = base64.urlsafe_b64decode(encoded_signature + "=" * (-len(encoded_signature) % 4))
        payload = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode("utf-8")
        username, expires_at, session_id = payload.rsplit("|", 2)
        expires_at = int(expires_at)
    except (ValueError, TypeError, UnicodeError):
        return None, "MANAGER_SESSION_INVALID"
    if not hmac.compare_digest(signature, expected):
        return None, "MANAGER_SESSION_INVALID"
    current = int(time.time()) if now is None else int(now)
    if not username or not session_id:
        return None, "MANAGER_SESSION_INVALID"
    if expires_at < current:
        return None, "MANAGER_SESSION_EXPIRED"
    return (username, session_id), None


def parse_manager_session_claims(value, now=None):
    return _manager_session_claims(value, now)[0]


def manager_session_crypto_key(value, now=None):
    claims = parse_manager_session_claims(value, now)
    if not claims:
        return None
    material = b'jxai-manager-session-api-v1:' + claims[1].encode('utf-8')
    digest = hmac.new(config.MANAGER_SESSION_SECRET.encode('utf-8'), material, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest[:24]).decode('ascii').rstrip('=')


def manager_session_status(value, now=None):
    claims, error = _manager_session_claims(value, now)
    if error:
        return None, None, error
    from models.manager.users import ManagerUserService

    user = ManagerUserService().get_user(claims[0])
    return _session_user_status(user, claims)


async def amanager_session_status(value, now=None):
    claims, error = _manager_session_claims(value, now)
    if error:
        return None, None, error
    from models.manager.users import ManagerUserService

    user = await ManagerUserService().aget_user(claims[0])
    return _session_user_status(user, claims)


def _session_user_status(user, claims):
    if not user or user.get("status") != "approved":
        return None, claims, "MANAGER_ACCOUNT_UNAVAILABLE"
    if user.get("active_session_id") != claims[1]:
        return None, claims, "MANAGER_SESSION_REPLACED"
    return user, claims, None


def manager_session_error(error):
    from fastapi.responses import JSONResponse

    messages = {
        "MANAGER_SESSION_REQUIRED": "登录已过期或登录凭据缺失，请重新登录。",
        "MANAGER_SESSION_EXPIRED": "登录已过期，请重新登录。",
        "MANAGER_SESSION_INVALID": "登录状态无效，请重新登录。",
        "MANAGER_SESSION_REPLACED": "账号已在其他地方登录，请重新登录。",
        "MANAGER_ACCOUNT_UNAVAILABLE": "账号已停用或当前状态不允许登录。",
    }
    return JSONResponse({"success": False, "error": messages[error], "error_code": error}, status_code=401,
                        headers={"Cache-Control": "no-store"})


def renew_manager_session(response, username, session_id, now=None):
    response.set_cookie(config.MANAGER_COOKIE_NAME,
                        create_manager_session(username, now=now, session_id=session_id),
                        httponly=True, samesite="lax", path="/")
    response.headers["Cache-Control"] = "no-store"


def parse_manager_session(value, now=None):
    claims = parse_manager_session_claims(value, now)
    return claims[0] if claims else None


def approved_manager_user_from_token(value):
    claims = parse_manager_session_claims(value)
    if not claims:
        return None
    username, session_id = claims
    from models.manager.users import ManagerUserService

    user = ManagerUserService().get_user(username)
    if not user or user.get("status") != "approved" or user.get("active_session_id") != session_id:
        return None
    return user


async def aapproved_manager_user_from_token(value):
    user, _, error = await amanager_session_status(value)
    return None if error else user


async def aapproved_manager_user(request):
    internal_user = workflow_internal_user(request)
    if internal_user:
        return internal_user
    if hasattr(request, 'state') and hasattr(request.state, 'manager_user'):
        return request.state.manager_user
    return await aapproved_manager_user_from_token(request.cookies.get(config.MANAGER_COOKIE_NAME))


def approved_manager_user(request):
    internal_user = workflow_internal_user(request)
    if internal_user:
        return internal_user
    if hasattr(request, "state") and hasattr(request.state, "manager_user"):
        return request.state.manager_user
    return approved_manager_user_from_token(
        request.cookies.get(config.MANAGER_COOKIE_NAME)
    )


def manager_user_has_permission(user, permission):
    if not user or user.get('status') != 'approved':
        return False
    if user.get('is_admin'):
        return True
    from models.manager.permissions import normalize_permissions

    allowed = set(normalize_permissions(user.get('allowed_menus') or []))
    if permission in allowed:
        return True
    legacy_aliases = {
        'users': {'system:user-list'},
        'common-tools': {'common-tools:database', 'data:query', 'common-tools:aes', 'common-tools:json', 'common-tools:compare', 'common-tools:python'},
        'tools': {'tools:docs', 'tools:custom', 'tools:call'},
        'app-config': {'system:app-config', 'system:runtime-logs'},
        'runtime-logs': {'system:runtime-logs'},
    }
    return any(permission in legacy_aliases.get(value, set()) for value in allowed)
