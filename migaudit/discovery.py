"""数据库自动检测：端口扫描 + 驱动探测。

只做用户显式发起的连接探测；不缓存凭据，不落盘。
"""
from __future__ import annotations

import copy
import socket
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .connectors import safe_test_connection

LABELS = {
    "sqlite": "SQLite",
    "mysql": "MySQL",
    "postgres": "PostgreSQL",
    "opengauss": "openGauss",
    "oracle": "Oracle",
    "mssql": "SQL Server",
    "dameng": "达梦 DM",
    "mongodb": "MongoDB",
}

# 端口 -> 可能的数据库类型。5432 同时可能是 PostgreSQL/openGauss。
PORT_CANDIDATES: Dict[int, Tuple[str, ...]] = {
    3306: ("mysql",),
    3307: ("mysql",),
    5432: ("postgres", "opengauss"),
    5433: ("postgres",),
    5434: ("postgres",),
    5435: ("postgres",),
    1521: ("oracle",),
    1522: ("oracle",),
    1433: ("mssql",),
    1434: ("mssql",),
    5236: ("dameng",),
    5237: ("dameng",),
    27017: ("mongodb",),
    27018: ("mongodb",),
}

COMMON_PORTS: Tuple[int, ...] = tuple(PORT_CANDIDATES.keys())
ALL_TYPES: Tuple[str, ...] = ("mysql", "postgres", "opengauss", "oracle", "mssql", "dameng", "mongodb")
NETWORK_KEYS = (
    "path", "uri", "host", "user", "password", "database", "schema", "auth_source",
    "sslmode", "ssl_ca", "query_timeout",
)


def _is_open(host: str, port: int, timeout: float) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        return sock.connect_ex((host, port)) == 0
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def scan_ports(host: str, ports: Iterable[int], timeout: float = 0.45) -> List[int]:
    unique = []
    for port in ports:
        try:
            value = int(port)
        except (TypeError, ValueError):
            continue
        if 0 < value < 65536 and value not in unique:
            unique.append(value)
    if not unique:
        return []
    workers = min(16, max(1, len(unique)))
    open_ports: List[int] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_is_open, host, port, timeout): port for port in unique}
        for future in as_completed(futures):
            try:
                if future.result():
                    open_ports.append(futures[future])
            except Exception:
                pass
    return sorted(open_ports)


def _candidate_config(connection: Dict[str, Any], kind: str, port: Optional[int]) -> Dict[str, Any]:
    config = {"type": kind}
    for key in NETWORK_KEYS:
        value = connection.get(key)
        if value not in (None, ""):
            config[key] = value
    if port:
        config["port"] = port
    config.setdefault("query_timeout", 6)
    if kind in ("postgres", "opengauss") and not config.get("schema"):
        config["schema"] = "public"
    if kind == "mssql" and not config.get("schema"):
        config["schema"] = "dbo"
    return config


def _test_candidate(connection: Dict[str, Any], kind: str, port: Optional[int], base_dir: Optional[str]) -> Dict[str, Any]:
    started = time.monotonic()
    config = _candidate_config(connection, kind, port)
    try:
        result = safe_test_connection(config, base_dir=base_dir)
    except Exception as exc:  # pragma: no cover - 兜底
        result = {"ok": False, "error": str(exc)[:300]}
    elapsed = int((time.monotonic() - started) * 1000)
    return {
        "type": kind,
        "label": LABELS.get(kind, kind),
        "port": port,
        "port_open": True,
        "ok": bool(result.get("ok")),
        "version": result.get("version") or "",
        "driver": result.get("driver") or "",
        "tables": result.get("tables"),
        "latency_ms": result.get("elapsed_ms", elapsed),
        "error": "" if result.get("ok") else str(result.get("error") or "连接失败")[:300],
        "error_code": "" if result.get("ok") else result.get("error_code", ""),
        "error_zh": "" if result.get("ok") else result.get("error_zh", ""),
        "error_en": "" if result.get("ok") else result.get("error_en", ""),
    }


def _credentials_supplied(connection: Dict[str, Any]) -> bool:
    if connection.get("uri"):
        return "@" in str(connection.get("uri"))
    return bool(connection.get("user") and connection.get("password"))


def detect_connection(connection: Dict[str, Any], base_dir: Optional[str] = None) -> Dict[str, Any]:
    """识别数据库类型/端口，并在凭据可用时验证连接。

    - SQLite: 直接测试文件。
    - MongoDB URI: 直接按 URI 测试。
    - 指定 host/port: 只探测该端口对应的类型。
    - 只给 host: 扫描常见端口，再逐类型探测。
    """
    connection = dict(connection or {})
    started = time.monotonic()
    credentials = _credentials_supplied(connection)

    path = str(connection.get("path") or "").strip()
    if path:
        candidate = _test_candidate(connection, "sqlite", None, base_dir)
        candidate["port"] = None
        return {
            "ok": True,
            "host": "",
            "open_ports": [],
            "candidates": [candidate],
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "scanned_ports": 0,
            "credentials_supplied": credentials,
        }

    uri = str(connection.get("uri") or "").strip()
    if uri.startswith("mongodb"):
        candidate = _test_candidate(connection, "mongodb", connection.get("port"), base_dir)
        return {
            "ok": True,
            "host": str(connection.get("host") or ""),
            "open_ports": [],
            "candidates": [candidate],
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "scanned_ports": 0,
            "credentials_supplied": credentials,
        }

    host = str(connection.get("host") or "127.0.0.1").strip()
    try:
        requested_port = int(connection.get("port") or 0)
    except (TypeError, ValueError):
        requested_port = 0

    if requested_port:
        ports = [requested_port]
        open_ports = scan_ports(host, ports)
        types = PORT_CANDIDATES.get(requested_port, ALL_TYPES)
        if not open_ports:
            # 端口未开放时仍返回候选，前端可提示用户端口/防火墙问题。
            candidates = [
                {
                    "type": kind, "label": LABELS[kind], "port": requested_port,
                    "port_open": False, "ok": False, "version": "", "driver": "", "tables": None,
                    "latency_ms": 0, "error": f"端口 {requested_port} 未开放或不可达",
                }
                for kind in types
            ]
            return {
                "ok": False,
                "host": host,
                "open_ports": [],
                "candidates": candidates,
                "elapsed_ms": int((time.monotonic() - started) * 1000),
                "scanned_ports": len(ports),
            }
    else:
        open_ports = scan_ports(host, COMMON_PORTS)
        ports = open_ports or list(COMMON_PORTS)

    jobs: List[Tuple[str, Optional[int]]] = []
    for port in open_ports:
        for kind in PORT_CANDIDATES.get(port, ALL_TYPES):
            jobs.append((kind, port))
    if not jobs:
        return {
            "ok": False,
            "host": host,
            "open_ports": [],
            "candidates": [],
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "scanned_ports": len(ports),
            "credentials_supplied": credentials,
        }

    candidates: List[Dict[str, Any]] = []
    workers = min(6, len(jobs))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(_test_candidate, connection, kind, port, base_dir): (kind, port)
            for kind, port in jobs
        }
        for future in as_completed(futures):
            try:
                candidates.append(future.result())
            except Exception:
                kind, port = futures[future]
                candidates.append({
                    "type": kind, "label": LABELS.get(kind, kind), "port": port,
                    "ok": False, "version": "", "driver": "", "tables": None,
                    "latency_ms": 0, "error": "探测失败",
                })
    for item in candidates:
        item["port_open"] = bool(item.get("port") and item.get("port") in open_ports)
    candidates.sort(key=lambda item: (not item.get("ok"), not item.get("port_open"), item.get("port") or 0, item.get("type") or ""))
    return {
        "ok": any(item.get("ok") for item in candidates),
        "host": host,
        "open_ports": open_ports,
        "candidates": candidates,
        "elapsed_ms": int((time.monotonic() - started) * 1000),
        "scanned_ports": len(ports),
        "credentials_supplied": credentials,
    }
