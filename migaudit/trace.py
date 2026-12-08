"""运行追溯：诊断事件、脱敏上下文和每运行日志。"""
from __future__ import annotations

import json
import os
import platform
import re
import threading
import traceback
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Optional

from . import __version__
from .diagnostics import bilingual_error
from .util import short_error

_LOCK = threading.Lock()
_SECRET_KEYS = re.compile(
    r"(?i)^(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|ssl[_-]?key)$"
)
_URI_CREDENTIALS = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://[^:/@\s]+:)([^@\s]+)(@)")
_SECRET_TEXT = re.compile(
    r"(?i)(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key)\s*[:=]\s*['\"]?([^'\"\s,;)]+)"
)


def new_trace_id() -> str:
    from .util import new_id

    return new_id("trace")


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sanitize(value: Any, key: Optional[str] = None, depth: int = 0) -> Any:
    """移除密码/token，并把 URI 里的 userinfo 密码替换为 ***。"""
    if depth > 8:
        return "…"
    if key and _SECRET_KEYS.match(str(key)):
        return "***"
    if isinstance(value, dict):
        return {str(k): sanitize(v, str(k), depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [sanitize(item, None, depth + 1) for item in value]
    if isinstance(value, str):
        cleaned = _URI_CREDENTIALS.sub(r"\1***\3", value)
        cleaned = _SECRET_TEXT.sub(r"\1=***", cleaned)
        return cleaned[:4000]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:2000]


def exception_event(
    exc: BaseException,
    stage: str,
    trace_id: str,
    context: Optional[Dict[str, Any]] = None,
    code: Optional[str] = None,
    zh: Optional[str] = None,
    en: Optional[str] = None,
) -> dict:
    raw = sanitize(short_error(exc))
    info = bilingual_error(raw)
    if code is None:
        code = info.get("error_code") if stage in ("connect", "connection") else "EXECUTION_ERROR"
    if zh is None:
        zh = info.get("error_zh") if stage in ("connect", "connection") else "执行失败：请查看异常堆栈、阶段和上下文定位问题。"
    if en is None:
        en = info.get("error_en") if stage in ("connect", "connection") else "Execution failed: inspect the traceback, stage, and context to locate the cause."
    tb = traceback.format_exc()
    if tb.strip() == "NoneType: None":
        tb = f"{type(exc).__name__}: {exc}"
    tb = sanitize(tb)[-12000:]
    return {
        "id": f"{trace_id}:{stage}:{int(datetime.now().timestamp() * 1000)}",
        "level": "error",
        "timestamp": _now(),
        "trace_id": trace_id,
        "stage": stage,
        "code": str(code or "EXECUTION_ERROR").upper(),
        "zh": zh,
        "en": en,
        "message": raw[:2000],
        "exception": type(exc).__name__,
        "exception_repr": sanitize(repr(exc))[:2000],
        "traceback": tb,
        "context": sanitize(context or {}),
        "app_version": __version__,
        "platform": platform.platform(),
    }


def event_for_message(
    message: str,
    stage: str,
    trace_id: str,
    context: Optional[Dict[str, Any]] = None,
    code: str = "EXECUTION_ERROR",
    zh: Optional[str] = None,
    en: Optional[str] = None,
) -> dict:
    return {
        "id": f"{trace_id}:{stage}:{int(datetime.now().timestamp() * 1000)}",
        "level": "error",
        "timestamp": _now(),
        "trace_id": trace_id,
        "stage": stage,
        "code": code,
        "zh": zh or "执行失败：请查看阶段和上下文定位问题。",
        "en": en or "Execution failed: inspect the stage and context to locate the cause.",
        "message": str(message)[:2000],
        "exception": "",
        "exception_repr": "",
        "traceback": "",
        "context": sanitize(context or {}),
        "app_version": __version__,
        "platform": platform.platform(),
    }


class RunLog:
    """每个运行一个 JSONL 日志文件，便于事后追溯。"""

    def __init__(self, data_dir: str, trace_id: str):
        self.trace_id = trace_id
        self.dir = os.path.join(os.path.abspath(data_dir), "logs")
        os.makedirs(self.dir, exist_ok=True)
        safe_id = re.sub(r"[^A-Za-z0-9_.-]", "_", trace_id)
        self.path = os.path.join(self.dir, safe_id + ".log")

    def write(self, level: str, event: str, **fields: Any) -> None:
        record = {
            "ts": _now(),
            "level": level.upper(),
            "event": event,
            "trace_id": self.trace_id,
            **sanitize(fields),
        }
        line = json.dumps(record, ensure_ascii=False, default=str)
        with _LOCK:
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")

    def write_events(self, events: Iterable[dict]) -> None:
        for item in events or []:
            self.write(
                "error",
                "diagnostic",
                code=item.get("code"),
                stage=item.get("stage"),
                zh=item.get("zh"),
                en=item.get("en"),
                message=item.get("message"),
                exception=item.get("exception"),
                traceback=item.get("traceback", "")[-6000:],
                context=item.get("context"),
            )

    def read(self, limit: int = 300_000) -> str:
        if not os.path.isfile(self.path):
            return ""
        try:
            size = os.path.getsize(self.path)
            with open(self.path, "rb") as handle:
                if size > limit:
                    handle.seek(size - limit)
                data = handle.read()
            return data.decode("utf-8", errors="replace")
        except OSError:
            return ""
