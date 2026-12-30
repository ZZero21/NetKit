import json

from flask import abort, g

from app.models.db import execute, one, query

VALID_TYPES = ("host", "port", "subdomain", "web", "nettool")


def save_task(task_type, target, params, summary, result):
    if task_type not in VALID_TYPES:
        raise ValueError("不支持的任务类型：" + str(task_type))
    operator = (g.get("user") or {}).get("username", "system")
    return execute(
        """INSERT INTO scan_tasks(task_type,target,params,summary,result,operator)
           VALUES(%s,%s,%s,%s,%s,%s)""",
        (
            task_type,
            str(target)[:255],
            json.dumps(params, ensure_ascii=False),
            str(summary)[:255],
            json.dumps(result, ensure_ascii=False),
            operator,
        ),
    )


def list_tasks(task_type=None, limit=20):
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, 100))

    if task_type:
        if task_type not in VALID_TYPES:
            abort(400, "无效的 task_type")
        rows = query(
            """SELECT id,task_type,target,params,summary,operator,created_at
               FROM scan_tasks WHERE task_type=%s ORDER BY id DESC LIMIT %s""",
            (task_type, limit),
        )
    else:
        rows = query(
            """SELECT id,task_type,target,params,summary,operator,created_at
               FROM scan_tasks ORDER BY id DESC LIMIT %s""",
            (limit,),
        )
    for row in rows:
        try:
            row["params"] = json.loads(row["params"])
        except (TypeError, ValueError):
            row["params"] = {}
    return rows


def get_task(task_id):
    row = one("SELECT * FROM scan_tasks WHERE id=%s", (task_id,))
    if not row:
        abort(404, "没有这条扫描记录")
    for key in ("params", "result"):
        try:
            row[key] = json.loads(row[key])
        except (TypeError, ValueError):
            row[key] = {}
    return row
