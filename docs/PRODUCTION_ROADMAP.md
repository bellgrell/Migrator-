# 生产化补强路线图

## 已完成（Phase 1：安全基础）

- [x] 连接密码 Fernet 加密，API/任务 JSON 不回传明文
- [x] MongoDB URI 凭据加密
- [x] 历史任务明文凭据自动迁移
- [x] 诊断日志/异常堆栈/上下文脱敏
- [x] API Token（`X-API-Token` / Bearer）
- [x] 非回环绑定强制 Token
- [x] 浏览器 Token 输入与 sessionStorage
- [x] 57 项测试（含加密、迁移、API 鉴权、类型矩阵、PDF、并行）
- [x] 表级并行执行 `parallel_tables`（1–8，默认 1）与 SQLite 基准
- [x] TLS 证书参数与 Webhook 告警
- [x] PDF 报告导出
- [x] 类型边界测试（NULL/空串/Unicode/BLOB/Timestamp/JSON）

## 下一阶段（Phase 2：规模与可靠性）

- [x] 表级并行（单表内仍串行；分片/流式未完成）
- [ ] 大表流式哈希、分块 diff、断点续跑
- [ ] 查询超时/重试/限流
- [ ] 100 万 / 1,000 万 / 1 亿行基准与资源报告
- [ ] 内存上限与并发度配置

验收标准：固定数据集下结果一致；基准可复现；失败可恢复；内存不随表数线性失控。

## Phase 3：验证矩阵

- [ ] 达梦真实实例 + dmPython（当前未验证）
- [ ] MySQL/PostgreSQL/openGauss/Oracle/SQL Server/MongoDB 多版本矩阵
- [ ] 类型边界集：LOB、JSON、数组、时区、精度、NULL/空串、字符集
- [ ] 每次 CI 跑 golden dataset
- [ ] 与人工 SQL 对账的交叉验证

## Phase 4：运维与协作

- [x] 管理员/只读 API Token 角色（最小 RBAC）
- [x] 用户 Token 与 admin/operator/viewer 角色
- [x] 用户操作 audit_events
- [ ] 用户管理界面、逐用户全量审计（下一阶段）
- [ ] 服务端模式与 Windows
- [x] Webhook 失败/告警通知
- [x] 定时审计页面/API
- [x] 执行失败重试（0–3 次）
- [x] 每运行 JSONL 日志、API 日志、诊断 Trace
- [ ] 集中日志/指标采集与健康检查面板
- [ ] 任务审批、验收签字、问题闭环

## Phase 5：交付与生态

- [x] 中英文界面切换（导航/页面/编辑器/计划/诊断）
- [x] PDF 报告基础版
- [ ] PDF 模板定制/验收签字
- [ ] 调度平台/工单/CI 集成
- [ ] 连接器 SDK/插件
- [ ] 支持流程与 SLA（如需商业化）
