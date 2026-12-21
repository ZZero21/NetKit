import os
import re

import pymysql
from flask import g

import config


def connect():
    return pymysql.connect(database=config.DB_NAME,
                           cursorclass=pymysql.cursors.DictCursor, **config.DB)


def init_tables():
    # 已经建好库的同学，不需要再给账号 CREATE DATABASE 权限。
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,64}", config.DB_NAME):
        raise ValueError("库名只用字母、数字和下划线")
    try:
        conn = connect()
    except pymysql.OperationalError as e:
        if e.args[0] != 1049:
            raise
        with pymysql.connect(**config.DB) as temp:
            with temp.cursor() as cur:
                cur.execute("CREATE DATABASE `" + config.DB_NAME + "` CHARACTER SET utf8mb4")
        conn = connect()

    with conn:
        with open(os.path.join(config.ROOT, "database", "init.sql"), encoding="utf-8") as f:
            statements = f.read().split(";")
        with conn.cursor() as cur:
            for sql in statements:
                if sql.strip():
                    cur.execute(sql)
        conn.commit()


# 同一个请求用同一个连接，最后一起提交或回滚。
def query(sql, args=()):
    with g.db.cursor() as cur:
        cur.execute(sql, args)
        return list(cur.fetchall())


def one(sql, args=()):
    with g.db.cursor() as cur:
        cur.execute(sql, args)
        return cur.fetchone()


def execute(sql, args=()):
    with g.db.cursor() as cur:
        cur.execute(sql, args)
        return cur.lastrowid
