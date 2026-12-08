"""连接错误的中英双语诊断。

保持原始错误不变，同时给出可执行的中文/英文提示。
"""
from __future__ import annotations

from typing import Any, Dict


MESSAGES: Dict[str, Dict[str, str]] = {
    "driver_missing": {
        "zh": "缺少数据库驱动：请安装对应驱动后重试。",
        "en": "Database driver is missing: install the required driver and try again.",
    },
    "auth_failed": {
        "zh": "认证失败：请检查用户名、密码、账号权限以及是否允许从当前主机登录。",
        "en": "Authentication failed: check the username, password, account privileges, and host-based access.",
    },
    "database_missing": {
        "zh": "数据库或服务名不可用：请检查数据库名、Oracle 服务名，或当前账号是否有权访问。",
        "en": "Database or service is not available: verify the database name/Oracle service name and the account's access.",
    },
    "network_unreachable": {
        "zh": "无法连接目标端口：请检查主机、端口、防火墙和数据库服务是否启动。",
        "en": "Cannot reach the target port: verify the host, port, firewall, and that the database service is running.",
    },
    "timeout": {
        "zh": "连接超时：网络不可达，或数据库响应过慢。",
        "en": "Connection timed out: the network is unreachable or the database is responding too slowly.",
    },
    "dns_failed": {
        "zh": "无法解析主机名：请检查主机地址或 DNS 设置。",
        "en": "Cannot resolve the host name: check the host address or DNS settings.",
    },
    "ssl_failed": {
        "zh": "SSL/TLS 握手或证书校验失败：请检查 SSL 模式、证书和 CA 文件。",
        "en": "SSL/TLS handshake or certificate verification failed: check the SSL mode, certificate, and CA file.",
    },
    "permission_denied": {
        "zh": "权限不足：当前账号没有读取目标对象的权限。",
        "en": "Permission denied: the account lacks privileges to read the target objects.",
    },
    "sqlite_file": {
        "zh": "SQLite 文件不可读：路径不存在、不是数据库文件，或没有读权限。",
        "en": "SQLite file is not readable: missing path, invalid database file, or no read permission.",
    },
    "config_invalid": {
        "zh": "连接配置不完整或格式不正确：请检查必填字段和端口。",
        "en": "Connection configuration is incomplete or invalid: check required fields and the port.",
    },
    "unknown": {
        "zh": "连接失败：请查看原始错误并检查连接参数、网络和账号权限。",
        "en": "Connection failed: review the raw error and verify the connection settings, network, and privileges.",
    },
}


def _contains_any(text: str, values: tuple) -> bool:
    return any(value in text for value in values)


def classify_connection_error(raw: str) -> str:
    text = str(raw or "").lower()
    if not text:
        return "unknown"

    if _contains_any(text, ("no module named", "importerror", "驱动未安装", "驱动不可用", "driver not installed", "missing driver")):
        return "driver_missing"

    if _contains_any(text, ("unable to open database file", "file is not a database", "not a database", "sqlite", "no such file")):
        return "sqlite_file"

    if _contains_any(text, (
        "access denied", "authentication failed", "password authentication failed", "login failed",
        "invalid username", "invalid password", "authentication error", "not authorized",
        "ora-01017", "ora-28000", "18456", "1045", "28p01", "authenticationfailed",
        "username or password", "用户名或密码", "密码错误",
    )):
        return "auth_failed"

    if _contains_any(text, (
        "unknown database", "database does not exist", "database \"", "cannot open database",
        "ora-12505", "ora-12514", "3d000", "1049", "4060", "invalid database", "服务名",
        "database/service", "service name not", "database not found",
    )):
        return "database_missing"

    if _contains_any(text, ("certificate", "ssl", "tls", "sslmode", "ca file", "certificate verify failed")):
        return "ssl_failed"

    if _contains_any(text, ("timed out", "timeout", "etimedout", "ora-12170", "read timeout", "connect timeout")):
        return "timeout"

    if _contains_any(text, (
        "name or service not known", "nodename nor servname", "getaddrinfo", "unknownhost",
        "temporary failure in name resolution", "host not found", "dns",
    )):
        return "dns_failed"

    if _contains_any(text, (
        "permission denied", "not permitted", "insufficient privilege", "ora-01031",
        "access violation", "command denied", "read-only", "readonly", "只读", "权限",
    )):
        return "permission_denied"

    if _contains_any(text, (
        "connection refused", "can't connect", "cannot connect", "could not connect",
        "actively refused", "10061", "2003", "08001", "server selection timeout",
        "no route to host", "network is unreachable", "connection reset", "broken pipe",
    )):
        return "network_unreachable"

    if _contains_any(text, ("missing", "required", "invalid port", "configuration", "配置", "参数")):
        return "config_invalid"

    return "unknown"


def bilingual_error(raw: Any) -> Dict[str, str]:
    text = str(raw or "").strip() or "未知错误 / Unknown error"
    code = classify_connection_error(text)
    message = MESSAGES.get(code, MESSAGES["unknown"])
    return {
        "error_code": code,
        "error_zh": message["zh"],
        "error_en": message["en"],
        "error": text[:2000],
    }
