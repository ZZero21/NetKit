import json
import subprocess

from app.models.db import execute


def read_command(args):
    try:
        res = subprocess.run(args, capture_output=True, text=True, timeout=4)
        if res.returncode == 0:
            return res.stdout, ""
        return "", res.stderr.strip() or "命令执行失败"
    except (OSError, subprocess.TimeoutExpired) as e:
        return "", str(e)


def check():
    # 两条命令都只读运行 Flask 的这台机器，网页传来的内容不当命令执行。
    addr, addr_error = read_command(["ip", "-br", "addr"])
    routes, route_error = read_command(["ip", "route"])
    dns_error = ""
    try:
        with open("/etc/resolv.conf", encoding="utf-8") as f:
            dns = f.read()
    except OSError as e:
        dns = ""
        dns_error = str(e)

    interfaces = []
    for line in addr.splitlines():
        values = line.split()
        if len(values) >= 2 and values[0] != "lo":
            interfaces.append({"name": values[0], "state": values[1], "addresses": values[2:]})
    servers = []
    for line in dns.splitlines():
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

    report = {"interfaces": interfaces, "default_routes": default_routes,
              "dns": servers, "tips": tips,
              "summary": "请检查本机配置" if tips else "本机配置未见明显缺项，未测试外网连通性",
              "raw": {"ip -br addr": addr_error or addr, "ip route": route_error or routes,
                      "/etc/resolv.conf": dns_error or dns}}
    report["id"] = execute("INSERT INTO diagnostics(report) VALUES(%s)",
                           (json.dumps(report, ensure_ascii=False),))
    return report
