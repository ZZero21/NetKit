import csv
import io
from collections import Counter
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
    rows = query(
        """SELECT asset_id,status,DATE(checked_at) AS day FROM status_history
           WHERE id IN (SELECT MAX(id) FROM status_history
           GROUP BY asset_id,GREATEST(DATE(checked_at),%s)) ORDER BY id""",
        (start,),
    )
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
        result.append({
            "date": str(day),
            "total": len(state),
            "online": online,
            "online_rate": rate(online, len(state)),
        })
    return result


def summary(days):
    days = int(choice(str(days), ["7", "30", "90"]))
    counts = dict.fromkeys(STATES, 0)
    for row in query("SELECT status,COUNT(*) AS n FROM assets WHERE deleted_at IS NULL GROUP BY status"):
        counts[row["status"]] = row["n"]
    total = sum(counts.values())
    kinds = query(
        """SELECT kind,COUNT(*) AS n FROM assets WHERE deleted_at IS NULL
           GROUP BY kind ORDER BY n DESC"""
    )
    services = query(
        """SELECT s.service,COUNT(*) AS n FROM services s JOIN assets a ON a.id=s.asset_id
           WHERE a.deleted_at IS NULL AND s.service<>'' GROUP BY s.service ORDER BY n DESC"""
    )
    alerts = one(
        """SELECT COUNT(*) AS n FROM alerts e JOIN assets a ON e.asset_id=a.id
           WHERE a.deleted_at IS NULL AND e.closed_at IS NULL"""
    )
    pending = one("SELECT COUNT(*) AS n FROM dns_changes WHERE state='待审核'")

    # 扩展统计维度
    ports = query(
        """SELECT s.protocol,s.port,s.service,COUNT(*) AS n
           FROM services s JOIN assets a ON a.id=s.asset_id
           WHERE a.deleted_at IS NULL
           GROUP BY s.protocol,s.port,s.service
           ORDER BY n DESC, s.port ASC LIMIT 10"""
    )
    importance_rows = query(
        """SELECT importance,COUNT(*) AS n FROM assets
           WHERE deleted_at IS NULL GROUP BY importance"""
    )
    imp_map = {"核心": 0, "重要": 0, "一般": 0}
    for row in importance_rows:
        imp_map[row["importance"]] = row["n"]
    importance = [{"importance": k, "n": imp_map[k]} for k in ("核心", "重要", "一般")]

    fp_counter = Counter()
    web_rows = query(
        """SELECT w.detected,w.confirmed FROM web_history w
           JOIN assets a ON a.id=w.asset_id WHERE a.deleted_at IS NULL"""
    )
    for row in web_rows:
        raw = row["confirmed"] or row["detected"] or ""
        for part in raw.split("/"):
            name = part.strip()
            if name:
                fp_counter[name] += 1
    web_fingerprints = [{"name": k, "n": v} for k, v in fp_counter.most_common(10)]

    alert_stats = {"open_high": 0, "open_mid": 0, "open_low": 0, "closed": 0, "by_category": []}
    sev_rows = query(
        """SELECT e.severity,e.closed_at IS NOT NULL AS is_closed,COUNT(*) AS n
           FROM alerts e JOIN assets a ON e.asset_id=a.id
           WHERE a.deleted_at IS NULL
           GROUP BY e.severity,is_closed"""
    )
    for row in sev_rows:
        if row["is_closed"]:
            alert_stats["closed"] += row["n"]
        elif row["severity"] == "高":
            alert_stats["open_high"] += row["n"]
        elif row["severity"] == "中":
            alert_stats["open_mid"] += row["n"]
        else:
            alert_stats["open_low"] += row["n"]
    alert_stats["by_category"] = query(
        """SELECT e.category,COUNT(*) AS n FROM alerts e
           JOIN assets a ON e.asset_id=a.id
           WHERE a.deleted_at IS NULL AND e.closed_at IS NULL
           GROUP BY e.category ORDER BY n DESC LIMIT 8"""
    )

    scan_counts = {"host": 0, "port": 0, "subdomain": 0, "web": 0, "nettool": 0}
    try:
        for row in query("SELECT task_type,COUNT(*) AS n FROM scan_tasks GROUP BY task_type"):
            scan_counts[row["task_type"]] = row["n"]
    except Exception:
        pass

    # 机房在线率统计
    room_buckets = {}
    unassigned_room_count = 0
    for row in query("SELECT room,status,COUNT(*) AS n FROM assets WHERE deleted_at IS NULL GROUP BY room,status"):
        rname = row["room"] or ""
        if not rname:
            unassigned_room_count += row["n"]
            continue
        b = room_buckets.setdefault(rname, {"room": rname, "total": 0, "online": 0, "offline": 0, "abnormal": 0, "unknown": 0})
        b["total"] += row["n"]
        if row["status"] == "在线":
            b["online"] += row["n"]
        elif row["status"] == "离线":
            b["offline"] += row["n"]
        elif row["status"] == "异常":
            b["abnormal"] += row["n"]
        else:
            b["unknown"] += row["n"]
    rooms_summary = []
    for b in room_buckets.values():
        b["online_rate"] = rate(b["online"], b["total"])
        rooms_summary.append(b)
    rooms_summary.sort(key=lambda x: (-x["total"], x["room"]))

    svc_total = one(
        """SELECT COUNT(*) AS n FROM services s JOIN assets a ON a.id=s.asset_id
           WHERE a.deleted_at IS NULL"""
    )["n"]

    return {
        "total": total,
        "status": counts,
        "online_rate": rate(counts["在线"], total),
        "kinds": kinds,
        "services": services,
        "trend": trend(days),
        "open_alerts": alerts["n"],
        "pending": pending["n"],
        "ports": ports,
        "importance": importance,
        "web_fingerprints": web_fingerprints,
        "alert_stats": alert_stats,
        "scan_counts": scan_counts,
        "rooms_summary": rooms_summary,
        "unassigned_room_count": unassigned_room_count,
        "open_services_count": svc_total,
    }


def export_csv(days):
    data = summary(days)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["设备总数", "在线", "离线", "异常", "未知", "待处理告警", "待审核变更"])
    writer.writerow(
        [data["total"]]
        + list(data["status"].values())
        + [data["open_alerts"], data["pending"]]
    )
    writer.writerow([])
    writer.writerow(["日期", "台账设备数", "最后登记为在线的设备数", "在线率(%)"])
    for row in data["trend"]:
        writer.writerow([row["date"], row["total"], row["online"], row["online_rate"]])
    return Response(
        buf.getvalue().encode("utf-8-sig"),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=netkit.csv"},
    )


def export_markdown(days):
    days_int = int(choice(str(days), ["7", "30", "90"]))
    data = summary(days_int)
    today = data["trend"][-1]["date"] if data["trend"] else ""
    lines = [
        f"# NetKit 网络资产统计评估报告（近 {days_int} 天）",
        "",
        f"> 生成日期：{today}",
        "",
        "## 一、资产总体概览",
        "",
        f"- **台账设备总数**：{data['total']} 台",
        f"- **当前在线率**：{data['online_rate']}%",
        f"- **状态分布**：在线 {data['status']['在线']} / 离线 {data['status']['离线']} / 异常 {data['status']['异常']} / 未知 {data['status']['未知']}",
        f"- **待处理告警**：{data['open_alerts']} 条（高危 {data['alert_stats']['open_high']} / 中危 {data['alert_stats']['open_mid']} / 低危 {data['alert_stats']['open_low']}）",
        f"- **待审核 DNS 变更**：{data['pending']} 条",
        "",
        "## 二、重要程度与类型分布",
        "",
        "### 重要程度",
        "| 等级 | 数量 |",
        "| --- | ---: |",
    ]
    for item in data["importance"]:
        lines.append(f"| {item['importance']} | {item['n']} |")
    lines.extend(["", "### 资产类型", "| 类型 | 数量 |", "| --- | ---: |"])
    for item in data["kinds"]:
        lines.append(f"| {item['kind']} | {item['n']} |")
    if not data["kinds"]:
        lines.append("| 暂无数据 | 0 |")

    lines.extend(["", "## 三、开放端口与服务 Top 10", "", "| 协议 | 端口 | 服务 | 资产数 |", "| --- | ---: | --- | ---: |"])
    for p in data["ports"]:
        lines.append(f"| {p['protocol']} | {p['port']} | {p['service'] or '未知'} | {p['n']} |")
    if not data["ports"]:
        lines.append("| — | — | 暂无记录 | 0 |")

    lines.extend(["", "## 四、Web 指纹组件 Top 10", "", "| 组件 | 出现次数 |", "| --- | ---: |"])
    for fp in data["web_fingerprints"]:
        lines.append(f"| {fp['name']} | {fp['n']} |")
    if not data["web_fingerprints"]:
        lines.append("| 暂无记录 | 0 |")

    lines.extend(["", f"## 五、近 {days_int} 天在线率趋势", "", "| 日期 | 总数 | 在线 | 在线率 |", "| --- | ---: | ---: | ---: |"])
    for row in data["trend"]:
        lines.append(f"| {row['date']} | {row['total']} | {row['online']} | {row['online_rate']}% |")

    content = "\n".join(lines) + "\n"
    return Response(
        content.encode("utf-8"),
        mimetype="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename=netkit-report-{days_int}d.md"},
    )
