"""通用工具函数。"""
from __future__ import annotations

import datetime as dt
import fnmatch
import json
import os
import re
import secrets
import time
from typing import Any, Dict, Iterable, List, Optional

UTC = dt.timezone.utc


# --------------------------------------------------------------------------- 时间
def now_iso() -> str:
    """当前 UTC 时间，形如 2026-01-02T03:04:05Z。"""
    return dt.datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_iso(value: str) -> Optional[dt.datetime]:
    if not value:
        return None
    try:
        text = value.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed
    except (ValueError, TypeError):
        return None


def duration_ms(started: float) -> int:
    return int(round((time.monotonic() - started) * 1000))


# --------------------------------------------------------------------------- ID
_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"


def new_id(prefix: str) -> str:
    stamp = ""
    value = int(time.time() * 1000)
    while value:
        value, rem = divmod(value, 32)
        stamp = _ALPHABET[rem] + stamp
    return f"{prefix}_{stamp}{secrets.token_hex(3)}"


# --------------------------------------------------------------------------- JSON
def json_dumps(obj: Any, **kwargs: Any) -> str:
    kwargs.setdefault("ensure_ascii", False)
    kwargs.setdefault("default", str)
    return json.dumps(obj, **kwargs)


def json_loads(text: Optional[str], default: Any = None) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


def load_json_file(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


# --------------------------------------------------------------------------- 路径
def resolve_path(path: str, base_dir: Optional[str] = None) -> str:
    path = os.path.expanduser(path or "")
    if not os.path.isabs(path):
        path = os.path.join(base_dir or os.getcwd(), path)
    return os.path.abspath(path)


def file_size(path: str) -> int:
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def format_bytes(size: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{size} B"


# --------------------------------------------------------------------------- 状态
STATUS_RANK = {"pass": 0, "skip": 1, "warn": 2, "fail": 3, "error": 4}
RUN_STATUS_LABEL = {
    "passed": "通过",
    "warned": "有警告",
    "failed": "未通过",
    "error": "执行失败",
    "running": "运行中",
    "interrupted": "已中断",
}
CHECK_STATUS_LABEL = {
    "pass": "通过",
    "warn": "警告",
    "fail": "失败",
    "error": "错误",
    "skip": "跳过",
}
SEVERITY_LABEL = {"critical": "严重", "major": "重要", "minor": "次要", "info": "提示"}
SEVERITY_RANK = {"info": 0, "minor": 1, "major": 2, "critical": 3}


def overall_status(statuses: Iterable[str]) -> str:
    worst = "pass"
    for status in statuses:
        if status == "error":
            return "error"
        if STATUS_RANK.get(status, 0) > STATUS_RANK.get(worst, 0):
            worst = status
    if worst == "fail":
        return "failed"
    if worst == "warn":
        return "warned"
    if worst == "error":
        return "error"
    return "passed"


# --------------------------------------------------------------------------- 脱敏
DEFAULT_SENSITIVE = re.compile(
    r"(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"credit|card[_-]?no|cardnum|cvv|cvc|ssn|id[_-]?card|idcard|phone|mobile|"
    r"email|address|真实姓名|身份证|手机号|邮箱|住址|密码)",
    re.IGNORECASE,
)


def is_sensitive(column: str, pattern: str = "") -> bool:
    if pattern:
        try:
            return re.search(pattern, column, re.IGNORECASE) is not None
        except re.error:
            return False
    return DEFAULT_SENSITIVE.search(column or "") is not None


def mask_value(value: Any) -> str:
    if value is None:
        return "NULL"
    text = str(value)
    if len(text) <= 2:
        return "**"
    if len(text) <= 6:
        return text[0] + "*" * (len(text) - 1)
    return text[:2] + "*" * min(8, len(text) - 4) + text[-2:]


# --------------------------------------------------------------------------- 其它
def short_error(exc: BaseException, limit: int = 600) -> str:
    text = f"{type(exc).__name__}: {exc}".strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def pct(part: float, total: float) -> float:
    if not total:
        return 0.0
    return round(part * 100.0 / total, 2)


def any_glob(name: str, patterns: Optional[Iterable[str]]) -> bool:
    for pattern in patterns or []:
        if fnmatch.fnmatchcase(name, pattern):
            return True
    return False


def truncate(text: str, length: int = 120) -> str:
    if text is None:
        return ""
    return text if len(text) <= length else text[: length - 1] + "…"


def as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def compact_dict(data: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in data.items() if value not in (None, "", [], {})}


def split_table_name(name: str) -> List[str]:
    """拆分 schema.table，支持反引号/双引号包裹。"""
    parts: List[str] = []
    current = ""
    quote = None
    for char in name:
        if quote:
            if char == quote:
                quote = None
            else:
                current += char
        elif char in ("`", '"'):
            quote = char
        elif char == ".":
            parts.append(current)
            current = ""
        else:
            current += char
    parts.append(current)
    return [part for part in parts if part]
