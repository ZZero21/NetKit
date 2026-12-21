import csv
import io
from datetime import timedelta

from flask import Response

from app.models.db import one, query
from app.services.host_service import STATES
from app.utils.check import choice


def rate(online, total):
    if not total:
        return 0
    return round(online * 100 / total, 2)


def trend(days):
    today = one("SELECT CURDATE() AS today")["today"]
    start = today - timedelta(days=days - 1)
    # 每台设备每天取最后一次状态。开始日期以前的最后一次也要带上。
    rows = query("""SELECT asset_id,status,DATE(checked_at) AS day FROM status_history
                    WHERE id IN (SELECT MAX(id) FROM status_history
                    GROUP BY asset_id,GREATEST(DATE(checked_at),%s)) ORDER BY id""", (start,))
    state = {}
    result = []
    index = 0
    for i in range(days):
        day = start + timedelta(days=i)
        while index < len(rows) and rows[index]["day"] <= day:
            item = rows[index]
            if item["status"] == "已删除":
                state.pop(item["asset_id"], None)
            else:
                state[item["asset_id"]] = item["status"]
            index += 1
        online = list(state.values()).count("在线")
        result.append({"date": str(day), "total": len(state), "online": online,
                       "online_rate": rate(online, len(state))})
    return result


def summary(days):
    days = int(choice(days, ["7", "30", "90"]))
    counts = dict.fromkeys(STATES, 0)
    for row in query("SELECT status,COUNT(*) AS n FROM assets WHERE deleted_at IS NULL GROUP BY status"):
        counts[row["status"]] = row["n"]
    total = sum(counts.values())
    kinds = query("""SELECT kind,COUNT(*) AS n FROM assets WHERE deleted_at IS NULL
                     GROUP BY kind ORDER BY n DESC""")
    services = query("""SELECT s.service,COUNT(*) AS n FROM services s JOIN assets a ON a.id=s.asset_id
                        WHERE a.deleted_at IS NULL AND s.service<>'' GROUP BY s.service ORDER BY n DESC""")
    alerts = one("""SELECT COUNT(*) AS n FROM alerts e JOIN assets a ON e.asset_id=a.id
                    WHERE a.deleted_at IS NULL AND e.closed_at IS NULL""")
    pending = one("SELECT COUNT(*) AS n FROM dns_changes WHERE state='待审核'")
    return {"total": total, "status": counts, "online_rate": rate(counts["在线"], total),
            "kinds": kinds, "services": services, "trend": trend(days),
            "open_alerts": alerts["n"], "pending": pending["n"]}


def export_csv(days):
    data = summary(days)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["设备总数", "在线", "离线", "异常", "未知", "待处理告警", "待审核变更"])
    writer.writerow([data["total"]] + list(data["status"].values()) +
                    [data["open_alerts"], data["pending"]])
    writer.writerow([])
    writer.writerow(["日期", "台账设备数", "最后登记为在线的设备数", "在线率(%)"])
    for row in data["trend"]:
        writer.writerow([row["date"], row["total"], row["online"], row["online_rate"]])
    return Response(buf.getvalue().encode("utf-8-sig"), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=netkit.csv"})
