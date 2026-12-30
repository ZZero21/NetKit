from bs4 import BeautifulSoup
from flask import abort, g

from app.models.db import execute
from app.services.domain_service import domain_name
from app.utils.check import field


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
    html = field(data, "html", 200000, "")
    soup = BeautifulSoup(html, "html.parser")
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
    execute("""INSERT INTO web_history(asset_id,site,detected,confirmed,result,operator)
               VALUES(%s,%s,%s,%s,%s,%s)""",
            (asset_id, site, detected, confirmed, result, g.user["username"]))
    return {"site": site, "detected": detected, "confirmed": confirmed, "result": result}
