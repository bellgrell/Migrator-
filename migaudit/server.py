"""可选的无界面 JSON API（不包含 Web 前端）。"""
from __future__ import annotations

import hmac
import json
import mimetypes
import ssl
import urllib.request
import os
import sys
import threading
import time
import traceback
import secrets as random_secrets
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

from . import APP_SUBTITLE, __version__
from .checks import CHECK_CATALOG
from .connectors import create_connector, safe_test_connection
from .demo import DEMO_JOB_NAME, seed_demo
from .discovery import detect_connection
from .engine import normalize_job, run_audit
from .report import render_csv, render_html, render_json, render_pdf
from .secrets import (
    SecretBox,
    encrypt_job_config,
    migrate_jobs,
    redact_job,
    resolve_job_config,
)
from .store import Store
from .trace import RunLog, exception_event
from .util import json_dumps, new_id, now_iso, short_error

MAX_BODY = 4 * 1024 * 1024
WEB_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class App:
    def __init__(self, base_dir: str, data_dir: str, token: Optional[str] = None, read_token: Optional[str] = None):
        self.base_dir = os.path.abspath(base_dir)
        self.data_dir = os.path.abspath(data_dir)
        os.makedirs(self.data_dir, exist_ok=True)
        self.store = Store(os.path.join(self.data_dir, "migaudit.db"))
        self.secret_box = SecretBox(self.data_dir)
        self.api_token = str(token or os.environ.get("MIGAUDIT_API_TOKEN") or "")
        self.api_read_token = str(read_token or os.environ.get("MIGAUDIT_API_READ_TOKEN") or "")
        self.alert_webhook = os.environ.get("MIGAUDIT_ALERT_WEBHOOK", "").strip()
        self.alert_on = {
            item.strip().lower()
            for item in (os.environ.get("MIGAUDIT_ALERT_ON", "failed,error,warned").split(","))
            if item.strip()
        }
        self.secrets_migrated = migrate_jobs(self.store, self.secret_box)
        self.started = time.time()
        self.active: Dict[str, dict] = {}
        self.lock = threading.Lock()
        self.scheduler_stop = threading.Event()
        self.scheduler_thread: Optional[threading.Thread] = None
        self.interrupted = self.store.mark_interrupted()

    def auth_required(self) -> bool:
        return bool(self.api_token or self.api_read_token or self.store.list_users())

    def start_scheduler(self) -> None:
        if self.scheduler_thread is not None:
            return
        if os.environ.get("MIGAUDIT_SCHEDULER", "1") == "0":
            return
        self.scheduler_thread = threading.Thread(target=self._scheduler_loop, name="migaudit-scheduler", daemon=True)
        self.scheduler_thread.start()

    def _scheduler_loop(self) -> None:
        while not self.scheduler_stop.wait(10):
            try:
                for schedule in self.store.due_schedules():
                    job = self.store.get_job(schedule["job_id"])
                    if job is None:
                        self.store.update_schedule(schedule["id"], enabled=False)
                        self.store.append_audit("scheduler", "schedule.missing_job", schedule["id"], {"job_id": schedule["job_id"]})
                        continue
                    with self.lock:
                        busy = any(item.get("job_id") == job["id"] for item in self.active.values())
                    if busy:
                        continue
                    try:
                        self.start_run(job, actor="scheduler")
                        now = datetime.now(timezone.utc).replace(microsecond=0)
                        next_at = now + timedelta(minutes=max(1, int(schedule["interval_minutes"])))
                        self.store.mark_schedule_run(
                            schedule["id"], now.isoformat().replace("+00:00", "Z"),
                            next_at.isoformat().replace("+00:00", "Z"),
                        )
                        self.store.append_audit("scheduler", "schedule.run", schedule["id"], {"job_id": job["id"]})
                    except Exception as exc:
                        self.store.append_audit("scheduler", "schedule.failed", schedule["id"], {"error": short_error(exc)})
            except Exception:
                pass

    def notify_webhook(self, run_id: str, result: dict) -> None:
        """异步发送运行失败/警告告警；URL 由环境变量提供，不记录凭据。"""
        url = self.alert_webhook
        status = str(result.get("status") or "").lower()
        if not url or status not in self.alert_on:
            return
        summary = result.get("summary") or {}
        payload = {
            "event": "audit.run.finished",
            "app": "MigraAudit",
            "version": __version__,
            "run_id": run_id,
            "job_id": result.get("job_id"),
            "job_name": result.get("job_name"),
            "status": status,
            "verdict": summary.get("verdict"),
            "summary": {
                "tables": summary.get("tables"),
                "checks": summary.get("checks"),
                "failed": summary.get("failed"),
                "warned": summary.get("warned"),
                "errored": summary.get("errored"),
                "source_rows": summary.get("source_rows"),
                "target_rows": summary.get("target_rows"),
            },
            "trace_id": (result.get("diagnostics") or {}).get("trace_id") or run_id,
            "finished_at": result.get("finished_at") or now_iso(),
        }

        def send() -> None:
            log = RunLog(self.data_dir, run_id)
            try:
                body = json_dumps(payload, separators=(",", ":")).encode("utf-8")
                request = urllib.request.Request(
                    url, data=body, method="POST",
                    headers={"Content-Type": "application/json", "User-Agent": "MigraAudit-Alert/1"},
                )
                with urllib.request.urlopen(request, timeout=8) as response:
                    log.write("info", "webhook.sent", status=response.status, url_host=urlparse(url).netloc)
            except Exception as exc:
                log.write("error", "webhook.failed", message=short_error(exc), url_host=urlparse(url).netloc)

        threading.Thread(target=send, name=f"webhook-{run_id}", daemon=True).start()

    # ------------------------------------------------------------------ 运行
    def start_run(self, job: dict, actor: str = "manual") -> str:
        job_id = job["id"]
        try:
            runtime_config = resolve_job_config(job.get("config") or {}, self.secret_box)
        except Exception as exc:
            raise ApiError(500, f"无法解密任务凭据：{short_error(exc)}") from exc
        with self.lock:
            for run_id, item in self.active.items():
                if item.get("job_id") == job_id:
                    raise ApiError(409, f"该任务已有运行中的审计（{run_id}），请等待完成")
            run_id = new_id("run")
            started_at = now_iso()
            self.active[run_id] = {
                "run_id": run_id,
                "job_id": job_id,
                "progress": 0,
                "label": "准备中",
                "started_at": started_at,
                "actor": actor,
            }
        try:
            self.store.create_run(run_id, job_id, job.get("name") or "未命名审计任务", started_at)
        except Exception:
            with self.lock:
                self.active.pop(run_id, None)
            raise
        runtime_job = dict(job)
        runtime_job["config"] = runtime_config
        thread = threading.Thread(
            target=self._execute,
            args=(run_id, runtime_job, actor),
            name=f"audit-{run_id}",
            daemon=True,
        )
        thread.start()
        return run_id

    def _execute(self, run_id: str, job: dict, actor: str = "manual") -> None:
        log = RunLog(self.data_dir, run_id)

        def log_write(level: str, event: str, **fields: Any) -> None:
            try:
                log.write(level, event, **fields)
            except Exception:
                pass

        def progress(percent: int, label: str) -> None:
            with self.lock:
                entry = self.active.get(run_id)
                if entry is not None:
                    entry["progress"] = int(percent)
                    entry["label"] = label
            log_write("info", "progress", percent=int(percent), label=label)

        config = job.get("config") or {}
        log_write("info", "run.start", job_id=job.get("id"), job_name=job.get("name"),
                  actor=actor,
                  source_type=(config.get("source") or {}).get("type"),
                  target_type=(config.get("target") or {}).get("type"),
                  table_count=len(config.get("tables") or []))
        try:
            retries = max(0, min(3, int((config.get("options") or {}).get("retries") or 0)))
            result = None
            last_exc = None
            attempts = 0
            for attempt in range(retries + 1):
                attempts = attempt + 1
                if attempt:
                    log_write("warn", "run.retry", attempt=attempts, max_attempts=retries + 1)
                    progress(1, f"执行失败，重试 {attempt}/{retries}")
                    time.sleep(min(2 * attempt, 10))
                try:
                    result = run_audit(
                        config, base_dir=self.base_dir, progress=progress,
                        trace_id=run_id, log_path=log.path,
                    )
                    last_exc = None
                except Exception as exc:
                    last_exc = exc
                    result = None
                if result is not None and (result.get("status") != "error" or attempt >= retries):
                    break
                if attempt >= retries:
                    break
            if result is None:
                raise last_exc or RuntimeError("审计执行失败")
            result["id"] = run_id
            result["job_id"] = job["id"]
            result["job_name"] = job.get("name") or config.get("name")
            result["actor"] = actor
            result["attempts"] = attempts
            if result.get("status") == "running":
                result["status"] = "error"
                result["error"] = result.get("error") or "审计未正常结束"
            diagnostics = result.setdefault("diagnostics", {})
            diagnostics.setdefault("trace_id", run_id)
            diagnostics["log_path"] = log.path
            diagnostics.setdefault("events", [])
            diagnostics["attempts"] = attempts
            log_write("info", "run.finish", status=result.get("status"), attempts=attempts,
                      verdict=(result.get("summary") or {}).get("verdict"),
                      duration_ms=result.get("duration_ms"))
            try:
                log.write_events(diagnostics.get("events") or [])
            except Exception:
                pass
            self.store.finish_run(run_id, result)
            self.notify_webhook(run_id, result)
        except Exception as exc:  # 保底：任何异常都要落一条可读记录
            diagnostic = exception_event(
                exc, "run", run_id,
                {"job_name": job.get("name"), "job_id": job.get("id"),
                 "source_type": (config.get("source") or {}).get("type"),
                 "target_type": (config.get("target") or {}).get("type")},
            )
            try:
                log.write_events([diagnostic])
            except Exception:
                pass
            log_write("error", "run.exception", message=str(exc), traceback=diagnostic.get("traceback", "")[-6000:])
            result = {
                "id": run_id,
                "job_id": job.get("id"),
                "job_name": job.get("name"),
                "status": "error",
                "actor": actor,
                "attempts": max(1, retries + 1) if 'retries' in locals() else 1,
                "started_at": self.active.get(run_id, {}).get("started_at") or now_iso(),
                "finished_at": now_iso(),
                "duration_ms": 0,
                "source": {},
                "target": {},
                "summary": {
                    "tables": 0,
                    "checks": 1,
                    "passed": 0,
                    "warned": 0,
                    "failed": 0,
                    "errored": 1,
                    "skipped": 0,
                    "findings": 1,
                    "severity": {"critical": 1, "major": 0, "minor": 0, "info": 0},
                    "verdict": "执行失败",
                },
                "global_checks": [
                    {
                        "id": "execution",
                        "name": "任务执行",
                        "status": "error",
                        "severity": "critical",
                        "message": short_error(exc),
                        "metrics": {},
                        "details": [],
                        "duration_ms": 0,
                    }
                ],
                "tables": [],
                "error": short_error(exc),
                "diagnostics": {
                    "trace_id": run_id,
                    "log_path": log.path,
                    "generated_at": now_iso(),
                    "finished_at": now_iso(),
                    "events": [diagnostic],
                    "error_count": 1,
                },
                "config": {"tables": config.get("tables") or [], "options": config.get("options") or {}},
            }
            # 让错误检查项也能直接打开同一个诊断
            result["global_checks"][0]["diagnostic"] = diagnostic
            self.store.finish_run(run_id, result)
            self.notify_webhook(run_id, result)
        finally:
            with self.lock:
                self.active.pop(run_id, None)

    def run_view(self, run_id: str) -> dict:
        item = self.store.get_run(run_id, include_result=True)
        if item is None:
            raise ApiError(404, "运行记录不存在")
        with self.lock:
            entry = self.active.get(run_id)
        if entry:
            item["progress"] = entry.get("progress", 0)
            item["progress_label"] = entry.get("label", "")
        return item

    def read_log(self, run_id: str, limit: int = 300_000) -> str:
        return RunLog(self.data_dir, run_id).read(limit=limit)

    def log_api_error(self, trace_id: str, status: int, method: str, path: str, message: str) -> None:
        try:
            log = RunLog(self.data_dir, "api")
            log.write(
                "error", "api.error", trace_id=trace_id, status=int(status),
                method=method, path=path, message=str(message)[:2000],
            )
        except Exception:
            pass

    def running_jobs(self) -> List[dict]:
        with self.lock:
            return [
                {
                    "run_id": key,
                    "job_id": value.get("job_id"),
                    "progress": value.get("progress", 0),
                    "label": value.get("label", ""),
                }
                for key, value in self.active.items()
            ]

    def seed_demo(self) -> dict:
        existing = next(
            (job for job in self.store.list_jobs() if job.get("name") == DEMO_JOB_NAME), None
        )
        if existing:
            with self.lock:
                busy = any(item.get("job_id") == existing["id"] for item in self.active.values())
            if busy:
                raise ApiError(409, "示例任务正在运行，请等待完成后再重置示例数据")
        config, info = seed_demo(self.base_dir, self.data_dir)
        config = normalize_job(config)
        if existing:
            job = self.store.save_job(config, job_id=existing["id"])
            created = False
        else:
            job = self.store.save_job(config)
            created = True
        return {"job": redact_job(job), "info": info, "created": created}


# =========================================================================== HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = f"MigraAudit/{__version__}"
    protocol_version = "HTTP/1.1"
    app: App

    # ------------------------------------------------------------------ 基础
    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(
            "[migaudit] %s - %s\n" % (self.address_string(), fmt % args)
        )

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_json(self, status: int, payload: Any) -> None:
        body = json_dumps(payload, separators=(",", ":")).encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8", {"Cache-Control": "no-store"})

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY:
            raise ApiError(413, "请求体过大")
        raw = self.rfile.read(length) if length > 0 else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise ApiError(400, f"JSON 解析失败：{short_error(exc)}") from exc
        if not isinstance(data, dict):
            raise ApiError(400, "请求体必须是 JSON 对象")
        return data

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._dispatch("PUT")

    def do_DELETE(self) -> None:
        self._dispatch("DELETE")

    def do_HEAD(self) -> None:
        self._dispatch("HEAD")

    # ------------------------------------------------------------------ 路由
    def _dispatch(self, method: str) -> None:
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        parts = [part for part in path.split("/") if part]
        api_trace = new_id("api")
        try:
            if parts[:1] == ["api"]:
                needs_auth = self.app.auth_required()
                if not needs_auth:
                    self.identity = {"username": "local", "role": "admin", "source": "local"}
                if needs_auth and path != "/api/health":
                    if not self._authorized(write=method not in ("GET", "HEAD")):
                        raise ApiError(401, "需要 API Token：请使用 X-API-Token 或 Authorization: Bearer")
                self._api(method, parts, query)
            else:
                self._static(path, method)
        except ApiError as exc:
            self.app.log_api_error(api_trace, exc.status, method, path, exc.message)
            self._send_json(exc.status, {
                "error": exc.message,
                "error_code": "API_ERROR",
                "trace_id": api_trace,
                "timestamp": now_iso(),
            })
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover - 服务端兜底
            traceback.print_exc()
            message = short_error(exc)
            self.app.log_api_error(api_trace, 500, method, path, message)
            self._send_json(500, {
                "error": message,
                "error_code": "API_EXCEPTION",
                "trace_id": api_trace,
                "timestamp": now_iso(),
            })

    def _static(self, path: str, method: str) -> None:
        if method not in ("GET", "HEAD"):
            raise ApiError(405, "不支持的方法")
        relative = path.lstrip("/") or "index.html"
        if relative in ("", "."):
            relative = "index.html"
        if relative == "index.html":
            relative = "index.html"
        target = os.path.abspath(os.path.join(WEB_ROOT, relative))
        root = os.path.abspath(WEB_ROOT)
        if not (target == root or target.startswith(root + os.sep)):
            raise ApiError(404, "资源不存在")
        if os.path.isdir(target):
            target = os.path.join(target, "index.html")
        if not os.path.isfile(target):
            raise ApiError(404, "资源不存在")
        with open(target, "rb") as handle:
            body = handle.read()
        content_type = mimetypes.guess_type(target)[0] or "application/octet-stream"
        if target.endswith(".js"):
            content_type = "text/javascript; charset=utf-8"
        elif target.endswith(".css"):
            content_type = "text/css; charset=utf-8"
        elif target.endswith(".svg"):
            content_type = "image/svg+xml"
        elif target.endswith(".html"):
            content_type = "text/html; charset=utf-8"
        self._send_bytes(200, body, content_type, {
            "Cache-Control": "no-cache",
            "X-Content-Type-Options": "nosniff",
        })

    def _authorized(self, write: bool = False) -> bool:
        expected = self.app.api_token
        read_expected = self.app.api_read_token
        if not expected and not read_expected and not self.app.store.list_users():
            self.identity = {"username": "local", "role": "admin", "source": "local"}
            return True
        supplied = self.headers.get("X-API-Token") or ""
        if not supplied:
            auth = self.headers.get("Authorization") or ""
            if auth.lower().startswith("bearer "):
                supplied = auth[7:].strip()
        if expected and hmac.compare_digest(str(supplied), expected):
            self.identity = {"username": "env-admin", "role": "admin", "source": "env"}
            return True
        if read_expected and hmac.compare_digest(str(supplied), read_expected):
            self.identity = {"username": "env-readonly", "role": "viewer", "source": "env"}
            if write:
                raise ApiError(403, "只读 Token 不能执行写操作 / read-only token cannot write")
            return True
        user = self.app.store.get_user_by_token(supplied) if supplied else None
        if user:
            self.identity = {"username": user["username"], "role": user["role"], "source": "user", "user_id": user["id"]}
            if write and user["role"] == "viewer":
                raise ApiError(403, "只读用户不能执行写操作 / viewer cannot write")
            return True
        self.identity = None
        return False

    def _require_admin(self) -> None:
        if (self.identity or {}).get("role") != "admin":
            raise ApiError(403, "需要管理员权限 / administrator required")

    def _actor(self) -> str:
        return str((getattr(self, "identity", None) or {}).get("username") or "unknown")

    def _api(self, method: str, parts: List[str], query: Dict[str, List[str]]) -> None:
        app = self.app
        if len(parts) == 2 and parts[1] == "health" and method in ("GET", "HEAD"):
            self._send_json(
                200,
                {
                    "ok": True,
                    "app": "MigraAudit",
                    "subtitle": APP_SUBTITLE,
                    "version": __version__,
                    "time": now_iso(),
                    "uptime_s": int(time.time() - app.started),
                    "platform": sys.platform,
                },
            )
            return

        if len(parts) == 2 and parts[1] == "me" and method in ("GET", "HEAD"):
            self._send_json(200, {"identity": getattr(self, "identity", None)})
            return

        if parts[1:2] == ["users"]:
            self._users(method, parts)
            return
        if parts[1:3] == ["audit", "events"] and method in ("GET", "HEAD"):
            self._require_admin()
            limit = int((query.get("limit") or ["100"])[0])
            self._send_json(200, {"events": app.store.list_audit_events(limit=limit)})
            return
        if parts[1:2] == ["schedules"]:
            self._schedules(method, parts, query)
            return

        if len(parts) == 2 and parts[1] == "meta" and method in ("GET", "HEAD"):
            self._send_json(
                200,
                {
                    "version": __version__,
                    "checks": CHECK_CATALOG,
                    "connectors": [
                        {"type": "sqlite", "label": "SQLite", "driver": "内置", "readonly": True},
                        {"type": "mysql", "label": "MySQL", "driver": "PyMySQL（可选）", "readonly": True},
                        {"type": "postgres", "label": "PostgreSQL", "driver": "psycopg2（可选）", "readonly": True},
                        {"type": "opengauss", "label": "openGauss", "driver": "psycopg2（可选）", "readonly": True},
                        {"type": "oracle", "label": "Oracle", "driver": "python-oracledb（可选）", "readonly": True},
                        {"type": "mssql", "label": "SQL Server", "driver": "pyodbc / pymssql（可选）", "readonly": False},
                        {"type": "dameng", "label": "达梦 DM", "driver": "dmPython（可选）", "readonly": False},
                        {"type": "mongodb", "label": "MongoDB", "driver": "pymongo（可选）", "readonly": True, "document": True},
                    ],
                    "demo_job_name": DEMO_JOB_NAME,
                    "base_dir": app.base_dir,
                    "data_dir": app.data_dir,
                    "interrupted": app.interrupted,
                },
            )
            return

        if len(parts) == 2 and parts[1] == "dashboard" and method in ("GET", "HEAD"):
            data = app.store.dashboard()
            data["running"] = app.running_jobs()
            self._send_json(200, data)
            return

        if parts[1:2] == ["jobs"]:
            self._jobs(method, parts, query)
            return
        if parts[1:2] == ["runs"]:
            self._runs(method, parts, query)
            return
        if parts[1:3] == ["connections", "test"] and method == "POST":
            payload = self._read_json()
            config = payload.get("connection") if isinstance(payload.get("connection"), dict) else payload
            self._send_json(200, safe_test_connection(config, base_dir=app.base_dir))
            return
        if parts[1:3] == ["connections", "detect"] and method == "POST":
            payload = self._read_json()
            config = payload.get("connection") if isinstance(payload.get("connection"), dict) else payload
            self._send_json(200, detect_connection(config, base_dir=app.base_dir))
            return
        if parts[1:2] == ["discover"] and method == "POST":
            self._discover()
            return
        if parts[1:3] == ["demo", "seed"] and method == "POST":
            result = app.seed_demo()
            self._send_json(200 if not result["created"] else 201, result)
            return
        raise ApiError(404, f"接口不存在：{method} {self.path}")

    def _users(self, method: str, parts: List[str]) -> None:
        app = self.app
        self._require_admin()
        if len(parts) == 2:
            if method in ("GET", "HEAD"):
                self._send_json(200, {"users": app.store.list_users()})
                return
            if method == "POST":
                payload = self._read_json()
                username = str(payload.get("username") or "").strip()
                role = str(payload.get("role") or "viewer").strip().lower()
                if not username:
                    raise ApiError(400, "username 不能为空")
                if role not in ("admin", "operator", "viewer"):
                    raise ApiError(400, "role 必须是 admin / operator / viewer")
                token = random_secrets.token_urlsafe(32)
                try:
                    user = app.store.create_user(username, role, token, created_by=self._actor())
                except Exception as exc:
                    raise ApiError(400, f"创建用户失败：{short_error(exc)}") from exc
                self._send_json(201, {"user": user, "token": token, "note": "Token 只显示这一次"})
                return
            raise ApiError(405, "不支持的方法")
        if len(parts) == 3 and method == "DELETE":
            if not app.store.delete_user(parts[2], actor=self._actor()):
                raise ApiError(404, "用户不存在")
            self._send_json(200, {"ok": True})
            return
        raise ApiError(404, "接口不存在")

    def _schedules(self, method: str, parts: List[str], query: Dict[str, List[str]]) -> None:
        app = self.app
        jobs = {job["id"]: job for job in app.store.list_jobs()}
        if len(parts) == 2:
            if method in ("GET", "HEAD"):
                schedules = app.store.list_schedules()
                for item in schedules:
                    job = jobs.get(item["job_id"])
                    item["job_name"] = job.get("name") if job else None
                self._send_json(200, {"schedules": schedules})
                return
            if method == "POST":
                payload = self._read_json()
                job_id = str(payload.get("job_id") or "")
                if job_id not in jobs:
                    raise ApiError(400, "job_id 不存在")
                try:
                    interval = max(1, min(10080, int(payload.get("interval_minutes") or 60)))
                except (TypeError, ValueError):
                    raise ApiError(400, "interval_minutes 必须是整数")
                schedule = app.store.create_schedule(
                    job_id, interval, enabled=bool(payload.get("enabled", True)),
                    name=str(payload.get("name") or jobs[job_id].get("name") or ""),
                    created_by=self._actor(),
                )
                app.store.append_audit(self._actor(), "schedule.create", schedule["id"], {"job_id": job_id})
                self._send_json(201, schedule)
                return
            raise ApiError(405, "不支持的方法")
        schedule_id = parts[2]
        schedule = app.store.get_schedule(schedule_id)
        if schedule is None:
            raise ApiError(404, "计划不存在")
        if len(parts) == 3:
            if method in ("GET", "HEAD"):
                schedule["job_name"] = (jobs.get(schedule["job_id"]) or {}).get("name")
                self._send_json(200, schedule)
                return
            if method == "PUT":
                payload = self._read_json()
                fields: Dict[str, Any] = {}
                if "name" in payload:
                    fields["name"] = str(payload.get("name") or "")
                if "enabled" in payload:
                    fields["enabled"] = bool(payload.get("enabled"))
                if "interval_minutes" in payload:
                    interval = max(1, min(10080, int(payload.get("interval_minutes") or schedule["interval_minutes"])))
                    fields["interval_minutes"] = interval
                    now = datetime.now(timezone.utc).replace(microsecond=0)
                    fields["next_run_at"] = (now + timedelta(minutes=interval)).isoformat().replace("+00:00", "Z")
                updated = app.store.update_schedule(schedule_id, **fields)
                app.store.append_audit(self._actor(), "schedule.update", schedule_id, fields)
                self._send_json(200, updated)
                return
            if method == "DELETE":
                app.store.delete_schedule(schedule_id, actor=self._actor())
                self._send_json(200, {"ok": True})
                return
            raise ApiError(405, "不支持的方法")
        if len(parts) == 4 and parts[3] == "run" and method == "POST":
            job = jobs.get(schedule["job_id"])
            if job is None:
                raise ApiError(404, "计划关联的任务不存在")
            run_id = app.start_run(job, actor=self._actor())
            now = datetime.now(timezone.utc).replace(microsecond=0)
            next_at = now + timedelta(minutes=max(1, int(schedule["interval_minutes"])))
            app.store.mark_schedule_run(
                schedule_id, now.isoformat().replace("+00:00", "Z"),
                next_at.isoformat().replace("+00:00", "Z"),
            )
            app.store.append_audit(self._actor(), "schedule.run", schedule_id, {"run_id": run_id})
            self._send_json(202, {"run_id": run_id, "status": "running"})
            return
        raise ApiError(404, "接口不存在")

    def _jobs(self, method: str, parts: List[str], query: Dict[str, List[str]]) -> None:
        app = self.app
        if len(parts) == 2:
            if method in ("GET", "HEAD"):
                self._send_json(200, {"jobs": [redact_job(job) for job in app.store.list_jobs()]})
                return
            if method == "POST":
                payload = self._read_json()
                config = payload.get("config") if isinstance(payload.get("config"), dict) else payload
                try:
                    normalized = normalize_job(config)
                except ValueError as exc:
                    raise ApiError(400, str(exc)) from exc
                encrypted = encrypt_job_config(normalized, app.secret_box)
                job = app.store.save_job(encrypted)
                app.store.append_audit(self._actor(), "job.create", job["id"], {"name": job.get("name")})
                self._send_json(201, redact_job(job))
                return
            raise ApiError(405, "不支持的方法")

        job_id = parts[2]
        if len(parts) == 3:
            if method in ("GET", "HEAD"):
                job = app.store.get_job(job_id)
                if job is None:
                    raise ApiError(404, "审计任务不存在")
                self._send_json(200, redact_job(job))
                return
            if method == "PUT":
                payload = self._read_json()
                config = payload.get("config") if isinstance(payload.get("config"), dict) else payload
                try:
                    normalized = normalize_job(config)
                except ValueError as exc:
                    raise ApiError(400, str(exc)) from exc
                previous = app.store.get_job(job_id)
                if previous is None:
                    raise ApiError(404, "审计任务不存在")
                encrypted = encrypt_job_config(normalized, app.secret_box, previous=previous.get("config") or {})
                try:
                    job = app.store.save_job(encrypted, job_id=job_id)
                except KeyError as exc:
                    raise ApiError(404, "审计任务不存在") from exc
                app.store.append_audit(self._actor(), "job.update", job_id, {"name": job.get("name")})
                self._send_json(200, redact_job(job))
                return
            if method == "DELETE":
                keep_runs = str((query.get("keep_runs") or ["0"])[0]).lower() in ("1", "true", "yes")
                if not app.store.delete_job(job_id, keep_runs=keep_runs):
                    raise ApiError(404, "审计任务不存在")
                app.store.append_audit(self._actor(), "job.delete", job_id, {"keep_runs": keep_runs})
                self._send_json(200, {"ok": True})
                return
            raise ApiError(405, "不支持的方法")

        if len(parts) == 4 and parts[3] == "run" and method == "POST":
            job = app.store.get_job(job_id)
            if job is None:
                raise ApiError(404, "审计任务不存在")
            run_id = app.start_run(job, actor=self._actor())
            app.store.append_audit(self._actor(), "job.run", job_id, {"run_id": run_id})
            self._send_json(202, {"run_id": run_id, "status": "running"})
            return
        raise ApiError(404, "接口不存在")

    def _runs(self, method: str, parts: List[str], query: Dict[str, List[str]]) -> None:
        app = self.app
        if len(parts) == 2 and method in ("GET", "HEAD"):
            job_id = (query.get("job_id") or [None])[0]
            status = (query.get("status") or [None])[0]
            try:
                limit = int((query.get("limit") or ["30"])[0])
                offset = int((query.get("offset") or ["0"])[0])
            except ValueError:
                raise ApiError(400, "limit/offset 参数无效")
            runs = app.store.list_runs(job_id=job_id, status=status, limit=limit, offset=offset)
            self._send_json(200, {"runs": runs})
            return

        if len(parts) < 3:
            raise ApiError(404, "接口不存在")
        run_id = parts[2]
        if len(parts) == 3 and method in ("GET", "HEAD"):
            self._send_json(200, app.run_view(run_id))
            return
        if len(parts) == 3 and method == "DELETE":
            if not app.store.delete_run(run_id):
                raise ApiError(404, "运行记录不存在")
            self._send_json(200, {"ok": True})
            return
        if len(parts) == 4 and parts[3] == "export" and method in ("GET", "HEAD"):
            self._export(run_id, query)
            return
        if len(parts) == 4 and parts[3] == "log" and method in ("GET", "HEAD"):
            item = app.store.get_run(run_id)
            if item is None:
                raise ApiError(404, "运行记录不存在")
            text = app.read_log(run_id)
            if not text:
                raise ApiError(404, "该运行还没有日志文件")
            body = text.encode("utf-8")
            self._send_bytes(200, body, "text/plain; charset=utf-8", {
                "Content-Disposition": f'inline; filename="{run_id}.log"',
                "Cache-Control": "no-store",
            })
            return
        raise ApiError(404, "接口不存在")

    def _export(self, run_id: str, query: Dict[str, List[str]]) -> None:
        fmt = str((query.get("format") or ["html"])[0]).lower()
        item = self.app.store.get_run(run_id, include_result=True)
        if not item or not item.get("result"):
            raise ApiError(404, "该运行没有可导出的结果")
        result = item["result"]
        result.setdefault("id", run_id)
        result.setdefault("job_name", item.get("job_name"))
        if fmt == "html":
            body = render_html(result).encode("utf-8")
            content_type = "text/html; charset=utf-8"
            extension = "html"
        elif fmt == "csv":
            body = render_csv(result).encode("utf-8")
            content_type = "text/csv; charset=utf-8"
            extension = "csv"
        elif fmt == "json":
            body = render_json(result).encode("utf-8")
            content_type = "application/json; charset=utf-8"
            extension = "json"
        elif fmt == "pdf":
            try:
                body = render_pdf(result)
            except RuntimeError as exc:
                raise ApiError(400, str(exc)) from exc
            content_type = "application/pdf"
            extension = "pdf"
        else:
            raise ApiError(400, "format 仅支持 html / csv / json / pdf")
        filename = f"migaudit_{run_id}.{extension}"
        self._send_bytes(
            200,
            body,
            content_type,
            {
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    def _discover(self) -> None:
        payload = self._read_json()
        config = payload.get("connection") if isinstance(payload.get("connection"), dict) else payload
        try:
            connector = create_connector(config, base_dir=self.app.base_dir)
        except Exception as exc:
            raise ApiError(400, short_error(exc)) from exc
        try:
            connector.connect()
            names = connector.list_tables()
            tables = []
            for index, name in enumerate(names[:300]):
                columns = [column.to_dict() for column in connector.columns(name)]
                primary_key = connector.primary_key(name)
                rows = connector.estimate_rows(name) if index < 100 else None
                tables.append(
                    {
                        "name": name,
                        "columns": columns,
                        "primary_key": primary_key,
                        "row_estimate": rows,
                    }
                )
            info = {
                "ok": True,
                "dialect": connector.dialect,
                "detail": connector.describe(),
                "tables": tables,
                "truncated": len(names) > 300,
            }
        except Exception as exc:
            raise ApiError(400, f"读取表结构失败：{short_error(exc)}") from exc
        finally:
            connector.close()
        self._send_json(200, info)



def create_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    base_dir: Optional[str] = None,
    data_dir: Optional[str] = None,
    token: Optional[str] = None,
    read_token: Optional[str] = None,
) -> ThreadingHTTPServer:
    base = os.path.abspath(base_dir or os.getcwd())
    data = os.path.abspath(data_dir or os.path.join(base, "data"))
    token = str(token or os.environ.get("MIGAUDIT_API_TOKEN") or "")
    read_token = str(read_token or os.environ.get("MIGAUDIT_API_READ_TOKEN") or "")
    if host not in ("127.0.0.1", "localhost", "::1") and not token and not read_token:
        raise ValueError("绑定非回环地址时必须设置 MIGAUDIT_API_TOKEN 或 --token")
    app = App(base, data, token=token, read_token=read_token)
    handler = type("MigraAuditHandler", (Handler,), {"app": app})

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = True

    httpd = Server((host, port), handler)
    httpd.app = app  # type: ignore[attr-defined]
    app.start_scheduler()
    return httpd


def serve(
    host: str = "127.0.0.1",
    port: int = 8787,
    base_dir: Optional[str] = None,
    data_dir: Optional[str] = None,
    open_browser: bool = False,
    token: Optional[str] = None,
    tls_cert: Optional[str] = None,
    tls_key: Optional[str] = None,
    read_token: Optional[str] = None,
) -> None:
    httpd = create_server(host, port, base_dir, data_dir, token=token, read_token=read_token)
    if tls_cert or tls_key:
        if not tls_cert or not tls_key:
            raise ValueError("TLS 需要同时提供 --tls-cert 和 --tls-key")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=tls_cert, keyfile=tls_key)
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    url_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{url_host}:{httpd.server_address[1]}"
    print()
    print(f"  MigraAudit · {APP_SUBTITLE}")
    print(f"  ────────────────────────────────────────────")
    print(f"  控制台   {url}")
    print(f"  数据目录 {httpd.app.data_dir}")
    print(f"  按 Ctrl+C 停止")
    print()
    if open_browser:
        import webbrowser

        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  正在停止…")
    finally:
        httpd.server_close()
