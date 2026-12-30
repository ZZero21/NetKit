import ipaddress
import json
import re
import socket
import ssl
import subprocess
import time
from urllib.parse import urlparse

import dns.exception
import dns.resolver
import psutil
import requests
from flask import abort

from app.models.db import execute
from app.services import scan_store
from app.utils.check import choice

HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
DNS_TYPES = ["A", "AAAA", "CNAME", "MX", "NS", "TXT", "SOA", "PTR"]


def read_command(args, timeout=4):
    try:
        res = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        if res.returncode == 0:
            return res.stdout, ""
        return res.stdout, res.stderr.strip() or "命令执行失败"
    except (OSError, subprocess.TimeoutExpired) as e:
        return "", str(e)


def validate_host(value):
    if not isinstance(value, str):
        abort(400, "目标地址必须是字符串")
    host = value.strip()
    if not host or host.startswith("-") or len(host) > 253:
        abort(400, "目标地址格式无效")
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    if ".." in host or not HOST_RE.fullmatch(host):
        abort(400, "请输入合法的 IP 地址或域名，不要包含空格或特殊符号")
    return host.lower().rstrip(".")


def validate_http_url(value):
    if not isinstance(value, str):
        abort(400, "URL 必须是字符串")
    url = value.strip()
    if not url:
        abort(400, "URL 不能为空")
    if not url.startswith(("http://", "https://")):
        abort(400, "URL 仅支持 http:// 或 https://")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        abort(400, "URL 格式无效")
    validate_host(parsed.hostname)
    return url


def mask_headers(headers):
    out = {}
    for k, v in headers.items():
        if k.lower() == "set-cookie":
            names = []
            for part in str(v).split(","):
                m = re.match(r"\s*([^=;\s]+)=", part)
                if m:
                    names.append(m.group(1))
            out[k] = ", ".join(sorted(set(names))) if names else "<redacted>"
        else:
            out[k] = str(v)[:300]
    return out


def fetch_tls_cert(host, port=443, timeout=4):
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as ssock:
                cert = ssock.getpeercert()
                if not cert:
                    return None
                subject = dict(x[0] for x in cert.get("subject", ()))
                issuer = dict(x[0] for x in cert.get("issuer", ()))
                san = [v for k, v in cert.get("subjectAltName", ()) if k == "DNS"]
                return {
                    "subject_cn": subject.get("commonName", ""),
                    "issuer_cn": issuer.get("commonName", issuer.get("organizationName", "")),
                    "not_before": cert.get("notBefore", ""),
                    "not_after": cert.get("notAfter", ""),
                    "san": san[:20],
                    "tls_version": ssock.version() or "",
                }
    except (OSError, ssl.SSLError, ValueError) as e:
        return {"error": str(e)}


def check():
    # 两条命令都只读运行 Flask 的这台机器，网页传来的内容不当命令执行。
    addr, addr_error = read_command(["ip", "-br", "addr"])
    routes, route_error = read_command(["ip", "route"])
    dns_error = ""
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as f:
            dns_text = f.read()
    except OSError as e:
        dns_text = ""
        dns_error = str(e)

    interfaces = []
    for line in addr.splitlines():
        values = line.split()
        if len(values) >= 2 and values[0] != "lo":
            interfaces.append({"name": values[0], "state": values[1], "addresses": values[2:]})
    servers = []
    for line in dns_text.splitlines():
        values = line.split()
        if len(values) >= 2 and values[0] == "nameserver":
            servers.append(values[1])
    default_routes = [line for line in routes.splitlines() if line.startswith("default ")]
    tips = []
    if addr_error or route_error:
        tips.append("读取网卡或路由失败，请检查 ip 命令是否可用")
    if not addr_error and not any(i["addresses"] and i["state"] != "DOWN" for i in interfaces):
        tips.append("没有可用的非回环地址，请检查本机或 WSL 的网络适配器")
    if not route_error and not default_routes:
        tips.append("缺少 IPv4 默认路由，请检查网关和 VPN 设置")
    if dns_error or not servers:
        tips.append("没读到 DNS 配置，检查 /etc/resolv.conf 和它指向的文件")

    report = {
        "interfaces": interfaces,
        "default_routes": default_routes,
        "dns": servers,
        "tips": tips,
        "summary": "请检查本机配置" if tips else "本机配置未见明显缺项，未测试外网连通性",
        "raw": {
            "ip -br addr": addr_error or addr,
            "ip route": route_error or routes,
            "/etc/resolv.conf": dns_error or dns_text,
        },
    }
    report["id"] = execute(
        "INSERT INTO diagnostics(report) VALUES(%s)",
        (json.dumps(report, ensure_ascii=False),),
    )
    return report


def _run_ping(data):
    target = validate_host(data.get("target"))
    try:
        count = int(data.get("count", 3))
    except (TypeError, ValueError):
        abort(400, "count 必须是整数")
    try:
        timeout = int(data.get("timeout", 2))
    except (TypeError, ValueError):
        abort(400, "timeout 必须是整数")
    count = max(1, min(count, 4))
    timeout = max(1, min(timeout, 5))

    stdout, stderr = read_command(
        ["ping", "-c", str(count), "-W", str(timeout), target],
        timeout=count * timeout + 4,
    )
    raw = (stdout + ("\n" + stderr if stderr else "")).strip()
    transmitted = received = 0
    loss_pct = 100.0
    m = re.search(r"(\d+)\s+packets transmitted,\s+(\d+)\s+received.*?([\d.]+)%\s+packet loss", raw)
    if m:
        transmitted, received, loss_pct = int(m.group(1)), int(m.group(2)), float(m.group(3))
    rtt = {}
    rm = re.search(r"rtt min/avg/max/mdev\s*=\s*([\d.]+)/([\d.]+)/([\d.]+)/([\d.]+)", raw)
    if rm:
        rtt = {
            "min_ms": float(rm.group(1)),
            "avg_ms": float(rm.group(2)),
            "max_ms": float(rm.group(3)),
            "mdev_ms": float(rm.group(4)),
        }
    reachable = received > 0
    summary = (
        f"Ping {target} 可达（丢包 {loss_pct:.0f}%，平均 {rtt.get('avg_ms', '-')} ms）"
        if reachable
        else f"Ping {target} 不可达或超时"
    )
    result = {
        "tool": "ping",
        "target": target,
        "reachable": reachable,
        "transmitted": transmitted,
        "received": received,
        "loss_pct": loss_pct,
        "rtt": rtt,
        "raw": raw,
    }
    return target, {"count": count, "timeout": timeout}, summary, result


def _run_dns(data):
    target = validate_host(data.get("target"))
    rr_type = choice(str(data.get("rr_type", "A")).upper(), DNS_TYPES)
    nameserver = str(data.get("nameserver", "") or "").strip()
    resolver = dns.resolver.Resolver(configure=True)
    resolver.timeout = 3.0
    resolver.lifetime = 4.0
    if nameserver:
        try:
            ipaddress.ip_address(nameserver)
        except ValueError:
            abort(400, "自定义 DNS 服务器必须是合法 IP")
        resolver.nameservers = [nameserver]

    t0 = time.monotonic()
    records = []
    ttl = None
    error = ""
    try:
        ans = resolver.resolve(target, rr_type)
        ttl = ans.rrset.ttl if ans.rrset else None
        for rdata in ans:
            records.append(str(rdata).strip('"'))
    except dns.exception.DNSException as e:
        error = str(e)
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    summary = f"DNS {rr_type} {target} 返回 {len(records)} 条记录" if not error else f"DNS {rr_type} {target} 查询无结果"
    result = {
        "tool": "dns",
        "target": target,
        "rr_type": rr_type,
        "nameserver": nameserver or (resolver.nameservers[0] if resolver.nameservers else ""),
        "ttl": ttl,
        "records": records,
        "elapsed_ms": elapsed_ms,
        "error": error,
    }
    return target, {"rr_type": rr_type, "nameserver": nameserver}, summary, result


def _run_tcp(data):
    target = validate_host(data.get("target"))
    try:
        port = int(data.get("port"))
    except (TypeError, ValueError):
        abort(400, "端口必须是 1-65535 之间的整数")
    if not 1 <= port <= 65535:
        abort(400, "端口必须是 1-65535 之间的整数")
    try:
        timeout = float(data.get("timeout", 3.0))
    except (TypeError, ValueError):
        timeout = 3.0
    timeout = max(0.5, min(timeout, 8.0))

    t0 = time.monotonic()
    reachable = False
    banner = ""
    error = ""
    try:
        with socket.create_connection((target, port), timeout=timeout) as sock:
            reachable = True
            sock.settimeout(1.2)
            try:
                raw_b = sock.recv(256)
                if raw_b:
                    banner = raw_b.decode("utf-8", errors="replace").strip()[:240]
            except OSError:
                pass
    except OSError as e:
        error = str(e)
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    summary = f"TCP {target}:{port} {'可达' if reachable else '不可达'}（{elapsed_ms} ms）"
    result = {
        "tool": "tcp",
        "target": target,
        "port": port,
        "reachable": reachable,
        "latency_ms": elapsed_ms,
        "banner": banner,
        "error": error,
    }
    return f"{target}:{port}", {"port": port, "timeout": timeout}, summary, result


def _run_http(data):
    url = validate_http_url(data.get("url") or data.get("target"))
    http_method = choice(str(data.get("method", "GET")).upper(), ["GET", "HEAD"])
    verify_tls = bool(data.get("verify_tls", True))
    parsed = urlparse(url)
    t0 = time.monotonic()
    redirects = []
    headers = {}
    status_code = None
    final_url = url
    error = ""
    tls_info = None
    try:
        resp = requests.request(
            http_method,
            url,
            timeout=6,
            allow_redirects=True,
            verify=verify_tls,
            stream=True,
            headers={"User-Agent": "NetKit/1.0 NetworkTool"},
        )
        status_code = resp.status_code
        final_url = resp.url
        redirects = [{"url": r.url, "status_code": r.status_code} for r in resp.history]
        headers = mask_headers(resp.headers)
        resp.close()
    except requests.RequestException as e:
        error = str(e)
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)

    if parsed.scheme == "https" or final_url.startswith("https://"):
        fp = urlparse(final_url if final_url.startswith("https://") else url)
        tls_info = fetch_tls_cert(fp.hostname, fp.port or 443, timeout=4)

    summary = f"HTTP {http_method} {url} 状态 {status_code}" if status_code is not None else f"HTTP 探测失败：{url}"
    result = {
        "tool": "http",
        "url": url,
        "final_url": final_url,
        "method": http_method,
        "status_code": status_code,
        "elapsed_ms": elapsed_ms,
        "redirects": redirects,
        "headers": headers,
        "tls": tls_info,
        "error": error,
    }
    return url, {"method": http_method}, summary, result


def _run_local_ports():
    listeners = []
    raw, err = read_command(["ss", "-tuln"], timeout=4)
    if not err and raw:
        for line in raw.splitlines()[1:]:
            parts = line.split()
            if len(parts) < 5:
                continue
            proto = parts[0].upper()
            state = parts[1]
            local = parts[4]
            if ":" in local:
                addr, port_s = local.rsplit(":", 1)
                listeners.append({
                    "protocol": proto,
                    "state": state,
                    "address": addr,
                    "port": int(port_s) if port_s.isdigit() else port_s,
                })
    else:
        try:
            for c in psutil.net_connections(kind="inet"):
                if c.status == psutil.CONN_LISTEN or c.type == socket.SOCK_DGRAM:
                    proto = "TCP" if c.type == socket.SOCK_STREAM else "UDP"
                    listeners.append({
                        "protocol": proto,
                        "state": c.status or "OPEN",
                        "address": c.laddr.ip if c.laddr else "",
                        "port": c.laddr.port if c.laddr else "",
                    })
        except psutil.Error as e:
            err = str(e)
    summary = f"本机共发现 {len(listeners)} 个监听端口"
    result = {"tool": "local_ports", "listeners": listeners, "raw": raw, "error": err}
    return "localhost", {}, summary, result


def run_tool(data):
    tool = choice(data.get("tool"), ["ping", "dns", "tcp", "http", "local_ports"])
    if tool == "ping":
        target, params, summary, result = _run_ping(data)
    elif tool == "dns":
        target, params, summary, result = _run_dns(data)
    elif tool == "tcp":
        target, params, summary, result = _run_tcp(data)
    elif tool == "http":
        target, params, summary, result = _run_http(data)
    else:
        target, params, summary, result = _run_local_ports()

    result["task_id"] = scan_store.save_task("nettool", target, {"tool": tool, **params}, summary, result)
    result["summary"] = summary
    return result
