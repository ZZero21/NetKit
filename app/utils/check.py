from flask import abort


def field(data, name, size=80, default=None):
    value = data.get(name, default)
    if not isinstance(value, str):
        abort(400, name + " 需要填字符串")
    value = value.strip()
    if not value and default is None:
        abort(400, name + " 不能为空")
    if len(value) > size:
        abort(400, name + " 太长了")
    return value


def choice(value, options):
    if value not in options:
        abort(400, "可选值：" + "、".join(options))
    return value


def check_password(pwd):
    if not isinstance(pwd, str) or not 8 <= len(pwd) <= 128:
        raise ValueError("密码长度要在 8 到 128 位之间")
    if not any(c.isupper() for c in pwd) or not any(c.islower() for c in pwd):
        raise ValueError("密码需要同时包含大写和小写字母")
    if not any(c.isdigit() for c in pwd) or not any(not c.isalnum() and not c.isspace() for c in pwd):
        raise ValueError("密码还需要数字和特殊符号")
