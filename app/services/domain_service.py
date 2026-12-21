import json
import re

from flask import abort, g

from app.models.db import execute, one, query
from app.services.asset_service import address, find
from app.utils.check import choice, field


def domain_name(value):
    if not isinstance(value, str):
        abort(400, "域名需要填字符串")
    name = value.strip().lower().removesuffix(".")
    if not 1 <= len(name) <= 253:
        abort(400, "域名长度不对")
    for part in name.split("."):
        if not re.fullmatch("[a-z0-9-]{1,63}", part) or part.startswith("-") or part.endswith("-"):
            abort(400, "域名格式不对，不用填 https:// 或路径")
    return name


def submit(asset_id, data):
    name = domain_name(data.get("domain"))
    rr = choice(data.get("type"), ["A", "AAAA", "CNAME", "NS", "MX"])
    source = field(data, "source")
    items = data.get("values")
    if not isinstance(items, list) or len(items) > 100:
        abort(400, "values 要填列表，最多 100 条")
    result = set()
    for item in items:
        if rr in ("A", "AAAA"):
            if not isinstance(item, str):
                abort(400, "记录值应是 IP 地址")
            value = address(item.strip())
            if (rr == "AAAA") != (":" in value):
                abort(400, "A 对应 IPv4，AAAA 对应 IPv6")
        else:
            # MX 只登记邮件主机名。
            value = domain_name(item)
        result.add(value)
    if rr == "CNAME" and len(result) > 1:
        abort(400, "一条 CNAME 只能有一个目标")

    # 顺序不同不算变更。传空列表表示申请移除这组记录。
    new = json.dumps(sorted(result))
    key = (asset_id, name, rr)
    saved = one("""SELECT new_values FROM dns_changes
                   WHERE asset_id=%s AND domain=%s AND rr_type=%s AND state='已通过'
                   ORDER BY id DESC LIMIT 1""", key)
    old = saved["new_values"] if saved else "[]"
    pending = one("""SELECT id,new_values FROM dns_changes
                     WHERE asset_id=%s AND domain=%s AND rr_type=%s AND state='待审核'""", key)
    if pending:
        if pending["new_values"] == new:
            return {"id": pending["id"], "state": "待审核"}
        execute("UPDATE dns_changes SET state='已过期' WHERE id=%s", (pending["id"],))
    if old == new:
        return {"state": "无变化"}
    change_id = execute("""INSERT INTO dns_changes(asset_id,domain,rr_type,old_values,new_values,source)
                           VALUES(%s,%s,%s,%s,%s,%s)""", key + (old, new, source))
    return {"id": change_id, "state": "待审核", "before": json.loads(old), "after": sorted(result)}


def review(change_id, data):
    state = choice(data.get("state"), ["已通过", "已驳回"])
    row = one("SELECT asset_id FROM dns_changes WHERE id=%s", (change_id,))
    if not row:
        abort(404, "没有这次变更")
    find(row["asset_id"], True)
    row = one("SELECT state FROM dns_changes WHERE id=%s FOR UPDATE", (change_id,))
    if row["state"] != "待审核":
        abort(409, "这条记录已处理或已被更新的记录替代")
    execute("""UPDATE dns_changes SET state=%s,reviewer=%s,reviewed_at=NOW() WHERE id=%s""",
            (state, g.user["username"], change_id))
    return {"id": change_id, "state": state}


def graph():
    nodes = {}
    edges = []
    for row in query("SELECT id,asset_no,ip FROM assets WHERE deleted_at IS NULL"):
        key = "asset:" + str(row["id"])
        nodes[key] = row["asset_no"]
        if row["ip"]:
            ip = "ip:" + row["ip"]
            nodes[ip] = row["ip"]
            edges.append({"source": key, "target": ip, "type": "IP"})

    # 同一设备同一组记录，只取最后一次审核通过的版本。
    rows = query("""SELECT d.* FROM dns_changes d JOIN assets a ON a.id=d.asset_id
                    WHERE a.deleted_at IS NULL AND d.id IN
                    (SELECT MAX(id) FROM dns_changes WHERE state='已通过'
                     GROUP BY asset_id,domain,rr_type)""")
    for row in rows:
        targets = json.loads(row["new_values"])
        if not targets:
            continue
        name = "domain:" + row["domain"]
        nodes[name] = row["domain"]
        edges.append({"source": "asset:" + str(row["asset_id"]), "target": name, "type": "域名"})
        prefix = "ip:" if row["rr_type"] in ("A", "AAAA") else "domain:"
        for value in targets:
            key = prefix + value
            nodes[key] = value
            edges.append({"source": name, "target": key, "type": row["rr_type"]})
    return {"nodes": [{"id": k, "name": v} for k, v in nodes.items()], "edges": edges}
