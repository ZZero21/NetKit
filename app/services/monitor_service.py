import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from flask import abort, g

from app.models.db import connect, execute, query
from app.services import host_service
from app.utils.check import choice

VALID_INTERVALS = (0, 5, 15, 30, 60)
_lock = threading.Lock()
_started = False


def _read_settings_with_conn(conn):
    with conn.cursor() as cur:
        cur.execute("SELECT k,v FROM system_settings WHERE k LIKE 'auto_probe_%%'")
        return {row["k"]: row["v"] for row in cur.fetchall()}


def _write_setting_with_conn(conn, key, value, operator="system"):
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO system_settings(k,v,updated_by,updated_at)
               VALUES(%s,%s,%s,NOW())
               ON DUPLICATE KEY UPDATE v=VALUES(v),updated_by=VALUES(updated_by),updated_at=NOW()""",
            (key, str(value), operator),
        )


def _format_config(kv):
    try:
        interval = int(kv.get("auto_probe_interval_min", "0"))
    except ValueError:
        interval = 0
    if interval not in VALID_INTERVALS:
        interval = 0
    method = kv.get("auto_probe_method", "auto")
    if method not in ("auto", "icmp", "tcp"):
        method = "auto"
    return {
        "interval_min": interval,
        "enabled": interval > 0,
        "method": method,
        "last_at": kv.get("auto_probe_last_at", ""),
        "last_summary": kv.get("auto_probe_last_summary", ""),
    }


def get_config():
    rows = query("SELECT k,v FROM system_settings WHERE k LIKE 'auto_probe_%%'")
    return _format_config({r["k"]: r["v"] for r in rows})


def save_config(data):
    raw_interval = data.get("interval_min", 0)
    try:
        interval = int(raw_interval)
    except (TypeError, ValueError):
        abort(400, "巡检间隔必须是整数分钟")
    if interval not in VALID_INTERVALS:
        abort(400, "巡检间隔可选值：0（关闭）、5、15、30、60 分钟")
    method = choice(data.get("method", "auto"), ["auto", "icmp", "tcp"])
    operator = (g.get("user") or {}).get("username", "admin")
    for k, v in (("auto_probe_interval_min", interval), ("auto_probe_method", method)):
        execute(
            """INSERT INTO system_settings(k,v,updated_by,updated_at)
               VALUES(%s,%s,%s,NOW())
               ON DUPLICATE KEY UPDATE v=VALUES(v),updated_by=VALUES(updated_by),updated_at=NOW()""",
            (k, str(v), operator),
        )
    return get_config()


def _run_once(app):
    conn = connect()
    try:
        kv = _read_settings_with_conn(conn)
        cfg = _format_config(kv)
        if not cfg["enabled"]:
            return
        last_at_str = cfg["last_at"]
        now = datetime.now()
        if last_at_str:
            try:
                last_dt = datetime.strptime(last_at_str, "%Y-%m-%d %H:%M:%S")
                if (now - last_dt).total_seconds() < cfg["interval_min"] * 60:
                    return
            except ValueError:
                pass

        with conn.cursor() as cur:
            cur.execute(
                "SELECT id,asset_no,ip,status FROM assets WHERE deleted_at IS NULL AND ip<>'' ORDER BY id LIMIT 256"
            )
            rows = list(cur.fetchall())

        if not rows:
            summary = "台账中暂无带 IP 的可巡检资产"
            _write_setting_with_conn(conn, "auto_probe_last_at", now.strftime("%Y-%m-%d %H:%M:%S"), "auto-probe")
            _write_setting_with_conn(conn, "auto_probe_last_summary", summary, "auto-probe")
            conn.commit()
            return

        workers = min(16, max(1, len(rows)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            probes = list(pool.map(lambda r: host_service.probe_host(r["ip"], method=cfg["method"], timeout=1.0), rows))

        alive_count = 0
        changed_count = 0
        today_str = now.strftime("%Y-%m-%d")
        with conn.cursor() as cur:
            for row, p in zip(rows, probes):
                new_status = "在线" if p["alive"] else "离线"
                if p["alive"]:
                    alive_count += 1
                    reason = f"定时自动巡检存活（{p['method'].upper()}" + (
                        f"/{p['open_port']}" if p["open_port"] else ""
                    ) + f"，{p['latency_ms']} ms）"
                else:
                    reason = f"定时自动巡检无响应（{cfg['method'].upper()}）"

                cur.execute(
                    "SELECT DATE(checked_at) AS d FROM status_history WHERE asset_id=%s ORDER BY id DESC LIMIT 1",
                    (row["id"],),
                )
                last_hist = cur.fetchone()
                last_day = str(last_hist["d"]) if last_hist and last_hist["d"] else ""
                if row["status"] != new_status or row["status"] == "未知" or last_day != today_str:
                    cur.execute("UPDATE assets SET status=%s WHERE id=%s", (new_status, row["id"]))
                    cur.execute(
                        "INSERT INTO status_history(asset_id,status,reason) VALUES(%s,%s,%s)",
                        (row["id"], new_status, reason[:160]),
                    )
                    if new_status == "离线":
                        cur.execute(
                            "SELECT id FROM alerts WHERE asset_id=%s AND category='设备状态' AND closed_at IS NULL",
                            (row["id"],),
                        )
                        old_alert = cur.fetchone()
                        if old_alert:
                            cur.execute(
                                "UPDATE alerts SET message=%s,severity='中' WHERE id=%s",
                                (f"离线：{reason}"[:255], old_alert["id"]),
                            )
                        else:
                            cur.execute(
                                "INSERT INTO alerts(asset_id,category,severity,message) VALUES(%s,'设备状态','中',%s)",
                                (row["id"], f"离线：{reason}"[:255]),
                            )
                    if row["status"] != new_status:
                        changed_count += 1

        summary = f"自动巡检 {len(rows)} 台：在线 {alive_count} / 离线 {len(rows) - alive_count}" + (
            f"（状态变更 {changed_count} 台）" if changed_count else ""
        )
        _write_setting_with_conn(conn, "auto_probe_last_at", now.strftime("%Y-%m-%d %H:%M:%S"), "auto-probe")
        _write_setting_with_conn(conn, "auto_probe_last_summary", summary, "auto-probe")
        conn.commit()
    except Exception as e:
        try:
            conn.rollback()
        except Exception:
            pass
        app.logger.warning("自动巡检执行异常：%s", e)
    finally:
        conn.close()


def start_background_monitor(app):
    global _started
    if app.testing:
        return
    with _lock:
        if _started:
            return
        _started = True

    def loop():
        time.sleep(3)
        while True:
            _run_once(app)
            time.sleep(10)

    t = threading.Thread(target=loop, name="netkit-auto-probe", daemon=True)
    t.start()
