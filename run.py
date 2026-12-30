import os
import sys
from getpass import getpass

import pymysql
from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash

import config
from app.models.db import connect, init_tables
from app.utils.check import check_password


def init():
    init_tables()
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE role='admin' LIMIT 1")
            if cur.fetchone():
                if not os.path.exists(config.KEY_FILE):
                    raise ValueError("已有账号但找不到密钥，请恢复原来的 data/netkit.key")
                print("数据表已检查，原来的管理员和密码不变")
                return

            while True:
                pwd = getpass("给 admin 设置密码（至少 8 位，包含大小写、数字和符号）：")
                try:
                    check_password(pwd)
                except ValueError as e:
                    print(e)
                    continue
                if pwd == getpass("再输一次："):
                    break
                print("两次输入不一致，重新设置")

            # 两把钥匙分开用：一把签登录会话，另一把加密联系方式。
            if not os.path.exists(config.KEY_FILE):
                os.makedirs(os.path.dirname(config.KEY_FILE), exist_ok=True)
                with open(config.KEY_FILE, "xb") as f:
                    os.chmod(config.KEY_FILE, 0o600)
                    f.write(Fernet.generate_key() + b"\n" + Fernet.generate_key())
            cur.execute("INSERT INTO users(username,password_hash,role) VALUES('admin',%s,'admin')",
                        (generate_password_hash(pwd),))
        db.commit()
    print("初始化完成，用 python run.py 启动，登录名是 admin")


if __name__ == "__main__":
    if sys.argv[1:] == ["init"]:
        try:
            init()
        except (ValueError, OSError, pymysql.Error) as e:
            sys.exit("初始化失败，请检查 .env 和 MySQL 权限：" + str(e))
    elif len(sys.argv) == 1:
        if not os.path.isfile(config.KEY_FILE):
            sys.exit("第一次使用请先配置 .env，运行 python run.py init")
        from app import create_app
        from app.services import monitor_service
        app = create_app()
        monitor_service.start_background_monitor(app)
        app.run(host="127.0.0.1", port=5000)
    else:
        sys.exit("用法：python run.py init 或 python run.py")
