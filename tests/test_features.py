# 综合功能验证脚本（使用本地 mock Web 目标与 mock OpenAI 兼容服务，结束后自动清理测试数据）
# 运行方式：.venv/bin/python -m tests.test_features
import base64
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from werkzeug.security import generate_password_hash

from app import create_app
from app.models.db import connect, init_tables


class MockWebHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path == "/favicon.ico":
            self.send_response(200)
            self.send_header("Content-Type", "image/x-icon")
            self.end_headers()
            self.wfile.write(b"\x00\x00\x01\x00mockicon")
            return
        body = (
            '<!doctype html><html><head><title>NetKit Test Portal</title>'
            '<meta name="generator" content="WordPress 6.5"></head>'
            '<body><div id="app" data-v-123456>wp-content</div></body></html>'
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Server", "nginx/1.24.0")
        self.send_header("X-Powered-By", "PHP/8.2")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Set-Cookie", "PHPSESSID=supersecretvalue123; Path=/; HttpOnly")
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Server", "nginx/1.24.0")
        self.end_headers()


class MockOpenAIHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, code, data):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.endswith("/models"):
            self._send_json(200, {"data": [{"id": "mock-gpt-4o"}, {"id": "mock-deepseek"}]})
            return
        self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        if not self.path.endswith("/chat/completions"):
            self._send_json(404, {"error": {"message": "not found"}})
            return
        length = int(self.headers.get("Content-Length", "0"))
        req = json.loads(self.rfile.read(length).decode("utf-8"))
        user_msg = req["messages"][-1]["content"]
        model = req.get("model", "mock-model")

        if "子域名前缀" in user_msg:
            reply = '["portal","oa","jwgl","vpn-gw","bad prefix!"]'
        elif "资产台账数据抽取" in req["messages"][0]["content"]:
            reply = json.dumps([
                {
                    "asset_no": "AI-TEST-01",
                    "name": "教学服务器",
                    "kind": "服务器",
                    "ip": "192.0.2.55",
                    "room": "博北408",
                    "seat": "A01",
                    "importance": "核心",
                    "contact": "13800138000",
                }
            ], ensure_ascii=False)
        elif "连通性测试" in req["messages"][0]["content"]:
            reply = "连接成功"
        else:
            reply = "# 测试评估报告\n\n- 当前系统运行正常\n- 建议定期核查暴露端口"

        self._send_json(200, {
            "id": "chatcmpl-mock",
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": reply}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30},
        })


def start_server(handler):
    srv = HTTPServer(("127.0.0.1", 0), handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, srv.server_address[1]


def main():
    init_tables()
    web_srv, web_port = start_server(MockWebHandler)
    ai_srv, ai_port = start_server(MockOpenAIHandler)

    app = create_app()
    app.testing = True
    client = app.test_client()

    temp_admin = "_nk_test_admin_" + os.urandom(4).hex()
    temp_user = "_nk_test_user_" + os.urandom(4).hex()
    temp_pwd = "Test!" + os.urandom(8).hex() + "9"
    temp_asset_no = "NKTEST-" + os.urandom(4).hex()

    # 记录测试前的最大 ID 与原 ai_config，确保测试结束完全还原
    with connect() as db, db.cursor() as cur:
        cur.execute("SELECT * FROM ai_config WHERE id=1")
        prev_ai_cfg = cur.fetchone()
        cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM scan_tasks")
        prev_scan_id = cur.fetchone()["m"]
        cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM ai_reports")
        prev_report_id = cur.fetchone()["m"]
        cur.execute("SELECT COALESCE(MAX(id), 0) AS m FROM operation_logs")
        prev_log_id = cur.fetchone()["m"]
        cur.execute("SELECT * FROM system_settings")
        prev_settings = list(cur.fetchall())
        cur.execute("SELECT COUNT(*) AS n FROM assets WHERE deleted_at IS NOT NULL")
        had_recycle_rows = cur.fetchone()["n"] > 0
        cur.execute("INSERT INTO users(username,password_hash,role) VALUES(%s,%s,'admin')",
                    (temp_admin, generate_password_hash(temp_pwd)))
        cur.execute("INSERT INTO users(username,password_hash,role) VALUES(%s,%s,'user')",
                    (temp_user, generate_password_hash(temp_pwd)))
        db.commit()

    created_asset_id = None
    try:
        # 1. 登录临时管理员
        assert client.post("/api/login", json={"username": temp_admin, "password": temp_pwd}).status_code == 200

        # 2. 编码、哈希、AES-GCM、HMAC、JWT 测试
        plain = "  NetKit 测试+123\n"
        for method in ("base64", "base32", "hex", "url", "html", "unicode", "rot13", "fernet"):
            enc = client.post("/api/convert", json={"method": method, "action": "encode", "text": plain})
            assert enc.status_code == 200, f"{method} encode failed: {enc.json}"
            dec = client.post("/api/convert", json={"method": method, "action": "decode", "text": enc.json["result"]})
            assert dec.status_code == 200 and dec.json["result"] == plain, f"{method} roundtrip failed"

        enc_aes = client.post("/api/convert", json={"method": "aes_gcm", "action": "encode", "text": plain, "key": "mysecret"})
        assert enc_aes.status_code == 200
        dec_aes = client.post("/api/convert", json={"method": "aes_gcm", "action": "decode", "text": enc_aes.json["result"], "key": "mysecret"})
        assert dec_aes.status_code == 200 and dec_aes.json["result"] == plain
        assert client.post("/api/convert", json={"method": "aes_gcm", "action": "decode", "text": enc_aes.json["result"], "key": "wrong"}).status_code == 400

        for h in ("md5", "sha1", "sha256", "sha512"):
            hr = client.post("/api/convert", json={"method": h, "action": "encode", "text": "hello"})
            assert hr.status_code == 200 and len(hr.json["result"]) in (32, 40, 64, 128)
        hm = client.post("/api/convert", json={"method": "hmac_sha256", "action": "encode", "text": "hello", "key": "k"})
        assert hm.status_code == 200 and len(hm.json["result"]) == 64

        hdr = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').decode().rstrip("=")
        pld = base64.urlsafe_b64encode(b'{"sub":"admin","role":"admin"}').decode().rstrip("=")
        jwt_res = client.post("/api/convert", json={"method": "jwt_decode", "action": "decode", "text": f"{hdr}.{pld}.sig"})
        assert jwt_res.status_code == 200 and "admin" in jwt_res.json["result"]

        # 3. 安全网络工具测试
        assert client.post("/api/nettools/run", json={"tool": "ping", "target": "127.0.0.1; id"}).status_code == 400
        ping_r = client.post("/api/nettools/run", json={"tool": "ping", "target": "127.0.0.1", "count": 1})
        assert ping_r.status_code == 200 and ping_r.json["reachable"] is True
        tcp_r = client.post("/api/nettools/run", json={"tool": "tcp", "target": "127.0.0.1", "port": web_port})
        assert tcp_r.status_code == 200 and tcp_r.json["reachable"] is True
        http_r = client.post("/api/nettools/run", json={"tool": "http", "url": f"http://127.0.0.1:{web_port}/"})
        assert http_r.status_code == 200 and http_r.json["status_code"] == 200
        assert "supersecretvalue123" not in json.dumps(http_r.json["headers"])
        lp_r = client.post("/api/nettools/run", json={"tool": "local_ports"})
        assert lp_r.status_code == 200 and isinstance(lp_r.json["listeners"], list)

        # 4. 主机存活探测与范围限制
        assert client.post("/api/scan/hosts", json={"targets": "10.0.0.0/16"}).status_code == 400
        hs_r = client.post("/api/scan/hosts", json={"targets": "127.0.0.1", "method": "auto"})
        assert hs_r.status_code == 200 and hs_r.json["alive_count"] == 1

        # 5. 创建临时资产 + 单机自动测活 + 端口扫描与服务基线同步
        ar = client.post("/api/assets", json={"asset_no": temp_asset_no, "name": "测试机", "kind": "服务器", "ip": "127.0.0.1", "room": "博北408"})
        assert ar.status_code == 201
        created_asset_id = ar.json["id"]

        pr_r = client.post(f"/api/assets/{created_asset_id}/probe", json={"method": "auto"})
        assert pr_r.status_code == 200 and pr_r.json["alive"] is True and pr_r.json["status"] == "在线"

        mc_r = client.post("/api/monitor/config", json={"interval_min": 15, "method": "auto"})
        assert mc_r.status_code == 200 and mc_r.json["enabled"] is True and mc_r.json["interval_min"] == 15
        assert client.get("/api/monitor/config").json["interval_min"] == 15

        ps_r = client.post("/api/scan/ports", json={"asset_id": created_asset_id, "ports": f"{web_port},65432", "sync_to_asset": True})
        assert ps_r.status_code == 200 and ps_r.json["open_count"] >= 1
        assert any(p["port"] == web_port for p in ps_r.json["open_ports"])

        # 6. 子域名发现（本地无公网 DNS 时仅测试参数校验与接口结构）
        sub_r = client.post("/api/scan/subdomains", json={"domain": "invalid.test", "use_builtin": False, "custom_words": "www,api", "timeout": 0.8})
        assert sub_r.status_code == 200 and sub_r.json["tested_count"] == 2

        # 7. Web 指纹主动识别（验证规则命中、Favicon 哈希与 Cookie 脱敏）
        wf_r = client.post("/api/scan/web", json={
            "url": f"http://127.0.0.1:{web_port}/",
            "asset_id": created_asset_id,
            "save_to_asset": True,
        })
        assert wf_r.status_code == 200
        names = {f["name"] for f in wf_r.json["fingerprints"]}
        assert "Nginx" in names and "PHP" in names and "WordPress" in names, f"Unexpected fingerprints: {names}"
        assert "supersecretvalue123" not in json.dumps(wf_r.json)
        assert "PHPSESSID" in wf_r.json["cookie_names"]
        assert wf_r.json["favicon"] and "mmh3" in wf_r.json["favicon"]

        # 8. OpenAI 兼容大模型全链路测试（使用 mock server）
        base_url = f"http://127.0.0.1:{ai_port}/v1/chat/completions"  # 测试自动规范化
        cfg_r = client.post("/api/ai/config", json={
            "base_url": base_url,
            "api_key": "sk-test-1234567890abcdef",
            "model": "mock-gpt-4o",
            "temperature": 0.2,
            "timeout_sec": 30,
        })
        assert cfg_r.status_code == 200
        assert cfg_r.json["base_url"] == f"http://127.0.0.1:{ai_port}/v1"
        assert cfg_r.json["has_api_key"] is True
        assert "1234567890abcdef" not in cfg_r.json["api_key_masked"]

        models_r = client.post("/api/ai/models", json={})
        assert models_r.status_code == 200 and "mock-gpt-4o" in models_r.json["models"]

        test_r = client.post("/api/ai/test", json={})
        assert test_r.status_code == 200 and test_r.json["ok"] is True

        disc_r = client.post("/api/ai/discover", json={"mode": "subdomain_wordlist", "domain": "campus.test"})
        assert disc_r.status_code == 200 and "jwgl" in disc_r.json["words"] and "bad prefix!" not in disc_r.json["words"]

        fp_ai_r = client.post("/api/ai/fingerprint", json={"telemetry": wf_r.json})
        assert fp_ai_r.status_code == 200 and fp_ai_r.json["analysis"]

        chat_r = client.post("/api/ai/ledger", json={"mode": "chat", "question": "当前有哪些风险？"})
        assert chat_r.status_code == 200 and chat_r.json["answer"]

        ext_r = client.post("/api/ai/ledger", json={"mode": "extract_assets", "text": "博北408 新增教学服务器"})
        assert ext_r.status_code == 200 and ext_r.json["assets"][0]["asset_no"] == "AI-TEST-01"

        rep_r = client.post("/api/ai/reports", json={"days": "30", "focus": "开放端口"})
        assert rep_r.status_code == 201
        rid = rep_r.json["id"]
        assert any(x["id"] == rid for x in client.get("/api/ai/reports").json)
        assert client.delete(f"/api/ai/reports/{rid}", json={}).status_code == 200

        # 9. 统计增强、图谱增强与 Markdown 导出
        st = client.get("/api/stats?days=30").json
        for k in ("ports", "importance", "web_fingerprints", "alert_stats", "scan_counts", "rooms_summary", "open_services_count"):
            assert k in st, f"Missing stats key: {k}"
        assert any(r["room"] == "博北408" and r["online"] >= 1 for r in st["rooms_summary"])
        gr = client.get("/api/graph").json
        edge_types = {e["type"] for e in gr["edges"]}
        assert "服务" in edge_types and "Web" in edge_types, f"Missing graph edge types: {edge_types}"
        md = client.get("/api/stats/report?days=30")
        assert md.status_code == 200 and "NetKit 网络资产统计评估报告" in md.get_data(as_text=True)

        # 10. 扫描历史查询
        assert len(client.get("/api/scans?limit=10").json) >= 4
        assert client.get(f"/api/scans/{ps_r.json['task_id']}").status_code == 200

        # 10.5 回收站彻底删除与编号释放测试
        assert client.delete(f"/api/assets/{created_asset_id}", json={}).status_code == 200
        dup_r = client.post("/api/assets", json={"asset_no": temp_asset_no, "name": "重名测试", "kind": "服务器"})
        assert dup_r.status_code == 409 and "回收站" in dup_r.json["error"]
        purge_r = client.delete(f"/api/recycle/{created_asset_id}", json={})
        assert purge_r.status_code == 200
        created_asset_id = None
        re_r = client.post("/api/assets", json={"asset_no": temp_asset_no, "name": "重建测试", "kind": "服务器"})
        assert re_r.status_code == 201
        created_asset_id = re_r.json["id"]
        assert client.delete(f"/api/assets/{created_asset_id}", json={}).status_code == 200
        if not had_recycle_rows:
            empty_r = client.delete("/api/recycle", json={})
            assert empty_r.status_code == 200 and empty_r.json["purged"] >= 1
            created_asset_id = None
        else:
            assert client.delete(f"/api/recycle/{created_asset_id}", json={}).status_code == 200
            created_asset_id = None

        # 11. 权限隔离测试（普通用户）
        client.post("/api/logout", json={})
        assert client.post("/api/login", json={"username": temp_user, "password": temp_pwd}).status_code == 200
        assert client.get("/api/stats/report?days=7").status_code == 200
        assert client.get("/api/monitor/config").status_code == 200
        assert client.post("/api/monitor/config", json={"interval_min": 5}).status_code == 403
        assert client.delete("/api/recycle", json={}).status_code == 403
        assert client.delete("/api/recycle/999999", json={}).status_code == 403
        assert client.post("/api/assets/999999/probe", json={}).status_code == 403
        for url in ("/api/scans", "/api/ai/config", "/api/ai/reports"):
            assert client.get(url).status_code == 403, f"Expected 403 for {url}"
        for url in ("/api/scan/hosts", "/api/scan/ports", "/api/scan/subdomains", "/api/scan/web", "/api/nettools/run", "/api/ai/test"):
            assert client.post(url, json={}).status_code == 403, f"Expected 403 for {url}"

        print("ALL FEATURE TESTS PASSED")
    finally:
        web_srv.shutdown()
        ai_srv.shutdown()
        with connect() as db, db.cursor() as cur:
            if created_asset_id is not None:
                cur.execute("DELETE FROM services WHERE asset_id=%s", (created_asset_id,))
                cur.execute("DELETE FROM web_history WHERE asset_id=%s", (created_asset_id,))
                cur.execute("DELETE FROM status_history WHERE asset_id=%s", (created_asset_id,))
                cur.execute("DELETE FROM alerts WHERE asset_id=%s", (created_asset_id,))
                cur.execute("DELETE FROM dns_changes WHERE asset_id=%s", (created_asset_id,))
                cur.execute("DELETE FROM assets WHERE id=%s", (created_asset_id,))
            cur.execute("DELETE FROM scan_tasks WHERE id>%s", (prev_scan_id,))
            cur.execute("DELETE FROM ai_reports WHERE id>%s", (prev_report_id,))
            cur.execute("DELETE FROM operation_logs WHERE id>%s", (prev_log_id,))
            cur.execute("DELETE FROM users WHERE username IN (%s,%s)", (temp_admin, temp_user))
            if prev_ai_cfg:
                cur.execute(
                    """REPLACE INTO ai_config(id,base_url,api_key,model,temperature,timeout_sec,updated_by,updated_at)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        prev_ai_cfg["id"],
                        prev_ai_cfg["base_url"],
                        prev_ai_cfg["api_key"],
                        prev_ai_cfg["model"],
                        prev_ai_cfg["temperature"],
                        prev_ai_cfg["timeout_sec"],
                        prev_ai_cfg["updated_by"],
                        prev_ai_cfg["updated_at"],
                    ),
                )
            else:
                cur.execute("DELETE FROM ai_config WHERE id=1")
            cur.execute("DELETE FROM system_settings")
            for s in prev_settings:
                cur.execute(
                    "INSERT INTO system_settings(k,v,updated_by,updated_at) VALUES(%s,%s,%s,%s)",
                    (s["k"], s["v"], s["updated_by"], s["updated_at"]),
                )
            db.commit()


if __name__ == "__main__":
    main()
