import ipaddress
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor

import dns.exception
import dns.resolver
import requests
from flask import abort, g

from app.models.db import execute, one, query
from app.services import scan_store
from app.services.asset_service import address, find
from app.utils.check import choice, field

BUILTIN_SUBDOMAINS = [
    "www", "mail", "webmail", "smtp", "pop", "imap", "ftp", "sftp", "ssh", "vpn",
    "ssl", "ns", "ns1", "ns2", "dns", "api", "app", "m", "mobile", "dev",
    "test", "qa", "stage", "staging", "uat", "prod", "beta", "alpha", "demo", "lab",
    "admin", "manage", "manager", "console", "panel", "portal", "dashboard", "oa", "erp", "crm",
    "hr", "finance", "pay", "shop", "store", "mall", "blog", "news", "forum", "bbs",
    "wiki", "docs", "doc", "help", "support", "service", "status", "monitor", "grafana", "prometheus",
    "zabbix", "kibana", "log", "logs", "elk", "sentry", "git", "gitlab", "gitea", "svn",
    "ci", "cd", "jenkins", "build", "nexus", "harbor", "registry", "docker", "k8s", "rancher",
    "auth", "sso", "login", "cas", "oauth", "ldap", "ad", "id", "iam", "account",
    "cdn", "static", "assets", "img", "image", "images", "media", "video", "file", "files",
    "upload", "download", "dl", "storage", "oss", "s3", "minio", "nas", "backup", "bak",
    "db", "mysql", "redis", "mongo", "pg", "sql", "phpmyadmin", "pma", "mq", "kafka",
    "proxy", "gateway", "gw", "lb", "edge", "waf", "fw", "router", "switch", "wifi",
    "wlan", "campus", "edu", "library", "lib", "jw", "jwgl", "course", "lms", "exam",
    "stu", "student", "teacher", "faculty", "alumni", "cloud", "ai", "llm", "chat", "search",
    "ws", "wss", "socket", "rpc", "grpc", "internal", "intranet", "extranet", "office", "home",
    "mirror", "mirrors", "repo", "apt", "yum", "npm", "pypi", "ntp", "time", "remote",
]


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
    saved = one(
        """SELECT new_values FROM dns_changes
           WHERE asset_id=%s AND domain=%s AND rr_type=%s AND state='已通过'
           ORDER BY id DESC LIMIT 1""",
        key,
    )
    old = saved["new_values"] if saved else "[]"
    pending = one(
        """SELECT id,new_values FROM dns_changes
           WHERE asset_id=%s AND domain=%s AND rr_type=%s AND state='待审核'""",
        key,
    )
    if pending:
        if pending["new_values"] == new:
            return {"id": pending["id"], "state": "待审核"}
        execute("UPDATE dns_changes SET state='已过期' WHERE id=%s", (pending["id"],))
    if old == new:
        return {"state": "无变化"}
    change_id = execute(
        """INSERT INTO dns_changes(asset_id,domain,rr_type,old_values,new_values,source)
           VALUES(%s,%s,%s,%s,%s,%s)""",
        key + (old, new, source),
    )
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
    execute(
        """UPDATE dns_changes SET state=%s,reviewer=%s,reviewed_at=NOW() WHERE id=%s""",
        (state, g.user["username"], change_id),
    )
    return {"id": change_id, "state": state}


def graph():
    nodes = {}
    edges = []
    for row in query("SELECT id,asset_no,name,ip,room,status,importance FROM assets WHERE deleted_at IS NULL"):
        key = "asset:" + str(row["id"])
        nodes[key] = {
            "id": key,
            "name": row["asset_no"],
            "kind": "asset",
            "asset_id": row["id"],
            "asset_name": row["name"],
            "room": row["room"],
            "status": row["status"],
            "importance": row["importance"],
        }
        if row["ip"]:
            ip = "ip:" + row["ip"]
            nodes.setdefault(ip, {"id": ip, "name": row["ip"], "kind": "ip"})
            edges.append({"source": key, "target": ip, "type": "IP"})

    # 同一设备同一组记录，只取最后一次审核通过的版本。
    rows = query(
        """SELECT d.* FROM dns_changes d JOIN assets a ON a.id=d.asset_id
           WHERE a.deleted_at IS NULL AND d.id IN
           (SELECT MAX(id) FROM dns_changes WHERE state='已通过'
            GROUP BY asset_id,domain,rr_type)"""
    )
    for row in rows:
        targets = json.loads(row["new_values"])
        if not targets:
            continue
        name = "domain:" + row["domain"]
        nodes.setdefault(name, {"id": name, "name": row["domain"], "kind": "domain"})
        edges.append({"source": "asset:" + str(row["asset_id"]), "target": name, "type": "域名"})
        prefix = "ip:" if row["rr_type"] in ("A", "AAAA") else "domain:"
        target_kind = "ip" if row["rr_type"] in ("A", "AAAA") else "domain"
        for value in targets:
            key = prefix + value
            nodes.setdefault(key, {"id": key, "name": value, "kind": target_kind})
            edges.append({"source": name, "target": key, "type": row["rr_type"]})

    # 开放端口/服务关联
    svc_rows = query(
        """SELECT s.asset_id,s.protocol,s.port,s.service,s.result
           FROM services s JOIN assets a ON a.id=s.asset_id
           WHERE a.deleted_at IS NULL ORDER BY s.asset_id,s.port"""
    )
    for s in svc_rows:
        label = f"{s['protocol']}/{s['port']}" + (f" {s['service']}" if s["service"] else "")
        key = f"svc:{s['protocol']}/{s['port']}:{s['service'] or 'unknown'}"
        nodes.setdefault(key, {"id": key, "name": label, "kind": "service", "result": s["result"]})
        edges.append({
            "source": "asset:" + str(s["asset_id"]),
            "target": key,
            "type": "服务",
            "result": s["result"],
        })

    # Web 指纹站点关联（按设备+站点取最新一条）
    web_rows = query(
        """SELECT w.asset_id,w.site,w.detected,w.confirmed,w.result
           FROM web_history w JOIN assets a ON a.id=w.asset_id
           WHERE a.deleted_at IS NULL AND w.id IN
           (SELECT MAX(id) FROM web_history GROUP BY asset_id,site)"""
    )
    for w in web_rows:
        comp = w["confirmed"] or w["detected"] or w["result"]
        label = w["site"] + (f" · {comp[:40]}" if comp else "")
        key = f"web:{w['asset_id']}:{w['site']}"
        nodes[key] = {"id": key, "name": label, "kind": "web", "site": w["site"], "result": w["result"]}
        edges.append({"source": "asset:" + str(w["asset_id"]), "target": key, "type": "Web", "result": w["result"]})

    return {"nodes": list(nodes.values()), "edges": edges}


def _make_resolver(nameserver="", timeout=2.0):
    resolver = dns.resolver.Resolver(configure=True)
    resolver.timeout = timeout
    resolver.lifetime = timeout + 0.5
    if nameserver:
        try:
            ipaddress.ip_address(nameserver)
        except ValueError:
            abort(400, "自定义 DNS 服务器必须是合法 IP")
        resolver.nameservers = [nameserver]
    return resolver


def _resolve_records(fqdn, nameserver="", timeout=2.0):
    resolver = _make_resolver(nameserver=nameserver, timeout=timeout)
    a_list, aaaa_list, cname_list = [], [], []
    for rr in ("CNAME", "A", "AAAA"):
        try:
            ans = resolver.resolve(fqdn, rr)
            for rdata in ans:
                val = str(rdata).rstrip(".")
                if rr == "CNAME":
                    cname_list.append(val)
                elif rr == "A":
                    a_list.append(val)
                else:
                    aaaa_list.append(val)
        except dns.exception.DNSException:
            continue
    return a_list, aaaa_list, cname_list


def _clean_words(raw_words, limit=300):
    if not raw_words:
        return []
    if isinstance(raw_words, str):
        tokens = re.split(r"[\s,;]+", raw_words.strip())
    elif isinstance(raw_words, list):
        tokens = [str(x).strip() for x in raw_words]
    else:
        abort(400, "custom_words 格式应为字符串或列表")
    cleaned = []
    seen = set()
    for t in tokens:
        w = t.lower().strip(".")
        if not w:
            continue
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", w):
            continue
        if w not in seen:
            seen.add(w)
            cleaned.append(w)
            if len(cleaned) >= limit:
                break
    return cleaned


def _fetch_crtsh(root_domain):
    found = set()
    error = ""
    try:
        resp = requests.get(
            "https://crt.sh/",
            params={"q": f"%.{root_domain}", "output": "json"},
            timeout=5,
            headers={"User-Agent": "NetKit/1.0 SubdomainDiscovery"},
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, list):
                suffix = "." + root_domain
                for row in data[:500]:
                    nv = str(row.get("name_value", ""))
                    for line in nv.splitlines():
                        name = line.strip().lower().lstrip("*.").rstrip(".")
                        if name == root_domain or name.endswith(suffix):
                            found.add(name)
        else:
            error = f"crt.sh 返回状态 {resp.status_code}"
    except (requests.RequestException, ValueError) as e:
        error = str(e)
    return sorted(found)[:200], error


def discover(data):
    root_domain = domain_name(data.get("domain"))
    use_builtin = bool(data.get("use_builtin", True))
    use_crtsh = bool(data.get("use_crtsh", False))
    nameserver = str(data.get("nameserver", "") or "").strip()
    try:
        timeout = float(data.get("timeout", 1.8))
    except (TypeError, ValueError):
        timeout = 1.8
    timeout = max(0.8, min(timeout, 5.0))
    if nameserver:
        _make_resolver(nameserver=nameserver, timeout=timeout)

    custom_list = _clean_words(data.get("custom_words"), limit=300)
    candidates = {}
    if use_builtin:
        for w in BUILTIN_SUBDOMAINS:
            candidates[f"{w}.{root_domain}"] = "内置字典"
    for w in custom_list:
        fqdn = f"{w}.{root_domain}"
        candidates[fqdn] = "自定义字典" if fqdn not in candidates else candidates[fqdn]

    t0 = time.monotonic()
    crtsh_error = ""
    if use_crtsh:
        passive, crtsh_error = _fetch_crtsh(root_domain)
        for fqdn in passive:
            if fqdn not in candidates:
                candidates[fqdn] = "crt.sh"

    if not candidates:
        abort(400, "请至少启用内置字典、填写自定义前缀或开启 crt.sh")

    # 泛解析检测：随机探测两个不可能存在的子域名
    wildcard_ips = set()
    for _ in range(2):
        rand_label = "nk-wc-" + os.urandom(6).hex()
        wa, waaaa, _ = _resolve_records(f"{rand_label}.{root_domain}", nameserver=nameserver, timeout=timeout)
        wildcard_ips.update(wa)
        wildcard_ips.update(waaaa)

    def probe_fqdn(item):
        fqdn, source = item
        a_list, aaaa_list, cname_list = _resolve_records(fqdn, nameserver=nameserver, timeout=timeout)
        if not (a_list or aaaa_list or cname_list):
            return None
        all_ips = set(a_list + aaaa_list)
        if wildcard_ips and all_ips and all_ips.issubset(wildcard_ips) and not cname_list:
            return None
        return {
            "subdomain": fqdn,
            "a": a_list,
            "aaaa": aaaa_list,
            "cname": cname_list,
            "source": source,
        }

    items = list(candidates.items())
    workers = min(32, max(1, len(items)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = [r for r in pool.map(probe_fqdn, items) if r is not None]
    results.sort(key=lambda x: x["subdomain"])
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)

    asset_rows = query("SELECT id,asset_no,name,ip FROM assets WHERE deleted_at IS NULL AND ip<>''")
    ip_to_asset = {}
    for row in asset_rows:
        ip_to_asset.setdefault(row["ip"], row)

    for r in results:
        matched = None
        for ip in r["a"] + r["aaaa"]:
            if ip in ip_to_asset:
                matched = ip_to_asset[ip]
                break
        if matched:
            r["asset_id"] = matched["id"]
            r["asset_no"] = matched["asset_no"]
            r["asset_name"] = matched["name"]
        else:
            r["asset_id"] = None

    summary = f"探测 {len(items)} 个候选子域，发现 {len(results)} 个有效记录" + (
        "（检测到泛解析，已过滤）" if wildcard_ips else ""
    )
    payload = {
        "domain": root_domain,
        "tested_count": len(items),
        "found_count": len(results),
        "wildcard_detected": bool(wildcard_ips),
        "wildcard_ips": sorted(wildcard_ips),
        "crtsh_error": crtsh_error,
        "elapsed_ms": elapsed_ms,
        "subdomains": results,
    }
    payload["task_id"] = scan_store.save_task(
        "subdomain",
        root_domain,
        {"use_builtin": use_builtin, "use_crtsh": use_crtsh, "custom_count": len(custom_list)},
        summary,
        payload,
    )
    payload["summary"] = summary
    return payload
