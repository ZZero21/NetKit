import os

from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(ROOT, ".env"))

DB_NAME = os.getenv("DB_NAME", "netkit")
DB = {
    "host": os.getenv("DB_HOST", "127.0.0.1"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "netkit"),
    "password": os.getenv("DB_PASSWORD", ""),
    "charset": "utf8mb4",
    "connect_timeout": 5
}
KEY_FILE = os.path.join(ROOT, "data", "netkit.key")
