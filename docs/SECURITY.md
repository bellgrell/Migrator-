# MigraAudit 安全模型

## 1. 数据与信任边界

- 审计连接默认只读：SQLite `mode=ro` + `query_only`，MySQL/PostgreSQL/openGauss 只读会话，Oracle 只读事务。
- SQL Server / 达梦依靠只读账号；工具只发送 SELECT。
- 应用默认绑定 `127.0.0.1`，原生窗口通过本机回环加载控制台。
- 报告、日志、诊断包默认只保存在本机。

## 2. 凭据存储

保存任务时：

- 连接 `password` 使用 Fernet 加密为 `password_enc`；
- MongoDB URI 若包含 `user:password@`，整个 URI 加密为 `uri_enc`；
- API 响应只返回 `password_saved` / `uri_saved` 布尔值，不返回明文或密文；
- 历史任务中的明文密码/URI 在应用启动时自动迁移；
- 密钥优先级：
  1. 环境变量 `MIGAUDIT_MASTER_KEY`（Fernet key，建议由 KMS/Secret Manager 注入）
  2. `data/.secret.key`（自动生成，权限 0600）

**密钥丢失后密文不可恢复。** 生产部署必须备份密钥或使用外部主密钥，并建立轮换流程。

> 本地文件加密只防止任务 JSON/数据库被直接读取，不等同于 Vault/KMS；拥有主机 root 权限和密钥文件的人仍可解密。

## 3. API 访问控制

- 未设置 Token 时只允许绑定回环地址。
- 绑定 `0.0.0.0` 等非回环地址必须设置 `MIGAUDIT_API_TOKEN` 或 `--token`。
- `/api/health` 公开；其他 `/api/*` 要求：
  - `X-API-Token: <token>`，或
  - `Authorization: Bearer <token>`
- Token 使用常量时间比较。
- 浏览器控制台在 401 时提示输入 Token，并仅保存在当前标签页的 sessionStorage。

**当前是最小角色模型：管理员 Token（读写）和只读 Token（仅 GET/HEAD），没有用户、逐用户审计和更细粒度授权。** 完整 RBAC 属于后续阶段。

## 4. 传输安全

- 默认回环 HTTP 不经过网络。
- 非回环部署必须使用 TLS：可使用内置 `--tls-cert/--tls-key`，或放在 Nginx/Caddy/企业网关之后终止 TLS；不要直接暴露明文 HTTP。
- Token 不应出现在 URL 查询参数或日志中。

## 5. 日志与诊断脱敏

- 运行日志、诊断事件、诊断包不记录连接密码。
- 上下文递归脱敏：password/passwd/pwd/secret/token/api_key 等字段替换为 `***`。
- `scheme://user:password@host` 形式替换为 `scheme://user:***@host`。
- 异常消息和 traceback 也经过脱敏。
- 报告不包含连接配置。

## 6. 残余风险

1. 本机管理员可读取密钥文件并解密。
2. 单 Token 无 RBAC、无用户审计、无细粒度授权。
3. 没有内置限流、防暴力破解和 IP 白名单。
4. 原生窗口/GUI 本身没有登录，依赖本机账户和回环绑定。
5. 连接测试/自动检测仍会把用户输入的凭据发送给本机服务；远程部署必须 TLS。
6. 数据库账号权限由用户负责；建议只读账号。
7. 没有 KMS/Vault 集成和自动密钥轮换。
8. 没有安全认证（SOC2/ISO）或第三方渗透测试报告。

## 7. 生产部署建议

- 专用主机/容器，不对公网暴露回环端口。
- TLS（内置或反向代理）+ API Token。
- 只读数据库账号，网络层最小权限。
- `MIGAUDIT_MASTER_KEY` 由 Secret Manager 注入，定期轮换。
- 备份 `data/` 与密钥，限制目录权限 0700/0600。
- 集中收集 `data/logs/`，设置保留期。
- 将诊断包视为内部敏感材料，传输前确认脱敏。
