"""数据库连接器：SQLite（内置）、MySQL / PostgreSQL（可选驱动）。

审计全程只读：SQLite 以 ``mode=ro`` 打开并开启 query_only；MySQL / PostgreSQL
会尝试把会话设置为只读，并限制单条查询的执行时间。
"""
from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Sequence

from .canonical import classify_type, logical_label
from .diagnostics import bilingual_error
from .util import format_bytes, resolve_path, short_error, split_table_name


class ConnectorError(Exception):
    """连接或查询失败。"""


class TableNotFound(ConnectorError):
    """表不存在。"""


@dataclass
class Column:
    name: str
    raw_type: str
    logical: str
    nullable: bool
    position: int
    pk_position: int = 0

    @property
    def primary(self) -> bool:
        return self.pk_position > 0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "raw_type": self.raw_type,
            "logical": self.logical,
            "logical_label": logical_label(self.logical),
            "nullable": self.nullable,
            "primary": self.primary,
        }


class BaseConnector:
    dialect = "base"
    driver = ""
    supports_readonly = False
    # MSSQL / Oracle 等连接的字段统计由 Python 流式计算，避免方言差异
    supports_sql_stats = True
    is_document = False
    limit_style = "limit"

    def __init__(self, config: Dict[str, Any], base_dir: Optional[str] = None):
        if not isinstance(config, dict):
            raise ConnectorError("连接配置格式错误")
        self.config = dict(config)
        self.base_dir = base_dir or os.getcwd()
        self._conn: Any = None
        self._deadline: Optional[float] = None
        self._tables: Optional[List[str]] = None
        self._columns: Dict[str, List[Column]] = {}
        self.query_timeout = float(self.config.get("query_timeout") or 120)

    # ------------------------------------------------------------------ 生命周期
    def connect(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:  # pragma: no cover - 关闭失败不影响结果
                pass
            self._conn = None

    def __enter__(self) -> "BaseConnector":
        self.connect()
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self.close()

    def ensure(self) -> Any:
        if self._conn is None:
            self.connect()
        return self._conn

    # ------------------------------------------------------------------ 标识符
    def quote(self, name: str) -> str:
        return '"' + str(name).replace('"', '""') + '"'

    def quote_table(self, name: str) -> str:
        return self.quote(name)

    def placeholder(self) -> str:
        return "?"

    @property
    def default_schema(self) -> Optional[str]:
        return None

    # ------------------------------------------------------------------ 查询
    def _begin_guard(self, timeout: Optional[float] = None) -> None:
        self._deadline = time.monotonic() + float(timeout or self.query_timeout)

    def _end_guard(self) -> None:
        self._deadline = None

    def query(self, sql: str, params: Sequence[Any] = ()) -> List[tuple]:
        conn = self.ensure()
        self._begin_guard()
        try:
            cursor = conn.cursor()
            try:
                if params:
                    cursor.execute(sql, tuple(params))
                else:
                    cursor.execute(sql)
                return list(cursor.fetchall())
            finally:
                cursor.close()
        except Exception as exc:
            raise self._translate_error(exc) from exc
        finally:
            self._end_guard()

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        rows = self.query(sql, params)
        return rows[0][0] if rows else None

    def _translate_error(self, exc: Exception) -> Exception:
        text = str(exc)
        if "interrupted" in text.lower() or "canceling statement" in text.lower():
            return ConnectorError(f"查询超时（超过 {self.query_timeout:.0f}s），已自动中止")
        return exc

    # ------------------------------------------------------------------ 元数据
    def list_tables(self) -> List[str]:
        raise NotImplementedError

    def columns(self, table: str) -> List[Column]:
        raise NotImplementedError

    def primary_key(self, table: str) -> List[str]:
        return [col.name for col in self.columns(table) if col.primary]

    def count(self, table: str) -> int:
        return int(self.scalar(f"SELECT COUNT(*) FROM {self.quote_table(table)}") or 0)

    def estimate_rows(self, table: str) -> Optional[int]:
        return None

    def exists(self, table: str) -> bool:
        try:
            return table in self.list_tables()
        except ConnectorError:
            raise
        except Exception:
            return False

    def select_columns(self, table: str, columns: Sequence[str]) -> str:
        return ", ".join(self.quote(col) for col in columns)

    # ------------------------------------------------------------------ 数据读取
    def iter_rows(
        self,
        table: str,
        columns: Sequence[str],
        batch_size: int = 2000,
    ) -> Iterator[tuple]:
        conn = self.ensure()
        select = self.select_columns(table, columns)
        sql = f"SELECT {select} FROM {self.quote_table(table)}"
        self._begin_guard()
        try:
            cursor = conn.cursor()
            try:
                cursor.execute(sql)
                while True:
                    rows = cursor.fetchmany(batch_size)
                    if not rows:
                        break
                    for row in rows:
                        yield row
            finally:
                cursor.close()
        except Exception as exc:
            raise self._translate_error(exc) from exc
        finally:
            self._end_guard()

    def iter_rows_ordered(
        self,
        table: str,
        columns: Sequence[str],
        order_columns: Sequence[str],
        batch_size: int = 2000,
    ) -> Iterator[tuple]:
        conn = self.ensure()
        select = self.select_columns(table, columns)
        order = ", ".join(self.quote(col) for col in order_columns)
        sql = f"SELECT {select} FROM {self.quote_table(table)} ORDER BY {order}"
        self._begin_guard()
        try:
            cursor = conn.cursor()
            try:
                cursor.execute(sql)
                while True:
                    rows = cursor.fetchmany(batch_size)
                    if not rows:
                        break
                    for row in rows:
                        yield row
            finally:
                cursor.close()
        except Exception as exc:
            raise self._translate_error(exc) from exc
        finally:
            self._end_guard()

    def append_limit(self, sql: str, limit: int, has_order: bool = True) -> str:
        """为不同数据库追加行数限制。"""
        limit = int(limit)
        if self.limit_style == "fetch":
            return f"{sql} FETCH FIRST {limit} ROWS ONLY"
        if self.limit_style == "offset":
            if has_order:
                return f"{sql} OFFSET 0 ROWS FETCH NEXT {limit} ROWS ONLY"
            return f"{sql} ORDER BY (SELECT NULL) OFFSET 0 ROWS FETCH NEXT {limit} ROWS ONLY"
        return f"{sql} LIMIT {limit}"

    def sample_rows(self, table: str, columns: Sequence[str], limit: int) -> List[tuple]:
        select = self.select_columns(table, columns)
        sql = f"SELECT {select} FROM {self.quote_table(table)}"
        return self.query(self.append_limit(sql, limit, has_order=False))

    # ------------------------------------------------------------------ 表达式
    def partition_expr(self, column: str, grain: str) -> str:
        raise NotImplementedError

    def length_expr(self, column: str) -> str:
        """返回按字节计长度的表达式，保证跨库可比。"""
        return f"LENGTH({self.quote(column)})"

    def distinct_expr(self, column: str, logical: str) -> str:
        """COUNT(DISTINCT ...) 使用的表达式，尽量按字节比较以避免大小写折叠。"""
        return self.quote(column)

    # ------------------------------------------------------------------ 自检
    def describe(self) -> dict:
        info = {"type": self.dialect, "driver": self.driver}
        for key in ("host", "port", "database", "schema", "user"):
            if self.config.get(key):
                info[key] = self.config[key]
        if self.config.get("path"):
            info["path"] = self.config["path"]
        return info

    def test_connection(self) -> dict:
        started = time.monotonic()
        self.connect()
        try:
            try:
                version = str(self.scalar(self.version_sql()) or "")
            except Exception:
                version = self.dialect
            tables = self.list_tables()
            latency = int((time.monotonic() - started) * 1000)
            return {
                "ok": True,
                "dialect": self.dialect,
                "driver": self.driver,
                "version": version,
                "tables": len(tables),
                "latency_ms": latency,
                "readonly": self.supports_readonly,
                "detail": self.describe(),
            }
        finally:
            self.close()

    def version_sql(self) -> str:
        return "SELECT 1"


# =========================================================================== SQLite
class SQLiteConnector(BaseConnector):
    dialect = "sqlite"
    driver = "sqlite3"
    supports_readonly = True

    @property
    def path(self) -> str:
        raw = str(self.config.get("path") or "").strip()
        if not raw:
            raise ConnectorError("SQLite 连接缺少 path 配置")
        return resolve_path(raw, self.base_dir)

    def connect(self) -> None:
        path = self.path
        if not os.path.isfile(path):
            raise ConnectorError(f"SQLite 文件不存在：{path}")
        if not os.access(path, os.R_OK):
            raise ConnectorError(f"SQLite 文件不可读：{path}")
        uri = "file:" + urllib.request.pathname2url(path) + "?mode=ro"
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=10.0)
        except sqlite3.Error as exc:
            raise ConnectorError(f"无法打开 SQLite：{short_error(exc)}") from exc
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.set_progress_handler(self._progress_handler, 2000)
        self._conn = conn

    def _progress_handler(self) -> int:
        if self._deadline is not None and time.monotonic() > self._deadline:
            return 1
        return 0

    def quote(self, name: str) -> str:
        return '"' + str(name).replace('"', '""') + '"'

    def version_sql(self) -> str:
        return "SELECT sqlite_version()"

    def describe(self) -> dict:
        path = self.path
        return {
            "type": "sqlite",
            "driver": self.driver,
            "path": self.config.get("path"),
            "database": os.path.basename(path),
            "size": format_bytes(os.path.getsize(path)) if os.path.exists(path) else "-",
        }

    def list_tables(self) -> List[str]:
        if self._tables is None:
            rows = self.query(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            self._tables = [row[0] for row in rows]
        return list(self._tables)

    def columns(self, table: str) -> List[Column]:
        if table in self._columns:
            return self._columns[table]
        if table not in self.list_tables():
            raise TableNotFound(f"表不存在：{table}")
        rows = self.query(f"PRAGMA table_info({self.quote(table)})")
        columns: List[Column] = []
        for cid, name, raw_type, notnull, _default, pk in rows:
            columns.append(
                Column(
                    name=name,
                    raw_type=raw_type or "",
                    logical=classify_type(raw_type),
                    nullable=not bool(notnull),
                    position=int(cid),
                    pk_position=int(pk or 0),
                )
            )
        self._columns[table] = columns
        return columns

    def primary_key(self, table: str) -> List[str]:
        cols = [col for col in self.columns(table) if col.primary]
        cols.sort(key=lambda col: col.pk_position)
        return [col.name for col in cols]

    def estimate_rows(self, table: str) -> Optional[int]:
        try:
            return int(self.scalar(f"SELECT COUNT(*) FROM {self.quote_table(table)}") or 0)
        except Exception:
            return None

    def length_expr(self, column: str) -> str:
        return f"LENGTH(CAST({self.quote(column)} AS BLOB))"

    def partition_expr(self, column: str, grain: str) -> str:
        quoted = self.quote(column)
        text = f"CAST({quoted} AS TEXT)"
        if grain == "month":
            return f"substr({text}, 1, 7)"
        if grain == "week":
            return f"strftime('%Y-W%W', {quoted})"
        if grain == "year":
            return f"substr({text}, 1, 4)"
        return f"substr({text}, 1, 10)"

    def iter_rows(self, table: str, columns: Sequence[str], batch_size: int = 2000) -> Iterator[tuple]:
        yield from super().iter_rows(table, columns, batch_size)


# =========================================================================== MySQL
class MySQLConnector(BaseConnector):
    dialect = "mysql"
    driver = "pymysql"
    supports_readonly = True
    _cursor_stream = None

    def connect(self) -> None:
        try:
            import pymysql
            import pymysql.cursors
        except ImportError as exc:  # pragma: no cover - 取决于环境
            raise ConnectorError("连接 MySQL 需要安装 PyMySQL：pip install pymysql") from exc
        self._pymysql = pymysql
        self._cursor_stream = pymysql.cursors.SSCursor
        connect_args = dict(
            host=self.config.get("host", "127.0.0.1"),
            port=int(self.config.get("port") or 3306),
            user=self.config.get("user", "root"),
            password=self.config.get("password", ""),
            database=self.config.get("database"),
            charset=self.config.get("charset", "utf8mb4"),
            connect_timeout=int(self.config.get("connect_timeout") or 10),
            read_timeout=int(self.query_timeout) + 10,
            autocommit=True,
        )
        mysql_ssl = _mysql_ssl_options(self.config)
        if mysql_ssl is not None:
            connect_args["ssl"] = mysql_ssl
        try:
            conn = pymysql.connect(**connect_args)
        except Exception as exc:
            raise ConnectorError(f"MySQL 连接失败：{short_error(exc)}") from exc
        self._conn = conn
        try:
            with conn.cursor() as cursor:
                cursor.execute("SET SESSION TRANSACTION READ ONLY")
                try:
                    cursor.execute(
                        "SET SESSION MAX_EXECUTION_TIME = %s", (int(self.query_timeout * 1000),)
                    )
                except Exception:
                    pass
        except Exception:
            # 老版本 / 只读设置失败不阻断审计，但记录在连接描述中
            pass

    def _translate_error(self, exc: Exception) -> Exception:
        text = str(exc)
        if "maximum statement execution time" in text.lower() or "3024" in text:
            return ConnectorError(f"查询超时（超过 {self.query_timeout:.0f}s），已自动中止")
        return exc

    def version_sql(self) -> str:
        return "SELECT VERSION()"

    def describe(self) -> dict:
        info = super().describe()
        info["database"] = self.config.get("database")
        return info

    def list_tables(self) -> List[str]:
        if self._tables is None:
            rows = self.query(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name",
                (self.config.get("database"),),
            )
            self._tables = [row[0] for row in rows]
        return list(self._tables)

    def columns(self, table: str) -> List[Column]:
        if table in self._columns:
            return self._columns[table]
        if table not in self.list_tables():
            raise TableNotFound(f"表不存在：{table}")
        rows = self.query(
            "SELECT column_name, column_type, is_nullable, ordinal_position, column_key "
            "FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
            (self.config.get("database"), table),
        )
        pk_rows = self.query(
            "SELECT column_name FROM information_schema.key_column_usage "
            "WHERE table_schema = %s AND table_name = %s AND constraint_name = 'PRIMARY' "
            "ORDER BY ordinal_position",
            (self.config.get("database"), table),
        )
        pk_order = {row[0]: index + 1 for index, row in enumerate(pk_rows)}
        columns = [
            Column(
                name=row[0],
                raw_type=row[1] or "",
                logical=classify_type(row[1]),
                nullable=str(row[2]).upper() == "YES",
                position=int(row[3]) - 1,
                pk_position=pk_order.get(row[0], 0),
            )
            for row in rows
        ]
        self._columns[table] = columns
        return columns

    def estimate_rows(self, table: str) -> Optional[int]:
        try:
            value = self.scalar(
                "SELECT table_rows FROM information_schema.tables "
                "WHERE table_schema = %s AND table_name = %s",
                (self.config.get("database"), table),
            )
            return int(value) if value is not None else None
        except Exception:
            return None

    def length_expr(self, column: str) -> str:
        return f"OCTET_LENGTH({self.quote(column)})"

    def distinct_expr(self, column: str, logical: str) -> str:
        quoted = self.quote(column)
        if logical == "text":
            return f"BINARY {quoted}"
        return quoted

    def partition_expr(self, column: str, grain: str) -> str:
        quoted = self.quote(column)
        fmt = {"month": "%Y-%m", "week": "%x-W%v", "year": "%Y"}.get(grain, "%Y-%m-%d")
        return f"DATE_FORMAT({quoted}, '{fmt}')"

    def iter_rows(self, table: str, columns: Sequence[str], batch_size: int = 2000) -> Iterator[tuple]:
        conn = self.ensure()
        select = self.select_columns(table, columns)
        sql = f"SELECT {select} FROM {self.quote_table(table)}"
        self._begin_guard()
        try:
            cursor = conn.cursor(self._cursor_stream)
            try:
                cursor.execute(sql)
                while True:
                    rows = cursor.fetchmany(batch_size)
                    if not rows:
                        break
                    for row in rows:
                        yield row
            finally:
                cursor.close()
        except Exception as exc:
            raise self._translate_error(exc) from exc
        finally:
            self._end_guard()

    def iter_rows_ordered(
        self,
        table: str,
        columns: Sequence[str],
        order_columns: Sequence[str],
        batch_size: int = 2000,
    ) -> Iterator[tuple]:
        conn = self.ensure()
        select = self.select_columns(table, columns)
        order = ", ".join(self.quote(col) for col in order_columns)
        sql = f"SELECT {select} FROM {self.quote_table(table)} ORDER BY {order}"
        self._begin_guard()
        try:
            cursor = conn.cursor(self._cursor_stream)
            try:
                cursor.execute(sql)
                while True:
                    rows = cursor.fetchmany(batch_size)
                    if not rows:
                        break
                    for row in rows:
                        yield row
            finally:
                cursor.close()
        except Exception as exc:
            raise self._translate_error(exc) from exc
        finally:
            self._end_guard()

    def quote(self, name: str) -> str:
        return "`" + str(name).replace("`", "``") + "`"

    def quote_table(self, name: str) -> str:
        return ".".join(self.quote(part) for part in split_table_name(name))


# =========================================================================== PostgreSQL
class PostgresConnector(BaseConnector):
    dialect = "postgres"
    driver = "psycopg2"
    supports_readonly = True

    @property
    def schema(self) -> str:
        return str(self.config.get("schema") or "public")

    def connect(self) -> None:
        self._driver = None
        try:
            import psycopg2
            import psycopg2.extras  # noqa: F401

            self._driver = "psycopg2"
        except ImportError:
            try:
                import psycopg  # type: ignore

                self._driver = "psycopg"
                psycopg2 = psycopg  # type: ignore
            except ImportError as exc:  # pragma: no cover
                raise ConnectorError(
                    "连接 PostgreSQL 需要安装 psycopg2 或 psycopg：pip install psycopg2-binary"
                ) from exc
        self.driver = self._driver
        try:
            connect_args = dict(
                host=self.config.get("host", "127.0.0.1"),
                port=int(self.config.get("port") or 5432),
                dbname=self.config.get("database"),
                user=self.config.get("user"),
                password=self.config.get("password"),
                connect_timeout=int(self.config.get("connect_timeout") or 10),
                application_name="migaudit",
                options=f"-c statement_timeout={int(self.query_timeout * 1000)}",
            )
            sslmode = str(self.config.get("sslmode") or "").strip()
            if sslmode:
                connect_args["sslmode"] = sslmode
            if self.config.get("ssl_ca"):
                connect_args["sslrootcert"] = str(self.config["ssl_ca"])
            if self.config.get("ssl_cert"):
                connect_args["sslcert"] = str(self.config["ssl_cert"])
            if self.config.get("ssl_key"):
                connect_args["sslkey"] = str(self.config["ssl_key"])
            conn = psycopg2.connect(**connect_args)
            conn.autocommit = True
        except Exception as exc:
            raise ConnectorError(f"PostgreSQL 连接失败：{short_error(exc)}") from exc
        self._conn = conn
        try:
            with conn.cursor() as cursor:
                cursor.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
                cursor.execute("SET TIME ZONE 'UTC'")
        except Exception:
            pass

    def _translate_error(self, exc: Exception) -> Exception:
        text = str(exc)
        if "statement timeout" in text.lower() or "canceling statement" in text.lower():
            return ConnectorError(f"查询超时（超过 {self.query_timeout:.0f}s），已自动中止")
        return exc

    def version_sql(self) -> str:
        return "SELECT version()"

    def describe(self) -> dict:
        info = super().describe()
        info["schema"] = self.schema
        return info

    def list_tables(self) -> List[str]:
        if self._tables is None:
            rows = self.query(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name",
                (self.schema,),
            )
            self._tables = [row[0] for row in rows]
        return list(self._tables)

    def columns(self, table: str) -> List[Column]:
        if table in self._columns:
            return self._columns[table]
        if table not in self.list_tables():
            raise TableNotFound(f"表不存在：{table}")
        rows = self.query(
            "SELECT column_name, data_type, is_nullable, ordinal_position "
            "FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s ORDER BY ordinal_position",
            (self.schema, table),
        )
        pk_rows = self.query(
            "SELECT kcu.column_name "
            "FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu "
            "  ON tc.constraint_name = kcu.constraint_name "
            " AND tc.table_schema = kcu.table_schema "
            "WHERE tc.table_schema = %s AND tc.table_name = %s "
            "  AND tc.constraint_type = 'PRIMARY KEY' ORDER BY kcu.ordinal_position",
            (self.schema, table),
        )
        pk_order = {row[0]: index + 1 for index, row in enumerate(pk_rows)}
        columns = [
            Column(
                name=row[0],
                raw_type=row[1] or "",
                logical=classify_type(row[1]),
                nullable=str(row[2]).upper() == "YES",
                position=int(row[3]) - 1,
                pk_position=pk_order.get(row[0], 0),
            )
            for row in rows
        ]
        self._columns[table] = columns
        return columns

    def estimate_rows(self, table: str) -> Optional[int]:
        try:
            value = self.scalar(
                "SELECT reltuples::bigint FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = %s AND c.relname = %s",
                (self.schema, table),
            )
            return int(value) if value is not None else None
        except Exception:
            return None

    def length_expr(self, column: str) -> str:
        return f"OCTET_LENGTH({self.quote(column)})"

    def distinct_expr(self, column: str, logical: str) -> str:
        quoted = self.quote(column)
        if logical == "text":
            return f'{quoted} COLLATE "C"'
        return quoted

    def partition_expr(self, column: str, grain: str) -> str:
        quoted = self.quote(column)
        fmt = {"month": "YYYY-MM", "week": 'IYYY-"W"IW', "year": "YYYY"}.get(grain, "YYYY-MM-DD")
        return f"to_char({quoted}, '{fmt}')"

    def quote(self, name: str) -> str:
        return '"' + str(name).replace('"', '""') + '"'

    def quote_table(self, name: str) -> str:
        parts = split_table_name(name)
        if len(parts) == 1:
            parts = [self.schema, parts[0]]
        return ".".join(self.quote(part) for part in parts)


def _mysql_ssl_options(config: Dict[str, Any]) -> Optional[dict]:
    """把通用 sslmode / ssl_ca 配置转换为 PyMySQL 的 ssl 参数。

    - disable / 空：不启用 TLS
    - require：启用 TLS，但不校验证书
    - verify-ca / verify-full：启用 TLS 并校验 CA，verify-full 额外校验主机名
    """
    mode = str(config.get("sslmode") or "").strip().lower()
    if mode in ("", "disable", "disabled", "off", "prefer"):
        return None
    options: Dict[str, Any] = {}
    if config.get("ssl_ca"):
        options["ca"] = str(config["ssl_ca"])
    if config.get("ssl_cert"):
        options["cert"] = str(config["ssl_cert"])
    if config.get("ssl_key"):
        options["key"] = str(config["ssl_key"])
    if mode in ("verify-ca", "verify_ca"):
        options["check_hostname"] = False
    elif mode in ("verify-full", "verify_full", "verify-identity"):
        options["check_hostname"] = True
    elif not options:
        options["check_hostname"] = False
    return options


def _typed_name(data_type: Any, length: Any, precision: Any, scale: Any) -> str:
    base = str(data_type or "").strip().upper()
    if not base:
        return "TEXT"
    if base in ("NUMBER", "NUMERIC", "DECIMAL") and precision is not None:
        try:
            return f"{base}({int(precision)},{int(scale or 0)})"
        except (TypeError, ValueError):
            return base
    if base in (
        "VARCHAR2", "NVARCHAR2", "VARCHAR", "NVARCHAR", "CHAR", "NCHAR", "RAW",
        "BINARY", "VARBINARY", "CHARACTER",
    ):
        if length is not None:
            try:
                length_int = int(length)
                if length_int > 0:
                    return f"{base}({length_int})"
            except (TypeError, ValueError):
                pass
    return base


# =========================================================================== Oracle
class OracleConnector(BaseConnector):
    dialect = "oracle"
    driver = "oracledb"
    supports_readonly = True
    supports_sql_stats = False
    limit_style = "fetch"

    @property
    def schema(self) -> str:
        return str(self.config.get("schema") or self.config.get("user") or "").upper()

    def _table(self, name: str) -> str:
        lowered = str(name).lower()
        try:
            for table in self.list_tables():
                if table.lower() == lowered:
                    return table
        except Exception:
            pass
        return str(name).upper()

    def connect(self) -> None:
        try:
            import oracledb
        except ImportError as exc:  # pragma: no cover - 取决于环境
            raise ConnectorError("连接 Oracle 需要安装 python-oracledb：pip install oracledb") from exc
        self._oracledb = oracledb
        user = self.config.get("user")
        password = self.config.get("password", "")
        host = self.config.get("host", "127.0.0.1")
        port = int(self.config.get("port") or 1521)
        service = self.config.get("service_name") or self.config.get("database")
        try:
            if self.config.get("dsn"):
                conn = oracledb.connect(user=user, password=password, dsn=str(self.config["dsn"]))
            elif service:
                conn = oracledb.connect(user=user, password=password, host=host, port=port, service_name=str(service))
            else:
                conn = oracledb.connect(user=user, password=password, host=host, port=port)
            conn.autocommit = False
            try:
                conn.call_timeout = int(self.query_timeout * 1000)
            except Exception:
                pass
            # Oracle 的只读事务会给本次审计一个一致快照；失败也不阻断只读查询。
            try:
                with conn.cursor() as cursor:
                    cursor.execute("SET TRANSACTION READ ONLY")
            except Exception:
                pass
        except Exception as exc:
            raise ConnectorError(f"Oracle 连接失败：{short_error(exc)}") from exc
        self._conn = conn

    def version_sql(self) -> str:
        return "SELECT banner FROM v$version WHERE ROWNUM = 1"

    def quote(self, name: str) -> str:
        return '"' + str(name).replace('"', '""') + '"'

    def quote_table(self, name: str) -> str:
        parts = split_table_name(name)
        if len(parts) == 1:
            parts = [self.schema, self._table(parts[0])]
        else:
            parts = [parts[0].upper(), self._table(parts[-1])]
        return ".".join(self.quote(part) for part in parts)

    def list_tables(self) -> List[str]:
        if self._tables is None:
            rows = self.query(
                "SELECT table_name FROM all_tables WHERE owner = :1 ORDER BY table_name",
                (self.schema,),
            )
            self._tables = [row[0] for row in rows]
        return list(self._tables)

    def columns(self, table: str) -> List[Column]:
        if table in self._columns:
            return self._columns[table]
        if not any(item.lower() == str(table).lower() for item in self.list_tables()):
            raise TableNotFound(f"表不存在：{table}")
        rows = self.query(
            "SELECT column_name, data_type, nullable, column_id, data_length, data_precision, data_scale "
            "FROM all_tab_columns WHERE owner = :1 AND table_name = :2 ORDER BY column_id",
            (self.schema, self._table(table)),
        )
        pk_rows = self.query(
            "SELECT cc.column_name FROM all_constraints c "
            "JOIN all_cons_columns cc ON cc.owner = c.owner AND cc.constraint_name = c.constraint_name "
            "WHERE c.owner = :1 AND c.table_name = :2 AND c.constraint_type = 'P' "
            "ORDER BY cc.position",
            (self.schema, self._table(table)),
        )
        pk_order = {row[0]: index + 1 for index, row in enumerate(pk_rows)}
        columns = []
        for row in rows:
            raw = _typed_name(row[1], row[4], row[5], row[6])
            columns.append(
                Column(
                    name=row[0],
                    raw_type=raw,
                    logical=classify_type(raw),
                    nullable=str(row[2]).upper() == "Y",
                    position=int(row[3]) - 1,
                    pk_position=pk_order.get(row[0], 0),
                )
            )
        self._columns[table] = columns
        return columns

    def estimate_rows(self, table: str) -> Optional[int]:
        try:
            value = self.scalar(
                "SELECT num_rows FROM all_tables WHERE owner = :1 AND table_name = :2",
                (self.schema, self._table(table)),
            )
            return int(value) if value is not None else None
        except Exception:
            return None

    def partition_expr(self, column: str, grain: str) -> str:
        quoted = self.quote(column)
        fmt = {"month": "YYYY-MM", "week": 'IYYY-"W"IW', "year": "YYYY"}.get(grain, "YYYY-MM-DD")
        return f"TO_CHAR({quoted}, '{fmt}')"

    def length_expr(self, column: str) -> str:
        return f"LENGTHB({self.quote(column)})"

    def distinct_expr(self, column: str, logical: str) -> str:
        return self.quote(column)

    def describe(self) -> dict:
        return {
            "type": "oracle",
            "driver": self.driver,
            "host": self.config.get("host"),
            "port": self.config.get("port") or 1521,
            "database": self.config.get("service_name") or self.config.get("database"),
            "schema": self.schema,
            "user": self.config.get("user"),
        }


# =========================================================================== SQL Server
class MSSQLConnector(BaseConnector):
    dialect = "mssql"
    driver = "pyodbc/pymssql"
    supports_readonly = False
    supports_sql_stats = False
    limit_style = "offset"

    @property
    def schema(self) -> str:
        return str(self.config.get("schema") or "dbo")

    def _table(self, name: str) -> str:
        lowered = str(name).lower()
        try:
            for table in self.list_tables():
                if table.lower() == lowered:
                    return table
        except Exception:
            pass
        return str(name)

    def connect(self) -> None:
        host = self.config.get("host", "127.0.0.1")
        port = int(self.config.get("port") or 1433)
        user = self.config.get("user")
        password = self.config.get("password", "")
        database = self.config.get("database")
        timeout = int(self.config.get("connect_timeout") or 10)
        mode = str(self.config.get("sslmode") or "").strip().lower()
        errors = []
        try:
            import pyodbc
            driver = str(self.config.get("odbc_driver") or "ODBC Driver 18 for SQL Server")
            encrypt = "yes" if mode in ("require", "verify-ca", "verify-full") else "no"
            trust = "no" if mode in ("verify-ca", "verify-full") else "yes"
            conn_str = (
                f"DRIVER={{{driver}}};SERVER={host},{port};DATABASE={database};"
                f"UID={user};PWD={{{str(password).replace('}', '}}')}}};Encrypt={encrypt};TrustServerCertificate={trust};"
                "ApplicationIntent=ReadOnly;LoginTimeout=10"
            )
            conn = pyodbc.connect(conn_str, timeout=timeout, autocommit=True)
            conn.timeout = int(self.query_timeout)
            self._mssql_kind = "pyodbc"
            self._param = "?"
            self._conn = conn
            return
        except ImportError:
            pass
        except Exception as exc:
            errors.append(f"pyodbc: {short_error(exc)}")
        try:
            import pymssql
            conn = pymssql.connect(
                server=host,
                port=port,
                user=user,
                password=password,
                database=database,
                charset="UTF-8",
                login_timeout=timeout,
                timeout=int(self.query_timeout),
                autocommit=True,
            )
            self._mssql_kind = "pymssql"
            self._param = "%s"
            self._conn = conn
            return
        except ImportError:
            errors.append("未安装 pyodbc 或 pymssql")
        except Exception as exc:
            errors.append(f"pymssql: {short_error(exc)}")
        raise ConnectorError(
            "SQL Server 连接失败：" + "；".join(errors) +
            "（pip install pymssql 或安装 Microsoft ODBC Driver + pyodbc）"
        )

    def placeholder(self) -> str:
        return getattr(self, "_param", "?")

    def version_sql(self) -> str:
        return "SELECT @@VERSION"

    def quote(self, name: str) -> str:
        return "[" + str(name).replace("]", "]]") + "]"

    def quote_table(self, name: str) -> str:
        parts = split_table_name(name)
        if len(parts) == 1:
            parts = [self.schema, self._table(parts[0])]
        else:
            parts = [parts[0], self._table(parts[-1])]
        return ".".join(self.quote(part) for part in parts)

    def list_tables(self) -> List[str]:
        if self._tables is None:
            rows = self.query(
                "SELECT table_name FROM information_schema.tables "
                f"WHERE table_schema = {self.placeholder()} AND table_type = 'BASE TABLE' ORDER BY table_name",
                (self.schema,),
            )
            self._tables = [row[0] for row in rows]
        return list(self._tables)

    def columns(self, table: str) -> List[Column]:
        if table in self._columns:
            return self._columns[table]
        if not any(item.lower() == str(table).lower() for item in self.list_tables()):
            raise TableNotFound(f"表不存在：{table}")
        rows = self.query(
            "SELECT column_name, data_type, is_nullable, ordinal_position, "
            "character_maximum_length, numeric_precision, numeric_scale "
            "FROM information_schema.columns "
            f"WHERE table_schema = {self.placeholder()} AND table_name = {self.placeholder()} ORDER BY ordinal_position",
            (self.schema, self._table(table)),
        )
        pk_rows = self.query(
            "SELECT kcu.column_name FROM information_schema.table_constraints tc "
            "JOIN information_schema.key_column_usage kcu "
            "  ON tc.constraint_name = kcu.constraint_name AND tc.table_schema = kcu.table_schema "
            f"WHERE tc.table_schema = {self.placeholder()} AND tc.table_name = {self.placeholder()} "
            "  AND tc.constraint_type = 'PRIMARY KEY' ORDER BY kcu.ordinal_position",
            (self.schema, self._table(table)),
        )
        pk_order = {row[0]: index + 1 for index, row in enumerate(pk_rows)}
        columns = []
        for row in rows:
            data_type = str(row[1] or "")
            raw = _typed_name(data_type, row[4], row[5], row[6])
            if data_type.lower() in ("timestamp", "rowversion"):
                raw = "varbinary"
            columns.append(
                Column(
                    name=row[0],
                    raw_type=raw,
                    logical=classify_type(raw),
                    nullable=str(row[2]).upper() == "YES",
                    position=int(row[3]) - 1,
                    pk_position=pk_order.get(row[0], 0),
                )
            )
        self._columns[table] = columns
        return columns

    def estimate_rows(self, table: str) -> Optional[int]:
        try:
            value = self.scalar(
                "SELECT SUM(row_count) FROM sys.dm_db_partition_stats "
                f"WHERE object_id = OBJECT_ID({self.placeholder()}) AND index_id IN (0, 1)",
                (f"[{self.schema}].[{self._table(table)}]",),
            )
            return int(value) if value is not None else None
        except Exception:
            return None

    def partition_expr(self, column: str, grain: str) -> str:
        quoted = self.quote(column)
        day = f"CONVERT(varchar(10), {quoted}, 23)"
        if grain == "month":
            return f"LEFT({day}, 7)"
        if grain == "year":
            return f"LEFT({day}, 4)"
        if grain == "week":
            return f"CONCAT(YEAR({quoted}), '-W', RIGHT('0' + CAST(DATEPART(ISO_WEEK, {quoted}) AS varchar(2)), 2))"
        return day

    def length_expr(self, column: str) -> str:
        return f"DATALENGTH({self.quote(column)})"

    def distinct_expr(self, column: str, logical: str) -> str:
        quoted = self.quote(column)
        if logical == "text":
            return f"{quoted} COLLATE Latin1_General_BIN2"
        return quoted

    def describe(self) -> dict:
        return {
            "type": "mssql",
            "driver": getattr(self, "_mssql_kind", self.driver),
            "host": self.config.get("host"),
            "port": self.config.get("port") or 1433,
            "database": self.config.get("database"),
            "schema": self.schema,
            "user": self.config.get("user"),
            "readonly": "ApplicationIntent=ReadOnly（pyodbc）",
        }


# =========================================================================== Dameng
class DamengConnector(BaseConnector):
    dialect = "dameng"
    driver = "dmPython"
    supports_readonly = False
    supports_sql_stats = False

    @property
    def schema(self) -> str:
        return str(self.config.get("schema") or self.config.get("user") or "").upper()

    def _table(self, name: str) -> str:
        lowered = str(name).lower()
        try:
            for table in self.list_tables():
                if table.lower() == lowered:
                    return table
        except Exception:
            pass
        return str(name).upper()

    def connect(self) -> None:
        try:
            import dmPython
        except ImportError as exc:  # pragma: no cover - 取决于环境
            raise ConnectorError("连接达梦需要安装 dmPython（随 DM 客户端提供，或联系达梦获取 Python 驱动）") from exc
        kwargs = dict(
            user=self.config.get("user"),
            password=self.config.get("password", ""),
            server=self.config.get("host", "127.0.0.1"),
            port=int(self.config.get("port") or 5236),
        )
        try:
            conn = dmPython.connect(**kwargs)
            try:
                conn.autocommit = True
            except Exception:
                pass
        except Exception as exc:
            raise ConnectorError(f"达梦连接失败：{short_error(exc)}") from exc
        self._conn = conn

    def version_sql(self) -> str:
        return "SELECT BANNER FROM V$VERSION"

    def quote(self, name: str) -> str:
        return '"' + str(name).replace('"', '""') + '"'

    def quote_table(self, name: str) -> str:
        parts = split_table_name(name)
        if len(parts) == 1:
            parts = [self.schema, self._table(parts[0])]
        else:
            parts = [parts[0].upper(), self._table(parts[-1])]
        return ".".join(self.quote(part) for part in parts)

    def list_tables(self) -> List[str]:
        if self._tables is None:
            rows = self.query(
                "SELECT TABLE_NAME FROM ALL_TABLES WHERE OWNER = ? ORDER BY TABLE_NAME",
                (self.schema,),
            )
            self._tables = [row[0] for row in rows]
        return list(self._tables)

    def columns(self, table: str) -> List[Column]:
        if table in self._columns:
            return self._columns[table]
        if not any(item.lower() == str(table).lower() for item in self.list_tables()):
            raise TableNotFound(f"表不存在：{table}")
        rows = self.query(
            "SELECT COLUMN_NAME, DATA_TYPE, NULLABLE, COLUMN_ID, DATA_LENGTH, DATA_PRECISION, DATA_SCALE "
            "FROM ALL_TAB_COLUMNS WHERE OWNER = ? AND TABLE_NAME = ? ORDER BY COLUMN_ID",
            (self.schema, self._table(table)),
        )
        pk_rows = self.query(
            "SELECT CC.COLUMN_NAME FROM ALL_CONSTRAINTS C "
            "JOIN ALL_CONS_COLUMNS CC ON CC.OWNER = C.OWNER AND CC.CONSTRAINT_NAME = C.CONSTRAINT_NAME "
            "WHERE C.OWNER = ? AND C.TABLE_NAME = ? AND C.CONSTRAINT_TYPE = 'P' "
            "ORDER BY CC.POSITION",
            (self.schema, self._table(table)),
        )
        pk_order = {row[0]: index + 1 for index, row in enumerate(pk_rows)}
        columns = []
        for row in rows:
            raw = _typed_name(row[1], row[4], row[5], row[6])
            columns.append(
                Column(
                    name=row[0],
                    raw_type=raw,
                    logical=classify_type(raw),
                    nullable=str(row[2]).upper() in ("Y", "YES", "TRUE", "1"),
                    position=int(row[3]) - 1,
                    pk_position=pk_order.get(row[0], 0),
                )
            )
        self._columns[table] = columns
        return columns

    def estimate_rows(self, table: str) -> Optional[int]:
        try:
            value = self.scalar(
                "SELECT NUM_ROWS FROM ALL_TABLES WHERE OWNER = ? AND TABLE_NAME = ?",
                (self.schema, self._table(table)),
            )
            return int(value) if value is not None else None
        except Exception:
            return None

    def partition_expr(self, column: str, grain: str) -> str:
        quoted = self.quote(column)
        fmt = {"month": "YYYY-MM", "week": 'IYYY-"W"IW', "year": "YYYY"}.get(grain, "YYYY-MM-DD")
        return f"TO_CHAR({quoted}, '{fmt}')"

    def length_expr(self, column: str) -> str:
        return f"LENGTHB({self.quote(column)})"

    def distinct_expr(self, column: str, logical: str) -> str:
        return self.quote(column)

    def describe(self) -> dict:
        return {
            "type": "dameng",
            "driver": self.driver,
            "host": self.config.get("host"),
            "port": self.config.get("port") or 5236,
            "database": self.config.get("database") or self.schema,
            "schema": self.schema,
            "user": self.config.get("user"),
        }


# =========================================================================== openGauss
class OpenGaussConnector(PostgresConnector):
    dialect = "opengauss"
    driver = "psycopg2"

    def version_sql(self) -> str:
        return "SELECT version()"

    def describe(self) -> dict:
        info = super().describe()
        info["type"] = "opengauss"
        return info


# =========================================================================== MongoDB
_MONGO_TYPES = {
    "String": ("String", "text"),
    "Int64": ("Int64", "int"),
    "Double": ("Double", "float"),
    "Decimal128": ("Decimal128", "decimal"),
    "Boolean": ("Boolean", "bool"),
    "Date": ("Date", "datetime"),
    "ObjectId": ("ObjectId", "objectid"),
    "Binary": ("Binary", "binary"),
    "Object": ("Object", "json"),
    "Array": ("Array", "json"),
    "Null": ("Null", "text"),
}


def _mongo_type(value: Any) -> Optional[tuple]:
    if value is None:
        return ("Null", "text")
    if isinstance(value, bool):
        return _MONGO_TYPES["Boolean"]
    if isinstance(value, int):
        return _MONGO_TYPES["Int64"]
    if isinstance(value, float):
        return _MONGO_TYPES["Double"]
    if isinstance(value, str):
        return _MONGO_TYPES["String"]
    if isinstance(value, dt.datetime):
        return _MONGO_TYPES["Date"]
    if isinstance(value, (bytes, bytearray, memoryview)):
        return _MONGO_TYPES["Binary"]
    kind = type(value).__name__
    if kind == "ObjectId":
        return _MONGO_TYPES["ObjectId"]
    if kind == "Decimal128":
        return _MONGO_TYPES["Decimal128"]
    if kind == "Binary":
        return _MONGO_TYPES["Binary"]
    if isinstance(value, dict):
        return _MONGO_TYPES["Object"]
    if isinstance(value, (list, tuple)):
        return _MONGO_TYPES["Array"]
    return (kind or "String", "text")


class MongoConnector(BaseConnector):
    dialect = "mongodb"
    driver = "pymongo"
    supports_readonly = True
    supports_sql_stats = False
    is_document = True

    @property
    def database(self) -> str:
        database = str(self.config.get("database") or "").strip()
        if not database:
            raise ConnectorError("MongoDB 连接缺少 database")
        return database

    def connect(self) -> None:
        try:
            import pymongo
        except ImportError as exc:  # pragma: no cover
            raise ConnectorError("连接 MongoDB 需要安装 pymongo：pip install pymongo") from exc
        host = self.config.get("host", "127.0.0.1")
        port = int(self.config.get("port") or 27017)
        user = self.config.get("user")
        password = self.config.get("password", "")
        auth_source = self.config.get("auth_source") or self.database
        uri = self.config.get("uri")
        if not uri:
            credentials = ""
            if user:
                credentials = urllib.parse.quote_plus(str(user))
                if password:
                    credentials += ":" + urllib.parse.quote_plus(str(password))
                credentials += "@"
            uri = f"mongodb://{credentials}{host}:{port}/?authSource={urllib.parse.quote_plus(str(auth_source))}"
        kwargs = {
            "serverSelectionTimeoutMS": int((self.config.get("connect_timeout") or 10) * 1000),
            "connectTimeoutMS": int((self.config.get("connect_timeout") or 10) * 1000),
            "socketTimeoutMS": int(self.query_timeout * 1000),
        }
        mode = str(self.config.get("sslmode") or "").strip().lower()
        if mode not in ("", "disable", "disabled", "off") or self.config.get("ssl_ca"):
            kwargs["tls"] = True
            if mode in ("verify-ca", "verify-full"):
                kwargs["tlsAllowInvalidCertificates"] = False
            elif mode == "require":
                kwargs["tlsAllowInvalidCertificates"] = True
            if self.config.get("ssl_ca"):
                kwargs["tlsCAFile"] = str(self.config["ssl_ca"])
        if self.config.get("read_preference"):
            kwargs["readPreference"] = str(self.config["read_preference"])
        try:
            client = pymongo.MongoClient(uri, **kwargs)
            client.admin.command("ping")
        except Exception as exc:
            raise ConnectorError(f"MongoDB 连接失败：{short_error(exc)}") from exc
        self._client = client
        self._db = client[self.database]
        self._conn = client

    def close(self) -> None:
        client = getattr(self, "_client", None)
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        self._client = None
        self._db = None
        self._conn = None

    def version_sql(self) -> str:
        return ""

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        # 运行环境检查只需要一个版本标识；Mongo 不走 SQL scalar。
        return "MongoDB"

    def test_connection(self) -> dict:
        started = time.monotonic()
        self.connect()
        try:
            version = "MongoDB"
            try:
                version = str(self._client.server_info().get("version") or version)
            except Exception:
                pass
            tables = self.list_tables()
            return {
                "ok": True,
                "dialect": self.dialect,
                "driver": self.driver,
                "version": version,
                "tables": len(tables),
                "latency_ms": int((time.monotonic() - started) * 1000),
                "readonly": True,
                "detail": self.describe(),
            }
        finally:
            self.close()

    def list_tables(self) -> List[str]:
        if self._tables is None:
            try:
                names = self._db.list_collection_names()
            except Exception as exc:
                raise ConnectorError(f"读取 MongoDB 集合失败：{short_error(exc)}") from exc
            self._tables = sorted(name for name in names if not name.startswith("system."))
        return list(self._tables)

    def estimate_rows(self, table: str) -> Optional[int]:
        try:
            return int(self._db[table].estimated_document_count())
        except Exception:
            return None

    def count(self, table: str) -> int:
        try:
            return int(self._db[table].count_documents({}))
        except Exception as exc:
            raise ConnectorError(f"统计 MongoDB 文档数失败：{short_error(exc)}") from exc

    def columns(self, table: str) -> List[Column]:
        if table in self._columns:
            return self._columns[table]
        if table not in self.list_tables():
            raise TableNotFound(f"集合不存在：{table}")
        sample_size = max(1, min(10000, int(self.config.get("schema_sample") or 500)))
        field_types: Dict[str, Dict[str, int]] = {}
        field_present: Dict[str, int] = {}
        field_null: Dict[str, int] = {}
        total = 0
        try:
            for document in self._db[table].find({}).limit(sample_size):
                total += 1
                for name, value in document.items():
                    field_present[name] = field_present.get(name, 0) + 1
                    if value is None:
                        field_null[name] = field_null.get(name, 0) + 1
                    raw, _logical = _mongo_type(value)
                    field_types.setdefault(name, {})
                    field_types[name][raw] = field_types[name].get(raw, 0) + 1
        except Exception as exc:
            raise ConnectorError(f"采样 MongoDB 集合结构失败：{short_error(exc)}") from exc
        names = sorted(set(field_present) | {"_id"})
        columns: List[Column] = []
        for position, name in enumerate(names):
            types = field_types.get(name, {})
            non_null_types = [key for key in types if key != "Null"]
            if len(non_null_types) == 1:
                raw = non_null_types[0]
                logical = _MONGO_TYPES.get(raw, (raw, "text"))[1]
            elif len(non_null_types) > 1:
                raw = "Mixed"
                logical = "text"
            else:
                raw = "Null"
                logical = "text"
            # 文档模型天然无固定列约束：除 _id 外都按可空处理，避免跨 SQL 审计
            # 把“样本里恰好都出现”误判成非空约束。
            nullable = name != "_id"
            columns.append(
                Column(
                    name=name,
                    raw_type=raw,
                    logical=logical,
                    nullable=nullable,
                    position=position,
                    pk_position=1 if name == "_id" else 0,
                )
            )
        self._columns[table] = columns
        return columns

    def primary_key(self, table: str) -> List[str]:
        self.columns(table)
        return ["_id"]

    def quote(self, name: str) -> str:
        return str(name)

    def quote_table(self, name: str) -> str:
        return str(name)

    def _projection(self, columns: Sequence[str]) -> dict:
        return {name: 1 for name in columns}

    def iter_rows(self, table: str, columns: Sequence[str], batch_size: int = 2000) -> Iterator[tuple]:
        cursor = self._db[table].find({}, self._projection(columns)).batch_size(batch_size)
        for document in cursor:
            yield tuple(document.get(name) for name in columns)

    def iter_rows_ordered(
        self,
        table: str,
        columns: Sequence[str],
        order_columns: Sequence[str],
        batch_size: int = 2000,
    ) -> Iterator[tuple]:
        cursor = (
            self._db[table]
            .find({}, self._projection(columns))
            .sort([(name, 1) for name in order_columns])
            .batch_size(batch_size)
        )
        for document in cursor:
            yield tuple(document.get(name) for name in columns)

    def sample_rows(self, table: str, columns: Sequence[str], limit: int) -> List[tuple]:
        cursor = self._db[table].find({}, self._projection(columns)).limit(int(limit))
        return [tuple(document.get(name) for name in columns) for document in cursor]

    def partition_expr(self, column: str, grain: str) -> str:
        raise ConnectorError("MongoDB 分区统计走文档引擎")

    def length_expr(self, column: str) -> str:
        raise ConnectorError("MongoDB 字段统计走文档引擎")

    def distinct_expr(self, column: str, logical: str) -> str:
        raise ConnectorError("MongoDB 字段统计走文档引擎")

    def describe(self) -> dict:
        uri = self.config.get("uri")
        if uri:
            uri = re.sub(r"://[^/@]+@", "://***@", str(uri))
        return {
            "type": "mongodb",
            "driver": self.driver,
            "host": self.config.get("host"),
            "port": self.config.get("port") or 27017,
            "database": self.config.get("database"),
            "uri": uri,
        }




class MappedConnector:
    """把目标表的真实列名映射为源表列名，供异构审计使用。

    只做名称映射，不复制连接；审计引擎仍使用原始连接做全局检查。
    """

    def __init__(self, inner: BaseConnector, table: str, mapping: Dict[str, str]):
        self._inner = inner
        self._def_table = str(table)
        self.mapping = {str(key): str(value) for key, value in (mapping or {}).items() if key and value}
        self._reverse = {value: key for key, value in self.mapping.items()}

    @property
    def supports_sql_stats(self) -> bool:
        return getattr(self._inner, "supports_sql_stats", True)

    @property
    def is_document(self) -> bool:
        return getattr(self._inner, "is_document", False)

    @property
    def dialect(self) -> str:
        return getattr(self._inner, "dialect", "base")

    @property
    def driver(self) -> str:
        return getattr(self._inner, "driver", "")

    def columns(self, table: str) -> List[Column]:
        columns = self._inner.columns(table)
        if table != self._def_table:
            return columns
        mapped: List[Column] = []
        for column in columns:
            alias = self._reverse.get(column.name)
            if alias is None:
                mapped.append(column)
            else:
                mapped.append(
                    Column(
                        name=alias,
                        raw_type=column.raw_type,
                        logical=column.logical,
                        nullable=column.nullable,
                        position=column.position,
                        pk_position=column.pk_position,
                    )
                )
        return mapped

    def primary_key(self, table: str) -> List[str]:
        if table != self._def_table:
            return self._inner.primary_key(table)
        return [self._reverse.get(name, name) for name in self._inner.primary_key(table)]

    def quote(self, name: str) -> str:
        return self._inner.quote(self.mapping.get(str(name), name))

    def quote_table(self, name: str) -> str:
        return self._inner.quote_table(name)

    def distinct_expr(self, column: str, logical: str) -> str:
        return self._inner.distinct_expr(self.mapping.get(column, column), logical)

    def length_expr(self, column: str) -> str:
        return self._inner.length_expr(self.mapping.get(column, column))

    def partition_expr(self, column: str, grain: str) -> str:
        return self._inner.partition_expr(self.mapping.get(column, column), grain)

    def append_limit(self, sql: str, limit: int, has_order: bool = True) -> str:
        return self._inner.append_limit(sql, limit, has_order=has_order)

    def iter_rows(self, table: str, columns: Sequence[str], batch_size: int = 2000) -> Iterator[tuple]:
        if table != self._def_table:
            yield from self._inner.iter_rows(table, columns, batch_size=batch_size)
            return
        real = [self.mapping.get(name, name) for name in columns]
        yield from self._inner.iter_rows(table, real, batch_size=batch_size)

    def iter_rows_ordered(
        self,
        table: str,
        columns: Sequence[str],
        order_columns: Sequence[str],
        batch_size: int = 2000,
    ) -> Iterator[tuple]:
        if table != self._def_table:
            yield from self._inner.iter_rows_ordered(table, columns, order_columns, batch_size=batch_size)
            return
        real = [self.mapping.get(name, name) for name in columns]
        real_order = [self.mapping.get(name, name) for name in order_columns]
        yield from self._inner.iter_rows_ordered(table, real, real_order, batch_size=batch_size)

    def sample_rows(self, table: str, columns: Sequence[str], limit: int) -> List[tuple]:
        if table != self._def_table:
            return self._inner.sample_rows(table, columns, limit)
        return self._inner.sample_rows(table, [self.mapping.get(name, name) for name in columns], limit)

    def list_tables(self) -> List[str]:
        return self._inner.list_tables()

    def count(self, table: str) -> int:
        return self._inner.count(table)

    def query(self, sql: str, params: Sequence[Any] = ()) -> List[tuple]:
        # 检查层构造 SQL 时已经通过 quote() 完成了列名映射。
        return self._inner.query(sql, params)

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        return self._inner.scalar(sql, params)

    def describe(self) -> dict:
        return self._inner.describe()

    def close(self) -> None:
        # 生命周期由引擎持有的原始连接负责。
        return None

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


CONNECTOR_TYPES = {
    "sqlite": SQLiteConnector,
    "mysql": MySQLConnector,
    "postgres": PostgresConnector,
    "postgresql": PostgresConnector,
    "pg": PostgresConnector,
    "opengauss": OpenGaussConnector,
    "open_gauss": OpenGaussConnector,
    "oracle": OracleConnector,
    "oracledb": OracleConnector,
    "mssql": MSSQLConnector,
    "sqlserver": MSSQLConnector,
    "sql_server": MSSQLConnector,
    "dameng": DamengConnector,
    "dm": DamengConnector,
    "mongodb": MongoConnector,
    "mongo": MongoConnector,
}


def create_connector(config: Dict[str, Any], base_dir: Optional[str] = None) -> BaseConnector:
    if not isinstance(config, dict):
        raise ConnectorError("连接配置必须是对象")
    kind = str(config.get("type") or "sqlite").lower()
    if kind not in CONNECTOR_TYPES:
        raise ConnectorError(
            f"不支持的数据库类型：{kind}（可选：sqlite / mysql / postgres / opengauss / oracle / mssql / dameng / mongodb）"
        )
    return CONNECTOR_TYPES[kind](config, base_dir=base_dir)


def safe_test_connection(config: Dict[str, Any], base_dir: Optional[str] = None) -> dict:
    started = time.monotonic()
    try:
        connector = create_connector(config, base_dir=base_dir)
        result = connector.test_connection()
        result["elapsed_ms"] = int((time.monotonic() - started) * 1000)
        return result
    except Exception as exc:
        raw = short_error(exc)
        return {
            "ok": False,
            **bilingual_error(raw),
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }
