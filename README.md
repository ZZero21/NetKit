# NetKit

网络资产综合管理系统

NetKit 面向校园机房和小型网络环境，用于管理电脑、服务器和交换机，记录设备状态、处理告警、审核域名变更，并导出统计报表。

![NetKit 工作台：资产概览、在线率趋势、设备类型分布和待处理事项](dashboard.webp)

## 功能介绍

| 模块 | 功能 |
| --- | --- |
| 工作台 | 查看资产总数、在线率趋势、设备类型分布和待处理事项 |
| 资产台账 | 新增、查询、编辑、删除和恢复资产，批量导入或导出 CSV，设备详情整合状态/服务/Web 指纹/DNS/告警 |
| 机房地图 | 按机房和座位查看设备分布、状态及详情 |
| 资产关联 | 查看设备、IP 地址与域名之间的关联 |
| 主机存活 | 支持单 IP、范围、CIDR 并发 ICMP/TCP 探测，一键巡检台账全部资产并自动更新状态与告警 |
| 端口扫描 | 支持预设/自定义端口范围并发 TCP 扫描、Banner 抓取、高危端口标记及一键同步至服务基线 |
| 子域名发现 | 内置常见子域字典并发解析、可选 `crt.sh` 被动查询、泛解析过滤、AI 推荐字典与一键登记/入库 |
| Web 指纹 | 在线探测 Header/Cookie 名/Title/Meta/Favicon/TLS 证书与安全响应头，内置规则引擎 + AI 深度识别 |
| 网络工具 | 安全白名单命令工具（Ping、DNS 查询、TCP 连通性、HTTP/TLS 探测、本机监听端口）及本机网络体检 |
| 风险中心 | 处理异常告警，审核域名变更，查看历史记录 |
| 操作日志 | 按操作人员、操作内容和执行结果筛选记录 |
| 统计报表 | 在线率趋势、开放端口/服务 Top 10、Web 指纹 Top 10、资产重要程度与告警分布，支持导出 CSV / Markdown |
| 工具箱 | Base64/Base32/Hex/URL/HTML/Unicode/ROT13 编解码、MD5/SHA/HMAC 摘要、JWT 解码、Fernet 与 AES-GCM 加解密 |
| AI 助手 | 基于 OpenAI 兼容接口（可自定义 API 地址与模型名），支持模型配置与测试、AI 资产发现、AI 指纹识别、台账问答/提取与 AI 安全评估报告生成 |
| 用户管理 | 创建普通用户、查看角色、要求普通用户重新登录 |

在线率按最近一次登记为在线的设备数占台账设备总数的比例计算。状态未知的设备也计入总数。设备恢复在线后，管理员仍需在风险中心处理对应告警。

## 技术栈

- 后端：Python、Flask、PyMySQL
- 前端：HTML、CSS、JavaScript
- 数据库：MySQL
- 数据处理与加密：CSV、JSON、cryptography
- 版本管理：Git、GitHub

## 项目结构

```text
NetKit/
├── app/
│   ├── models/          # 数据库操作
│   ├── routes/          # 路由接口
│   ├── services/        # 业务功能
│   ├── utils/           # 公共工具函数
│   ├── templates/       # 页面模板
│   ├── static/          # 样式、脚本和图片
│   └── __init__.py      # Flask 应用和权限检查
├── database/init.sql    # 建表脚本
├── data/                # 本地数据和密钥
├── docs/                # 项目文档
├── logs/                # 日志目录
├── reports/             # 本地报表目录
├── tests/               # 测试代码
├── .env.example         # 环境变量模板
├── .gitignore
├── config.py            # 项目配置
├── requirements.txt     # Python 依赖
├── run.py               # 程序入口
├── dashboard.webp       # 工作台截图
└── README.md
```

## 安装与运行

开发环境：Ubuntu / WSL Ubuntu、Python 3.14、MySQL 8.0、Git。网络体检使用 Linux 的 `ip` 命令。

### 1. 获取项目并安装依赖

在 Ubuntu 终端执行：

```bash
git clone -b feature/frontend https://github.com/ZZero21/NetKit.git
cd NetKit
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### 2. 创建数据库

登录 MySQL，在 `mysql>` 提示符下执行：

```sql
CREATE DATABASE IF NOT EXISTS netkit CHARACTER SET utf8mb4;
```

准备一个能从应用所在主机连接的 MySQL 账号。该账号在 `netkit` 库上需要 SELECT、INSERT、UPDATE、DELETE、CREATE、INDEX 和 REFERENCES 权限。

### 3. 配置数据库连接

首次配置时，在项目根目录执行：

```bash
cp .env.example .env
```

编辑 `.env`，填写实际的数据库地址、账号和密码：

```ini
DB_HOST=127.0.0.1
DB_PORT=3306
DB_USER=netkit
DB_PASSWORD=
DB_NAME=netkit
```

在 WSL 中连接 Windows 上的 MySQL 时，使用 WSL 能访问的 Windows 主机地址，并确认 MySQL 账号允许从对应地址连接。

如需通过环境变量预设 OpenAI 兼容大模型，也可补充（也可直接在网页「AI 助手 → 模型配置」中动态修改并持久化，API Key 使用 Fernet 加密存储）：

```ini
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=your-api-key
LLM_MODEL=gpt-4o-mini
LLM_TIMEOUT=60
```

支持任意 OpenAI 兼容接口（如 OpenAI、DeepSeek、SiliconFlow、OneAPI、vLLM、本地 Ollama 等）。

### 4. 初始化系统

```bash
python run.py init
```

首次初始化会创建数据表、生成密钥文件，并提示设置管理员 `admin` 的密码。该密码用于网页登录，与 MySQL 账号密码分开设置。

### 5. 启动网站

```bash
python run.py
```

保持终端运行，在浏览器打开 [NetKit 工作台](http://127.0.0.1:5000)。按 Ctrl+C 停止服务。以后在项目目录激活虚拟环境后直接启动即可，无需重复初始化。

## 用户权限

| 功能 | 管理员 | 普通用户 |
| --- | :---: | :---: |
| 工作台、资产查询 | ✓ | ✓ |
| 机房地图、资产关联 | ✓ | ✓ |
| 统计报表及导出（CSV / Markdown） | ✓ | ✓ |
| 修改个人密码 | ✓ | ✓ |
| 资产维护及批量导入导出 | ✓ | — |
| 主机存活、端口扫描、子域名发现、Web 指纹 | ✓ | — |
| 网络工具与体检、风险中心 | ✓ | — |
| AI 助手（模型配置、发现、分析、报告） | ✓ | — |
| 操作日志、工具箱 | ✓ | — |
| 用户管理 | ✓ | — |

普通用户查看资产时，联系人信息会脱敏显示。

## 注意事项

- `.env` 包含本机数据库连接信息，不要提交到仓库。
- `data/netkit.key` 用于登录会话签名和联系人信息加密。请单独妥善备份，恢复数据库时使用原来的密钥文件。
- 网络体检只读取当前主机配置，不代表外网连通性或其他设备的实时状态。
