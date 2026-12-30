import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor

from flask import abort

from app.models.db import execute, one
from app.services import scan_store
from app.services.host_service import alert
from app.services.network_service import validate_host
from app.utils.check import choice, field

PORT_PRESETS = {
    "common": [
        21, 22, 23, 25, 53, 80, 110, 111, 135, 139, 143, 443, 445, 465, 587,
        993, 995, 1433, 1521, 2049, 2375, 3000, 3306, 3389, 5000, 5432, 5672,
        5900, 6379, 7001, 8000, 8008, 8080, 8081, 8443, 8888, 9000, 9090, 9200,
        11211, 27017,
    ],
    "web": [80, 81, 443, 3000, 4000, 5000, 7001, 8000, 8008, 8080, 8081, 8088, 8443, 8888, 9000, 9090],
    "db": [1433, 1521, 3306, 3307, 5432, 6379, 9200, 9300, 11211, 27017],
    "campus": [21, 22, 23, 53, 80, 123, 161, 389, 443, 445, 636, 1433, 3306, 3389, 5000, 8000, 8080, 8443],
}

COMMON_SERVICES = {
    21: "FTP",
    22: "SSH",
    23: "Telnet",
    25: "SMTP",
    53: "DNS",
    80: "HTTP",
    110: "POP3",
    111: "RPCBind",
    123: "NTP",
    135: "MSRPC",
    139: "NetBIOS",
    143: "IMAP",
    161: "SNMP",
    389: "LDAP",
    443: "HTTPS",
    445: "SMB",
    465: "SMTPS",
    587: "SMTP-Sub",
    636: "LDAPS",
    993: "IMAPS",
    995: "POP3S",
    1433: "MSSQL",
    1521: "Oracle",
    2049: "NFS",
    2375: "Docker",
    3000: "WebApp",
    3306: "MySQL",
    3307: "MySQL",
    3389: "RDP",
    5000: "HTTP-Alt",
    5432: "PostgreSQL",
    5672: "RabbitMQ",
    5900: "VNC",
    6379: "Redis",
    7001: "WebLogic",
    8000: "HTTP-Alt",
    8008: "HTTP-Alt",
    8080: "HTTP-Proxy",
    8081: "HTTP-Alt",
    8088: "HTTP-Alt",
    8443: "HTTPS-Alt",
    8888: "HTTP-Alt",
    9000: "HTTP-Alt",
    9090: "Prometheus/Web",
    9200: "Elasticsearch",
    9300: "Elasticsearch-Cluster",
    11211: "Memcached",
    27017: "MongoDB",
}

RISKY_PORTS = {
    21: "FTP 明文传输凭据",
    23: "Telnet 明文远程管理，建议改为 SSH",
    445: "SMB 文件共享，需警惕勒索与横向移动",
    1433: "MSSQL 数据库直接暴露风险",
    1521: "Oracle 数据库直接暴露风险",
    2049: "NFS 共享可能存在未授权挂载风险",
    2375: "Docker API 未加密暴露可导致宿主接管",
    3306: "MySQL 数据库建议限制内网访问",
    3389: "RDP 远程桌面易遭暴力破解",
    5432: "PostgreSQL 数据库建议限制来源",
    5900: "VNC 远程桌面风险较高",
    6379: "Redis 默认易出现未授权访问",
    7001: "WebLogic 管理端口历史高危漏洞较多",
    9200: "Elasticsearch 需确认认证与访问控制",
    11211: "Memcached 易存在未授权或放大攻击风险",
    27017: "MongoDB 需确认已启用身份认证",
}


def save(asset_id, data):
    protocol = choice(data.get("protocol", "TCP"), ["TCP", "UDP"])
    port = data.get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        abort(400, "端口要填 1 到 65535 之间的整数")
    service = field(data, "service", 64, "")
    key = (asset_id, protocol, port)
    old = one("SELECT expected FROM services WHERE asset_id=%s AND protocol=%s AND port=%s", key)
    # 没有明确修改基线时，沿用上次登记的值，不能拿本次结果当基线。
    expected = field(data, "expected", 64, old["expected"] if old else "")
    if not service:
        result = "未知"
    elif not expected:
        result = "待复核"
    elif service.lower() == expected.lower():
        result = "正常"
    else:
        result = "异常"
        alert(
            asset_id,
            protocol + "/" + str(port),
            "中",
            "基线是 " + expected + "，本次登记为 " + service,
        )

    if old:
        execute(
            """UPDATE services SET service=%s,expected=%s,result=%s,updated_at=NOW()
               WHERE asset_id=%s AND protocol=%s AND port=%s""",
            (service, expected, result) + key,
        )
    else:
        execute(
            """INSERT INTO services(asset_id,protocol,port,service,expected,result)
               VALUES(%s,%s,%s,%s,%s,%s)""",
            key + (service, expected, result),
        )
    return {
        "protocol": protocol,
        "port": port,
        "service": service,
        "expected": expected,
        "result": result,
    }


def parse_ports(spec, max_ports=1024):
    if not spec:
        return list(PORT_PRESETS["common"])
    if spec in PORT_PRESETS:
        return list(PORT_PRESETS[spec])
    if not isinstance(spec, str):
        abort(400, "端口规格格式无效")
    ports = []
    seen = set()
    for tok in re.split(r"[\s,]+", spec.strip()):
        if not tok:
            continue
        if "-" in tok:
            parts = tok.split("-", 1)
            if not (parts[0].isdigit() and parts[1].isdigit()):
                abort(400, "无效的端口范围：" + tok)
            start, end = int(parts[0]), int(parts[1])
            if not (1 <= start <= 65535 and 1 <= end <= 65535 and start <= end):
                abort(400, "端口范围需在 1-65535 之间：" + tok)
            if end - start + 1 > max_ports:
                abort(400, f"单次最多扫描 {max_ports} 个端口")
            rng = range(start, end + 1)
        else:
            if not tok.isdigit():
                abort(400, "无效的端口：" + tok)
            p = int(tok)
            if not 1 <= p <= 65535:
                abort(400, "端口需在 1-65535 之间：" + tok)
            rng = [p]
        for p in rng:
            if p not in seen:
                if len(ports) >= max_ports:
                    abort(400, f"单次最多扫描 {max_ports} 个端口")
                seen.add(p)
                ports.append(p)
    if not ports:
        abort(400, "未解析出有效端口")
    return ports


def identify_banner(port, raw_banner):
    b = (raw_banner or "").strip()
    low = b.lower()
    if low.startswith("ssh-"):
        return "SSH", b.splitlines()[0][:120]
    if low.startswith("220") and ("ftp" in low or port == 21):
        return "FTP", b.splitlines()[0][:120]
    if low.startswith("220") and ("smtp" in low or "esmtp" in low or port in (25, 465, 587)):
        return "SMTP", b.splitlines()[0][:120]
    if "http/" in low:
        first = b.splitlines()[0][:120]
        srv = re.search(r"(?im)^server:\s*(.+)$", b)
        detail = first + (f" | Server: {srv.group(1).strip()}" if srv else "")
        return ("HTTPS" if port in (443, 8443) else "HTTP"), detail[:160]
    if "mysql" in low or "mariadb" in low or port in (3306, 3307):
        return "MySQL", b[:120] if b else ""
    if "redis" in low or "-err" in low or port == 6379:
        return "Redis", b[:120] if b else ""
    if "mongodb" in low or port == 27017:
        return "MongoDB", b[:120] if b else ""
    return COMMON_SERVICES.get(port, "Unknown"), b.replace("\r", " ").replace("\n", " ")[:160]


def _scan_one_port(host, port, timeout=0.8, grab_banner=True):
    t0 = time.monotonic()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            latency_ms = round((time.monotonic() - t0) * 1000, 2)
            banner_bytes = b""
            if grab_banner:
                sock.settimeout(0.8)
                try:
                    if port in (80, 81, 3000, 5000, 8000, 8008, 8080, 8081, 8088, 8888, 9000, 9090):
                        sock.sendall(f"HEAD / HTTP/1.0\r\nHost: {host}\r\n\r\n".encode("ascii", "ignore"))
                    banner_bytes = sock.recv(512)
                except OSError:
                    pass
            raw_banner = banner_bytes.decode("utf-8", errors="replace") if banner_bytes else ""
            service, clean_banner = identify_banner(port, raw_banner)
            return {
                "protocol": "TCP",
                "port": port,
                "service": service,
                "banner": clean_banner,
                "latency_ms": latency_ms,
                "risk": RISKY_PORTS.get(port, ""),
            }
    except OSError:
        return None


def sync_to_asset(asset_id, open_ports):
    if not isinstance(open_ports, list):
        abort(400, "open_ports 必须是列表")
    synced = []
    for item in open_ports[:200]:
        if not isinstance(item, dict):
            continue
        port = item.get("port")
        if isinstance(port, str) and port.isdigit():
            port = int(port)
        service = str(item.get("service", "") or COMMON_SERVICES.get(port, "Unknown"))[:64]
        protocol = item.get("protocol", "TCP")
        res = save(asset_id, {"protocol": protocol, "port": port, "service": service})
        synced.append(res)
    return {"asset_id": asset_id, "synced": len(synced), "items": synced}


def _detect_transparent_proxy(target, exclude_ports):
    if target.startswith("127.") or target in ("::1", "localhost"):
        return ""
    candidates = [p for p in (59123, 61457, 54391, 63217) if p not in exclude_ports][:2]
    if len(candidates) < 2:
        return ""
    suspicious = 0
    for port in candidates:
        t0 = time.monotonic()
        try:
            with socket.create_connection((target, port), timeout=0.35) as sock:
                elapsed = (time.monotonic() - t0) * 1000
                banner = b""
                sock.settimeout(0.25)
                try:
                    banner = sock.recv(64)
                except OSError:
                    pass
                if elapsed < 20.0 and not banner:
                    suspicious += 1
        except OSError:
            return ""
    if suspicious == len(candidates):
        return (
            f"检测到疑似 TUN / 透明代理劫持：未使用的随机高端口 {', '.join(map(str, candidates))} "
            "均在 20 ms 内完成 TCP 握手且无 Banner。如开启了 sing-box / Clash 等 TUN 模式，"
            "请暂时关闭或将内网网段加入排除路由后重新扫描。"
        )
    return ""


def scan_ports(data):
    asset_id = data.get("asset_id")
    target = str(data.get("target", "") or "").strip()
    if asset_id is not None and not target:
        row = one("SELECT id,ip FROM assets WHERE id=%s AND deleted_at IS NULL", (int(asset_id),))
        if not row or not row["ip"]:
            abort(400, "所选资产不存在或未填写 IP")
        target = row["ip"]
    target = validate_host(target)

    preset = str(data.get("preset", "") or "").strip()
    ports_spec = str(data.get("ports", "") or "").strip()
    ports = parse_ports(ports_spec or preset or "common", max_ports=1024)
    grab_banner = bool(data.get("grab_banner", True))
    try:
        timeout = float(data.get("timeout", 0.8))
    except (TypeError, ValueError):
        timeout = 0.8
    timeout = max(0.2, min(timeout, 3.0))

    workers = min(64, max(1, len(ports)))
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(lambda p: _scan_one_port(target, p, timeout=timeout, grab_banner=grab_banner), ports))
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    open_ports = [r for r in results if r is not None]
    open_ports.sort(key=lambda x: x["port"])
    risky_count = sum(1 for r in open_ports if r["risk"])
    proxy_warning = _detect_transparent_proxy(target, set(ports)) if len(ports) >= 3 and len(open_ports) >= 3 else ""

    synced_info = None
    if asset_id is not None and bool(data.get("sync_to_asset", False)) and open_ports:
        synced_info = sync_to_asset(int(asset_id), open_ports)

    summary = f"扫描 {target} 共 {len(ports)} 个端口，开放 {len(open_ports)} 个" + (
        f"（高危 {risky_count} 个）" if risky_count else ""
    )
    payload = {
        "target": target,
        "asset_id": int(asset_id) if asset_id is not None else None,
        "scanned_count": len(ports),
        "open_count": len(open_ports),
        "risky_count": risky_count,
        "elapsed_ms": elapsed_ms,
        "proxy_warning": proxy_warning,
        "open_ports": open_ports,
        "synced": synced_info,
    }
    payload["task_id"] = scan_store.save_task(
        "port",
        target,
        {"preset": preset or "custom", "ports_count": len(ports), "grab_banner": grab_banner},
        summary,
        payload,
    )
    payload["summary"] = summary
    return payload
