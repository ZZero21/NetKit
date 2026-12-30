import csv
import io
import socket

from flask import abort, g
from werkzeug.exceptions import BadRequest

from app.models.db import execute, one, query
from app.services import host_service as host
from app.services.crypto_service import decrypt, encrypt, mask
from app.utils.check import choice, field

COLUMNS = ["asset_no", "name", "kind", "ip", "room", "seat", "importance", "contact"]
LEVELS = ["一般", "重要", "核心"]


def address(ip):
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            return socket.inet_ntop(family, socket.inet_pton(family, ip))
        except (OSError, ValueError):
            continue
    abort(400, "IP 地址格式不对")


def values(data):
    ip = field(data, "ip", 45, "")
    if ip:
        ip = address(ip)
    contact = field(data, "contact", 120, "")
    return (field(data, "asset_no", 40), field(data, "name"), field(data, "kind", 40),
            ip, field(data, "room", 40, ""), field(data, "seat", 20, ""),
            choice(data.get("importance", "一般"), LEVELS), encrypt(contact) if contact else "")


def display(row):
    if row["contact"]:
        contact = decrypt(row["contact"])
        row["contact"] = contact if g.user["role"] == "admin" else mask(contact)
    return row


def find(asset_id, lock=False):
    sql = "SELECT * FROM assets WHERE id=%s AND deleted_at IS NULL"
    if lock:
        sql += " FOR UPDATE"
    row = one(sql, (asset_id,))
    if row is None:
        abort(404, "资产不存在或已放进回收站")
    return display(row)


def search(args, deleted=False):
    sql = "SELECT * FROM assets WHERE deleted_at IS " + ("NOT NULL" if deleted else "NULL")
    params = []
    if args.get("q"):
        word = "%" + args["q"] + "%"
        sql += " AND (name LIKE %s OR asset_no LIKE %s OR ip LIKE %s)"
        params.extend([word, word, word])
    # 列名只从这个固定列表里取，筛选内容单独传给数据库。
    for key in ["status", "room", "kind", "importance"]:
        if args.get(key):
            sql += " AND " + key + "=%s"
            params.append(args[key])
    rows = query(sql + " ORDER BY room,seat,id", params)
    return [display(row) for row in rows]


def add(data):
    if not set(data).issubset(COLUMNS):
        abort(400, "请检查资产字段，设备状态需要单独登记")
    item = values(data)
    dup = one("SELECT id,deleted_at FROM assets WHERE asset_no=%s", (item[0],))
    if dup:
        if dup["deleted_at"] is not None:
            abort(409, f"资产编号「{item[0]}」仍在回收站中，请前往回收站恢复或彻底删除/清空后再新建")
        abort(409, f"资产编号「{item[0]}」已存在")
    asset_id = execute("""INSERT INTO assets(asset_no,name,kind,ip,room,seat,importance,contact)
                          VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""", item)
    host.record(asset_id, "未知", "新建资产")
    return asset_id


def edit(asset_id, data):
    row = find(asset_id, True)
    if not data or not set(data).issubset(COLUMNS):
        abort(400, "请只修改资产基本信息，状态单独登记")
    row.update(data)
    execute("""UPDATE assets SET asset_no=%s,name=%s,kind=%s,ip=%s,room=%s,seat=%s,
               importance=%s,contact=%s WHERE id=%s""", values(row) + (asset_id,))


def remove(asset_id):
    find(asset_id, True)
    execute("UPDATE assets SET deleted_at=NOW() WHERE id=%s", (asset_id,))
    host.record(asset_id, "已删除", "移入回收站")
    execute("""UPDATE dns_changes SET state='已过期' WHERE asset_id=%s AND state='待审核'""",
            (asset_id,))


def restore(asset_id):
    if not one("SELECT id FROM assets WHERE id=%s AND deleted_at IS NOT NULL FOR UPDATE", (asset_id,)):
        abort(404, "回收站里没有这台设备")
    execute("UPDATE assets SET deleted_at=NULL,status='未知' WHERE id=%s", (asset_id,))
    host.record(asset_id, "未知", "恢复后需要重新确认状态")


def _purge_asset_ids(ids):
    if not ids:
        return
    placeholders = ",".join(["%s"] * len(ids))
    params = tuple(ids)
    for table in ("services", "web_history", "status_history", "alerts", "dns_changes"):
        execute(f"DELETE FROM {table} WHERE asset_id IN ({placeholders})", params)
    execute(
        f"DELETE FROM assets WHERE id IN ({placeholders}) AND deleted_at IS NOT NULL",
        params,
    )


def purge(asset_id):
    row = one(
        "SELECT id,asset_no FROM assets WHERE id=%s AND deleted_at IS NOT NULL FOR UPDATE",
        (asset_id,),
    )
    if not row:
        abort(404, "回收站里没有这台设备")
    _purge_asset_ids([asset_id])
    return {"id": asset_id, "asset_no": row["asset_no"], "message": "已彻底删除，编号已释放"}


def empty_recycle():
    rows = query("SELECT id FROM assets WHERE deleted_at IS NOT NULL FOR UPDATE")
    ids = [r["id"] for r in rows]
    if not ids:
        return {"purged": 0, "message": "回收站已是空的"}
    _purge_asset_ids(ids)
    return {"purged": len(ids), "message": f"已清空回收站，共彻底删除 {len(ids)} 台设备"}


def import_csv(raw):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        abort(400, "请把 CSV 另存为 UTF-8")
    rows = csv.DictReader(io.StringIO(text), strict=True)
    seen = set()
    errors = []
    ids = []
    try:
        fields = rows.fieldnames or []
        if not {"asset_no", "name", "kind"}.issubset(fields):
            abort(400, "首行至少需要 asset_no,name,kind")
        if len(fields) != len(set(fields)) or not set(fields).issubset(COLUMNS):
            abort(400, "表头重复或含有不支持的列")
        for row in rows:
            if len(ids) + len(errors) >= 1000:
                abort(400, "每次最多导入 1000 行")
            try:
                if None in row or None in row.values():
                    abort(400, "列数和表头不一致")
                number = field(row, "asset_no", 40)
                if number.lower() in seen:
                    abort(400, "文件内编号重复")
                seen.add(number.lower())
                if one("SELECT id FROM assets WHERE asset_no=%s", (number,)):
                    abort(400, "编号已存在，请同时检查回收站")
                ids.append(add(row))
            except BadRequest as e:
                errors.append({"line": rows.line_num, "error": e.description})
    except csv.Error:
        abort(400, "CSV 格式有误，请检查引号")
    if errors:
        # 非 2xx 响应会回滚整批。改好文件后可以直接重传。
        return {"imported": 0, "errors": errors}, 400
    if not ids:
        abort(400, "只有表头，没有资产数据")
    return {"imported": len(ids), "ids": ids}, 201


def details(asset_id):
    row = find(asset_id)
    args = (asset_id,)
    row["services"] = query("SELECT * FROM services WHERE asset_id=%s ORDER BY port", args)
    row["history"] = query("SELECT * FROM status_history WHERE asset_id=%s ORDER BY id DESC", args)
    row["web"] = query("SELECT * FROM web_history WHERE asset_id=%s ORDER BY id DESC", args)
    row["alerts"] = query("SELECT * FROM alerts WHERE asset_id=%s ORDER BY id DESC", args)
    row["dns"] = query("SELECT * FROM dns_changes WHERE asset_id=%s ORDER BY id DESC", args)
    return row
