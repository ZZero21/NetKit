# 在项目根目录运行 python -m tests.check_api，会单独创建和清理一个空测试库。
import os
import tempfile

import pymysql
from cryptography.fernet import Fernet
from werkzeug.security import generate_password_hash

import config
from app import create_app
from app.models.db import connect, init_tables


def check(client, pwd):
    assert client.get("/api/assets").status_code == 401
    login = {"username": "admin", "password": pwd}
    assert client.post("/api/login", json=login).status_code == 200
    assert client.get("/api/stats").json["total"] == 0
    item = {"asset_no": "PC-08", "name": "实验机", "kind": "终端",
            "ip": "192.0.2.8", "room": "博北408", "seat": "08", "contact": "12345678901"}
    asset_id = client.post("/api/assets", json=item).json["id"]
    path = "/api/assets/" + str(asset_id)
    assert client.post("/api/assets", json=item).status_code == 409
    assert client.get(path).json["contact"] == item["contact"]
    with connect() as db:
        with db.cursor() as cur:
            cur.execute("SELECT contact FROM assets WHERE id=%s", (asset_id,))
            assert cur.fetchone()["contact"] != item["contact"]

    # 第二行没问题，第三行重复。失败时第二行也不能留在库里。
    csv = "asset_no,name,kind\nPC-09,实验机,终端\nPC-08,重复,终端"
    res = client.post("/api/assets/import", data=csv.encode(), content_type="text/csv")
    assert res.status_code == 400 and res.json["errors"][0]["line"] == 3
    assert len(client.get("/api/assets").json) == 1
    csv = csv.split("PC-08")[0]
    res = client.post("/api/assets/import", data=csv.encode(), content_type="text/csv")
    assert res.json["imported"] == 1
    other = "/api/assets/" + str(res.json["ids"][0])
    assert client.patch(other, json={"contact": "1234567"}).status_code == 200


    record = {"domain": "lab.test", "type": "A", "source": "本地样例",
              "values": ["192.0.2.8", "192.0.2.9"]}
    change = client.post(path + "/dns", json=record).json["id"]
    assert not any(e["type"] == "A" for e in client.get("/api/graph").json["edges"])
    url = "/api/changes/" + str(change) + "/review"
    assert client.post(url, json={"state": "已通过"}).status_code == 200
    assert client.post(url, json={"state": "已通过"}).status_code == 409
    assert len([e for e in client.get("/api/graph").json["edges"] if e["type"] == "A"]) == 2
    record["values"].reverse()
    assert client.post(path + "/dns", json=record).json["state"] == "无变化"

    status = {"status": "在线", "reason": "机房核实"}
    client.post(path + "/status", json=status)
    assert client.get("/api/rooms").json["博北408"][0]["status"] == "在线"
    stats = client.get("/api/stats").json
    assert stats["online_rate"] == 50 and stats["trend"][-1]["online"] == 1
    assert "在线率" in client.get("/api/stats/export").get_data(as_text=True)
    assert client.post(path + "/services", json={"port": 65536}).status_code == 400
    baseline = {"port": 443, "service": "HTTPS", "expected": "HTTPS"}
    assert client.post(path + "/services", json=baseline).json["result"] == "正常"
    for i in range(2):
        res = client.post(path + "/services", json={"port": 443, "service": "HTTP"})
        assert res.json["result"] == "异常"
    alerts = client.get("/api/alerts").json
    assert len(alerts) == 1
    client.post("/api/alerts/" + str(alerts[0]["id"]) + "/close", json={})
    assert client.get("/api/stats").json["open_alerts"] == 0
    web = {"site": "lab.test", "html": '<meta name="generator" content="示例平台">'}
    assert client.post(path + "/web", json=web).json["detected"] == "示例平台"

    for method in ["base64", "hex", "url", "fernet"]:
        plain = "  网络测试+中文\n"
        data = {"action": "encode", "method": method, "text": plain}
        data["text"] = client.post("/api/convert", json=data).json["result"]
        data["action"] = "decode"
        assert client.post("/api/convert", json=data).json["result"] == plain
    assert "raw" in client.post("/api/diagnostics", json={}).json
    assert len(client.get("/api/diagnostics").json) == 1

    assert client.delete(path, json={}).status_code == 200
    assert client.get(path).status_code == 404
    assert client.get("/api/stats").json["total"] == 1
    assert client.post(path + "/restore", json={}).status_code == 200
    assert client.get(path).json["status"] == "未知"

    user = {"username": "student", "password": pwd, "confirm": pwd}
    assert client.post("/api/users", json=user).status_code == 201
    assert client.post("/api/logout", json={}).status_code == 200
    assert client.post("/api/login", json=user).json["role"] == "user"
    assert client.get(path).json["contact"] == "123****8901"
    assert client.get(other).json["contact"] == "***"
    assert client.delete(path, json={}).status_code == 403
    assert client.get("/api/logs").status_code == 403
    new = {"old_password": pwd, "password": pwd + "2", "confirm": pwd + "2"}
    assert client.post("/api/password", json=new).status_code == 200
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/login", json=user).status_code == 401
    user["password"] = new["password"]
    assert client.post("/api/login", json=user).status_code == 200


def main():
    # 只在建库成功后才做清理，绝不复用 .env 里指定的库名。
    name = "netkit_test_" + os.urandom(8).hex()
    config.DB_NAME = name
    pwd = "Test!" + os.urandom(12).hex() + "8"
    with pymysql.connect(**config.DB) as db, db.cursor() as cur:
        cur.execute("CREATE DATABASE " + name + " CHARACTER SET utf8mb4")
        try:
            init_tables()
            with tempfile.TemporaryDirectory() as folder:
                config.KEY_FILE = os.path.join(folder, "test.key")
                with open(config.KEY_FILE, "wb") as f:
                    f.write(Fernet.generate_key() + b"\n" + Fernet.generate_key())
                with connect() as conn:
                    with conn.cursor() as c:
                        c.execute("INSERT INTO users(username,password_hash,role) VALUES('admin',%s,'admin')",
                                  (generate_password_hash(pwd),))
                    conn.commit()
                app = create_app()
                app.testing = True
                check(app.test_client(), pwd)
        finally:
            cur.execute("DROP DATABASE " + name)
    print("NetKit 接口测试通过")


if __name__ == "__main__":
    main()
