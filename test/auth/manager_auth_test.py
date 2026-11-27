import base64
import hashlib
import hmac
import json
import os
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, padding, serialization
from cryptography.hazmat.primitives.asymmetric import padding as asymmetric_padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from utils.manager_auth import decrypt_manager_credentials, get_manager_login_public_key


COOKIE_AES_KEY = "jxai-bda179-blsjgfyxgs-cookie-aes-llm"


def encrypt_credentials(payload, key=COOKIE_AES_KEY):
    iv = os.urandom(16)
    padder = padding.PKCS7(algorithms.AES.block_size).padder()
    padded = padder.update(json.dumps(payload, separators=(",", ":")).encode()) + padder.finalize()
    encryptor = Cipher(
        algorithms.AES(hashlib.sha256(key.encode()).digest()), modes.CBC(iv)
    ).encryptor()
    encrypted = encryptor.update(padded) + encryptor.finalize()
    return {
        "version": 1,
        "iv": base64.b64encode(iv).decode("ascii"),
        "data": base64.b64encode(encrypted).decode("ascii"),
    }


def encrypt_hybrid_credentials(payload, public_key):
    key_material = os.urandom(64)
    iv = os.urandom(16)
    wrapped_key = public_key.encrypt(
        base64.b64encode(key_material),
        asymmetric_padding.OAEP(
            mgf=asymmetric_padding.MGF1(hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )
    padder = padding.PKCS7(algorithms.AES.block_size).padder()
    padded = padder.update(json.dumps(payload, separators=(",", ":")).encode()) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key_material[:32]), modes.CBC(iv)).encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    iv_text = base64.b64encode(iv).decode("ascii")
    data_text = base64.b64encode(ciphertext).decode("ascii")
    mac = hmac.new(
        key_material[32:],
        f"jxai-manager-credentials-v2:{iv_text}:{data_text}".encode("ascii"),
        hashlib.sha256,
    ).digest()
    return {
        "version": 2,
        "key": base64.b64encode(wrapped_key).decode("ascii"),
        "iv": iv_text,
        "data": data_text,
        "mac": base64.b64encode(mac).decode("ascii"),
    }


class ManagerAuthTest(unittest.TestCase):
    @patch("models.manager.config.get_app_config", return_value={"cookie_aes_key": COOKIE_AES_KEY})
    def test_manager_credentials_decrypt_with_cookie_aes_key(self, _get_app_config):
        self.assertEqual(
            decrypt_manager_credentials(
                encrypt_credentials({"username": "testuser", "password": "secret123"})
            ),
            {"username": "testuser", "password": "secret123"},
        )

    @patch("models.manager.config.get_app_config", return_value={"cookie_aes_key": COOKIE_AES_KEY})
    def test_manager_credentials_reject_invalid_ciphertext(self, _get_app_config):
        self.assertIsNone(decrypt_manager_credentials({"version": 1, "iv": "bad", "data": "bad"}))
        self.assertIsNone(
            decrypt_manager_credentials(
                encrypt_credentials({"username": "testuser", "password": "secret123"}, "wrong-key")
            )
        )

    @patch("models.manager.config.get_app_config", return_value={"cookie_aes_key": COOKIE_AES_KEY})
    def test_manager_credentials_preserve_password_confirmation(self, _get_app_config):
        self.assertEqual(
            decrypt_manager_credentials(
                encrypt_credentials({"username": "testuser", "password": "secret123", "password_confirm": "secret123"})
            ),
            {"username": "testuser", "password": "secret123", "password_confirm": "secret123"},
        )

    def test_manager_credentials_decrypt_authenticated_rsa_hybrid_payload(self):
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        with patch("utils.manager_auth._manager_login_private_key", return_value=private_key):
            credentials = encrypt_hybrid_credentials(
                {"username": "testuser", "password": "secret123", "password_confirm": "secret123"},
                serialization.load_pem_public_key(get_manager_login_public_key().encode("ascii")),
            )
            self.assertEqual(
                decrypt_manager_credentials(credentials),
                {"username": "testuser", "password": "secret123", "password_confirm": "secret123"},
            )
            credentials["data"] = base64.b64encode(b"tampered ciphertext").decode("ascii")
            self.assertIsNone(decrypt_manager_credentials(credentials))


if __name__ == "__main__":
    unittest.main()
