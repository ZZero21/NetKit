from flask import abort

from app.models.db import execute, one
from app.services.host_service import alert
from app.utils.check import choice, field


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
        alert(asset_id, protocol + "/" + str(port), "中",
              "基线是 " + expected + "，本次登记为 " + service)

    if old:
        execute("""UPDATE services SET service=%s,expected=%s,result=%s,updated_at=NOW()
                   WHERE asset_id=%s AND protocol=%s AND port=%s""",
                (service, expected, result) + key)
    else:
        execute("""INSERT INTO services(asset_id,protocol,port,service,expected,result)
                   VALUES(%s,%s,%s,%s,%s,%s)""", key + (service, expected, result))
    return {"protocol": protocol, "port": port, "service": service,
            "expected": expected, "result": result}
