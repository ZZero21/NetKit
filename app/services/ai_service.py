import json
import re
import time
from urllib.parse import urlparse

import requests
from cryptography.fernet import InvalidToken
from flask import abort, g

import config
from app.models.db import execute, one, query
from app.services import scan_store, statistics_service
from app.services.crypto_service import decrypt, encrypt, mask
from app.utils.check import choice, field


def _normalize_base_url(url):
    if not isinstance(url, str):
        abort(400, "API 地址必须是字符串")
    u = url.strip().rstrip("/")
    if not u:
        return ""
    if not u.startswith(("http://", "https://")):
        abort(400, "API 地址必须以 http:// 或 https:// 开头")
    parsed = urlparse(u)
    if not parsed.hostname:
        abort(400, "API 地址格式无效")
    for suffix in ("/chat/completions", "/models"):
        if u.lower().endswith(suffix):
            u = u[: -len(suffix)].rstrip("/")
    return u


def _safe_decrypt(token):
    if not token:
        return ""
    try:
        return decrypt(token)
    except InvalidToken:
        return ""


def get_config(include_secret=False):
    row = one("SELECT * FROM ai_config WHERE id=1")
    source = "db" if row else "env"
    if row:
        base_url = row["base_url"] or ""
        model = row["model"] or ""
        temperature = float(row["temperature"])
        timeout_sec = int(row["timeout_sec"])
        raw_key = _safe_decrypt(row["api_key"])
        updated_by = row["updated_by"] or ""
        updated_at = row["updated_at"]
    else:
        base_url = _normalize_base_url(config.LLM_BASE_URL) if config.LLM_BASE_URL else ""
        model = config.LLM_MODEL or ""
        temperature = 0.3
        timeout_sec = int(config.LLM_TIMEOUT or 60)
        raw_key = config.LLM_API_KEY or ""
        updated_by = ""
        updated_at = None

    result = {
        "base_url": base_url,
        "model": model,
        "temperature": temperature,
        "timeout_sec": timeout_sec,
        "has_api_key": bool(raw_key),
        "api_key_masked": mask(raw_key) if raw_key else "",
        "configured": bool(base_url and model),
        "source": source,
        "updated_by": updated_by,
        "updated_at": updated_at,
    }
    if include_secret:
        result["api_key"] = raw_key
    return result


def save_config(data):
    base_url = _normalize_base_url(data.get("base_url", ""))
    model = str(data.get("model", "") or "").strip()[:120]
    try:
        temperature = float(data.get("temperature", 0.3))
    except (TypeError, ValueError):
        abort(400, "temperature 必须是数字")
    if not 0 <= temperature <= 2:
        abort(400, "temperature 范围应在 0 到 2 之间")
    try:
        timeout_sec = int(data.get("timeout_sec", 60))
    except (TypeError, ValueError):
        abort(400, "timeout_sec 必须是整数")
    if not 5 <= timeout_sec <= 180:
        abort(400, "timeout_sec 范围应在 5 到 180 秒之间")

    existing = one("SELECT api_key FROM ai_config WHERE id=1")
    new_key = data.get("api_key")
    clear_key = bool(data.get("clear_api_key", False))
    if clear_key:
        enc_key = ""
    elif isinstance(new_key, str) and new_key.strip():
        enc_key = encrypt(new_key.strip())
    elif existing:
        enc_key = existing["api_key"]
    elif config.LLM_API_KEY:
        enc_key = encrypt(config.LLM_API_KEY)
    else:
        enc_key = ""

    operator = (g.get("user") or {}).get("username", "admin")
    execute(
        """INSERT INTO ai_config(id,base_url,api_key,model,temperature,timeout_sec,updated_by,updated_at)
           VALUES(1,%s,%s,%s,%s,%s,%s,NOW())
           ON DUPLICATE KEY UPDATE
           base_url=VALUES(base_url),
           api_key=VALUES(api_key),
           model=VALUES(model),
           temperature=VALUES(temperature),
           timeout_sec=VALUES(timeout_sec),
           updated_by=VALUES(updated_by),
           updated_at=NOW()""",
        (base_url, enc_key, model, round(temperature, 2), timeout_sec, operator),
    )
    return get_config(include_secret=False)


def _resolve_runtime_config(override=None):
    cfg = get_config(include_secret=True)
    if override and isinstance(override, dict):
        if override.get("base_url"):
            cfg["base_url"] = _normalize_base_url(override["base_url"])
        if override.get("model"):
            cfg["model"] = str(override["model"]).strip()[:120]
        if override.get("api_key") and str(override["api_key"]).strip():
            cfg["api_key"] = str(override["api_key"]).strip()
        if override.get("temperature") is not None:
            try:
                cfg["temperature"] = max(0.0, min(2.0, float(override["temperature"])))
            except (TypeError, ValueError):
                pass
        if override.get("timeout_sec") is not None:
            try:
                cfg["timeout_sec"] = max(5, min(180, int(override["timeout_sec"])))
            except (TypeError, ValueError):
                pass
    if not cfg["base_url"]:
        abort(400, "尚未配置大模型 API 地址，请先前往「AI 助手 → 模型配置」设置")
    return cfg


def _auth_headers(api_key):
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    return headers


def _extract_error(resp):
    try:
        body = resp.json()
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])[:240]
            if isinstance(err, str):
                return err[:240]
            if body.get("message"):
                return str(body["message"])[:240]
    except ValueError:
        pass
    return resp.text[:240] if resp.text else f"HTTP {resp.status_code}"


def list_models(override=None):
    cfg = _resolve_runtime_config(override)
    url = cfg["base_url"] + "/models"
    t0 = time.monotonic()
    try:
        resp = requests.get(url, headers=_auth_headers(cfg["api_key"]), timeout=min(cfg["timeout_sec"], 20))
    except requests.RequestException as e:
        abort(502, f"连接模型服务失败：{e}")
    if resp.status_code >= 400:
        abort(502, f"获取模型列表失败（{resp.status_code}）：{_extract_error(resp)}")
    try:
        data = resp.json()
    except ValueError:
        abort(502, "模型接口返回的不是有效 JSON")
    raw_list = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    models = sorted({str(item.get("id")) for item in raw_list if isinstance(item, dict) and item.get("id")})
    return {
        "base_url": cfg["base_url"],
        "models": models,
        "latency_ms": round((time.monotonic() - t0) * 1000, 2),
    }


def chat_completion(messages, override=None, temperature=None, max_tokens=None):
    cfg = _resolve_runtime_config(override)
    if not cfg["model"]:
        abort(400, "尚未配置模型名称，请先前往「AI 助手 → 模型配置」设置")
    url = cfg["base_url"] + "/chat/completions"
    body = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": cfg["temperature"] if temperature is None else temperature,
    }
    if max_tokens:
        body["max_tokens"] = int(max_tokens)

    t0 = time.monotonic()
    try:
        resp = requests.post(
            url,
            headers=_auth_headers(cfg["api_key"]),
            json=body,
            timeout=cfg["timeout_sec"],
        )
    except requests.Timeout:
        abort(504, f"大模型请求超时（{cfg['timeout_sec']} 秒）")
    except requests.RequestException as e:
        abort(502, f"连接大模型 API 失败：{e}")
    if resp.status_code >= 400:
        abort(502, f"大模型接口返回错误（{resp.status_code}）：{_extract_error(resp)}")
    try:
        data = resp.json()
    except ValueError:
        abort(502, "大模型接口返回的不是有效 JSON")
    choices = data.get("choices") or []
    if not choices:
        abort(502, "大模型返回结果缺少 choices 字段")
    msg = choices[0].get("message") or {}
    content = msg.get("content", "")
    if isinstance(content, list):
        content = "".join(str(p.get("text", "")) for p in content if isinstance(p, dict))
    return {
        "content": str(content).strip(),
        "model": data.get("model") or cfg["model"],
        "usage": data.get("usage") or {},
        "latency_ms": round((time.monotonic() - t0) * 1000, 2),
    }


def test_connection(override=None):
    res = chat_completion(
        [
            {"role": "system", "content": "你是一个连通性测试助手。"},
            {"role": "user", "content": "请简短回复：连接成功"},
        ],
        override=override,
        max_tokens=64,
    )
    return {
        "ok": True,
        "model": res["model"],
        "latency_ms": res["latency_ms"],
        "reply": res["content"][:200],
    }


def _extract_json_block(text):
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    raw = m.group(1).strip() if m else text.strip()
    try:
        return json.loads(raw)
    except ValueError:
        for opener, closer in (("[", "]"), ("{", "}")):
            s = raw.find(opener)
            e = raw.rfind(closer)
            if s != -1 and e > s:
                try:
                    return json.loads(raw[s : e + 1])
                except ValueError:
                    continue
    return None


def assist_discovery(data):
    mode = choice(data.get("mode", "analyze_scan"), ["subdomain_wordlist", "analyze_scan"])
    if mode == "subdomain_wordlist":
        domain = field(data, "domain", 253)
        scene = field(data, "scene", 300, "校园网与企业信息系统")
        messages = [
            {
                "role": "system",
                "content": (
                    "你是网络安全资产发现助手。请根据目标域名和业务场景，"
                    "推荐 30 到 60 个最可能存在且合法的子域名前缀（只输出前缀标签，不含根域名）。"
                    "请严格返回 JSON 数组，例如：[\"portal\",\"oa\",\"jwgl\",\"vpn\"]，不要多余解释。"
                ),
            },
            {
                "role": "user",
                "content": f"目标域名：{domain}\n业务场景：{scene}\n请生成子域名前缀 JSON 数组。",
            },
        ]
        res = chat_completion(messages, max_tokens=600)
        parsed = _extract_json_block(res["content"])
        words = []
        if isinstance(parsed, list):
            raw_items = parsed
        else:
            raw_items = re.split(r"[\s,;\"'\[\]]+", res["content"])
        seen = set()
        for item in raw_items:
            w = str(item).strip().lower().strip(".")
            if w.endswith("." + domain.lower()):
                w = w[: -(len(domain) + 1)]
            if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?", w) and w not in seen:
                seen.add(w)
                words.append(w)
                if len(words) >= 60:
                    break
        return {"mode": mode, "domain": domain, "words": words, "model": res["model"], "latency_ms": res["latency_ms"]}

    task_id = data.get("task_id")
    if task_id is not None and str(task_id) != "":
        task = scan_store.get_task(int(task_id))
        scan_summary = {
            "task_type": task["task_type"],
            "target": task["target"],
            "summary": task["summary"],
            "result": task["result"],
        }
    else:
        scan_summary = data.get("scan_data")
        if not isinstance(scan_summary, dict):
            abort(400, "请提供 task_id 或 scan_data")

    text_blob = json.dumps(scan_summary, ensure_ascii=False)[:8000]
    messages = [
        {
            "role": "system",
            "content": (
                "你是网络资产安全分析专家。请根据输入的扫描结果，用中文 Markdown 输出："
                "1) 资产分类与重要程度建议；2) 暴露面与高危风险点；3) 优先整改与核查建议。"
                "内容要精炼可执行，不要编造未出现的端口或漏洞。"
            ),
        },
        {"role": "user", "content": f"扫描数据：\n{text_blob}"},
    ]
    res = chat_completion(messages, max_tokens=1500)
    return {"mode": mode, "analysis": res["content"], "model": res["model"], "latency_ms": res["latency_ms"]}


def analyze_fingerprint(telemetry):
    if not isinstance(telemetry, dict):
        abort(400, "缺少 Web 探测特征数据")
    slim = {
        "url": telemetry.get("final_url") or telemetry.get("url"),
        "status_code": telemetry.get("status_code"),
        "title": telemetry.get("title"),
        "generator": telemetry.get("generator"),
        "headers": telemetry.get("headers"),
        "cookie_names": telemetry.get("cookie_names"),
        "security_headers": telemetry.get("security_headers"),
        "asset_clues": (telemetry.get("asset_clues") or [])[:20],
        "favicon": telemetry.get("favicon"),
        "tls": telemetry.get("tls"),
        "rule_hits": telemetry.get("fingerprints"),
    }
    messages = [
        {
            "role": "system",
            "content": (
                "你是资深 Web 指纹识别与安全工程师。根据提供的脱敏 HTTP/HTML 特征，"
                "推断可能的技术栈（Web 服务器、后端语言/框架、前端框架、CMS/中间件/网关），"
                "说明推断依据与可信度，并指出安全响应头或 TLS 配置的加固建议。"
                "请用简洁的中文 Markdown 回复。"
            ),
        },
        {"role": "user", "content": json.dumps(slim, ensure_ascii=False)[:7000]},
    ]
    res = chat_completion(messages, max_tokens=1200)
    return {"analysis": res["content"], "model": res["model"], "latency_ms": res["latency_ms"]}


def _ledger_context():
    stats = statistics_service.summary("30")
    assets = query(
        """SELECT id,asset_no,name,kind,ip,room,seat,importance,status
           FROM assets WHERE deleted_at IS NULL ORDER BY id DESC LIMIT 80"""
    )
    open_alerts = query(
        """SELECT e.id,a.asset_no,e.category,e.severity,e.message
           FROM alerts e JOIN assets a ON e.asset_id=a.id
           WHERE a.deleted_at IS NULL AND e.closed_at IS NULL
           ORDER BY e.id DESC LIMIT 40"""
    )
    pending_dns = query(
        """SELECT domain,rr_type,old_values,new_values,source
           FROM dns_changes WHERE state='待审核' ORDER BY id DESC LIMIT 20"""
    )
    return {
        "overview": {
            "total": stats["total"],
            "online_rate": stats["online_rate"],
            "status": stats["status"],
            "importance": stats["importance"],
            "open_alerts": stats["open_alerts"],
            "pending_dns": stats["pending"],
            "top_ports": stats["ports"],
            "web_fingerprints": stats["web_fingerprints"],
            "scan_counts": stats["scan_counts"],
        },
        "assets_sample_redacted": assets,
        "open_alerts": open_alerts,
        "pending_dns": pending_dns,
    }


def assist_ledger(data):
    mode = choice(data.get("mode", "chat"), ["chat", "extract_assets"])
    if mode == "chat":
        question = field(data, "question", 1500)
        ctx = _ledger_context()
        messages = [
            {
                "role": "system",
                "content": (
                    "你是 NetKit 网络资产台账智能管家。下面提供的是已脱敏的台账实时快照（不包含联系人隐私）。"
                    "请严格基于这些数据回答管理员关于资产盘点、风险排查、告警处置和整改优先级的问题，"
                    "使用中文 Markdown，条理清晰、直击重点。"
                ),
            },
            {
                "role": "user",
                "content": f"【台账快照】\n{json.dumps(ctx, ensure_ascii=False)[:9000]}\n\n【管理员提问】\n{question}",
            },
        ]
        res = chat_completion(messages, max_tokens=1600)
        return {"mode": mode, "answer": res["content"], "model": res["model"], "latency_ms": res["latency_ms"]}

    raw_text = field(data, "text", 8000)
    messages = [
        {
            "role": "system",
            "content": (
                "你是资产台账数据抽取助手。请将用户提供的文本或表格内容提取为 JSON 数组，"
                "每个元素仅包含字段：asset_no, name, kind, ip, room, seat, importance, contact。"
                "importance 只能是 '一般'、'重要' 或 '核心'；未知字段留空字符串。"
                "如果文本没有编号，可生成如 AUTO-01 的临时编号。只输出合法 JSON 数组，不要其他文字。"
            ),
        },
        {"role": "user", "content": raw_text},
    ]
    res = chat_completion(messages, max_tokens=1600)
    parsed = _extract_json_block(res["content"])
    if not isinstance(parsed, list):
        abort(502, "AI 未能返回有效的资产 JSON 数组，请优化输入描述后重试")
    items = []
    for i, item in enumerate(parsed[:100]):
        if not isinstance(item, dict):
            continue
        imp = str(item.get("importance", "一般")).strip()
        if imp not in ("一般", "重要", "核心"):
            imp = "一般"
        items.append({
            "asset_no": str(item.get("asset_no") or f"AUTO-{i + 1:02d}").strip()[:40],
            "name": str(item.get("name") or "未命名设备").strip()[:80],
            "kind": str(item.get("kind") or "终端").strip()[:40],
            "ip": str(item.get("ip") or "").strip()[:45],
            "room": str(item.get("room") or "").strip()[:40],
            "seat": str(item.get("seat") or "").strip()[:20],
            "importance": imp,
            "contact": str(item.get("contact") or "").strip()[:120],
        })
    return {"mode": mode, "assets": items, "model": res["model"], "latency_ms": res["latency_ms"]}


def generate_report(data):
    days = choice(str(data.get("days", "30")), ["7", "30", "90"])
    focus = field(data, "focus", 400, "")
    stats = statistics_service.summary(days)
    open_alerts = query(
        """SELECT a.asset_no,e.category,e.severity,e.message
           FROM alerts e JOIN assets a ON e.asset_id=a.id
           WHERE a.deleted_at IS NULL AND e.closed_at IS NULL
           ORDER BY e.id DESC LIMIT 30"""
    )
    pending_dns = query(
        "SELECT domain,rr_type,old_values,new_values,source FROM dns_changes WHERE state='待审核' ORDER BY id DESC LIMIT 20"
    )
    recent_scans = scan_store.list_tasks(limit=15)
    ctx = {
        "days": int(days),
        "stats": stats,
        "open_alerts": open_alerts,
        "pending_dns": pending_dns,
        "recent_scans": [
            {"type": s["task_type"], "target": s["target"], "summary": s["summary"]}
            for s in recent_scans
        ],
        "focus": focus,
    }
    messages = [
        {
            "role": "system",
            "content": (
                "你是高校/企业网络安全专家，请根据 NetKit 的实时运行数据撰写一份专业、严谨的中文 Markdown "
                "《网络资产与安全评估报告》，包含：1) 摘要与核心指标；2) 资产结构与在线态势分析；"
                "3) 开放服务与 Web 指纹暴露面；4) 告警与 DNS 变更风险剖析；5) 分阶段整改与加固建议。"
                "严禁虚构不存在的数据或漏洞编号。"
            ),
        },
        {"role": "user", "content": json.dumps(ctx, ensure_ascii=False)[:10000]},
    ]
    res = chat_completion(messages, max_tokens=2500)
    today = stats["trend"][-1]["date"] if stats["trend"] else ""
    title = f"网络资产与安全评估报告（{today} · 近 {days} 天）"
    prompt_summary = f"统计周期 {days} 天" + (f"；关注点：{focus}" if focus else "")
    operator = (g.get("user") or {}).get("username", "admin")
    report_id = execute(
        """INSERT INTO ai_reports(kind,title,model,prompt_summary,content,operator)
           VALUES(%s,%s,%s,%s,%s,%s)""",
        ("security_assessment", title[:160], res["model"][:120], prompt_summary[:255], res["content"], operator),
    )
    return get_report(report_id)


def list_reports():
    return query(
        """SELECT id,kind,title,model,prompt_summary,operator,created_at
           FROM ai_reports ORDER BY id DESC LIMIT 30"""
    )


def get_report(report_id):
    row = one("SELECT * FROM ai_reports WHERE id=%s", (report_id,))
    if not row:
        abort(404, "没有这份 AI 报告")
    return row


def delete_report(report_id):
    if not one("SELECT id FROM ai_reports WHERE id=%s", (report_id,)):
        abort(404, "没有这份 AI 报告")
    execute("DELETE FROM ai_reports WHERE id=%s", (report_id,))
    return {"message": "已删除报告"}
