import ipaddress
import re
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from flask import abort, g

from app.models.db import execute, one, query
from app.services import scan_store
from app.utils.check import choice, field

STATES = ["在线", "离线", "异常", "未知"]
DEFAULT_TCP_PROBE_PORTS = (22, 80, 443, 445, 3389, 8080)


def alert(asset_id, category, severity, message):
    # 反复登记同一个问题，只保留一条待处理告警。
    old = one(
        """SELECT id FROM alerts
           WHERE asset_id=%s AND category=%s AND closed_at IS NULL""",
        (asset_id, category),
    )
    if old:
        execute(
            "UPDATE alerts SET message=%s,severity=%s WHERE id=%s",
            (message, severity, old["id"]),
        )
    else:
        execute(
            "INSERT INTO alerts(asset_id,category,severity,message) VALUES(%s,%s,%s,%s)",
            (asset_id, category, severity, message),
        )


def close_alert(alert_id):
    row = one("SELECT * FROM alerts WHERE id=%s FOR UPDATE", (alert_id,))
    if not row:
        abort(404, "没有这条告警")
    if row["closed_at"]:
        abort(409, "这条告警已经处理过了")
    execute(
        "UPDATE alerts SET closed_at=NOW(),closed_by=%s WHERE id=%s",
        (g.user["username"], alert_id),
    )


def record(asset_id, status, reason):
    execute(
        "INSERT INTO status_history(asset_id,status,reason) VALUES(%s,%s,%s)",
        (asset_id, status, reason),
    )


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


def parse_targets(target_str, max_hosts=256):
    if not isinstance(target_str, str) or not target_str.strip():
        abort(400, "请输入要探测的 IP、网段或 CIDR")
    tokens = [t for t in re.split(r"[\s,;]+", target_str.strip()) if t]
    seen = set()
    ips = []

    def add_ip(addr):
        s = str(addr)
        if s not in seen:
            if len(ips) >= max_hosts:
                abort(400, f"单次最多探测 {max_hosts} 个地址，请缩小范围")
            seen.add(s)
            ips.append(s)

    for tok in tokens:
        if "/" in tok:
            try:
                net = ipaddress.ip_network(tok, strict=False)
            except ValueError:
                abort(400, "无效的 CIDR 网段：" + tok)
            if net.num_addresses > max_hosts + 2:
                abort(400, f"网段 {tok} 过大，单次最多支持 {max_hosts} 个主机")
            hosts = list(net.hosts()) if net.num_addresses > 2 else [net.network_address]
            if not hosts:
                hosts = [net.network_address]
            for h in hosts:
                add_ip(h)
        elif "-" in tok:
            left, right = tok.split("-", 1)
            try:
                start = ipaddress.ip_address(left.strip())
            except ValueError:
                abort(400, "无效的起始 IP：" + tok)
            if not isinstance(start, ipaddress.IPv4Address):
                abort(400, "范围语法仅支持 IPv4：" + tok)
            right = right.strip()
            if right.isdigit():
                parts = left.strip().split(".")
                end_octet = int(right)
                if not 0 <= end_octet <= 255:
                    abort(400, "无效的结束地址：" + tok)
                end = ipaddress.IPv4Address(".".join(parts[:3] + [str(end_octet)]))
            else:
                try:
                    end = ipaddress.ip_address(right)
                except ValueError:
                    abort(400, "无效的结束 IP：" + tok)
            if not isinstance(end, ipaddress.IPv4Address) or int(end) < int(start):
                abort(400, "无效的 IP 范围：" + tok)
            if int(end) - int(start) + 1 > max_hosts:
                abort(400, f"范围 {tok} 超过 {max_hosts} 个地址限制")
            for val in range(int(start), int(end) + 1):
                add_ip(ipaddress.IPv4Address(val))
        else:
            try:
                addr = ipaddress.ip_address(tok)
            except ValueError:
                abort(400, "无效的 IP 地址：" + tok)
            add_ip(addr)

    if not ips:
        abort(400, "未解析出有效 IP 地址")
    return ips


def _icmp_probe(ip, timeout=1.0):
    wait_s = max(1, min(int(round(timeout)), 4))
    t0 = time.monotonic()
    try:
        res = subprocess.run(
            ["ping", "-c", "1", "-W", str(wait_s), str(ip)],
            capture_output=True,
            text=True,
            timeout=wait_s + 2,
        )
        if res.returncode == 0:
            m = re.search(r"time[=<]([\d.]+)\s*ms", res.stdout)
            latency = float(m.group(1)) if m else round((time.monotonic() - t0) * 1000, 2)
            return True, latency
    except (OSError, subprocess.TimeoutExpired):
        pass
    return False, None


def _tcp_probe(ip, ports=DEFAULT_TCP_PROBE_PORTS, timeout=0.6):
    for port in ports:
        t0 = time.monotonic()
        try:
            with socket.create_connection((str(ip), port), timeout=timeout):
                return True, round((time.monotonic() - t0) * 1000, 2), port
        except OSError:
            continue
    return False, None, None


def probe_host(ip, method="auto", timeout=1.0, tcp_ports=DEFAULT_TCP_PROBE_PORTS):
    if method in ("icmp", "auto"):
        ok, latency = _icmp_probe(ip, timeout=timeout)
        if ok:
            return {"ip": ip, "alive": True, "method": "icmp", "latency_ms": latency, "open_port": None}
        if method == "icmp":
            return {"ip": ip, "alive": False, "method": "icmp", "latency_ms": None, "open_port": None}

    ok, latency, port = _tcp_probe(ip, ports=tcp_ports, timeout=min(timeout, 0.8))
    return {
        "ip": ip,
        "alive": ok,
        "method": "tcp" if ok else method,
        "latency_ms": latency,
        "open_port": port,
    }


def _detect_host_proxy_anomaly(results):
    non_loopback = [
        r for r in results
        if not (str(r["ip"]).startswith("127.") or str(r["ip"]) in ("::1", "localhost"))
    ]
    if len(non_loopback) >= 5 and all(r["alive"] for r in non_loopback):
        icmp_fast = [
            r for r in non_loopback
            if r["method"] == "icmp" and r["latency_ms"] is not None and r["latency_ms"] < 2.0
        ]
        if len(icmp_fast) == len(non_loopback):
            return (
                "检测到疑似 TUN / 透明代理劫持：所有非回环目标均在 2 ms 内 ICMP 响应。"
                "若本机开启了 sing-box / Clash 等 TUN 模式，请暂时关闭或将内网网段加入排除列表后重扫。"
            )
    return ""


def probe_single_asset(asset_id, data=None):
    data = data or {}
    row = one("SELECT id,asset_no,name,ip,status FROM assets WHERE id=%s AND deleted_at IS NULL", (asset_id,))
    if not row:
        abort(404, "资产不存在或已放进回收站")
    if not row["ip"]:
        abort(400, "该资产未填写 IP 地址，无法自动探测")
    method = choice(data.get("method", "auto"), ["auto", "icmp", "tcp"])
    try:
        timeout = float(data.get("timeout", 1.0))
    except (TypeError, ValueError):
        timeout = 1.0
    timeout = max(0.3, min(timeout, 3.0))

    p = probe_host(row["ip"], method=method, timeout=timeout)
    new_status = "在线" if p["alive"] else "离线"
    if p["alive"]:
        reason = f"自动探测存活（{p['method'].upper()}" + (
            f"/{p['open_port']}" if p["open_port"] else ""
        ) + f"，{p['latency_ms']} ms）"
    else:
        reason = f"自动探测无响应（{method.upper()}）"
    set_status(asset_id, {"status": new_status, "reason": reason[:160]})
    return {
        "asset_id": row["id"],
        "asset_no": row["asset_no"],
        "asset_name": row["name"],
        "old_status": row["status"],
        "status": new_status,
        "reason": reason,
        **p,
    }


def _asset_map():
    rows = query("SELECT id,asset_no,name,ip,status FROM assets WHERE deleted_at IS NULL AND ip<>''")
    mapping = {}
    for row in rows:
        mapping.setdefault(row["ip"], row)
    return mapping


def scan_hosts(data):
    targets_raw = field(data, "targets", 2000)
    method = choice(data.get("method", "auto"), ["auto", "icmp", "tcp"])
    try:
        timeout = float(data.get("timeout", 1.0))
    except (TypeError, ValueError):
        timeout = 1.0
    timeout = max(0.3, min(timeout, 3.0))

    ips = parse_targets(targets_raw, max_hosts=256)
    workers = min(32, max(1, len(ips)))
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda ip: probe_host(ip, method=method, timeout=timeout), ips))
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)

    assets = _asset_map()
    for item in results:
        matched = assets.get(item["ip"])
        if matched:
            item["asset_id"] = matched["id"]
            item["asset_no"] = matched["asset_no"]
            item["asset_name"] = matched["name"]
            item["asset_status"] = matched["status"]
        else:
            item["asset_id"] = None

    alive_count = sum(1 for r in results if r["alive"])
    proxy_warning = _detect_host_proxy_anomaly(results)
    summary = f"探测 {len(results)} 个目标，存活 {alive_count} 台（耗时 {elapsed_ms} ms）"
    payload = {
        "targets": targets_raw,
        "method": method,
        "total": len(results),
        "alive_count": alive_count,
        "elapsed_ms": elapsed_ms,
        "proxy_warning": proxy_warning,
        "hosts": results,
    }
    payload["task_id"] = scan_store.save_task(
        "host",
        targets_raw[:255],
        {"method": method, "timeout": timeout, "count": len(ips)},
        summary,
        payload,
    )
    payload["summary"] = summary
    return payload


def probe_ledger_assets(data):
    method = choice(data.get("method", "auto"), ["auto", "icmp", "tcp"])
    try:
        timeout = float(data.get("timeout", 1.0))
    except (TypeError, ValueError):
        timeout = 1.0
    timeout = max(0.3, min(timeout, 3.0))
    update_status = bool(data.get("update_status", True))

    ids = data.get("asset_ids")
    if isinstance(ids, list) and ids:
        valid_ids = [int(x) for x in ids if str(x).isdigit()][:256]
        if not valid_ids:
            abort(400, "asset_ids 参数无效")
        placeholders = ",".join(["%s"] * len(valid_ids))
        rows = query(
            f"SELECT id,asset_no,name,ip,status FROM assets WHERE deleted_at IS NULL AND ip<>'' AND id IN ({placeholders})",
            valid_ids,
        )
    else:
        rows = query(
            "SELECT id,asset_no,name,ip,status FROM assets WHERE deleted_at IS NULL AND ip<>'' ORDER BY id LIMIT 256"
        )

    if not rows:
        abort(400, "台账中没有带 IP 的可探测资产")

    t0 = time.monotonic()
    workers = min(32, max(1, len(rows)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        probes = list(pool.map(lambda r: probe_host(r["ip"], method=method, timeout=timeout), rows))
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)

    items = []
    alive_count = 0
    for row, p in zip(rows, probes):
        new_status = "在线" if p["alive"] else "离线"
        if p["alive"]:
            alive_count += 1
            reason = f"自动探测存活（{p['method'].upper()}" + (f"/{p['open_port']}" if p["open_port"] else "") + f"，{p['latency_ms']} ms）"
        else:
            reason = f"自动探测无响应（{method.upper()}）"
        if update_status:
            set_status(row["id"], {"status": new_status, "reason": reason[:160]})
        items.append({
            **p,
            "asset_id": row["id"],
            "asset_no": row["asset_no"],
            "asset_name": row["name"],
            "old_status": row["status"],
            "new_status": new_status if update_status else row["status"],
        })

    summary = f"台账巡检 {len(items)} 台，在线 {alive_count} 台，离线 {len(items) - alive_count} 台"
    proxy_warning = _detect_host_proxy_anomaly(items)
    payload = {
        "mode": "ledger",
        "method": method,
        "total": len(items),
        "alive_count": alive_count,
        "elapsed_ms": elapsed_ms,
        "proxy_warning": proxy_warning,
        "hosts": items,
    }
    payload["task_id"] = scan_store.save_task(
        "host",
        "台账全部资产",
        {"mode": "ledger", "method": method, "update_status": update_status},
        summary,
        payload,
    )
    payload["summary"] = summary
    return payload
