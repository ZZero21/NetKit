import base64
import re
from urllib.parse import quote, unquote

from cryptography.fernet import InvalidToken
from flask import abort, current_app

from app.utils.check import choice


def encrypt(text):
    return current_app.config["CIPHER"].encrypt(text.encode()).decode()


def decrypt(token):
    return current_app.config["CIPHER"].decrypt(token.encode()).decode()


def mask(contact):
    if len(contact) <= 7:
        return "***" if contact else ""
    return contact[:3] + "****" + contact[-4:]


def convert(data):
    method = choice(data.get("method"), ["base64", "hex", "url", "fernet"])
    action = choice(data.get("action"), ["encode", "decode"])
    text = data.get("text")
    # 空格和换行也属于原文，不能在这里 strip。
    if not isinstance(text, str):
        abort(400, "text 必须是字符串")
    try:
        if action == "encode":
            if method == "base64":
                return base64.b64encode(text.encode()).decode()
            if method == "hex":
                return text.encode().hex()
            if method == "url":
                return quote(text, safe="")
            return encrypt(text)

        if method == "base64":
            return base64.b64decode(text, validate=True).decode()
        if method == "hex":
            return bytes.fromhex(text).decode()
        if method == "url":
            if re.search(r"%(?![a-fA-F0-9]{2})", text):
                abort(400, "百分号后需要两位十六进制数")
            return unquote(text, errors="strict")
        return decrypt(text)
    except (InvalidToken, ValueError):
        abort(400, "输入内容和所选的解码方式不匹配")
