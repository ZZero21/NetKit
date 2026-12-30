import pymysql
from cryptography.fernet import Fernet, InvalidToken
from flask import Flask, abort, g, render_template, request, session
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

import config
from app.models.db import connect, execute, one
from app.utils.check import check_password, field


def create_app():
    from app.routes.api import api

    app = Flask(__name__)
    app.register_blueprint(api, url_prefix="/api")
    app.json.ensure_ascii = False
    app.config.update(MAX_CONTENT_LENGTH=2 * 1024 * 1024, SESSION_COOKIE_SAMESITE="Strict",
                      SESSION_COOKIE_HTTPONLY=True)
    with open(config.KEY_FILE, "rb") as f:
        secret, key = f.read().splitlines()
    app.secret_key = secret
    app.config["CIPHER"] = Fernet(key)

    @app.get("/")
    def index():
        return render_template("index.html")

    # 原来的接口清单移到这里，保留调试入口。
    @app.get("/api/routes")
    def routes_list():
        routes = []
        for rule in app.url_map.iter_rules():
            methods = sorted(rule.methods - {"HEAD", "OPTIONS"})
            routes.append(" ".join(methods) + " " + rule.rule)
        return {"name": "NetKit", "version": "0.1.0", "routes": sorted(routes)}

    @app.before_request
    def check_login():
        if request.endpoint in (None, "index", "static", "routes_list") or request.method == "OPTIONS":
            return
        g.data = {}
        if request.method not in ("GET", "HEAD"):
            if request.endpoint == "api.import_assets":
                if request.mimetype != "text/csv":
                    abort(415, "请用 text/csv 发送 CSV 文件")
            else:
                g.data = request.get_json()
                if not isinstance(g.data, dict):
                    abort(400, "请提交 JSON 对象")

        g.db = connect()
        if request.endpoint == "login":
            return
        g.user = one("""SELECT id,username,role FROM users
                        WHERE id=%s AND login_version=%s""",
                     (session.get("uid"), session.get("version")))
        if not g.user:
            abort(401, "请先登录")
        if g.user["role"] == "admin":
            return
        # 普通用户只能查看台账和统计、修改自己的密码、退出登录。
        if request.endpoint in ("logout", "password", "me"):
            return
        if request.method not in ("GET", "HEAD") or request.endpoint not in (
            "api.assets", "api.details", "api.graph", "api.rooms",
            "api.stats", "api.report", "api.report_markdown", "api.monitor_get"
        ):
            abort(403, "需要管理员权限")

    @app.post("/api/login")
    def login():
        username = field(g.data, "username", 40)
        pwd = g.data.get("password")
        user = one("SELECT * FROM users WHERE username=%s", (username,))
        if (not user or not isinstance(pwd, str) or len(pwd) > 128
                or not check_password_hash(user["password_hash"], pwd)):
            abort(401, "用户名或密码错误")
        session.clear()
        session["uid"] = user["id"]
        session["version"] = user["login_version"]
        g.user = user
        return {"username": user["username"], "role": user["role"]}

    @app.get("/api/me")
    def me():
        return g.user

    @app.post("/api/logout")
    def logout():
        execute("UPDATE users SET login_version=login_version+1 WHERE id=%s", (g.user["id"],))
        session.clear()
        return {"message": "已退出"}

    @app.post("/api/password")
    def password():
        row = one("SELECT password_hash FROM users WHERE id=%s FOR UPDATE", (g.user["id"],))
        old = g.data.get("old_password")
        if not isinstance(old, str) or not check_password_hash(row["password_hash"], old):
            abort(400, "原密码错误")
        new = g.data.get("password")
        check_password(new)
        if new == old or new != g.data.get("confirm"):
            abort(400, "新密码必须不同于原密码，并且两次输入要一致")
        execute("UPDATE users SET password_hash=%s,login_version=login_version+1 WHERE id=%s",
                (generate_password_hash(new), g.user["id"]))
        session.clear()
        return {"message": "密码已修改，请重新登录"}

    @app.post("/api/users")
    def create_user():
        username = field(g.data, "username", 40)
        pwd = g.data.get("password")
        check_password(pwd)
        if pwd != g.data.get("confirm"):
            abort(400, "两次密码不一致")
        execute("INSERT INTO users(username,password_hash,role) VALUES(%s,%s,'user')",
                (username, generate_password_hash(pwd)))
        return {"username": username, "role": "user"}, 201

    @app.after_request
    def finish(response):
        response.headers["Cache-Control"] = "no-store"
        if "db" not in g:
            return response
        if response.status_code >= 400:
            g.db.rollback()
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            # 只记是谁做了什么，不把请求里的密码、联系方式写进日志。
            name = (g.get("user") or {}).get("username", "未登录")
            execute("INSERT INTO operation_logs(username,action,result) VALUES(%s,%s,%s)",
                    (name, request.method + " " + request.path[:110], response.status_code))
        g.db.commit()
        return response

    @app.teardown_request
    def close_db(error):
        if "db" in g:
            g.db.close()

    @app.errorhandler(HTTPException)
    def http_error(error):
        return {"error": error.description}, error.code

    @app.errorhandler(ValueError)
    def bad_value(error):
        return {"error": str(error)}, 400

    @app.errorhandler(InvalidToken)
    def key_error(error):
        return {"error": "联系方式解密失败，请核对项目密钥"}, 500

    @app.errorhandler(pymysql.IntegrityError)
    def duplicate(error):
        return {"error": "编号或用户名重复，请同时检查回收站"}, 409

    @app.errorhandler(pymysql.Error)
    def db_error(error):
        app.logger.error("数据库错误，编号 %s", error.args[0])
        return {"error": "数据库操作失败，请检查连接配置和初始化状态"}, 500

    return app
