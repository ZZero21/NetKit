from flask import abort, g

from app.models.db import execute, one
from app.utils.check import choice, field

STATES = ["在线", "离线", "异常", "未知"]


def alert(asset_id, category, severity, message):
    # 反复登记同一个问题，只保留一条待处理告警。
    old = one("""SELECT id FROM alerts
                 WHERE asset_id=%s AND category=%s AND closed_at IS NULL""",
              (asset_id, category))
    if old:
        execute("UPDATE alerts SET message=%s,severity=%s WHERE id=%s",
                (message, severity, old["id"]))
    else:
        execute("INSERT INTO alerts(asset_id,category,severity,message) VALUES(%s,%s,%s,%s)",
                (asset_id, category, severity, message))


def close_alert(alert_id):
    row = one("SELECT * FROM alerts WHERE id=%s FOR UPDATE", (alert_id,))
    if not row:
        abort(404, "没有这条告警")
    if row["closed_at"]:
        abort(409, "这条告警已经处理过了")
    execute("UPDATE alerts SET closed_at=NOW(),closed_by=%s WHERE id=%s",
            (g.user["username"], alert_id))


def record(asset_id, status, reason):
    execute("INSERT INTO status_history(asset_id,status,reason) VALUES(%s,%s,%s)",
            (asset_id, status, reason))


def set_status(asset_id, data):
    # 登记已经确认的情况。只有超时、没有其它依据时，选未知。
    status = choice(data.get("status"), STATES)
    reason = field(data, "reason", 160)
    execute("UPDATE assets SET status=%s WHERE id=%s", (status, asset_id))
    record(asset_id, status, reason)
    if status in ("异常", "离线"):
        level = "高" if status == "异常" else "中"
        alert(asset_id, "设备状态", level, status + "：" + reason)
    return {"status": status, "reason": reason}
