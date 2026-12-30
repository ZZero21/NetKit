import base64
import codecs
import hashlib
import hmac
import html
import json
import os
import re
from urllib.parse import quote, unquote

from cryptography.exceptions import InvalidTag
from cryptography.fernet import InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import abort, current_app

from app.utils.check import choice

METHODS = [
    "base64",
    "base32",
    "hex",
    "url",
    "html",
    "unicode",
    "rot13",
    "fernet",
    "aes_gcm",
    "md5",
    "sha1",
    "sha256",
    "sha512",
    "hmac_sha256",
    "jwt_decode",
]

HASH_METHODS = ("md5", "sha1", "sha256", "sha512")


def encrypt(text):
    return current_app.config["CIPHER"].encrypt(text.encode()).decode()


def decrypt(token):
    return current_app.config["CIPHER"].decrypt(token.encode()).decode()


def mask(contact):
    if len(contact) <= 7:
        return "***" if contact else ""
    return contact[:3] + "****" + contact[-4:]


def _derive_aes_key(raw_key):
    if not isinstance(raw_key, str) or not raw_key:
        abort(400, "AES-GCM 需要填写密钥")
    return hashlib.sha256(raw_key.encode("utf-8")).digest()


def _b64url_decode(segment):
    padded = segment + "=" * ((4 - len(segment) % 4) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def convert(data):
    method = choice(data.get("method"), METHODS)
    raw_action = data.get("action", "encode")
    if method in HASH_METHODS or method == "hmac_sha256":
        if raw_action not in ("encode", "hash"):
            abort(400, "摘要/HMAC 为单向计算，请选择编码/计算方向")
        action = "encode"
    elif method == "jwt_decode":
        if raw_action not in ("decode", "encode"):
            abort(400, "不支持的方向")
        action = "decode"
    else:
        action = choice(raw_action, ["encode", "decode"])

    text = data.get("text")
    # 空格和换行也属于原文，不能在这里 strip。
    if not isinstance(text, str):
        abort(400, "text 必须是字符串")
    try:
        if method in HASH_METHODS:
            return getattr(hashlib, method)(text.encode("utf-8")).hexdigest()

        if method == "hmac_sha256":
            key = data.get("key")
            if not isinstance(key, str) or not key:
                abort(400, "HMAC-SHA256 需要填写密钥")
            return hmac.new(key.encode("utf-8"), text.encode("utf-8"), hashlib.sha256).hexdigest()

        if method == "jwt_decode":
            parts = text.strip().split(".")
            if len(parts) not in (2, 3) or not all(parts[:2]):
                abort(400, "JWT 格式应为 header.payload.signature")
            header = json.loads(_b64url_decode(parts[0]).decode("utf-8"))
            payload = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
            sig_info = "已提供签名段（本工具仅解码，不校验签名）" if len(parts) == 3 and parts[2] else "无签名段"
            return json.dumps(
                {"header": header, "payload": payload, "signature_note": sig_info},
                ensure_ascii=False,
                indent=2,
            )

        if method == "rot13":
            return codecs.encode(text, "rot_13")

        if action == "encode":
            if method == "base64":
                return base64.b64encode(text.encode()).decode()
            if method == "base32":
                return base64.b32encode(text.encode()).decode()
            if method == "hex":
                return text.encode().hex()
            if method == "url":
                return quote(text, safe="")
            if method == "html":
                return html.escape(text, quote=True)
            if method == "unicode":
                return text.encode("unicode_escape").decode("ascii")
            if method == "aes_gcm":
                key = _derive_aes_key(data.get("key"))
                nonce = os.urandom(12)
                ct = AESGCM(key).encrypt(nonce, text.encode("utf-8"), None)
                return base64.b64encode(nonce + ct).decode("ascii")
            return encrypt(text)

        if method == "base64":
            return base64.b64decode(text, validate=True).decode()
        if method == "base32":
            cleaned = re.sub(r"\s+", "", text)
            return base64.b32decode(cleaned, casefold=False).decode()
        if method == "hex":
            return bytes.fromhex(text).decode()
        if method == "url":
            if re.search(r"%(?![a-fA-F0-9]{2})", text):
                abort(400, "百分号后需要两位十六进制数")
            return unquote(text, errors="strict")
        if method == "html":
            return html.unescape(text)
        if method == "unicode":
            return text.encode("ascii").decode("unicode_escape")
        if method == "aes_gcm":
            key = _derive_aes_key(data.get("key"))
            raw = base64.b64decode(text.strip(), validate=True)
            if len(raw) < 28:
                abort(400, "AES-GCM 密文长度无效")
            nonce, ct = raw[:12], raw[12:]
            return AESGCM(key).decrypt(nonce, ct, None).decode("utf-8")
        return decrypt(text)
    except (InvalidTag, InvalidToken, ValueError, UnicodeDecodeError, UnicodeEncodeError, json.JSONDecodeError):
        abort(400, "输入内容或密钥与所选方式不匹配")
