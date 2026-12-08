# MigraAudit

**数据库数据迁移审计平台** · 原生桌面窗口 + 本地 Web 控制台（方案 A）

只读核对源库与目标库，定位漏迁、错迁、重复、结构漂移和内容差异，并保留可归档的证据链。
支持 SQLite、MySQL、PostgreSQL、openGauss、Oracle、SQL Server、达梦、MongoDB，任意源/目标组合。

![MigraAudit 控制台](docs/screenshots/dashboard.png)

## 方案 A：原生窗口，不打开浏览器

macOS 使用 **WKWebView 原生窗口**，Linux 使用 **GTK3 + WebKit2GTK 原生窗口**。
窗口内加载的是本机回环地址上的控制台；不启动浏览器、不需要互联网，也没有浏览器地址栏。

HTML/CSS/JS 只作为窗口内的渲染层，属于本地应用的一部分；所有资源由本机服务提供，
不引用外部 CDN、在线字体或远程脚本。

## 快速开始

### macOS

```bash
cd /Users/bellgrell/Documents/deepseek-harness/default-workspace
./desktop/build_app.sh
open MigraAudit.app
```

也可以运行：

```bash
./start-gui.sh
```

`MigraAudit.app` 会启动本地服务（`127.0.0.1:8787`），在原生 WKWebView 窗口中加载控制台。
关闭窗口会一并停止它启动的服务。

### Linux

```bash
cd ~/migaudit
./start-linux-gui.sh
```

需要 GTK3 + WebKit2GTK：

```bash
sudo apt install python3-gi gir1.2-webkit2-4.1 libgtk-3-0 libxcb-cursor0
```

安装应用菜单入口：

```bash
./install-linux.sh
# 之后可在应用菜单搜索 MigraAudit，或运行 migraaudit
```

`./start-gui.sh` 会按系统选择 macOS 或 Linux 的原生窗口。

### 远程 Linux 桌面

在远程桌面的终端里运行：

```bash
cd ~/migaudit
./start-linux-gui.sh
```

窗口出现在远程桌面上（X11/XWayland），不是从本机浏览器访问。
无桌面环境时只能使用 CLI 或 `serve` API；GUI 需要图形会话。

![远程 Linux 原生窗口](docs/screenshots/remote-linux.png)

## 自动检测数据库

连接配置卡片里有 **「自动检测数据库」** 按钮：

1. 先选一个网络数据库类型（MySQL / PostgreSQL / Oracle 等），填主机（默认 `127.0.0.1`），端口可留空；SQLite 直接填文件，MongoDB 可填 URI。
2. 点击自动检测。
3. 后端扫描常见端口：`3306` MySQL、`5432` PostgreSQL/openGauss、`1521` Oracle、
   `1433` SQL Server、`5236` 达梦、`27017` MongoDB，以及相邻端口。
4. 对端口开放的服务，用当前用户名/密码尝试连接，返回类型、版本、表数量/错误。
5. 选择候选后自动填好数据库类型和端口，再点「测试连接」或「从源库发现表」。

![自动检测数据库](docs/screenshots/detect.png)

说明：

- 绿色「已认证」表示当前凭据已认证成功；黄色「待认证」表示端口开放但没有提供用户名/密码；红色「认证失败」表示凭据或数据库名不匹配。
- 点击自动检测会先弹出主机、端口、用户名、密码、数据库、Schema 的扫描表单；扫描使用的凭据会被带到选中的连接里。
- 如果全部未通过：通常是没有填凭据、密码错误、数据库名/Oracle 服务名不对，或账号不允许从当前来源登录。

**保存提示“源库/目标库缺少 host”**：网络数据库的 host 是必填项。自动检测弹窗里的主机在点击扫描后会写回连接卡片；保存前也会同步字段可见性、提示并聚焦缺失项。

### 连接错误双语提示

每次「测试连接」失败都会同时显示中文、English 和原始驱动错误，例如：

```text
连接失败 / Connection failed
中文：认证失败：请检查用户名、密码、账号权限以及是否允许从当前主机登录。
English: Authentication failed: check the username, password, account privileges, and host-based access.
详情 / Detail: ConnectorError: MySQL 连接失败：OperationalError: (1045, "Access denied ...")
```

自动检测结果中的失败候选也会显示双语原因。
- Oracle 的服务名、SQL Server/openGauss 的数据库名、MySQL 的 database 必须匹配实际实例。
- 自定义端口可以直接填写，会自动尝试常见类型。
- SQLite 直接按文件检测，不进行端口扫描；从 SQLite 卡片扫描网络主机时会先询问主机地址。
- 扫描和探测只针对你填写的主机，不向外部服务上报任何信息。

## 离线可用

**断网后仍可打开并浏览：**

- 原生窗口启动本机服务，页面、脚本、样式、图标全部本地加载；
- SQLite 示例库、历史运行、已有报告都可离线查看；
- 不依赖 CDN、Google Fonts、远程 JS 或在线账号。

**需要网络的部分：**

- 连接远程 MySQL/PostgreSQL/Oracle/SQL Server/达梦/MongoDB 做审计；
- 把报告导出到网络磁盘；
- 如果通过 SSH 隧道访问远程服务，需要到远程主机的网络。

页面右上角会显示「本地离线可用」状态（浏览器报告离线时），但即使系统仍显示在线，
只要目标是本机回环服务，外网断开不会影响打开控制台。

已用 Playwright 阻断所有非 `127.0.0.1` 请求验证：概览、示例数据、运行详情均正常加载，
无任何外部请求或控制台错误。

## 界面

| 运行详情 | 任务编辑器 |
|---|---|
| ![运行详情](docs/screenshots/run-detail.png) | ![任务编辑器](docs/screenshots/editor.png) |

| 表发现 | 自动检测 |
|---|---|
| ![表发现](docs/screenshots/tables.png) | ![自动检测](docs/screenshots/detect.png) |

| 计划任务 | 运行诊断 |
|---|---|
| ![计划任务](docs/screenshots/schedules.png) | ![诊断](docs/screenshots/diagnostics.png) |

| English UI |
|---|
| ![English UI](docs/screenshots/i18n-en.png) |

主要页面：

- **概览**：通过率、待处理发现、检查趋势、最近运行、重点表；
- **审计任务**：新建/编辑/运行/历史/删除；
- **运行历史**：任务与状态筛选、证据详情、导出；
- **计划任务**：按分钟级间隔自动运行，可暂停/立即触发；
- **失败重试**：执行异常可配置 0–3 次重试；
- **中文 / English**：右上角切换界面语言，选择保存在 localStorage；
- **运行详情**：全库检查、逐表检查、指标与差异样本；
- **任务编辑器**：源/目标连接、自动检测、测试连接、发现表、逐表检查策略。

## 使用流程

1. 新建审计，填写任务名称和源/目标连接，点「自动检测数据库」识别类型和版本。
2. 点「从源库发现表」，勾选要审计的表。
3. 逐表配置主键、忽略列、业务唯一键、检查项、行数容差、分区列、字段映射、外键关系。
4. 保存并运行；审计在服务端线程执行，页面显示进度。
5. 在运行详情查看检查证据，导出 HTML / CSV / JSON。

## 安装依赖

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

可选数据库驱动：

```bash
.venv/bin/pip install pymysql psycopg2-binary pymongo oracledb pymssql
```

达梦需要达梦官方 `dmPython`；PyPI 没有通用 wheel。

`.venv` 与操作系统绑定，不要跨 macOS/Linux 复制。

## 支持的数据库

| 类型 | 连接方式 | 只读策略 |
|---|---|---|
| SQLite | 文件路径 | `mode=ro` + `query_only` |
| MySQL | host/port/user/password/database | 会话 `READ ONLY` |
| PostgreSQL | host/port/database/schema | 会话 `READ ONLY` |
| openGauss | host/port/database/schema | 会话 `READ ONLY` |
| Oracle | host/port/service_name/user/schema | `SET TRANSACTION READ ONLY` |
| SQL Server | host/port/database/schema | 需只读账号；SQL 只执行 SELECT |
| 达梦 | host/port/user/schema | 需只读账号；DM 方言 |
| MongoDB | URI 或 host/port + authSource | 仅 find/aggregate 读操作 |

远程连接支持 SSL、查询超时；MongoDB 以 collection 为表、document 为行，
采样字段作为列，默认主键 `_id`。

### 异构字段映射

```text
_id=id; name=full_name
```

JSON：

```json
{"_id": "id", "name": "full_name"}
```

映射会作用于目标表列读取、内容指纹、分布和差异比对。

## 检查项

- `presence` 表存在性
- `schema` 表结构、列、类型、可空性、主键
- `count` 行数与容差
- `hash` 全表内容指纹
- `columns` 字段分布指标
- `duplicates` 业务唯一键重复
- `relations` 外键孤儿行
- `diff` 逐行差异
- `partition` 分区分布
- `inventory` 全库表清单
- `preflight` 只读预检

## 报错追溯 / Diagnostics

![运行诊断与追溯](docs/screenshots/diagnostics.png)

每次运行都有独立的 **Trace ID** 和日志文件：

- 运行详情顶部显示诊断编号、阶段、错误代码、中英文说明和日志路径；
- 执行异常会显示红色诊断横幅，数据失败则显示可追溯条；
- 「查看诊断」展示每个异常事件的阶段、代码、异常类型、脱敏后的上下文和 Python traceback；
- 「查看日志」读取 `data/logs/<run_id>.log` 的 JSONL 日志；
- 「复制诊断包」导出 trace ID、运行摘要、源/目标类型、失败检查、诊断事件和脱敏上下文；
- 表级检查异常也可在检查详情里看到独立诊断；诊断包和日志中的密码/token/URI 凭据会被替换为 `***`。

日志示例：

```text
data/logs/run_xxxx.log
{"ts":"2026-...","level":"INFO","event":"run.start",...}
{"ts":"2026-...","level":"INFO","event":"progress","percent":8,"label":"..."}
{"ts":"2026-...","level":"ERROR","event":"diagnostic","code":"...","traceback":"..."}
```

API 报错也会返回 `trace_id`、`timestamp`、`error_code`，并在 `data/logs/api.log` 记录。

## 性能与并行

- 任务高级选项可设置 `表并行度`（1–8，默认 1）。
- 每个 worker 使用独立源/目标连接；默认 1 保持既有行为。
- 基准脚本：`benchmarks/benchmark_sqlite.py`。
- 具体限制与基准结果见 [docs/PERFORMANCE.md](docs/PERFORMANCE.md)；单表超大表的分块/流式仍未实现。
- 类型/版本验证矩阵见 [docs/VALIDATION_MATRIX.md](docs/VALIDATION_MATRIX.md)。

## 报告

运行详情可导出：

- **HTML**：完整归档报告；
- **PDF**：可打印/归档的审计报告（需 `pip install -e '.[pdf]'`）；
- **CSV**：检查清单；
- **JSON**：机器可读证据。

Linux 原生窗口点击导出时，会直接从本机审计服务下载并保存到 `~/Downloads`，自动生成不冲突的文件名，保存后可选择“打开文件”；不再依赖系统默认浏览器。

报告是独立导出文件，不是应用界面。应用本身没有浏览器、没有外部 Web 依赖。

## CLI / API

```bash
python3 -m migaudit gui                 # 打开原生窗口
python3 -m migaudit demo                # 生成示例库
python3 -m migaudit audit --job <id>    # 无界面执行
python3 -m migaudit checks              # 检查项目录
python3 -m migaudit serve --port 8787   # 本地服务 + Web 控制台（无浏览器壳）
```

`serve` 同时提供本地页面和 JSON API；原生窗口会自动启动它。

## 项目结构

```text
migaudit/
├── web/               # 本地控制台（index.html / styles.css / app.js）
├── linux_gui.py       # Linux GTK3 + WebKit2GTK 原生窗口
├── discovery.py       # 数据库自动检测：端口扫描 + 驱动探测
├── server.py          # 本地服务：静态控制台 + JSON API
├── engine.py          # 审计编排
├── checks.py          # 检查实现
├── connectors.py      # 8 种数据库连接器
├── canonical.py       # 跨库类型/值规范化与指纹
├── secrets.py         # 连接密码加密存储与 API 脱敏
├── store.py           # SQLite 审计存储
├── report.py          # HTML/CSV/JSON 导出
└── cli.py             # gui/demo/audit/checks/serve
desktop/
├── MigraAudit.swift   # macOS WKWebView 原生窗口
├── build_app.sh       # 构建 MigraAudit.app
└── Info.plist
start-gui.sh           # 按平台打开原生窗口
start-linux-gui.sh     # Linux WebKit 窗口
install-linux.sh       # Linux 应用菜单入口
```

数据默认在 `data/migaudit.db`，示例库在 `data/demo/`。

## 测试

```bash
.venv/bin/python -m unittest discover -s tests
```

当前 57 项测试；macOS 已通过，远程 Linux 主机恢复后同步验证。
覆盖规范化、引擎、Store、API、静态控制台、连接器、字段映射和 MongoDB。

## 真实验证

- SQLite
- MySQL 8.0
- PostgreSQL 16
- openGauss 6.0
- SQL Server 2022
- Oracle 23ai
- MongoDB 7.0
- **Oracle → SQL Server 异构审计**
- **MongoDB ↔ openGauss 双向异构**（字段映射）
- **自动检测远程 `192.168.0.11`**：成功扫描 1433/1521/3306/5432/5434，并识别 Oracle 23ai

达梦连接器已实现，但当前没有达梦服务与 `dmPython` 驱动，尚未完成成功审计的实机验证。

## 安全说明

- 所有连接默认只读；SQLite 使用只读 URI，MySQL/PostgreSQL/openGauss 设置只读会话，
  Oracle 使用只读事务。
- SQL Server / 达梦请使用只读账号。
- 自动检测会连接你填写的主机端口；不要对未授权主机扫描。
- 本机控制台默认绑定回环地址；不要在没有认证/防火墙的情况下暴露到公网。

### 凭据加密

保存审计任务时，连接密码以 Fernet 密文写入任务配置，API 不再返回明文或密文：

- 默认密钥文件：`data/.secret.key`（权限 0600）
- 可使用外部主密钥：`MIGAUDIT_MASTER_KEY`（Fernet key，便于密钥托管）
- 编辑任务时密码框显示“已保存，留空保持不变”
- 自动迁移历史任务里的明文密码
- 密钥丢失后密文不可恢复，请备份密钥或使用外部主密钥

> 这是本地静态加密，不等同于 Vault/KMS；更高要求应使用外部密钥托管。
> 完整威胁模型和残余风险见 [docs/SECURITY.md](docs/SECURITY.md)；后续补强计划见 [docs/PRODUCTION_ROADMAP.md](docs/PRODUCTION_ROADMAP.md)。

### 中英文切换

顶部 `EN / 中文` 按钮切换界面语言，偏好保存在浏览器 localStorage。导航、页面、表格、编辑器、计划任务、诊断和常见审计消息都会切换；用户数据（任务名、表名、数据值）保持原样。

### 多用户 / Token 角色

除环境变量管理员/只读 Token 外，支持用户 Token：

```bash
# 用管理员 Token 创建用户；Token 只返回一次
curl -X POST http://127.0.0.1:8787/api/users \
  -H 'X-API-Token: <admin-token>' -H 'Content-Type: application/json' \
  -d '{"username":"alice","role":"operator"}'
```

角色：`admin`（用户/审计管理）、`operator`（任务/计划/运行）、`viewer`（只读）。
用户操作写入 `audit_events`，管理员可通过 `/api/audit/events` 查看。

### API Token

绑定非回环地址时强制要求 Token：

```bash
export MIGAUDIT_API_TOKEN='change-me-long-random-token'
export MIGAUDIT_API_READ_TOKEN='read-only-token'   # 可选：只读角色
python3 -m migaudit serve --host 0.0.0.0 --port 8787
# 或
python3 -m migaudit serve --host 0.0.0.0 --token 'change-me' --read-token 'read-only-token'
curl -H 'X-API-Token: change-me' http://127.0.0.1:8787/api/meta
# 也支持 Authorization: Bearer <token>
```

`/api/health` 保持公开；其余 `/api/*` 需要 Token。管理员 Token 可读写，只读 Token 仅允许 GET/HEAD，写请求返回 403。未设置 Token 时只能绑定回环地址。
浏览器打开控制台时会提示输入 Token，并保存在当前标签页的 sessionStorage。原生本地窗口默认使用回环地址，不启用 Token。

### TLS / 反向代理

```bash
python3 -m migaudit serve --host 0.0.0.0 --token 'change-me' \
  --tls-cert /etc/migaudit/server.crt --tls-key /etc/migaudit/server.key
```

也可以放在 Nginx/Caddy/企业网关之后终止 TLS；不要在公网直接暴露明文 HTTP。

### Webhook 告警

```bash
export MIGAUDIT_ALERT_WEBHOOK='https://hooks.example.com/migaudit'
export MIGAUDIT_ALERT_ON='failed,error,warned'   # 默认
```

运行结束且状态命中时，异步 POST：

```json
{"event":"audit.run.finished","run_id":"...","status":"failed","verdict":"...","summary":{...},"trace_id":"..."}
```

Webhook 发送结果写入该运行的 JSONL 日志；不包含连接密码。
