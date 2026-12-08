"""SQLite 元数据存储：审计任务、运行记录与仪表盘聚合。"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional

from .util import now_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    config      TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id          TEXT PRIMARY KEY,
    job_id      TEXT NOT NULL,
    job_name    TEXT NOT NULL,
    status      TEXT NOT NULL,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    duration_ms INTEGER DEFAULT 0,
    summary     TEXT,
    result      TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_job ON runs(job_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at DESC);

CREATE TABLE IF NOT EXISTS users (
    id          TEXT PRIMARY KEY,
    username    TEXT UNIQUE NOT NULL,
    role        TEXT NOT NULL,
    token_hash  TEXT UNIQUE NOT NULL,
    created_at  TEXT NOT NULL,
    last_seen_at TEXT
);
CREATE TABLE IF NOT EXISTS schedules (
    id               TEXT PRIMARY KEY,
    job_id           TEXT NOT NULL,
    name             TEXT,
    interval_minutes INTEGER NOT NULL,
    enabled          INTEGER NOT NULL DEFAULT 1,
    last_run_at      TEXT,
    next_run_at      TEXT,
    created_at       TEXT NOT NULL,
    created_by       TEXT
);
CREATE INDEX IF NOT EXISTS idx_schedules_next ON schedules(enabled, next_run_at);
CREATE TABLE IF NOT EXISTS audit_events (
    id       TEXT PRIMARY KEY,
    ts       TEXT NOT NULL,
    actor    TEXT,
    action   TEXT NOT NULL,
    target   TEXT,
    detail   TEXT
);
CREATE INDEX IF NOT EXISTS idx_audit_events_ts ON audit_events(ts DESC);
"""

TERMINAL_STATUSES = ("passed", "warned", "failed", "error", "interrupted")


class Store:
    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        try:
            os.chmod(os.path.dirname(self.path), 0o700)
        except OSError:
            pass
        with self._connect() as conn:
            conn.executescript(SCHEMA)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn
        finally:
            conn.close()

    # ------------------------------------------------------------------ 任务
    @staticmethod
    def _job_row(row: sqlite3.Row) -> dict:
        config = {}
        try:
            config = json.loads(row["config"])
        except (ValueError, TypeError):
            pass
        return {
            "id": row["id"],
            "name": row["name"],
            "config": config,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "_updated_sort": row["updated_at"],
        }

    def list_jobs(self) -> List[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY updated_at DESC").fetchall()
            jobs = [self._job_row(row) for row in rows]
            latest: Dict[str, dict] = {}
            run_rows = conn.execute(
                "SELECT id, job_id, job_name, status, started_at, finished_at, duration_ms, summary "
                "FROM runs ORDER BY started_at DESC"
            ).fetchall()
            run_counts: Dict[str, int] = {}
            for run in run_rows:
                run_counts[run["job_id"]] = run_counts.get(run["job_id"], 0) + 1
                if run["job_id"] not in latest:
                    latest[run["job_id"]] = self._run_row(run)
        for job in jobs:
            job.pop("_updated_sort", None)
            job["last_run"] = latest.get(job["id"])
            job["run_count"] = run_counts.get(job["id"], 0)
            job["table_count"] = len((job.get("config") or {}).get("tables") or [])
        return jobs

    def get_job(self, job_id: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        job = self._job_row(row)
        job.pop("_updated_sort", None)
        return job

    def save_job(self, config: Dict[str, Any], job_id: Optional[str] = None) -> dict:
        from .util import new_id

        stamp = now_iso()
        name = str(config.get("name") or "未命名审计任务")
        payload = json.dumps(config, ensure_ascii=False)
        with self._connect() as conn:
            if job_id:
                existing = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if not existing:
                    raise KeyError(job_id)
                conn.execute(
                    "UPDATE jobs SET name = ?, config = ?, updated_at = ? WHERE id = ?",
                    (name, payload, stamp, job_id),
                )
                conn.commit()
                return self.get_job(job_id) or {}
            job_id = new_id("job")
            conn.execute(
                "INSERT INTO jobs (id, name, config, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (job_id, name, payload, stamp, stamp),
            )
            conn.commit()
        return self.get_job(job_id) or {}

    def delete_job(self, job_id: str, keep_runs: bool = False) -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            if not keep_runs:
                conn.execute("DELETE FROM runs WHERE job_id = ?", (job_id,))
            conn.commit()
        return True

    # ------------------------------------------------------------------ 运行
    @staticmethod
    def _run_row(row: sqlite3.Row, include_result: bool = False) -> dict:
        summary = {}
        try:
            summary = json.loads(row["summary"]) if row["summary"] else {}
        except (ValueError, TypeError):
            summary = {}
        item = {
            "id": row["id"],
            "job_id": row["job_id"],
            "job_name": row["job_name"],
            "status": row["status"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "duration_ms": row["duration_ms"] or 0,
            "summary": summary,
        }
        if include_result:
            try:
                item["result"] = json.loads(row["result"]) if row["result"] else None
            except (ValueError, TypeError):
                item["result"] = None
        return item

    def create_run(self, run_id: str, job_id: str, job_name: str, started_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO runs (id, job_id, job_name, status, started_at, summary, result, created_at) "
                "VALUES (?, ?, ?, 'running', ?, ?, NULL, ?)",
                (run_id, job_id, job_name, started_at, json.dumps({}, ensure_ascii=False), started_at),
            )
            conn.commit()

    def finish_run(self, run_id: str, result: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE runs SET status = ?, finished_at = ?, duration_ms = ?, summary = ?, result = ? "
                "WHERE id = ?",
                (
                    result.get("status", "error"),
                    result.get("finished_at") or now_iso(),
                    int(result.get("duration_ms") or 0),
                    json.dumps(result.get("summary") or {}, ensure_ascii=False),
                    json.dumps(result, ensure_ascii=False, default=str),
                    run_id,
                ),
            )
            conn.commit()

    def get_run(self, run_id: str, include_result: bool = True) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not row:
            return None
        return self._run_row(row, include_result=include_result)

    def list_runs(
        self,
        job_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[dict]:
        clauses = []
        params: List[Any] = []
        if job_id:
            clauses.append("job_id = ?")
            params.append(job_id)
        if status:
            clauses.append("status = ?")
            params.append(status)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        params.extend([max(1, min(500, int(limit))), max(0, int(offset))])
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM runs{where} ORDER BY started_at DESC LIMIT ? OFFSET ?", params
            ).fetchall()
        return [self._run_row(row) for row in rows]

    def delete_run(self, run_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))
            conn.commit()
            return cursor.rowcount > 0

    def mark_interrupted(self) -> int:
        """服务重启后，把遗留的“运行中”记录标记为中断。"""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE runs SET status = 'interrupted', finished_at = ? WHERE status = 'running'",
                (now_iso(),),
            )
            conn.commit()
            return cursor.rowcount

    # ------------------------------------------------------------------ 用户/计划/审计事件
    @staticmethod
    def hash_token(token: str) -> str:
        return hashlib.sha256(str(token).encode("utf-8")).hexdigest()

    @staticmethod
    def _user_row(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"], "username": row["username"], "role": row["role"],
            "created_at": row["created_at"], "last_seen_at": row["last_seen_at"],
        }

    def create_user(self, username: str, role: str, token: str, created_by: str = "") -> dict:
        from .util import new_id

        now = now_iso()
        user_id = new_id("user")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO users (id, username, role, token_hash, created_at) VALUES (?,?,?,?,?)",
                (user_id, username, role, self.hash_token(token), now),
            )
            conn.commit()
            self._audit_with(conn, created_by, "user.create", user_id, {"username": username, "role": role})
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return self._user_row(row)

    def list_users(self) -> List[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at").fetchall()
        return [self._user_row(row) for row in rows]

    def get_user_by_token(self, token: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE token_hash = ?", (self.hash_token(token),)
            ).fetchone()
            if row:
                conn.execute("UPDATE users SET last_seen_at = ? WHERE id = ?", (now_iso(), row["id"]))
                conn.commit()
        return self._user_row(row) if row else None

    def delete_user(self, user_id: str, actor: str = "") -> bool:
        with self._connect() as conn:
            row = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
            self._audit_with(conn, actor, "user.delete", user_id, {"username": row["username"]})
            return True

    @staticmethod
    def _schedule_row(row: sqlite3.Row) -> dict:
        return {
            "id": row["id"], "job_id": row["job_id"], "name": row["name"],
            "interval_minutes": int(row["interval_minutes"] or 0),
            "enabled": bool(row["enabled"]), "last_run_at": row["last_run_at"],
            "next_run_at": row["next_run_at"], "created_at": row["created_at"],
            "created_by": row["created_by"],
        }

    def create_schedule(self, job_id: str, interval_minutes: int, enabled: bool = True,
                        name: str = "", created_by: str = "") -> dict:
        from datetime import datetime, timedelta, timezone
        from .util import new_id

        now = datetime.now(timezone.utc).replace(microsecond=0)
        next_at = now + timedelta(minutes=max(1, int(interval_minutes)))
        schedule_id = new_id("sch")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO schedules (id, job_id, name, interval_minutes, enabled, next_run_at, created_at, created_by) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (schedule_id, job_id, name or None, max(1, int(interval_minutes)), 1 if enabled else 0,
                 next_at.isoformat().replace("+00:00", "Z"), now.isoformat().replace("+00:00", "Z"), created_by),
            )
            conn.commit()
            self._audit_with(conn, created_by, "schedule.create", schedule_id, {"job_id": job_id, "interval_minutes": interval_minutes})
            row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
        return self._schedule_row(row)

    def list_schedules(self) -> List[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM schedules ORDER BY created_at DESC").fetchall()
        return [self._schedule_row(row) for row in rows]

    def get_schedule(self, schedule_id: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
        return self._schedule_row(row) if row else None

    def update_schedule(self, schedule_id: str, **fields: Any) -> Optional[dict]:
        allowed = {"name", "interval_minutes", "enabled", "next_run_at", "last_run_at"}
        updates = {key: value for key, value in fields.items() if key in allowed}
        if not updates:
            return self.get_schedule(schedule_id)
        if "enabled" in updates:
            updates["enabled"] = 1 if updates["enabled"] else 0
        if "interval_minutes" in updates:
            updates["interval_minutes"] = max(1, int(updates["interval_minutes"]))
        with self._connect() as conn:
            sets = ", ".join(f"{key} = ?" for key in updates)
            conn.execute(f"UPDATE schedules SET {sets} WHERE id = ?", (*updates.values(), schedule_id))
            conn.commit()
            row = conn.execute("SELECT * FROM schedules WHERE id = ?", (schedule_id,)).fetchone()
        return self._schedule_row(row) if row else None

    def delete_schedule(self, schedule_id: str, actor: str = "") -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
            conn.commit()
            if cursor.rowcount:
                self._audit_with(conn, actor, "schedule.delete", schedule_id, {})
            return cursor.rowcount > 0

    def due_schedules(self) -> List[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM schedules WHERE enabled = 1 AND next_run_at IS NOT NULL AND next_run_at <= ?",
                (now_iso(),),
            ).fetchall()
        return [self._schedule_row(row) for row in rows]

    def mark_schedule_run(self, schedule_id: str, last_run_at: str, next_run_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE schedules SET last_run_at = ?, next_run_at = ? WHERE id = ?",
                (last_run_at, next_run_at, schedule_id),
            )
            conn.commit()

    def append_audit(self, actor: str, action: str, target: str = "", detail: Any = None) -> None:
        with self._connect() as conn:
            self._audit_with(conn, actor, action, target, detail)

    @staticmethod
    def _audit_with(conn: sqlite3.Connection, actor: str, action: str, target: str, detail: Any) -> None:
        from .util import new_id

        conn.execute(
            "INSERT INTO audit_events (id, ts, actor, action, target, detail) VALUES (?,?,?,?,?,?)",
            (new_id("evt"), now_iso(), actor or "system", action, target or "",
             json.dumps(detail or {}, ensure_ascii=False, default=str)),
        )
        conn.commit()

    def list_audit_events(self, limit: int = 100) -> List[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_events ORDER BY ts DESC LIMIT ?", (max(1, min(500, int(limit))),)
            ).fetchall()
        return [dict(row) for row in rows]

    # ------------------------------------------------------------------ 仪表盘
    def dashboard(self) -> dict:
        with self._connect() as conn:
            job_count = int(conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0])
            run_count = int(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0])
            job_rows = conn.execute("SELECT * FROM jobs ORDER BY updated_at DESC").fetchall()
            run_rows = conn.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT 60"
            ).fetchall()
        jobs = [self._job_row(row) for row in job_rows]
        runs = [self._run_row(row) for row in run_rows]

        latest_by_job: Dict[str, dict] = {}
        for run in runs:
            latest_by_job.setdefault(run["job_id"], run)

        severity = {"critical": 0, "major": 0, "minor": 0, "info": 0}
        findings = 0
        for run in latest_by_job.values():
            summary = run.get("summary") or {}
            for key in severity:
                severity[key] += int((summary.get("severity") or {}).get(key) or 0)
            findings += int(summary.get("findings") or 0)

        finished = [run for run in runs if run["status"] in TERMINAL_STATUSES]
        pass_rate = None
        if finished:
            passed = sum(1 for run in finished[:20] if run["status"] == "passed")
            pass_rate = round(passed * 100.0 / min(20, len(finished[:20])), 1)

        latest_run = runs[0] if runs else None
        trend = [
            {
                "id": run["id"],
                "status": run["status"],
                "started_at": run["started_at"],
                "failed": int((run.get("summary") or {}).get("failed") or 0),
                "warned": int((run.get("summary") or {}).get("warned") or 0),
                "checks": int((run.get("summary") or {}).get("checks") or 0),
                "duration_ms": run["duration_ms"],
            }
            for run in reversed(runs[:14])
        ]

        workspace_jobs = []
        for job in jobs[:6]:
            latest = latest_by_job.get(job["id"])
            workspace_jobs.append(
                {
                    "id": job["id"],
                    "name": job["name"],
                    "table_count": len((job.get("config") or {}).get("tables") or []),
                    "last_status": latest["status"] if latest else None,
                    "last_run_at": latest["started_at"] if latest else None,
                    "last_run_id": latest["id"] if latest else None,
                }
            )

        hot_tables: List[dict] = []
        for run in list(latest_by_job.values())[:4]:
            if run["status"] not in ("failed", "error", "warned"):
                continue
            detail = self.get_run(run["id"], include_result=True)
            if not detail or not detail.get("result"):
                continue
            for table in detail["result"].get("tables") or []:
                if table.get("status") in ("failed", "error", "warned"):
                    failed = [
                        {"name": item.get("name"), "status": item.get("status"), "message": item.get("message")}
                        for item in table.get("checks") or []
                        if item.get("status") in ("fail", "error", "warn")
                    ]
                    hot_tables.append(
                        {
                            "table": table.get("name"),
                            "status": table.get("status"),
                            "job_name": run["job_name"],
                            "run_id": run["id"],
                            "failed_checks": failed[:3],
                        }
                    )
            if len(hot_tables) >= 8:
                break

        return {
            "kpis": {
                "jobs": job_count,
                "runs": run_count,
                "pass_rate": pass_rate,
                "findings": findings,
                "critical": severity["critical"],
                "major": severity["major"],
                "source_rows": int((latest_run or {}).get("summary", {}).get("source_rows") or 0)
                if latest_run
                else 0,
                "target_rows": int((latest_run or {}).get("summary", {}).get("target_rows") or 0)
                if latest_run
                else 0,
                "last_run_at": latest_run["started_at"] if latest_run else None,
                "last_run_status": latest_run["status"] if latest_run else None,
            },
            "severity": severity,
            "trend": trend,
            "recent_runs": runs[:8],
            "jobs": workspace_jobs,
            "hot_tables": hot_tables[:8],
        }
