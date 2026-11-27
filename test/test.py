import base64
import json
import mimetypes
import os
from pathlib import Path

import requests
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

BASE_URL = os.getenv("JXAI_BASE_URL", "http://127.0.0.1:28081")
IMAGE_PATH = Path(os.getenv("JXAI_IMAGE_PATH", "/Users/chenduanyun/Desktop/1.png"))


def main():
    key = os.getenv("COOKIE_AES_KEY", "").encode("utf-8")
    if len(key) not in (16, 24, 32):
        raise RuntimeError("请通过 COOKIE_AES_KEY 配置服务端使用的 AES 密钥")
    mime_type = mimetypes.guess_type(IMAGE_PATH.name)[0] or "image/png"
    image_base64 = base64.b64encode(IMAGE_PATH.read_bytes()).decode("ascii")

    payload = {
        "messages": [
            {
                "role": "system",
                "content": "请仔细识别图片内容。回答只依据图片中可见的信息。",
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": "请识别图片里的文字并整理成简洁的要点。",
                    },
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{mime_type};base64,{image_base64}"
                        },
                    },
                ],
            },
        ],
        "stream": False,
        "use_cache": False,
    }

    headers = {"Content-Type": "application/json", "X-Request-Encrypted": "AES"}
    cookie = os.getenv("JXAI_COOKIE", "")
    # 如果本地服务要求登录态，可设置 JXAI_COOKIE 环境变量。
    headers["Cookie"] = cookie

    padder = padding.PKCS7(128).padder()
    plain = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    padded = padder.update(plain) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    encrypted = base64.b64encode(encryptor.update(padded) + encryptor.finalize())
    response = requests.post(
        f"{BASE_URL}/jxai/apijson/llm/chat",
        data=encrypted,
        headers=headers,
        timeout=120,
    )
    response.raise_for_status()

    result = response.json()
    if response.headers.get("X-Data-Encrypted") == "AES":
        decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        padded = decryptor.update(base64.b64decode(result["data"], validate=True)) + decryptor.finalize()
        unpadder = padding.PKCS7(128).unpadder()
        result["data"] = json.loads((unpadder.update(padded) + unpadder.finalize()).decode("utf-8"))
    if not result.get("success"):
        raise RuntimeError(result.get("message") or result.get("error") or result)

    choices = (result.get("data") or {}).get("choices") or []
    answer = (choices[0].get("message") or {}).get("content", "") if choices else ""
    print(answer or result)


if __name__ == "__main__":
    main()
