import json

from flask import Blueprint, abort, g, request

from app.models.db import execute, one, query
from app.services import asset_service as asset
from app.services import crypto_service, domain_service, fingerprint_service, host_service
from app.services import network_service, port_service, statistics_service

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
