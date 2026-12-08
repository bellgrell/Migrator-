"""连接密码的本地加密存储与 API 脱敏。

- 默认使用 data/.secret.key（0600）加密，密码不进入任务 JSON/API 响应。
- 可用环境变量 MIGAUDIT_MASTER_KEY 提供 Fernet key（便于外部密钥管理）。
- 这是本地静态加密，不等同于 Vault/KMS；生产建议使用环境变量主密钥或外部密钥系统。
"""
from __future__ import annotations

import copy
import os
import re
import stat
from typing import Any, Dict, Optional

from cryptography.fernet import Fernet, InvalidToken

PREFIX = "enc:v1:"
SIDES = ("source", "target")
_URI_WITH_CREDENTIALS = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/@\s]+@")


class SecretError(Exception):
    pass


class SecretBox:
    def __init__(self, data_dir: str):
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        env_key = os.environ.get("MIGAUDIT_MASTER_KEY", "").strip()
        if env_key:
            key = env_key.encode("utf-8")
        else:
            key_path = os.path.join(self.data_dir, ".secret.key")
            if os.path.isfile(key_path):
                with open(key_path, "rb") as handle:
                    key = handle.read().strip()
            else:
                key = Fernet.generate_key()
                with open(key_path, "wb") as handle:
                    handle.write(key)
                try:
                    os.chmod(key_path, stat.S_IRUSR | stat.S_IWUSR)
                except OSError:
                    pass
        try:
            self.fernet = Fernet(key)
        except Exception as exc:
            raise SecretError("MIGAUDIT_MASTER_KEY 不是有效的 Fernet key") from exc

    def encrypt(self, value: str) -> str:
        return PREFIX + self.fernet.encrypt(str(value).encode("utf-8")).decode("ascii")

    def decrypt(self, value: str) -> str:
        raw = str(value or "")
        if not raw.startswith(PREFIX):
            return raw
        try:
            return self.fernet.decrypt(raw[len(PREFIX):].encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError) as exc:
            raise SecretError("无法解密连接密码：密钥不匹配或密文损坏") from exc


def _previous_side(previous: Optional[dict], side: str) -> dict:
    if not previous:
        return {}
    value = previous.get(side)
    return value if isinstance(value, dict) else {}


def encrypt_job_config(config: dict, box: SecretBox, previous: Optional[dict] = None) -> dict:
    """把连接里的明文 password 加密为 password_enc；留空时保留旧密文。"""
    result = copy.deepcopy(config or {})
    for side in SIDES:
        conn = result.get(side)
        if not isinstance(conn, dict):
            continue
        old = _previous_side(previous, side)
        password = conn.pop("password", None)
        conn.pop("password_enc", None)
        if password not in (None, ""):
            conn["password_enc"] = box.encrypt(str(password))
        elif old.get("password_enc"):
            conn["password_enc"] = old["password_enc"]

        uri = conn.pop("uri", None)
        old_uri_enc = old.get("uri_enc")
        conn.pop("uri_enc", None)
        if uri:
            if _URI_WITH_CREDENTIALS.search(str(uri)):
                conn["uri_enc"] = box.encrypt(str(uri))
            else:
                conn["uri"] = uri
        elif old_uri_enc:
            conn["uri_enc"] = old_uri_enc
        elif old.get("uri"):
            # 旧任务里没有凭据的 URI 可继续明文保存。
            conn["uri"] = old["uri"]
    return result


def resolve_job_config(config: dict, box: SecretBox) -> dict:
    """返回运行时配置；解密 password_enc 到 password，不写回存储。"""
    result = copy.deepcopy(config or {})
    for side in SIDES:
        conn = result.get(side)
        if not isinstance(conn, dict):
            continue
        encrypted = conn.pop("password_enc", None)
        if encrypted:
            conn["password"] = box.decrypt(encrypted)
        uri_encrypted = conn.pop("uri_enc", None)
        if uri_encrypted:
            conn["uri"] = box.decrypt(uri_encrypted)
    return result


def redact_job_config(config: dict) -> dict:
    """API 返回给界面的配置：移除密码和密文，只保留是否已保存。"""
    result = copy.deepcopy(config or {})
    for side in SIDES:
        conn = result.get(side)
        if not isinstance(conn, dict):
            continue
        had_plain = bool(conn.pop("password", None))
        encrypted = bool(conn.pop("password_enc", None))
        conn["password_saved"] = had_plain or encrypted
        uri_encrypted = bool(conn.pop("uri_enc", None))
        plain_uri = conn.get("uri")
        if plain_uri and _URI_WITH_CREDENTIALS.search(str(plain_uri)):
            conn.pop("uri", None)
            uri_encrypted = True
        conn["uri_saved"] = uri_encrypted
    return result


def redact_job(job: dict) -> dict:
    result = copy.deepcopy(job or {})
    if isinstance(result.get("config"), dict):
        result["config"] = redact_job_config(result["config"])
    return result


def migrate_jobs(store: Any, box: SecretBox) -> int:
    """把历史任务中的明文密码迁移为密文，返回迁移数量。"""
    migrated = 0
    for job in store.list_jobs():
        config = job.get("config") or {}
        needs = any(
            isinstance(config.get(side), dict)
            and (
                config[side].get("password") not in (None, "")
                or (
                    config[side].get("uri")
                    and _URI_WITH_CREDENTIALS.search(str(config[side].get("uri")))
                )
            )
            for side in SIDES
        )
        if not needs:
            continue
        encrypted = encrypt_job_config(config, box)
        store.save_job(encrypted, job_id=job["id"])
        migrated += 1
    return migrated
