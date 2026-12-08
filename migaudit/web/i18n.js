/* MigraAudit UI localization: Chinese source, English target. */
(() => {
  "use strict";
  const KEY = "migaudit_lang";
  let lang = "zh";
  try { lang = localStorage.getItem(KEY) || "zh"; } catch (_) { lang = "zh"; }
  if (lang !== "en") lang = "zh";

  const EN = {
    // shell
    "数据迁移审计平台": "Data Migration Audit Platform",
    "主导航": "Main navigation", "首页": "Home", "概览": "Overview",
    "审计任务": "Audit jobs", "运行历史": "Run history", "计划任务": "Schedules", "帮助": "Help",
    "刷新": "Refresh", "新建审计": "New audit", "本地离线可用": "Local / offline ready",
    "审计运行中": "Audit running", "只读审计 · 本地运行": "Read-only audit · local",
    "工作台 / 概览": "Workspace / Overview", "工作台 / 审计任务": "Workspace / Audit jobs",
    "工作台 / 运行历史": "Workspace / Run history", "工作台 / 计划任务": "Workspace / Schedules",
    "资源 / 帮助": "Resources / Help", "运行历史 / 运行详情": "Run history / Run detail",
    "工作台 / 审计任务 / 新建": "Workspace / Audit jobs / New",
    "工作台 / 审计任务 / 编辑": "Workspace / Audit jobs / Edit",

    // dashboard
    "迁移质量指挥台": "MIGRATION QUALITY CONSOLE",
    "数据迁移质量总览": "Data migration quality overview",
    "只读核对源库与目标库，定位漏迁、错迁、重复与结构漂移，并保留可归档的证据链。":
      "Read-only reconciliation of source and target: find missing, wrong, duplicate or drifted data with an auditable evidence chain.",
    "待处理发现": "Open findings", "通过率": "Pass rate", "最新数据覆盖": "Latest data coverage",
    "累计运行": "Total runs", "最近 20 次运行口径": "Last 20 runs",
    "目标库": "Target", "最近运行": "Recent runs", "查看全部": "View all",
    "最新一次运行": "Latest run", "检查项": "Checks", "发现": "Findings", "耗时": "Duration",
    "问题分布": "Issue distribution", "最新任务快照": "Latest job snapshot",
    "只读审计不会修改源库或目标库；发现项仅用于迁移验收判断。":
      "The audit is read-only; findings are evidence for migration acceptance, not changes.",
    "检查趋势": "Check trend", "通过": "Pass", "警告": "Warning", "失败": "Fail",
    "管理": "Manage", "重点表": "Key tables", "来自最近运行": "From latest run",
    "离线可用": "Offline ready",
    "页面、示例库和 SQLite 审计全部在本机运行。断网时仍可打开、查看历史、浏览本地数据；只有连接远程数据库或导出到网络位置时才需要网络。":
      "The console, demo database and SQLite audits run locally. It opens and browses history offline; only remote databases or network exports need connectivity.",
    "生成示例并审计": "Generate demo & audit", "还没有运行数据": "No run data yet",
    "还没有运行记录": "No run history yet", "创建一个审计任务，或先看示例数据。": "Create an audit job or try the demo data.",
    "还没有审计任务": "No audit jobs yet", "暂无重点表": "No key tables yet",
    "暂无表级结果": "No table-level results yet", "运行出现执行异常": "Execution error",
    "查看诊断": "View diagnostics", "查看日志": "View log", "复制诊断包": "Copy diagnostic bundle",
    "诊断编号 / Trace ID": "Diagnostic ID / Trace ID", "阶段 / 代码": "Stage / Code",
    "日志：": "Log: ", "复制": "Copy", "可复制诊断包": "Diagnostic bundle available",
    "异常诊断": "Exception diagnostic", "代码 / 阶段": "Code / Stage",
    "诊断事件": "Diagnostic events", "Trace ID": "Trace ID", "日志文件": "Log file",
    "未生成": "Not generated", "个异常事件。诊断包不包含密码；原始连接信息已脱敏。":
      "exception event(s). The bundle contains no passwords; connection details are redacted.",
    "指标": "Metrics", "明细样本": "Sample details", "无指标": "No metrics", "无明细": "No details",
    "运行日志": "Run log", "日志行数": "Log lines", "复制日志": "Copy log",

    // tables/jobs/runs
    "全部任务": "All jobs", "任务名称": "Job name", "源库 → 目标库": "Source → Target",
    "表数": "Tables", "最近状态": "Latest status", "最近运行": "Last run",
    "运行次数": "Runs", "操作": "Actions", "运行": "Run", "编辑": "Edit", "历史": "History",
    "删除": "Delete", "未运行": "Not run", "全部状态": "All statuses",
    "导出最新 HTML": "Export latest HTML", "运行 ID": "Run ID", "检查": "Checks",
    "开始时间": "Started", "详情": "Details", "导出": "Export", "删除记录": "Delete record",
    "删除运行记录": "Delete run", "删除审计任务": "Delete audit job",
    "创建计划失败": "Failed to create schedule", "更新计划失败": "Failed to update schedule",
    "删除计划失败": "Failed to delete schedule", "触发计划失败": "Failed to trigger schedule",
    "每个 worker 使用独立的源/目标连接；默认 1，稳定优先":
      "Each worker uses its own source/target connection; default 1 for stability.",
    "仅对执行异常重试；数据失败不重试": "Retries execution errors only; data failures are not retried.",

    // editor
    "新建审计任务": "New audit job", "编辑审计任务": "Edit audit job",
    "配置连接、自动检测数据库、发现表并逐表设置检查策略。所有连接默认只读。":
      "Configure connections, auto-detect databases, discover tables and set per-table checks. Connections are read-only by default.",
    "名称（可选）": "Name (optional)", "任务名称": "Job name", "审计模式": "Audit mode",
    "只读审计 · 不修改源库/目标库 · 支持异构字段映射":
      "Read-only · does not modify source/target · heterogeneous column mapping supported",
    "数据库类型": "Database type", "数据库文件": "Database file",
    "MongoDB URI（可选）": "MongoDB URI (optional)", "主机": "Host", "端口": "Port",
    "用户名": "Username", "密码": "Password", "数据库名": "Database", "Schema": "Schema",
    "认证库 AuthSource": "AuthSource", "查询超时（秒）": "Query timeout (s)",
    "SSL 模式": "SSL mode", "SSL CA 文件": "SSL CA file", "测试连接": "Test connection",
    "自动检测数据库": "Auto-detect database", "从源库发现表": "Discover source tables",
    "全选": "Select all", "全不选": "Clear", "手动添加": "Add manually",
    "勾选表后配置主键、检查项、分区和字段映射": "Select tables, then configure keys, checks, partitions and column mapping.",
    "高级选项": "Advanced", "差异样本上限": "Diff sample limit",
    "逐行比对内存阈值": "Diff memory threshold", "表并行度（1–8）": "Table parallelism (1–8)",
    "执行失败重试次数（0–3）": "Execution retries (0–3)",
    "忽略表（通配符，逗号分隔）": "Ignore tables (globs, comma-separated)",
    "敏感字段": "Sensitive fields", "脱敏展示敏感字段": "Redact sensitive fields",
    "核对全库表清单": "Verify full table inventory", "保存任务": "Save job",
    "取消": "Cancel", "返回": "Back", "保存": "Save", "关闭": "Close",
    "配置检查项": "Configure checks", "还没有表": "No tables yet",
    "已保存，留空保持不变": "Saved; leave blank to keep",
    "密码已加密保存；留空保持不变，输入新值才会更新":
      "Password is encrypted; leave blank to keep it, enter a new value to replace.",
    "连接密码只用于本次连接/保存时加密": "Password is used only for this connection and encrypted when saved.",
    "含凭据，已加密保存；留空保持不变，输入新 URI 才会更新":
      "URI contains credentials and is encrypted; leave blank to keep it.",
    "仅扫描端口": "Scan ports only", "带凭据检测": "Detect with credentials",
    "扫描数据库主机": "Scan database host", "主机地址 / IP": "Host / IP",
    "端口（可留空自动扫描）": "Port (leave blank to scan)",
    "数据库名 / Oracle 服务名": "Database / Oracle service",
    "Schema（可选）": "Schema (optional)", "开始扫描": "Start scan",
    "支持自动识别：MySQL、PostgreSQL、openGauss、Oracle、SQL Server、达梦、MongoDB；SQLite 直接读取文件。":
      "Auto-detects MySQL, PostgreSQL, openGauss, Oracle, SQL Server, Dameng and MongoDB; SQLite is read from a file.",
    "扫描": "Scan", "使用": "Use", "已认证": "Authenticated", "待认证": "Pending auth",
    "认证失败": "Authentication failed", "不可达": "Unreachable",
    "模型": "Model", "主键（逗号分隔）": "Primary key (comma-separated)",
    "忽略列": "Ignored columns", "业务唯一键（分号分组）": "Business unique keys (semicolon groups)",
    "字段映射（源=目标，分号分隔）": "Column mapping (source=target; semicolon)",
    "行数容差": "Row tolerance", "分区列": "Partition column", "分区粒度": "Partition grain",
    "按天": "Day", "按周": "Week", "按月": "Month", "按年": "Year", "按原值": "Value",
    "外键关系 JSON": "Foreign-key relations JSON", "保存配置": "Save config",
    "手动添加表": "Add table manually", "表名（支持 schema.table）": "Table name (schema.table)",
    "添加": "Add", "已有表": "Table exists", "JSON 无效": "Invalid JSON",
    "外键关系必须是数组": "Relations must be an array",
    "存在未选择检查项的表": "Some selected tables have no checks",

    // run detail
    "运行详情": "Run detail", "重新运行": "Run again", "导出 HTML": "Export HTML",
    "导出 PDF": "Export PDF", "审计表": "Tables", "源库行数": "Source rows",
    "行数差异": "Row delta", "全库检查": "Global checks", "表级检查": "Table checks",
    "表级结果": "Table results", "运行执行出错": "Execution error",
    "发现失败": "Findings failed", "任务执行": "Job execution",
    "运行环境": "Run environment", "表元数据": "Table metadata",
    "任务执行失败": "Job execution failed", "读取表结构失败": "Failed to read table metadata",
    "逐行比对一致": "Row-by-row match", "行数一致": "Row count matches",
    "内容指纹一致": "Content hash matches", "内容指纹不一致": "Content hash mismatch",
    "表存在性": "Table presence", "表结构一致性": "Schema consistency",
    "行数核对": "Row count", "全表内容指纹": "Full-table hash",
    "字段分布核对": "Column distribution", "业务唯一键重复": "Business key duplicates",
    "外键完整性": "Foreign-key integrity", "逐行差异比对": "Row-by-row diff",
    "分区分布核对": "Partition distribution", "表清单覆盖": "Table inventory",

    // schedules
    "按固定间隔自动运行审计；失败会保留运行记录，并可配置 Webhook 告警。":
      "Run audits on a fixed interval; runs are retained and Webhook alerts can be configured.",
    "新建计划": "New schedule", "新建计划任务": "New schedule", "计划": "Schedule",
    "关联任务": "Job", "间隔": "Interval", "状态": "Status", "上次运行": "Last run",
    "下次运行": "Next run", "立即运行": "Run now", "暂停": "Pause", "启用": "Enable",
    "关联审计任务": "Audit job", "间隔（分钟）": "Interval (minutes)",
    "创建后立即启用": "Enable immediately", "创建": "Create", "删除计划": "Delete schedule",
    "计划已创建": "Schedule created", "计划已删除": "Schedule deleted", "计划已触发": "Schedule triggered",
    "还没有计划任务": "No schedules yet",
    "创建后可按分钟级间隔自动运行已有审计任务。":
      "Create a schedule to run an existing audit job at a minute-level interval.",
    "每": "Every", "分钟": "minutes",

    // help
    "使用说明": "User guide", "工作流": "Workflow", "新建任务": "New job",
    "从源库读取表、列、主键和行数，勾选要审计的表。": "Discover tables, columns, keys and row counts from the source.",
    "逐表设置主键、忽略列、业务唯一键、检查项、分区和字段映射。":
      "Configure keys, ignored columns, unique keys, checks, partitions and mapping per table.",
    "审计在服务端工作线程执行，页面轮询进度，不会阻塞浏览。":
      "Audits run in a worker thread; the page polls progress without blocking.",
    "全库检查和逐表检查都可查看指标、差异样本。": "Inspect metrics and samples for global and table checks.",
    "报告导出为独立文件，不是应用界面。应用本身没有浏览器、没有外部 Web 依赖。":
      "Reports are standalone exports, not the app UI. The app has no browser or external web dependency.",
    "支持的数据库": "Supported databases",

    // status/severity
    "有警告": "Warning", "未通过": "Failed", "执行失败": "Execution error",
    "运行中": "Running", "已中断": "Interrupted", "跳过": "Skipped",
    "严重": "Critical", "重要": "Major", "次要": "Minor", "提示": "Info",
    "未知": "Unknown", "未通过": "Failed", "已连接": "Connected",

    // misc/actions
    "删除": "Delete", "取消": "Cancel", "关闭": "Close", "复制": "Copy",
    "复制失败，请手动选择文本": "Copy failed; select the text manually",
    "已复制": "Copied", "已保存": "Saved", "保存任务失败": "Failed to save job",
    "操作失败": "Operation failed", "加载失败：": "Failed to load: ",
    "审计已启动": "Audit started", "任务已保存": "Job saved", "任务已删除": "Job deleted",
    "新增计划": "New schedule", "手动添加": "Add manually",
    "未知错误": "Unknown error", "本机离线可用": "Local / offline ready",
    "只读审计": "Read-only audit", "本地运行": "Local",
    "＋ 新建审计": "+ New audit", "＋ 新建计划": "+ New schedule",
    "查看全部 →": "View all →", "管理 →": "Manage →",
    "MigraAudit · 数据迁移审计平台": "MigraAudit · Data Migration Audit Platform",
    "任务": "Job", "源": "Source", "目标": "Target", "源库": "Source database", "目标库": "Target database",
    "定义源库/目标库、审计表与检查策略。运行记录会保留完整证据。":
      "Define source/target, audit tables and checks. Every run keeps the full evidence.",
    "SQLite 文件路径，相对项目根目录或绝对路径": "SQLite file path, relative to the project root or absolute",
    "点击「从源库发现表」读取表结构，或手动添加。": "Use “Discover source tables” to read the schema, or add tables manually.",
    "MySQL · PyMySQL（可选）": "MySQL · PyMySQL (optional)",
    "PostgreSQL · psycopg2（可选）": "PostgreSQL · psycopg2 (optional)",
    "openGauss · psycopg2（可选）": "openGauss · psycopg2 (optional)",
    "Oracle · python-oracledb（可选）": "Oracle · python-oracledb (optional)",
    "SQL Server · pyodbc / pymssql（可选）": "SQL Server · pyodbc / pymssql (optional)",
    "达梦 DM · dmPython（可选）": "Dameng DM · dmPython (optional)",
    "MongoDB · pymongo（可选）": "MongoDB · pymongo (optional)",
    "SQL Server / 达梦": "SQL Server / Dameng",
    "本地只读迁移审计，默认不修改任何源库/目标库。": "Local read-only migration audit; source and target are never modified by default.",
    "1. 新建任务": "1. Create a job", "2. 发现表": "2. Discover tables",
    "3. 配置检查": "3. Configure checks", "4. 运行": "4. Run", "5. 查看证据": "5. Review evidence",
    "6. 导出": "6. Export", "HTML / CSV / JSON 归档。": "HTML / CSV / JSON evidence.",
    "配置源库与目标库，点「自动检测」识别数据库类型和版本。":
      "Configure source and target; use “Auto-detect” to identify engine and version.",
    "从源库读取表、列、主键和行数，勾选要审计的表。":
      "Read tables, columns, keys and row counts from the source; select tables to audit.",
    "逐表设置主键、忽略列、业务唯一键、检查项、分区和字段映射。":
      "Set keys, ignored columns, unique keys, checks, partitions and mapping per table.",
    "审计在服务端工作线程执行，页面轮询进度，不会阻塞浏览。":
      "Audits run in a server worker; the page polls progress without blocking.",
    "全库检查和逐表检查都可查看指标、差异样本。": "Inspect metrics and samples for global and table checks.",
    "报告导出为独立文件，不是应用界面。应用本身没有浏览器、没有外部 Web 依赖。":
      "Reports are standalone files. The app has no browser or external web dependency.",
    "离线能力": "Offline capability",
    "本页面及其脚本、样式、图标全部由本机服务提供，不引用外部 CDN、在线字体或远程脚本。":
      "The page, scripts, styles and icons are served locally; no CDN, web fonts or remote scripts.",
    "断网时仍可打开：本机服务、SQLite 示例库、历史运行、已有报告都能正常访问。只有执行远程数据库审计、访问远程安装的服务或把文件导出到网络位置时，才需要相应网络。":
      "It still opens offline: local service, demo SQLite, run history and reports remain available. Only remote audits or network exports need connectivity.",
    "：本机服务、SQLite 示例库、历史运行、已有报告都能正常访问。只有执行远程数据库审计、访问远程安装的服务或把文件导出到网络位置时，才需要相应网络。":
      ": local service, demo SQLite, history and reports remain available. Only remote audits or network exports need connectivity.",
    "断网时仍可打开": "Offline availability",
    "原生窗口（macOS WKWebView / Linux WebKit2GTK）会随应用启动本机服务，因此不需要浏览器联网。":
      "The native window starts a local service, so no browser internet connection is required.",
    "内置，只读 URI；无需额外驱动。": "Built in, read-only URI; no extra driver.",
    "PyMySQL / psycopg2；只读会话。": "PyMySQL / psycopg2; read-only session.",
    "psycopg2；只读会话。": "psycopg2; read-only session.",
    "python-oracledb；只读事务。": "python-oracledb; read-only transaction.",
    "需只读账号；SQL 侧只执行 SELECT。": "A read-only account is required; SQL only runs SELECT.",
    "pymongo；collection 作为表，document 作为行。": "pymongo; a collection is a table and a document is a row.",
    "从一个已存在的数据库复制结构，可用 sqlite3 手工建库。":
      "Copy the schema from an existing database, or create it with sqlite3.",
    "级别": "Severity", "说明": "Description", "追溯编号": "Trace ID",
    "← 返回": "← Back", "可复制诊断包 / 查看运行日志": "Diagnostic bundle / View run log",
    "查看运行日志": "View run log", "可复制诊断包": "Diagnostic bundle available",
    "每次运行固化一条记录，可查看检查证据、导出报告。运行中的任务会自动刷新进度。":
      "Each run keeps a record with evidence and exports. Running jobs refresh progress automatically.",
    "断网时仍可打开：本机服务、SQLite 示例库、历史运行、已有报告都能正常访问。只有执行远程数据库审计、访问远程安装的服务或把文件导出到网络位置时，才需要相应网络。":
      "It still opens offline: local service, demo SQLite, history and reports remain available. Remote audits or network exports need connectivity.",
  };

  const PATTERNS = [
    [/^(\d+) 个字段的分布指标不一致（共 (\d+) 项）$/, "Column distribution differs for $1 columns ($2 metrics)"],
    [/^字段分布一致：(\d+) 个字段，(\d+) 类指标$/, "Column distribution matches: $1 columns, $2 metrics"],
    [/^未发现重复：(\d+) 个主键\/唯一键全部唯一$/, "No duplicates: all $1 key(s) are unique"],
    [/^外键完整性通过：(\d+) 组关系均无孤儿记录$/, "Foreign-key integrity passed: $1 relation(s), no orphans"],
    [/^外键完整性失败：(\d+) 组关系存在孤儿记录$/, "Foreign-key integrity failed: orphan rows in $1 relation(s)"],
    [/^(\d+) → (\d+) 行$/, "$1 → $2 rows"],
    [/^耗时 (\d+(?:\.\d+)?(?:ms|s|分钟|秒))$/, "Duration $1"],
    [/^(.+) · 耗时 (\d+(?:\.\d+)?(?:ms|s|分钟|秒))$/, "$1 · Duration $2"],
    [/^共 (\d+) 个$/, "$1 total"],
    [/^共 (\d+) 条记录$/, "$1 records"],
    [/^已选择 (\d+) \/ (\d+) 张表$/, "$1 of $2 tables selected"],
    [/^已发现 (\d+) 张表(（已截断）)?$/, "$1 tables discovered$2"],
    [/^(\d+) 张表 · 运行 (\d+) 次$/, "$1 tables · $2 runs"],
    [/^(\d+) 张表 · 一次运行$/, "$1 tables · 1 run"],
    [/^(\d+) 项检查全部通过$/, "All $1 checks passed"],
    [/^发现 (\d+) 项失败、(\d+) 项警告$/, "$1 failed, $2 warnings"],
    [/^(\d+) 项检查执行出错，需排查$/, "$1 checks errored; investigation required"],
    [/^每 (\d+) 分钟$/, "Every $1 minutes"],
    [/^(\d+) 个异常事件。诊断包不包含密码；原始连接信息已脱敏。$/, "$1 exception events. No passwords; connection details redacted."],
    [/^最近 (\d+) 次运行口径$/, "Last $1 runs"],
    [/^共 (\d+) 个任务$/, "$1 jobs"],
    [/^源 (\d+) 行 \/ 目标 (\d+) 行$/, "source $1 rows / target $2 rows"],
    [/^(\d+) 项$/, "$1 items"],
    [/^(\d+) 张表$/, "$1 tables"],
    [/^累计运行 ([\d,]+) 次$/, "$1 total runs"],
    [/^严重 ([\d,]+) · 重要 ([\d,]+)$/, "$1 critical · $2 major"],
    [/^目标库 ([\d,]+) 行$/, "$1 target rows"],
    [/^源库 ([\d,]+) 行$/, "$1 source rows"],
    [/^最近状态$/,"Latest status"],
    [/^(\d+) 张表 · (\d+) 次运行$/, "$1 tables · $2 runs"],
    [/^源库与目标库均存在表 (.+)$/, "Table $1 exists in both source and target"],
    [/^目标库缺少表 (.+)，数据未迁移$/, "Target table $1 is missing; data was not migrated"],
    [/^目标库缺少 (\d+) 张表：(.+)$/, "Target is missing $1 tables: $2"],
    [/^表清单一致：源库与目标库各 (\d+) 张表$/, "Table inventory matches: $1 tables on each side"],
    [/^结构一致，共 (\d+) 个字段，主键 (.+)$/, "Schema matches: $1 columns, primary key $2"],
    [/^目标库缺少 (\d+) 个字段（(.+)）$/, "Target is missing $1 column(s): $2"],
    [/^行数不一致：源 ([\d,]+) 行 \/ 目标 ([\d,]+) 行，差异 ([+-][\d,]+) 行（([+-][\d.]+)%）$/,
      "Row count mismatch: source $1 / target $2, delta $3 ($4%)"],
    [/^行数一致：源 ([\d,]+) 行 \/ 目标 ([\d,]+) 行$/, "Row counts match: source $1 / target $2"],
    [/^行数在容差内：(.+)$/, "Row count within tolerance: $1"],
    [/^内容指纹不一致：源 ([\d,]+) 行 \/ 目标 ([\d,]+) 行$/, "Content hash mismatch: source $1 / target $2"],
    [/^内容指纹一致：([\d,]+) 行 × (\d+) 字段$/, "Content hash matches: $1 rows × $2 columns"],
    [/^(\d+) 个字段的分布指标不一致（共 (\d+) 项）$/, "Column distribution differs for $1 columns ($2 metrics)"],
    [/^逐行比对一致：对齐 ([\d,]+) 行，(\d+) 个字段无差异$/, "Row diff matches: $1 rows aligned, $2 columns identical"],
    [/^缺失 (\d+) 行；多出 (\d+) 行；内容不一致 (\d+) 行$/, "Missing $1 rows; extra $2 rows; $3 changed rows"],
    [/^缺失 (\d+) 行；多出 (\d+) 行；内容不一致 (\d+) 行；已对齐 ([\d,]+) 行$/,
      "Missing $1; extra $2; changed $3; aligned $4"],
    [/^缺失 (\d+) 行；多出 (\d+) 行；1 行内容不一致（(\d+) 个字段）；已对齐 ([\d,]+) 行$/,
      "Missing $1; extra $2; 1 changed row ($3 fields); aligned $4"],
    [/^目标库存在 (\d+) 组重复键，多出 (\d+) 行（检查 (\d+) 个键）$/, "$1 duplicate key groups in target; $2 extra rows ($3 keys checked)"],
    [/^未发现重复：(.+)$/, "No duplicates found: $1"],
    [/^目标库发现 (\d+) 条孤儿记录（(\d+) 组关系）$/, "Target has $1 orphan rows ($2 relations)"],
    [/^未配置外键引用关系$/, "No foreign-key relations configured"],
    [/^sqlite → sqlite，只读模式$/, "sqlite → sqlite, read-only"],
    [/^mysql → opengauss，只读模式$/, "mysql → opengauss, read-only"],
  ];

  function translate(value) {
    if (lang !== "en") return value;
    const text = String(value ?? "");
    const trimmed = text.trim();
    if (!trimmed) return text;
    if (Object.prototype.hasOwnProperty.call(EN, trimmed)) {
      return text.replace(trimmed, EN[trimmed]);
    }
    for (const [pattern, replacement] of PATTERNS) {
      if (pattern.test(trimmed)) {
        return text.replace(trimmed, trimmed.replace(pattern, replacement));
      }
    }
    return text;
  }

  function localize(root) {
    if (lang !== "en" || !root) return;
    const skip = new Set(["SCRIPT", "STYLE", "CODE", "PRE", "TEXTAREA"]);
    const nodes = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        const parent = node.parentElement;
        if (!parent || skip.has(parent.tagName) || parent.closest("[data-no-i18n]")) return NodeFilter.FILTER_REJECT;
        if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (const node of nodes) {
      const next = translate(node.nodeValue);
      if (next !== node.nodeValue) node.nodeValue = next;
    }
    for (const element of root.querySelectorAll("[placeholder], [title], [aria-label]")) {
      for (const attribute of ["placeholder", "title", "aria-label"]) {
        const value = element.getAttribute(attribute);
        if (!value) continue;
        const next = translate(value);
        if (next !== value) element.setAttribute(attribute, next);
      }
    }
  }

  function setLang(next) {
    const value = next === "en" ? "en" : "zh";
    try { localStorage.setItem(KEY, value); } catch (_) {}
    document.documentElement.lang = value === "en" ? "en" : "zh-CN";
    location.reload();
  }

  function current() { return lang; }

  function boot() {
    document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
    document.title = translate(document.title);
    const button = document.getElementById("lang-toggle");
    if (button) {
      button.textContent = lang === "en" ? "中文" : "EN";
      button.title = lang === "en" ? "切换到中文" : "Switch to English";
      button.addEventListener("click", () => setLang(lang === "en" ? "zh" : "en"));
    }
    localize(document);
    setTimeout(() => localize(document), 150);
    if (typeof MutationObserver !== "undefined") {
      new MutationObserver(() => localize(document)).observe(document.body, { childList: true, subtree: true });
    }
  }

  window.MigraI18n = { localize, translate, setLang, current };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
  else boot();
})();
