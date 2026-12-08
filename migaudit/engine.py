"""审计编排引擎：加载任务、执行检查、汇总结果。"""
from __future__ import annotations

import copy
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from .checks import (
    CHECK_BY_ID,
    CHECK_FUNCTIONS,
    DEFAULT_IGNORE_TABLES,
    DEFAULT_TABLE_CHECKS,
    AuditContext,
    check_inventory,
    check_meta,
    err,
    make,
)
from .connectors import BaseConnector, ConnectorError, MappedConnector, create_connector
from .diagnostics import bilingual_error
from .trace import event_for_message, exception_event, new_trace_id
from .util import (
    any_glob,
    duration_ms,
    now_iso,
    overall_status,
    short_error,
)

ProgressFn = Callable[[int, str], None]


def normalize_job(job: Dict[str, Any]) -> Dict[str, Any]:
    """校验并规范化任务配置，拒绝明显错误的输入。"""
    if not isinstance(job, dict):
        raise ValueError("任务配置必须是 JSON 对象")
    normalized = copy.deepcopy(job)
    normalized["name"] = str(normalized.get("name") or "未命名审计任务").strip()[:120]

    for key, label in (("source", "源库"), ("target", "目标库")):
        config = normalized.get(key)
        if not isinstance(config, dict) or not config:
            raise ValueError(f"缺少{label}连接配置")
        config.setdefault("type", "sqlite")
        kind = str(config.get("type")).lower()
        kind = {
            "postgresql": "postgres", "pg": "postgres",
            "open_gauss": "opengauss",
            "oracledb": "oracle",
            "sqlserver": "mssql", "sql_server": "mssql",
            "dm": "dameng",
            "mongo": "mongodb",
        }.get(kind, kind)
        config["type"] = kind
        if kind == "sqlite":
            if not str(config.get("path") or "").strip():
                raise ValueError(f"{label}（SQLite）缺少 path")
        elif kind == "mongodb":
            if not str(config.get("database") or "").strip():
                raise ValueError(f"{label}（MongoDB）缺少 database")
            if not str(config.get("uri") or "").strip() and not str(config.get("host") or "").strip():
                raise ValueError(f"{label}（MongoDB）需要 uri 或 host")
        elif kind == "oracle":
            if not str(config.get("dsn") or "").strip() and not str(config.get("host") or "").strip():
                raise ValueError(f"{label}（Oracle）缺少 host 或 dsn")
            if not str(config.get("user") or "").strip():
                raise ValueError(f"{label}（Oracle）缺少 user")
            if not str(config.get("dsn") or "").strip() and not str(config.get("service_name") or config.get("database") or "").strip():
                raise ValueError(f"{label}（Oracle）缺少 service_name / database")
        elif kind == "dameng":
            if not str(config.get("host") or "").strip():
                raise ValueError(f"{label}（达梦）缺少 host")
            if not str(config.get("user") or "").strip():
                raise ValueError(f"{label}（达梦）缺少 user")
        else:
            if not str(config.get("host") or "").strip():
                raise ValueError(f"{label}（{kind}）缺少 host")
            if not str(config.get("database") or "").strip():
                raise ValueError(f"{label}（{kind}）缺少 database")
            if not str(config.get("user") or "").strip():
                raise ValueError(f"{label}（{kind}）缺少 user")
        if config.get("query_timeout") is not None:
            config["query_timeout"] = max(5, min(3600, int(config["query_timeout"])))

    options = normalized.get("options")
    normalized["options"] = options if isinstance(options, dict) else {}
    opts = normalized["options"]
    opts["sample_limit"] = max(1, min(500, int(opts.get("sample_limit") or 50)))
    opts["diff_max_rows"] = max(100, min(2_000_000, int(opts.get("diff_max_rows") or 50000)))
    opts["parallel_tables"] = max(1, min(8, int(opts.get("parallel_tables") or 1)))
    opts["retries"] = max(0, min(3, int(opts.get("retries") or 0)))
    opts["redact"] = bool(opts.get("redact", True))
    opts["inventory"] = bool(opts.get("inventory", True))
    if not isinstance(opts.get("ignore_tables"), list):
        opts["ignore_tables"] = list(DEFAULT_IGNORE_TABLES)
    if not isinstance(opts.get("redact_pattern"), str):
        opts["redact_pattern"] = ""

    defaults = normalized.get("defaults")
    normalized["defaults"] = defaults if isinstance(defaults, dict) else {}
    if not isinstance(normalized["defaults"].get("tolerance"), dict):
        normalized["defaults"].pop("tolerance", None)

    raw_tables = normalized.get("tables")
    if raw_tables is None:
        raw_tables = []
    if not isinstance(raw_tables, list):
        raise ValueError("tables 必须是数组")
    tables: List[dict] = []
    seen = set()
    for item in raw_tables:
        if isinstance(item, str):
            config: Dict[str, Any] = {"name": item}
        elif isinstance(item, dict):
            config = copy.deepcopy(item)
        else:
            continue
        name = str(config.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        config["name"] = name
        pk = config.get("pk")
        if isinstance(pk, str):
            config["pk"] = [part.strip() for part in pk.split(",") if part.strip()]
        elif pk is not None and not isinstance(pk, list):
            config.pop("pk", None)
        ignore = config.get("ignore_columns")
        if isinstance(ignore, str):
            config["ignore_columns"] = [part.strip() for part in ignore.split(",") if part.strip()]
        elif ignore is not None and not isinstance(ignore, list):
            config.pop("ignore_columns", None)
        if config.get("unique_keys") is not None and not isinstance(config["unique_keys"], list):
            config["unique_keys"] = [config["unique_keys"]]
        if config.get("relations") is not None and not isinstance(config["relations"], list):
            config["relations"] = []
        if config.get("checks") is not None and not isinstance(config["checks"], list):
            config.pop("checks", None)
        if config.get("tolerance") is not None and not isinstance(config["tolerance"], dict):
            config.pop("tolerance", None)
        if config.get("column_map") is not None:
            if not isinstance(config["column_map"], dict):
                config.pop("column_map", None)
            else:
                config["column_map"] = {
                    str(left): str(right) for left, right in config["column_map"].items()
                    if str(left).strip() and str(right).strip()
                }
        config.setdefault("check_pk", True)
        tables.append(config)
    normalized["tables"] = tables
    return normalized


def resolve_checks(table: Dict[str, Any], job: Dict[str, Any]) -> List[str]:
    valid = [check_id for check_id, meta in CHECK_BY_ID.items() if meta.get("scope") == "table"]
    configured = table.get("checks")
    if configured is None:
        configured = (job.get("defaults") or {}).get("checks")
    if configured is None:
        checks = list(DEFAULT_TABLE_CHECKS)
        if table.get("partition"):
            checks.append("partition")
        return checks
    result: List[str] = []
    for item in configured:
        check_id = str(item).strip()
        if check_id in valid and check_id not in result:
            result.append(check_id)
    return result


def _zero_summary() -> dict:
    return {
        "tables": 0,
        "tables_failed": 0,
        "tables_warned": 0,
        "tables_passed": 0,
        "tables_skipped": 0,
        "checks": 0,
        "passed": 0,
        "warned": 0,
        "failed": 0,
        "errored": 0,
        "skipped": 0,
        "source_rows": 0,
        "target_rows": 0,
        "rows_known": False,
        "findings": 0,
        "severity": {"critical": 0, "major": 0, "minor": 0, "info": 0},
        "verdict": "",
    }


def _summary_for(tables: List[dict], global_checks: List[dict]) -> dict:
    all_checks = list(global_checks)
    for table in tables:
        all_checks.extend(table.get("checks") or [])
    summary = _zero_summary()
    summary["tables"] = len(tables)
    summary["checks"] = len(all_checks)
    for item in all_checks:
        status = item.get("status")
        key = {
            "pass": "passed",
            "warn": "warned",
            "fail": "failed",
            "error": "errored",
            "skip": "skipped",
        }.get(status)
        if key:
            summary[key] += 1
        if status in ("fail", "warn", "error"):
            severity = str(item.get("severity") or "major")
            if severity in summary["severity"]:
                summary["severity"][severity] += 1
    for table in tables:
        status = table.get("status")
        if status == "failed" or status == "error":
            summary["tables_failed"] += 1
        elif status == "warned":
            summary["tables_warned"] += 1
        elif status == "skipped":
            summary["tables_skipped"] += 1
        else:
            summary["tables_passed"] += 1
    rows_known = bool(tables)
    source_rows = 0
    target_rows = 0
    for table in tables:
        if table.get("source_rows") is None or table.get("target_rows") is None:
            rows_known = False
        else:
            source_rows += int(table["source_rows"])
            target_rows += int(table["target_rows"])
    summary["source_rows"] = source_rows
    summary["target_rows"] = target_rows
    summary["rows_known"] = rows_known
    summary["findings"] = summary["failed"] + summary["warned"] + summary["errored"]
    if summary["errored"]:
        summary["verdict"] = f"{summary['errored']} 项检查执行出错，需排查"
    elif summary["failed"]:
        summary["verdict"] = f"发现 {summary['failed']} 项失败、{summary['warned']} 项警告"
    elif summary["warned"]:
        summary["verdict"] = f"全部通过，但有 {summary['warned']} 项警告"
    else:
        summary["verdict"] = f"{summary['passed']} 项检查全部通过"
    return summary


def _timed(
    check_id: str,
    func: Callable[..., dict],
    *args: Any,
    trace_id: Optional[str] = None,
    context: Optional[Dict[str, Any]] = None,
) -> dict:
    started = time.monotonic()
    try:
        result = func(*args)
        if not isinstance(result, dict):
            result = err(check_id, "检查函数未返回有效结果")
    except Exception as exc:  # 单项检查异常不应中断整个任务
        result = err(check_id, short_error(exc))
        if trace_id:
            result["diagnostic"] = exception_event(
                exc, "check", trace_id, {"check": check_id, **(context or {})}
            )
    result.setdefault("name", check_meta(check_id).get("name", check_id))
    result["duration_ms"] = duration_ms(started)
    result.setdefault("metrics", {})
    result.setdefault("details", [])
    result.setdefault("severity", check_meta(check_id).get("severity", "major"))
    return result


def _load_columns(connector: BaseConnector, table: str) -> tuple:
    columns = connector.columns(table)
    pk = connector.primary_key(table)
    return columns, pk


def _progress(progress: Optional[ProgressFn], percent: int, label: str) -> None:
    if not progress:
        return
    try:
        progress(max(0, min(100, int(percent))), label)
    except Exception:
        pass


def _process_table(
    source: BaseConnector,
    target: BaseConnector,
    table: dict,
    check_ids: List[str],
    source_tables: set,
    target_tables: set,
    job: dict,
    options: dict,
    trace_id: str,
    progress: Optional[ProgressFn],
    progress_lock: threading.Lock,
    counter: list,
    total_checks: int,
) -> tuple:
    """执行单表检查，返回 (table_result, diagnostics_events)；可由线程池调用。"""
    table_name = table["name"]
    table_started = time.monotonic()
    source_exists = table_name in source_tables
    target_exists = table_name in target_tables
    source_columns = []
    target_columns = []
    source_pk: List[str] = []
    target_pk: List[str] = []
    metadata_error = None
    metadata_diagnostic = None
    column_map = table.get("column_map") or {}
    target_context = MappedConnector(target, table_name, column_map) if column_map else target
    try:
        if source_exists:
            source_columns, source_pk = _load_columns(source, table_name)
        if target_exists:
            target_columns, target_pk = _load_columns(target_context, table_name)
    except Exception as exc:
        metadata_error = short_error(exc)
        metadata_diagnostic = exception_event(
            exc, "metadata", trace_id,
            {"table": table_name, "scope": "table_metadata"},
        )

    context = AuditContext(
        source=source,
        target=target_context,
        table=table,
        job=job,
        source_exists=source_exists,
        target_exists=target_exists,
        source_columns=source_columns,
        target_columns=target_columns,
        source_pk=source_pk,
        target_pk=target_pk,
        sample_limit=int(options.get("sample_limit") or 50),
        redact=bool(options.get("redact", True)),
        redact_pattern=str(options.get("redact_pattern") or ""),
    )
    checks: List[dict] = []
    diagnostics: List[dict] = []
    if metadata_error:
        checks.append({
            "id": "metadata",
            "name": "表元数据",
            "status": "error",
            "severity": "critical",
            "message": f"读取表结构失败：{metadata_error}",
            "metrics": {},
            "details": [],
            "duration_ms": 0,
            "diagnostic": metadata_diagnostic,
        })
        if metadata_diagnostic:
            diagnostics.append(metadata_diagnostic)

    for check_id in check_ids:
        with progress_lock:
            counter[0] += 1
            pct = 8 + int(counter[0] * 90 / total_checks)
        _progress(progress, pct, f"{table_name} · {check_meta(check_id).get('name', check_id)}")
        function = CHECK_FUNCTIONS.get(check_id)
        if function is None:
            check_result = err(check_id, f"未知检查项：{check_id}")
        else:
            check_result = _timed(
                check_id, function, context,
                trace_id=trace_id, context={"table": table_name},
            )
        if check_result.get("diagnostic"):
            diagnostics.append(check_result["diagnostic"])
        checks.append(check_result)
        with progress_lock:
            pct = 8 + int(counter[0] * 90 / total_checks)
        _progress(progress, pct, f"完成 {table_name} · {check_result.get('name', check_id)}")

    table_status = overall_status(item.get("status", "skip") for item in checks)
    count_check = next((item for item in checks if item.get("id") == "count"), None)
    source_rows = (count_check.get("metrics") or {}).get("source_rows") if count_check else None
    target_rows = (count_check.get("metrics") or {}).get("target_rows") if count_check else None
    return {
        "name": table_name,
        "status": table_status,
        "checks": checks,
        "source_rows": source_rows,
        "target_rows": target_rows,
        "duration_ms": duration_ms(table_started),
    }, diagnostics


def _worker_error_table(table: dict, exc: BaseException, trace_id: str) -> tuple:
    diagnostic = exception_event(
        exc, "table_worker", trace_id,
        {"table": table.get("name")},
    )
    return {
        "name": table.get("name"),
        "status": "error",
        "checks": [{
            "id": "execution",
            "name": "表执行",
            "status": "error",
            "severity": "critical",
            "message": f"表审计执行失败：{short_error(exc)}",
            "metrics": {},
            "details": [diagnostic],
            "duration_ms": 0,
            "diagnostic": diagnostic,
        }],
        "source_rows": None,
        "target_rows": None,
        "duration_ms": 0,
    }, [diagnostic]


def _parallel_tables(
    plan: list,
    normalized: dict,
    source_tables: set,
    target_tables: set,
    base_dir: Optional[str],
    trace_id: str,
    progress: Optional[ProgressFn],
    workers: int,
) -> tuple:
    """按表并行执行；每个 worker 使用独立的源/目标连接。"""
    tasks: queue.Queue = queue.Queue()
    for index, item in enumerate(plan):
        tasks.put((index, item))
    results: List[Optional[dict]] = [None] * len(plan)
    diagnostics: List[dict] = []
    diag_lock = threading.Lock()
    progress_lock = threading.Lock()
    total_checks = max(1, sum(len(check_ids) for _, check_ids in plan))
    counter = [0]

    def worker() -> None:
        source = None
        target = None
        try:
            try:
                source = create_connector(normalized["source"], base_dir=base_dir)
                target = create_connector(normalized["target"], base_dir=base_dir)
                source.connect()
                target.connect()
            except Exception as exc:
                # 连接初始化失败：把剩余任务全部落成错误表，避免线程池死锁。
                while True:
                    item = tasks.get()
                    try:
                        if item is None:
                            return
                        index, (table, check_ids) = item
                        table_result, events = _worker_error_table(table, exc, trace_id)
                        results[index] = table_result
                        with diag_lock:
                            diagnostics.extend(events)
                    finally:
                        tasks.task_done()

            while True:
                item = tasks.get()
                try:
                    if item is None:
                        return
                    try:
                        index, (table, check_ids) = item
                        table_result, events = _process_table(
                            source, target, table, check_ids, source_tables, target_tables,
                            normalized, normalized["options"], trace_id, progress,
                            progress_lock, counter, total_checks,
                        )
                        results[index] = table_result
                        with diag_lock:
                            diagnostics.extend(events)
                    except Exception as exc:
                        index, (table, check_ids) = item
                        table_result, events = _worker_error_table(table, exc, trace_id)
                        results[index] = table_result
                        with diag_lock:
                            diagnostics.extend(events)
                finally:
                    tasks.task_done()
        finally:
            for connector in (source, target):
                if connector is not None:
                    connector.close()

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="migaudit-table") as pool:
        futures = [pool.submit(worker) for _ in range(workers)]
        tasks.join()
        for _ in futures:
            tasks.put(None)
        tasks.join()
        for future in futures:
            future.result()
    return [item for item in results if item is not None], diagnostics


def run_audit(
    job: Dict[str, Any],
    base_dir: Optional[str] = None,
    progress: Optional[ProgressFn] = None,
    trace_id: Optional[str] = None,
    log_path: Optional[str] = None,
) -> dict:
    """执行一次审计，返回完整结果字典（不写入存储）。

    trace_id/log_path 由服务层传入，用于把运行、检查异常和日志串起来。
    """
    started_at = now_iso()
    started = time.monotonic()
    trace_id = trace_id or new_trace_id()
    normalized = normalize_job(job)
    result: Dict[str, Any] = {
        "job_name": normalized["name"],
        "status": "running",
        "started_at": started_at,
        "finished_at": None,
        "duration_ms": 0,
        "source": {},
        "target": {},
        "summary": _zero_summary(),
        "global_checks": [],
        "tables": [],
        "error": None,
        "diagnostics": {
            "trace_id": trace_id,
            "log_path": log_path or "",
            "generated_at": started_at,
            "events": [],
        },
        "config": {
            "tables": normalized["tables"],
            "options": normalized["options"],
            "defaults": normalized["defaults"],
        },
    }
    source: Optional[BaseConnector] = None
    target: Optional[BaseConnector] = None
    try:
        _progress(progress, 1, "连接数据库")
        source = create_connector(normalized["source"], base_dir=base_dir)
        target = create_connector(normalized["target"], base_dir=base_dir)
        source.connect()
        target.connect()
        result["source"] = source.describe()
        result["target"] = target.describe()

        _progress(progress, 4, "读取元数据")
        preflight = make(
            "preflight",
            "pass",
            f"{source.dialect} → {target.dialect}，只读模式",
            {
                "source": source.describe(),
                "target": target.describe(),
                "source_version": str(source.scalar(source.version_sql()) or ""),
                "target_version": str(target.scalar(target.version_sql()) or ""),
                "source_tables": len(source.list_tables()),
                "target_tables": len(target.list_tables()),
            },
            severity="info",
        )
        preflight["duration_ms"] = 0
        result["global_checks"].append(preflight)

        options = normalized["options"]
        if options.get("inventory", True):
            _progress(progress, 7, "核对表清单")
            inventory_result = _timed(
                "inventory", check_inventory, source, target, normalized,
                trace_id=trace_id, context={"scope": "inventory"},
            )
            result["global_checks"].append(inventory_result)
            if inventory_result.get("diagnostic"):
                result["diagnostics"]["events"].append(inventory_result["diagnostic"])

        tables = normalized["tables"]
        if not tables:
            patterns = list(options.get("ignore_tables") or DEFAULT_IGNORE_TABLES)
            discovered = [
                name
                for name in source.list_tables()
                if not any_glob(name, patterns)
            ]
            if not discovered:
                raise ConnectorError("源库中没有可审计的表（检查 ignore_tables 配置）")
            tables = [{"name": name, "check_pk": True} for name in discovered]
            result["config"]["tables"] = tables

        plan = [(table, resolve_checks(table, normalized)) for table in tables]
        total_checks = max(1, sum(len(checks) for _, checks in plan))
        source_tables = set(source.list_tables())
        target_tables = set(target.list_tables())
        workers = int(options.get("parallel_tables") or 1)
        if workers > 1 and len(plan) > 1:
            result["tables"], parallel_events = _parallel_tables(
                plan, normalized, source_tables, target_tables, base_dir,
                trace_id, progress, min(workers, len(plan)),
            )
            result["diagnostics"]["events"].extend(parallel_events)
        else:
            progress_lock = threading.Lock()
            counter = [0]
            for table, check_ids in plan:
                table_result, events = _process_table(
                    source, target, table, check_ids, source_tables, target_tables,
                    normalized, options, trace_id, progress,
                    progress_lock, counter, total_checks,
                )
                result["tables"].append(table_result)
                result["diagnostics"]["events"].extend(events)

        result["summary"] = _summary_for(result["tables"], result["global_checks"])
        result["status"] = overall_status(
            item.get("status", "skip")
            for item in (result["global_checks"] + [
                check for table in result["tables"] for check in table["checks"]
            ])
        )
        _progress(progress, 100, "审计完成")
    except Exception as exc:
        result["status"] = "error"
        result["error"] = short_error(exc)
        info = bilingual_error(result["error"])
        diagnostic = exception_event(
            exc, "run", trace_id,
            {
                "job_name": normalized.get("name"),
                "source_type": (normalized.get("source") or {}).get("type"),
                "target_type": (normalized.get("target") or {}).get("type"),
                "table_count": len(result.get("tables") or []),
            },
            code=info.get("error_code") or "EXECUTION_ERROR",
            zh=info.get("error_zh"),
            en=info.get("error_en"),
        )
        result["diagnostics"]["events"].append(diagnostic)
        if not result["global_checks"]:
            result["global_checks"] = []
        result["global_checks"].append(
            {
                "id": "execution",
                "name": "任务执行",
                "status": "error",
                "severity": "critical",
                "message": result["error"],
                "metrics": {"trace_id": trace_id, "error_code": diagnostic["code"]},
                "details": [diagnostic],
                "duration_ms": 0,
                "diagnostic": diagnostic,
            }
        )
        result["summary"] = _summary_for(result["tables"], result["global_checks"])
        _progress(progress, 100, "执行失败")
    finally:
        if source is not None:
            source.close()
        if target is not None:
            target.close()
        result["finished_at"] = now_iso()
        result["duration_ms"] = duration_ms(started)
        result["diagnostics"]["finished_at"] = result["finished_at"]
        result["diagnostics"]["duration_ms"] = result["duration_ms"]
        result["diagnostics"]["error_count"] = len(result["diagnostics"].get("events") or [])

    return result
