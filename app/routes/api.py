import json

from flask import Blueprint, abort, g, request

from app.models.db import execute, one, query
from app.services import ai_service, asset_service as asset
from app.services import crypto_service, domain_service, fingerprint_service, host_service
from app.services import network_service, port_service, scan_store, statistics_service
from app.services import monitor_service

api = Blueprint("api", __name__)


@api.get("/assets")
def assets():
    return asset.search(request.args)


@api.post("/assets")
def add_asset():
    return {"id": asset.add(g.data)}, 201


@api.get("/assets/<int:asset_id>")
def details(asset_id):
    return asset.details(asset_id)


@api.patch("/assets/<int:asset_id>")
def edit_asset(asset_id):
    asset.edit(asset_id, g.data)
    return asset.find(asset_id)


@api.delete("/assets/<int:asset_id>")
def delete_asset(asset_id):
    asset.remove(asset_id)
    return {"message": "已放进回收站"}


@api.get("/recycle")
def recycle():
    return asset.search(request.args, deleted=True)


@api.delete("/recycle/<int:asset_id>")
def purge_asset(asset_id):
    return asset.purge(asset_id)


@api.delete("/recycle")
def empty_recycle():
    return asset.empty_recycle()


@api.post("/assets/<int:asset_id>/restore")
def restore(asset_id):
    asset.restore(asset_id)
    return {"message": "已恢复"}


@api.post("/assets/import")
def import_assets():
    return asset.import_csv(request.get_data())


@api.get("/rooms")
def rooms():
    rows = query("""SELECT id,asset_no,room,seat,status FROM assets
                    WHERE deleted_at IS NULL AND room<>'' ORDER BY room,seat,id""")
    result = {}
    for row in rows:
        result.setdefault(row["room"], []).append(row)
    return result


@api.post("/assets/<int:asset_id>/status")
def status(asset_id):
    asset.find(asset_id, True)
    return host_service.set_status(asset_id, g.data)


@api.post("/assets/<int:asset_id>/services")
def service(asset_id):
    asset.find(asset_id, True)
    return port_service.save(asset_id, g.data)


@api.post("/assets/<int:asset_id>/web")
def web(asset_id):
    asset.find(asset_id, True)
    return fingerprint_service.save(asset_id, g.data)


@api.post("/assets/<int:asset_id>/dns")
def submit(asset_id):
    asset.find(asset_id, True)
    return domain_service.submit(asset_id, g.data)


@api.get("/changes")
def changes():
    return query("SELECT * FROM dns_changes ORDER BY id DESC")


@api.post("/changes/<int:change_id>/review")
def review(change_id):
    return domain_service.review(change_id, g.data)


@api.get("/graph")
def graph():
    return domain_service.graph()


@api.get("/alerts")
def alerts():
    return query("""SELECT e.*,a.asset_no FROM alerts e JOIN assets a ON e.asset_id=a.id
                    WHERE a.deleted_at IS NULL ORDER BY e.closed_at IS NULL DESC,e.id DESC""")


@api.post("/alerts/<int:alert_id>/close")
def close_alert(alert_id):
    host_service.close_alert(alert_id)
    return {"message": "处理完成"}


@api.post("/convert")
def convert():
    return {"result": crypto_service.convert(g.data)}


@api.post("/diagnostics")
def check_network():
    return network_service.check()


@api.get("/diagnostics")
def history():
    rows = query("SELECT * FROM diagnostics ORDER BY id DESC LIMIT 20")
    for row in rows:
        row["report"] = json.loads(row["report"])
    return rows


@api.get("/stats")
def stats():
    return statistics_service.summary(request.args.get("days", "7"))


@api.get("/stats/export")
def report():
    return statistics_service.export_csv(request.args.get("days", "7"))


@api.get("/logs")
def logs():
    return query("SELECT * FROM operation_logs ORDER BY id DESC LIMIT 200")


# 普通用户没有这两个接口的访问权限。
@api.get("/users")
def user_list():
    return query("SELECT id,username,role FROM users ORDER BY id")


@api.post("/users/<int:user_id>/signout")
def signout(user_id):
    row = one("SELECT role FROM users WHERE id=%s FOR UPDATE", (user_id,))
    if not row or row["role"] != "user":
        abort(400, "只能操作普通账号")
    execute("UPDATE users SET login_version=login_version+1 WHERE id=%s", (user_id,))
    return {"message": "该账号下次请求时需要重新登录"}


# ===== 扫描历史与信息收集 =====
@api.get("/scans")
def scan_list():
    return scan_store.list_tasks(
        task_type=request.args.get("type") or None,
        limit=request.args.get("limit", 20),
    )


@api.get("/scans/<int:task_id>")
def scan_detail(task_id):
    return scan_store.get_task(task_id)


@api.post("/nettools/run")
def nettools_run():
    return network_service.run_tool(g.data)


@api.post("/scan/hosts")
def scan_hosts():
    return host_service.scan_hosts(g.data)


@api.post("/scan/hosts/ledger")
def scan_hosts_ledger():
    return host_service.probe_ledger_assets(g.data)


@api.post("/assets/<int:asset_id>/probe")
def probe_asset(asset_id):
    return host_service.probe_single_asset(asset_id, g.data)


@api.get("/monitor/config")
def monitor_get():
    return monitor_service.get_config()


@api.post("/monitor/config")
def monitor_save():
    return monitor_service.save_config(g.data)


@api.post("/scan/ports")
def scan_ports():
    return port_service.scan_ports(g.data)


@api.post("/assets/<int:asset_id>/services/sync")
def sync_services(asset_id):
    asset.find(asset_id, True)
    return port_service.sync_to_asset(asset_id, g.data.get("open_ports", []))


@api.post("/scan/subdomains")
def scan_subdomains():
    return domain_service.discover(g.data)


@api.post("/scan/web")
def scan_web():
    return fingerprint_service.probe(g.data)


@api.get("/stats/report")
def report_markdown():
    return statistics_service.export_markdown(request.args.get("days", "30"))


# ===== AI 大模型（OpenAI 兼容接口） =====
@api.get("/ai/config")
def ai_get_config():
    return ai_service.get_config(include_secret=False)


@api.post("/ai/config")
def ai_save_config():
    return ai_service.save_config(g.data)


@api.post("/ai/models")
def ai_list_models():
    return ai_service.list_models(override=g.data if g.data else None)


@api.post("/ai/test")
def ai_test():
    return ai_service.test_connection(override=g.data if g.data else None)


@api.post("/ai/discover")
def ai_discover():
    return ai_service.assist_discovery(g.data)


@api.post("/ai/fingerprint")
def ai_fingerprint():
    return ai_service.analyze_fingerprint(g.data.get("telemetry", g.data))


@api.post("/ai/ledger")
def ai_ledger():
    return ai_service.assist_ledger(g.data)


@api.post("/ai/reports")
def ai_create_report():
    return ai_service.generate_report(g.data), 201


@api.get("/ai/reports")
def ai_list_reports():
    return ai_service.list_reports()


@api.get("/ai/reports/<int:report_id>")
def ai_get_report(report_id):
    return ai_service.get_report(report_id)


@api.delete("/ai/reports/<int:report_id>")
def ai_delete_report(report_id):
    return ai_service.delete_report(report_id)
