import base64
import hashlib
import re
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from flask import abort, g

from app.models.db import execute
from app.services import scan_store
from app.services.domain_service import domain_name
from app.services.network_service import fetch_tls_cert, mask_headers, validate_http_url
from app.utils.check import field

# 常见 Web 服务器、框架、CMS、中间件、前端与安全产品指纹规则
FINGERPRINT_RULES = [
    {"name": "Nginx", "category": "Web服务器", "header": ("server", r"nginx(?:/([\d.]+))?")},
    {"name": "Apache", "category": "Web服务器", "header": ("server", r"apache(?:/([\d.]+))?")},
    {"name": "IIS", "category": "Web服务器", "header": ("server", r"microsoft-iis(?:/([\d.]+))?")},
    {"name": "OpenResty", "category": "Web服务器", "header": ("server", r"openresty(?:/([\d.]+))?")},
    {"name": "Caddy", "category": "Web服务器", "header": ("server", r"caddy")},
    {"name": "Tomcat", "category": "应用服务器", "header": ("server", r"coyote|tomcat"), "body": r"apache tomcat(?:/([\d.]+))?"},
    {"name": "Jetty", "category": "应用服务器", "header": ("server", r"jetty(?:\(([\d.]+))?")},
    {"name": "Gunicorn", "category": "WSGI服务器", "header": ("server", r"gunicorn(?:/([\d.]+))?")},
    {"name": "Werkzeug/Flask", "category": "Web框架", "header": ("server", r"werkzeug(?:/([\d.]+))?")},
    {"name": "Uvicorn/FastAPI", "category": "Web框架", "header": ("server", r"uvicorn")},
    {"name": "Express", "category": "Web框架", "header": ("x-powered-by", r"express")},
    {"name": "PHP", "category": "开发语言", "header": ("x-powered-by", r"php(?:/([\d.]+))?"), "cookie": r"^phpsessid$"},
    {"name": "ASP.NET", "category": "Web框架", "header": ("x-powered-by", r"asp\.net"), "cookie": r"^asp\.net_sessionid$"},
    {"name": "Spring Boot", "category": "Web框架", "body": r"whitelabel error page", "cookie": r"^jsessionid$"},
    {"name": "Django", "category": "Web框架", "cookie": r"^csrftoken$", "body": r"csrfmiddlewaretoken"},
    {"name": "Laravel", "category": "Web框架", "cookie": r"^laravel_session$"},
    {"name": "ThinkPHP", "category": "Web框架", "header": ("x-powered-by", r"thinkphp"), "cookie": r"^thinkphp"},
    {"name": "Shiro", "category": "安全框架", "cookie": r"^rememberme$"},
    {"name": "WordPress", "category": "CMS", "body": r"wp-content|wp-includes|generator\"[^>]*wordpress"},
    {"name": "Drupal", "category": "CMS", "header": ("x-generator", r"drupal"), "body": r"drupal\.settings"},
    {"name": "Joomla", "category": "CMS", "body": r"generator\"[^>]*joomla"},
    {"name": "Discuz!", "category": "CMS", "body": r"discuz!|powered by discuz"},
    {"name": "Typecho", "category": "CMS", "body": r"generator\"[^>]*typecho"},
    {"name": "Hexo", "category": "静态站点", "body": r"generator\"[^>]*hexo"},
    {"name": "Hugo", "category": "静态站点", "body": r"generator\"[^>]*hugo"},
    {"name": "DedeCMS", "category": "CMS", "body": r"dedecms|powered by dedecms"},
    {"name": "RuoYi", "category": "管理系统", "body": r"ruoyi|若依管理系统", "title": r"若依|ruoyi"},
    {"name": "WebLogic", "category": "中间件", "body": r"weblogic server", "title": r"weblogic"},
    {"name": "Vue.js", "category": "前端框架", "body": r"data-v-[0-9a-f]{6,}|__vue__|vue\.runtime|vue\.min\.js"},
    {"name": "React", "category": "前端框架", "body": r"data-reactroot|__react_devtools|react-dom"},
    {"name": "Angular", "category": "前端框架", "body": r"ng-version=|angular\.min\.js"},
    {"name": "Next.js", "category": "前端框架", "header": ("x-powered-by", r"next\.js"), "body": r"__next_data__|/_next/static"},
    {"name": "Nuxt.js", "category": "前端框架", "body": r"__nuxt__|/_nuxt/"},
    {"name": "Bootstrap", "category": "UI框架", "body": r"bootstrap(?:\.min)?\.(?:css|js)"},
    {"name": "jQuery", "category": "前端库", "body": r"jquery(?:-[\d.]+)?(?:\.min)?\.js"},
    {"name": "Element UI", "category": "UI框架", "body": r"element-ui|el-button|el-table"},
    {"name": "Layui", "category": "UI框架", "body": r"layui(?:\.min)?\.(?:css|js)"},
    {"name": "Grafana", "category": "监控运维", "title": r"grafana", "body": r"grafana_user|window\.grafanabootdata"},
    {"name": "Prometheus", "category": "监控运维", "title": r"prometheus", "body": r"prometheus time series"},
    {"name": "Kibana", "category": "监控运维", "header": ("kbn-name", r".+"), "title": r"kibana"},
    {"name": "Zabbix", "category": "监控运维", "title": r"zabbix", "cookie": r"^zbx_session"},
    {"name": "Jenkins", "category": "DevOps", "header": ("x-jenkins", r"([\d.]+)"), "title": r"jenkins"},
    {"name": "GitLab", "category": "DevOps", "cookie": r"^_gitlab_session$", "title": r"gitlab"},
    {"name": "Gitea", "category": "DevOps", "cookie": r"^i_like_gitea$", "body": r"powered by gitea"},
    {"name": "Harbor", "category": "DevOps", "title": r"harbor", "cookie": r"^harbor"},
    {"name": "phpMyAdmin", "category": "数据库管理", "title": r"phpmyadmin", "cookie": r"^phpmyadmin"},
    {"name": "MinIO", "category": "对象存储", "header": ("server", r"minio"), "title": r"minio console"},
    {"name": "Swagger UI", "category": "API文档", "title": r"swagger ui", "body": r"swagger-ui-bundle"},
    {"name": "Cloudflare", "category": "CDN/WAF", "header": ("server", r"cloudflare"), "cookie": r"^__cf_bm$|^cf_clearance$"},
    {"name": "Aliyun ESA/WAF", "category": "CDN/WAF", "header": ("server", r"tengine|esa"), "cookie": r"^acw_tc$"},
    {"name": "OpenAPI/NetKit", "category": "业务系统", "title": r"netkit", "body": r"netkit"},
]

SECURITY_HEADERS = [
    ("content-security-policy", "CSP 内容安全策略"),
    ("strict-transport-security", "HSTS 强制 HTTPS"),
    ("x-frame-options", "X-Frame-Options 防点击劫持"),
    ("x-content-type-options", "X-Content-Type-Options 防 MIME 嗅探"),
    ("referrer-policy", "Referrer-Policy 来源策略"),
]


def _mmh3_32(data, seed=0):
    """纯 Python 实现 MurmurHash3 32-bit（与 Shodan/FOFA Favicon Hash 兼容）。"""
    c1, c2 = 0xCC9E2D51, 0x1B873593
    length = len(data)
    h1 = seed & 0xFFFFFFFF
    rounded_end = length & ~0x3

    for i in range(0, rounded_end, 4):
        k1 = data[i] | (data[i + 1] << 8) | (data[i + 2] << 16) | (data[i + 3] << 24)
        k1 = (k1 * c1) & 0xFFFFFFFF
        k1 = ((k1 << 15) | (k1 >> 17)) & 0xFFFFFFFF
        k1 = (k1 * c2) & 0xFFFFFFFF
        h1 ^= k1
        h1 = ((h1 << 13) | (h1 >> 19)) & 0xFFFFFFFF
        h1 = (h1 * 5 + 0xE6546B64) & 0xFFFFFFFF

    k1 = 0
    tail = length & 3
    if tail == 3:
        k1 ^= data[rounded_end + 2] << 16
    if tail >= 2:
        k1 ^= data[rounded_end + 1] << 8
    if tail >= 1:
        k1 ^= data[rounded_end]
        k1 = (k1 * c1) & 0xFFFFFFFF
        k1 = ((k1 << 15) | (k1 >> 17)) & 0xFFFFFFFF
        k1 = (k1 * c2) & 0xFFFFFFFF
        h1 ^= k1

    h1 ^= length
    h1 ^= (h1 >> 16)
    h1 = (h1 * 0x85EBCA6B) & 0xFFFFFFFF
    h1 ^= (h1 >> 13)
    h1 = (h1 * 0xC2B2AE35) & 0xFFFFFFFF
    h1 ^= (h1 >> 16)
    if h1 >= 0x80000000:
        h1 -= 0x100000000
    return h1


def _extract_cookie_names(raw_set_cookie):
    names = []
    if not raw_set_cookie:
        return names
    for part in str(raw_set_cookie).split(","):
        m = re.match(r"\s*([^=;\s]+)=", part)
        if m:
            names.append(m.group(1))
    return sorted(set(names))


def _match_rules(headers_lower, cookie_names, title, html_text, generator):
    hits = []
    body_low = html_text.lower()
    title_low = title.lower()
    cookies_low = [c.lower() for c in cookie_names]

    for rule in FINGERPRINT_RULES:
        evidence = []
        version = ""
        if "header" in rule:
            hk, pat = rule["header"]
            val = headers_lower.get(hk, "")
            if val:
                m = re.search(pat, val, re.I)
                if m:
                    evidence.append(f"Header {hk}: {val[:60]}")
                    if m.lastindex and m.group(1):
                        version = m.group(1)
        if "cookie" in rule:
            pat = rule["cookie"]
            for cn in cookies_low:
                if re.search(pat, cn, re.I):
                    evidence.append(f"Cookie: {cn}")
                    break
        if "title" in rule and title_low:
            m = re.search(rule["title"], title_low, re.I)
            if m:
                evidence.append(f"Title 匹配: {title[:50]}")
        if "body" in rule and body_low:
            m = re.search(rule["body"], body_low, re.I)
            if m:
                evidence.append(f"HTML 匹配: {m.group(0)[:50]}")
                if not version and m.lastindex and m.group(1):
                    version = m.group(1)

        if evidence:
            hits.append({
                "name": rule["name"],
                "category": rule["category"],
                "version": version,
                "evidence": "; ".join(evidence),
            })

    if generator and not any(generator.lower() in h["name"].lower() for h in hits):
        hits.append({
            "name": generator[:60],
            "category": "Meta Generator",
            "version": "",
            "evidence": f"meta generator: {generator[:80]}",
        })
    return hits


def save(asset_id, data):
    site = domain_name(data.get("site"))
    headers = data.get("headers", {})
    if not isinstance(headers, dict) or len(headers) > 100:
        abort(400, "headers 要按名称和值填写")
    hints = []
    for key, value in headers.items():
        if key.lower() in ("server", "x-powered-by"):
            value = field(headers, key, 120, "")
            if value:
                hints.append(value)

    # 只看传入的页面片段，不访问站点，也不保存原始网页和 Cookie。
    html_text = field(data, "html", 200000, "")
    soup = BeautifulSoup(html_text, "html.parser")
    for tag in soup.find_all("meta"):
        if tag.get("name", "").lower() == "generator":
            value = tag.get("content", "").strip()
            if value:
                hints.append(value[:120])
                break
    detected = " / ".join(sorted(set(hints)))
    if len(detected) > 512:
        abort(400, "组件信息过长")
    confirmed = field(data, "confirmed", 160, "")
    if confirmed:
        result = "人工确认"
    elif detected:
        result = "部分识别"
    else:
        result = "未识别"
    execute(
        """INSERT INTO web_history(asset_id,site,detected,confirmed,result,operator)
           VALUES(%s,%s,%s,%s,%s,%s)""",
        (asset_id, site, detected, confirmed, result, g.user["username"]),
    )
    return {"site": site, "detected": detected, "confirmed": confirmed, "result": result}


def _fetch_favicon(base_url, soup, verify_tls):
    fav_url = urljoin(base_url, "/favicon.ico")
    if soup:
        for link in soup.find_all("link"):
            rel = " ".join(link.get("rel", [])).lower()
            if "icon" in rel and link.get("href"):
                fav_url = urljoin(base_url, link["href"].strip())
                break
    try:
        resp = requests.get(
            fav_url,
            timeout=4,
            verify=verify_tls,
            stream=True,
            headers={"User-Agent": "NetKit/1.0 Fingerprint"},
        )
        if resp.status_code != 200:
            resp.close()
            return None
        content = resp.raw.read(131072, decode_content=True)
        resp.close()
        if not content:
            return None
        b64 = base64.encodebytes(content)
        return {
            "url": fav_url,
            "md5": hashlib.md5(content).hexdigest(),
            "mmh3": _mmh3_32(b64),
            "size": len(content),
        }
    except requests.RequestException:
        return None


def probe(data):
    raw_url = field(data, "url", 500)
    verify_tls = bool(data.get("verify_tls", True))
    use_ai = bool(data.get("use_ai", False))
    save_to_asset = bool(data.get("save_to_asset", False))
    asset_id = data.get("asset_id")
    if asset_id is not None and str(asset_id) != "":
        asset_id = int(asset_id)
    else:
        asset_id = None

    candidates = [raw_url] if raw_url.startswith(("http://", "https://")) else [f"https://{raw_url}", f"http://{raw_url}"]
    resp = None
    last_err = ""
    target_url = ""
    t0 = time.monotonic()
    for cand in candidates:
        cand = validate_http_url(cand)
        try:
            resp = requests.get(
                cand,
                timeout=8,
                allow_redirects=True,
                verify=verify_tls,
                stream=True,
                headers={"User-Agent": "Mozilla/5.0 (compatible; NetKit/1.0 Fingerprint)"},
            )
            target_url = cand
            break
        except requests.RequestException as e:
            last_err = str(e)
            continue

    if resp is None:
        abort(502, f"目标站点连接失败：{last_err}")

    try:
        chunks = []
        total = 0
        limit = 512 * 1024
        for chunk in resp.iter_content(chunk_size=16384):
            chunks.append(chunk)
            total += len(chunk)
            if total >= limit:
                break
        raw_bytes = b"".join(chunks)[:limit]
        encoding = resp.encoding or resp.apparent_encoding or "utf-8"
        html_text = raw_bytes.decode(encoding, errors="replace")
    finally:
        resp.close()

    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    final_url = resp.url
    parsed_final = urlparse(final_url)
    site_host = (parsed_final.hostname or "").lower()
    headers_masked = mask_headers(resp.headers)
    headers_lower = {k.lower(): str(v) for k, v in resp.headers.items()}
    cookie_names = _extract_cookie_names(resp.headers.get("Set-Cookie", ""))

    soup = BeautifulSoup(html_text, "html.parser")
    title = soup.title.string.strip()[:160] if soup.title and soup.title.string else ""
    generator = ""
    for tag in soup.find_all("meta"):
        if tag.get("name", "").lower() == "generator":
            generator = tag.get("content", "").strip()[:160]
            break

    assets_clues = []
    for tag in soup.find_all(["script", "link"]):
        src = tag.get("src") or (tag.get("href") if "stylesheet" in " ".join(tag.get("rel", [])).lower() else None)
        if src:
            assets_clues.append(src[:160])
            if len(assets_clues) >= 20:
                break

    sec_checks = []
    for hk, label in SECURITY_HEADERS:
        present = hk in headers_lower
        sec_checks.append({
            "header": hk,
            "label": label,
            "present": present,
            "value": headers_lower.get(hk, "")[:160],
        })

    tls_info = fetch_tls_cert(parsed_final.hostname, parsed_final.port or 443, timeout=4) if parsed_final.scheme == "https" else None
    favicon = _fetch_favicon(final_url, soup, verify_tls)
    fingerprints = _match_rules(headers_lower, cookie_names, title, html_text, generator)
    detected_summary = " / ".join(
        sorted({f["name"] + (" " + f["version"] if f["version"] else "") for f in fingerprints})
    )[:512]

    payload = {
        "url": target_url,
        "final_url": final_url,
        "site": site_host,
        "status_code": resp.status_code,
        "elapsed_ms": elapsed_ms,
        "redirects": [{"url": r.url, "status_code": r.status_code} for r in resp.history],
        "title": title,
        "generator": generator,
        "headers": headers_masked,
        "cookie_names": cookie_names,
        "security_headers": sec_checks,
        "asset_clues": assets_clues,
        "favicon": favicon,
        "tls": tls_info,
        "fingerprints": fingerprints,
        "detected": detected_summary,
        "ai_analysis": None,
    }

    if use_ai:
        from app.services import ai_service

        try:
            payload["ai_analysis"] = ai_service.analyze_fingerprint(payload)
        except Exception as e:
            payload["ai_analysis"] = {"error": str(e)}

    if save_to_asset and asset_id is not None:
        result_label = "部分识别" if detected_summary else "未识别"
        execute(
            """INSERT INTO web_history(asset_id,site,detected,confirmed,result,operator)
               VALUES(%s,%s,%s,%s,%s,%s)""",
            (asset_id, site_host[:253] or "unknown", detected_summary, "", result_label, g.user["username"]),
        )
        payload["saved_asset_id"] = asset_id

    summary = f"探测 {site_host}（{resp.status_code}），识别 {len(fingerprints)} 项组件"
    payload["task_id"] = scan_store.save_task(
        "web",
        final_url[:255],
        {"use_ai": use_ai, "asset_id": asset_id},
        summary,
        payload,
    )
    payload["summary"] = summary
    return payload
