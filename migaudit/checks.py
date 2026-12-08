"""审计检查项。

每个检查都是纯函数：接收 AuditContext，返回统一结构的结果字典。
检查之间互不影响，单项失败不会中断其他检查。
"""
from __future__ import annotations

import datetime as dt
import decimal
import fnmatch
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from .canonical import (
    MultisetHash,
    close_numbers,
    coerce_datetime,
    display_value,
    encode_value,
    row_digest,
)
from .connectors import BaseConnector, Column, ConnectorError
from .util import (
    as_float,
    as_int,
    is_sensitive,
    mask_value,
)

CHECK_CATALOG: List[dict] = [
    {
        "id": "presence",
        "name": "表存在性",
        "scope": "table",
        "severity": "critical",
        "cost": "低",
        "description": "确认审计表在源库与目标库中是否都存在，缺失目标表将直接判定失败。",
    },
    {
        "id": "schema",
        "name": "表结构一致性",
        "scope": "table",
        "severity": "major",
        "cost": "低",
        "description": "比对字段集合、逻辑类型、可空约束与主键定义，识别迁移过程中的结构漂移。",
    },
    {
        "id": "count",
        "name": "行数核对",
        "scope": "table",
        "severity": "critical",
        "cost": "低",
        "description": "对比源表与目标表总行数，支持绝对/百分比容差与警告阈值。",
    },
    {
        "id": "hash",
        "name": "全表内容指纹",
        "scope": "table",
        "severity": "critical",
        "cost": "高",
        "description": "对每行做规范化哈希并累加为顺序无关的多重集指纹，全表扫描验证内容是否等价。",
    },
    {
        "id": "columns",
        "name": "字段分布核对",
        "scope": "table",
        "severity": "major",
        "cost": "高",
        "description": "逐字段比较空值数、去重值数、数值合计/极值、字节长度等分布指标，定位数据质量漂移。",
    },
    {
        "id": "duplicates",
        "name": "业务唯一键重复",
        "scope": "table",
        "severity": "critical",
        "cost": "中",
        "description": "检查主键与配置的业务唯一键在目标库中是否出现重复，发现迁移导致的重复装载。",
    },
    {
        "id": "relations",
        "name": "外键完整性",
        "scope": "table",
        "severity": "critical",
        "cost": "中",
        "description": "按配置的引用关系检查目标库孤儿记录，验证父子表数据是否完整迁移。",
    },
    {
        "id": "diff",
        "name": "逐行差异比对",
        "scope": "table",
        "severity": "critical",
        "cost": "高",
        "description": "按主键对齐两表，统计缺失行、多余行与字段级差异，并给出脱敏样本。",
    },
    {
        "id": "partition",
        "name": "分区分布核对",
        "scope": "table",
        "severity": "major",
        "cost": "中",
        "description": "按日期/分类列分桶对比行数，快速定位某段时间或某个业务分区的数据缺口。",
    },
    {
        "id": "inventory",
        "name": "表清单覆盖",
        "scope": "run",
        "severity": "critical",
        "cost": "低",
        "description": "对比源库与目标库的表清单，发现漏迁表与目标库多余表。",
    },
    {
        "id": "preflight",
        "name": "运行环境",
        "scope": "run",
        "severity": "info",
        "cost": "低",
        "description": "记录连接方式、数据库版本、只读状态等运行上下文。",
        "internal": True,
    },
]

CHECK_BY_ID = {item["id"]: item for item in CHECK_CATALOG}

DEFAULT_TABLE_CHECKS = [
    "presence",
    "schema",
    "count",
    "hash",
    "columns",
    "duplicates",
    "relations",
    "diff",
]

DEFAULT_IGNORE_TABLES = ["*_staging", "*_tmp", "*_temp", "*_backup", "*_bak", "sqlite_*"]

MAX_DETAILS = 120


def check_meta(check_id: str) -> dict:
    return CHECK_BY_ID.get(check_id, {"id": check_id, "name": check_id, "severity": "major"})


def make(
    check_id: str,
    status: str,
    message: str,
    metrics: Optional[dict] = None,
    details: Optional[List[dict]] = None,
    severity: Optional[str] = None,
) -> dict:
    meta = check_meta(check_id)
    return {
        "id": check_id,
        "name": meta.get("name", check_id),
        "status": status,
        "severity": severity or meta.get("severity", "major"),
        "message": message,
        "metrics": metrics or {},
        "details": details or [],
    }


def skip(check_id: str, message: str, metrics: Optional[dict] = None) -> dict:
    return make(check_id, "skip", message, metrics=metrics, severity="info")


def err(check_id: str, message: str) -> dict:
    return make(check_id, "error", message, severity="critical")


@dataclass
class AuditContext:
    source: BaseConnector
    target: BaseConnector
    table: Dict[str, Any]
    job: Dict[str, Any]
    source_exists: bool
    target_exists: bool
    source_columns: List[Column] = field(default_factory=list)
    target_columns: List[Column] = field(default_factory=list)
    source_pk: List[str] = field(default_factory=list)
    target_pk: List[str] = field(default_factory=list)
    sample_limit: int = 50
    redact: bool = True
    redact_pattern: str = ""

    @property
    def name(self) -> str:
        return str(self.table.get("name", ""))

    @property
    def pk(self) -> List[str]:
        configured = self.table.get("pk")
        if isinstance(configured, str):
            configured = [part.strip() for part in configured.split(",") if part.strip()]
        if configured:
            return [str(item) for item in configured]
        return list(self.source_pk)

    @property
    def ignore_columns(self) -> List[str]:
        value = self.table.get("ignore_columns") or []
        if isinstance(value, str):
            value = [part.strip() for part in value.split(",") if part.strip()]
        return [str(item) for item in value]

    @property
    def tolerance(self) -> dict:
        value = self.table.get("tolerance") or self.job.get("defaults", {}).get("tolerance") or {}
        return value if isinstance(value, dict) else {}

    def present(self, column: str, value: Any) -> Any:
        shown = display_value(value)
        if self.redact and is_sensitive(column, self.redact_pattern) and shown is not None:
            return mask_value(shown)
        return shown

    def target_column(self, name: str) -> Optional[Column]:
        for column in self.target_columns:
            if column.name == name:
                return column
        return None

    def source_column(self, name: str) -> Optional[Column]:
        for column in self.source_columns:
            if column.name == name:
                return column
        return None


# --------------------------------------------------------------------------- 公共辅助
def _both_tables(ctx: AuditContext, check_id: str) -> Optional[dict]:
    if not ctx.source_exists and not ctx.target_exists:
        return skip(check_id, "源库与目标库均不存在该表")
    if not ctx.source_exists:
        return skip(check_id, "源库不存在该表，无法核对")
    if not ctx.target_exists:
        return skip(check_id, "目标库不存在该表，请先修复表存在性问题")
    return None


def _common_columns(ctx: AuditContext, skip_ignored: bool = True) -> List[Column]:
    ignored = set(ctx.ignore_columns) if skip_ignored else set()
    target_names = {column.name for column in ctx.target_columns}
    return [
        column
        for column in ctx.source_columns
        if column.name in target_names and column.name not in ignored
    ]


def _fmt_int(value: Any) -> str:
    if value is None:
        return "-"
    return f"{int(value):,}"


def _chunks(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for index in range(0, len(items), size):
        yield items[index : index + size]


# --------------------------------------------------------------------------- 1. 表存在性
def check_presence(ctx: AuditContext) -> dict:
    metrics = {
        "source_exists": ctx.source_exists,
        "target_exists": ctx.target_exists,
    }
    if not ctx.source_exists and not ctx.target_exists:
        return make("presence", "fail", f"源库与目标库均不存在表 {ctx.name}", metrics)
    if not ctx.source_exists:
        return make(
            "presence",
            "warn",
            f"源库不存在表 {ctx.name}，目标库存在该表（可能是多余表）",
            metrics,
            severity="minor",
        )
    if not ctx.target_exists:
        return make("presence", "fail", f"目标库缺少表 {ctx.name}，数据未迁移", metrics)
    return make("presence", "pass", f"源库与目标库均存在表 {ctx.name}", metrics)


# --------------------------------------------------------------------------- 2. 表结构
def check_schema(ctx: AuditContext) -> dict:
    blocked = _both_tables(ctx, "schema")
    if blocked:
        return blocked
    ignored = set(ctx.ignore_columns)
    ignore_type = set(ctx.table.get("ignore_type") or [])
    source_map = {column.name: column for column in ctx.source_columns}
    target_map = {column.name: column for column in ctx.target_columns}

    missing = [
        column.name
        for column in ctx.source_columns
        if column.name not in target_map and column.name not in ignored
    ]
    extra = [
        column.name
        for column in ctx.target_columns
        if column.name not in source_map and column.name not in ignored
    ]
    type_mismatch = []
    nullable_drift = []
    for name, source_col in source_map.items():
        if name in ignored or name not in target_map:
            continue
        target_col = target_map[name]
        if source_col.logical != target_col.logical and name not in ignore_type:
            type_mismatch.append(
                {
                    "column": name,
                    "source": source_col.raw_type or source_col.logical,
                    "target": target_col.raw_type or target_col.logical,
                }
            )
        if source_col.nullable != target_col.nullable:
            nullable_drift.append(
                {
                    "column": name,
                    "source": "可空" if source_col.nullable else "非空",
                    "target": "可空" if target_col.nullable else "非空",
                }
            )

    expected_pk = ctx.pk
    pk_match = (
        [name.lower() for name in expected_pk]
        == [name.lower() for name in ctx.target_pk]
    )
    details: List[dict] = []
    for name in missing:
        details.append({"kind": "missing_column", "column": name})
    for name in extra:
        details.append({"kind": "extra_column", "column": name})
    for item in type_mismatch:
        details.append({"kind": "type_mismatch", **item})
    for item in nullable_drift:
        details.append({"kind": "nullability_drift", **item})
    if not pk_match:
        details.append(
            {
                "kind": "primary_key_mismatch",
                "source": expected_pk,
                "target": ctx.target_pk,
            }
        )

    metrics = {
        "source_columns": len(ctx.source_columns),
        "target_columns": len(ctx.target_columns),
        "missing_columns": len(missing),
        "extra_columns": len(extra),
        "type_mismatches": len(type_mismatch),
        "nullability_drifts": len(nullable_drift),
        "pk_match": pk_match,
        "source_pk": expected_pk,
        "target_pk": ctx.target_pk,
    }

    if missing or not pk_match:
        parts = []
        if missing:
            parts.append(f"目标库缺少 {len(missing)} 个字段（{', '.join(missing[:6])}）")
        if not pk_match:
            parts.append(f"主键不一致（源 {expected_pk or '无'} / 目标 {ctx.target_pk or '无'}）")
        return make("schema", "fail", "；".join(parts), metrics, details, severity="critical")
    if type_mismatch or extra or nullable_drift:
        parts = []
        if type_mismatch:
            parts.append(f"{len(type_mismatch)} 个字段类型漂移")
        if extra:
            parts.append(f"目标库多出 {len(extra)} 个字段")
        if nullable_drift:
            parts.append(f"{len(nullable_drift)} 个字段可空约束变化")
        return make("schema", "warn", "结构存在漂移：" + "，".join(parts), metrics, details, severity="major")
    return make(
        "schema",
        "pass",
        f"结构一致，共 {len(ctx.source_columns)} 个字段，主键 {ctx.source_pk or '未定义'}",
        metrics,
    )


# --------------------------------------------------------------------------- 3. 行数
def check_count(ctx: AuditContext) -> dict:
    blocked = _both_tables(ctx, "count")
    if blocked:
        return blocked
    source_rows = ctx.source.count(ctx.name)
    target_rows = ctx.target.count(ctx.name)
    delta = target_rows - source_rows
    delta_pct = round(delta * 100.0 / source_rows, 4) if source_rows else None
    tolerance = ctx.tolerance
    abs_tol = abs(as_float(tolerance.get("abs"), 0.0))
    pct_tol = abs(as_float(tolerance.get("pct"), 0.0))
    warn_abs = tolerance.get("warn_abs")
    warn_pct = tolerance.get("warn_pct")

    within = abs(delta) <= abs_tol or (
        source_rows > 0 and delta_pct is not None and abs(delta_pct) <= pct_tol
    )
    metrics = {
        "source_rows": source_rows,
        "target_rows": target_rows,
        "delta": delta,
        "delta_pct": delta_pct,
        "tolerance": {"abs": abs_tol, "pct": pct_tol},
    }
    basis = f"源 {_fmt_int(source_rows)} 行 / 目标 {_fmt_int(target_rows)} 行"
    if delta == 0:
        return make("count", "pass", f"行数一致：{basis}", metrics)

    diff_text = f"差异 {delta:+,} 行" + (f"（{delta_pct:+.2f}%）" if delta_pct is not None else "")
    if within:
        metrics["within_tolerance"] = True
        return make(
            "count",
            "pass",
            f"行数在容差内：{basis}，{diff_text}",
            metrics,
            severity="minor",
        )
    warn_within = False
    if warn_abs is not None:
        warn_within = abs(delta) <= abs(as_float(warn_abs, 0.0))
    if not warn_within and warn_pct is not None and delta_pct is not None:
        warn_within = abs(delta_pct) <= abs(as_float(warn_pct, 0.0))
    if warn_within:
        metrics["within_warn_tolerance"] = True
        return make(
            "count",
            "warn",
            f"行数超出容差但仍在警告阈值内：{basis}，{diff_text}",
            metrics,
            severity="major",
        )
    return make("count", "fail", f"行数不一致：{basis}，{diff_text}", metrics)


# --------------------------------------------------------------------------- 4. 内容指纹
def _hash_table(conn: BaseConnector, table: str, columns: Sequence[Column]) -> MultisetHash:
    logicals = [column.logical for column in columns]
    names = [column.name for column in columns]
    accumulator = MultisetHash()
    for row in conn.iter_rows(table, names):
        accumulator.add(row_digest(row, logicals))
    return accumulator


def check_hash(ctx: AuditContext) -> dict:
    blocked = _both_tables(ctx, "hash")
    if blocked:
        return blocked
    columns = _common_columns(ctx)
    if not columns:
        return err("hash", "没有可比对字段（可能全部被忽略或目标表缺少字段）")
    source_hash = _hash_table(ctx.source, ctx.name, columns)
    target_hash = _hash_table(ctx.target, ctx.name, columns)
    metrics = {
        "columns": len(columns),
        "source": source_hash.signature(),
        "target": target_hash.signature(),
        "match": source_hash.matches(target_hash),
    }
    if source_hash.matches(target_hash):
        return make(
            "hash",
            "pass",
            f"内容指纹一致：{_fmt_int(source_hash.count)} 行 × {len(columns)} 字段",
            metrics,
        )
    details = []
    if source_hash.count == target_hash.count:
        details.append(
            {
                "kind": "hash_mismatch",
                "hint": "行数一致但内容指纹不同，可查看“逐行差异比对”和“字段分布核对”定位字段。",
            }
        )
    return make(
        "hash",
        "fail",
        (
            "内容指纹不一致："
            f"源 {_fmt_int(source_hash.count)} 行 / 目标 {_fmt_int(target_hash.count)} 行"
        ),
        metrics,
        details,
        severity="critical",
    )


# --------------------------------------------------------------------------- 5. 字段分布
def _read_text_value(value: Any) -> Any:
    if hasattr(value, "read") and callable(getattr(value, "read")) and not isinstance(value, (str, bytes, bytearray)):
        try:
            return value.read()
        except Exception:
            return value
    return value


def _payload_len(value: Any) -> Optional[int]:
    if type(value).__name__ == "Binary":
        try:
            return len(bytes(value.bytes))
        except Exception:
            return None
    value = _read_text_value(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return len(bytes(value))
    if isinstance(value, str):
        return len(value.encode("utf-8", "surrogatepass"))
    if value is None:
        return None
    try:
        return len(str(value).encode("utf-8", "surrogatepass"))
    except Exception:
        return None


def _python_column_stats(conn: BaseConnector, table: str, columns: Sequence[Column]) -> Dict[str, dict]:
    """对流式行做字段统计，供 MongoDB / SQL Server / Oracle / 达梦使用。

    不用 SQL 聚合是为了避免各数据库在大小写、字符长度（UTF-16/UTF-8）
    与 LOB 上的差异，保证异构审计的指标口径一致。
    """
    stats: Dict[str, dict] = {}
    numeric = {"int", "decimal", "float"}
    for column in columns:
        stats[column.name] = {
            "total": 0,
            "non_null": 0,
            "distinct": set(),
            "null": 0,
        }
        if column.logical in numeric:
            stats[column.name].update({"sum": None, "min": None, "max": None})
        elif column.logical == "bool":
            stats[column.name]["true_count"] = 0
        elif column.logical in ("date", "datetime"):
            stats[column.name].update({"min": None, "max": None})
        elif column.logical in ("text", "binary"):
            stats[column.name].update({"len_min": None, "len_max": None})

    names = [column.name for column in columns]
    for row in conn.iter_rows(table, names):
        for column, value in zip(columns, row):
            item = stats[column.name]
            item["total"] += 1
            if value is None:
                continue
            item["non_null"] += 1
            try:
                item["distinct"].add(row_digest([value], [column.logical]))
            except Exception:
                pass
            if column.logical in numeric:
                try:
                    number = decimal.Decimal(str(value))
                except (decimal.InvalidOperation, ValueError, TypeError):
                    number = None
                if number is not None and number.is_finite():
                    item["sum"] = number if item["sum"] is None else item["sum"] + number
                    item["min"] = number if item["min"] is None else min(item["min"], number)
                    item["max"] = number if item["max"] is None else max(item["max"], number)
            elif column.logical == "bool":
                truthy = value
                if isinstance(value, str):
                    truthy = value.strip().lower() in ("1", "t", "true", "y", "yes", "on")
                if truthy:
                    item["true_count"] += 1
            elif column.logical in ("date", "datetime"):
                if item["min"] is None or encode_value(value, column.logical) < encode_value(item["min"], column.logical):
                    item["min"] = value
                if item["max"] is None or encode_value(value, column.logical) > encode_value(item["max"], column.logical):
                    item["max"] = value
            elif column.logical in ("text", "binary"):
                length = _payload_len(value)
                if length is not None:
                    item["len_min"] = length if item["len_min"] is None else min(item["len_min"], length)
                    item["len_max"] = length if item["len_max"] is None else max(item["len_max"], length)

    for item in stats.values():
        item["distinct"] = len(item["distinct"])
        item["null"] = item["total"] - item["non_null"]
    return stats


def _column_stats(conn: BaseConnector, table: str, columns: Sequence[Column]) -> Dict[str, dict]:
    if not getattr(conn, "supports_sql_stats", True):
        return _python_column_stats(conn, table, columns)
    stats: Dict[str, dict] = {}
    for chunk in _chunks(list(columns), 30):
        expressions: List[str] = ["COUNT(*)"]
        plan: List[Tuple[str, str]] = []
        for column in chunk:
            quoted = conn.quote(column.name)
            fields = [("non_null", f"COUNT({quoted})")]
            fields.append(
                ("distinct", f"COUNT(DISTINCT {conn.distinct_expr(column.name, column.logical)})")
            )
            if column.logical in ("int", "decimal", "float"):
                fields += [
                    ("sum", f"SUM({quoted})"),
                    ("min", f"MIN({quoted})"),
                    ("max", f"MAX({quoted})"),
                ]
            elif column.logical == "bool":
                fields.append(("true_count", f"SUM(CASE WHEN {quoted} THEN 1 ELSE 0 END)"))
            elif column.logical in ("date", "datetime"):
                fields += [("min", f"MIN({quoted})"), ("max", f"MAX({quoted})")]
            elif column.logical in ("text", "binary"):
                length = conn.length_expr(column.name)
                fields += [("len_min", f"MIN({length})"), ("len_max", f"MAX({length})")]
            for key, expression in fields:
                expressions.append(expression)
                plan.append((column.name, key))
        sql = f"SELECT {', '.join(expressions)} FROM {conn.quote_table(table)}"
        row = conn.query(sql)[0]
        total = int(row[0] or 0)
        for (column_name, key), value in zip(plan, row[1:]):
            stats.setdefault(column_name, {})[key] = value
        for column in chunk:
            item = stats.setdefault(column.name, {})
            item["total"] = total
            item["null"] = total - int(item.get("non_null") or 0)
    return stats


def _compare_stat(
    column: Column,
    metric: str,
    left: Any,
    right: Any,
) -> bool:
    if metric in ("sum", "min", "max") and column.logical in ("int", "decimal", "float"):
        return close_numbers(left, right)
    if metric in ("min", "max") and column.logical in ("date", "datetime"):
        return encode_value(left, column.logical) == encode_value(right, column.logical)
    if metric in ("null", "distinct", "true_count", "len_min", "len_max"):
        return int(left or 0) == int(right or 0)
    return left == right


STAT_LABELS = {
    "null": "空值数",
    "distinct": "去重值数",
    "sum": "合计",
    "min": "最小值",
    "max": "最大值",
    "len_min": "最短字节数",
    "len_max": "最长字节数",
    "true_count": "真值数",
}


def check_columns(ctx: AuditContext) -> dict:
    blocked = _both_tables(ctx, "columns")
    if blocked:
        return blocked
    columns = _common_columns(ctx)
    if not columns:
        return skip("columns", "没有可比对字段")
    source_stats = _column_stats(ctx.source, ctx.name, columns)
    target_stats = _column_stats(ctx.target, ctx.name, columns)

    metric_order = ["null", "distinct", "sum", "true_count", "min", "max", "len_min", "len_max"]
    mismatches: List[dict] = []
    for column in columns:
        left = source_stats.get(column.name, {})
        right = target_stats.get(column.name, {})
        for metric in metric_order:
            if metric not in left and metric not in right:
                continue
            if not _compare_stat(column, metric, left.get(metric), right.get(metric)):
                mismatches.append(
                    {
                        "column": column.name,
                        "metric": STAT_LABELS.get(metric, metric),
                        "metric_key": metric,
                        "source": display_value(left.get(metric)),
                        "target": display_value(right.get(metric)),
                    }
                )
    metrics = {
        "columns_compared": len(columns),
        "mismatches": len(mismatches),
        "source_rows": source_stats.get(columns[0].name, {}).get("total"),
        "target_rows": target_stats.get(columns[0].name, {}).get("total"),
    }
    if mismatches:
        columns_affected = len({item["column"] for item in mismatches})
        return make(
            "columns",
            "fail",
            f"{columns_affected} 个字段的分布指标不一致（共 {len(mismatches)} 项）",
            metrics,
            mismatches[:MAX_DETAILS],
            severity="major",
        )
    return make(
        "columns",
        "pass",
        f"字段分布一致：{len(columns)} 个字段，{len(metric_order)} 类指标",
        metrics,
    )


# --------------------------------------------------------------------------- 6. 唯一键重复
def _normalize_keys(ctx: AuditContext) -> List[Tuple[str, List[str]]]:
    keys: List[Tuple[str, List[str]]] = []
    if ctx.table.get("check_pk", True) and ctx.target_pk:
        keys.append(("主键", list(ctx.target_pk)))
    raw = ctx.table.get("unique_keys") or []
    if isinstance(raw, str):
        raw = [raw]
    for item in raw:
        if isinstance(item, str):
            columns = [part.strip() for part in item.split(",") if part.strip()]
        elif isinstance(item, (list, tuple)):
            columns = [str(part).strip() for part in item if str(part).strip()]
        else:
            continue
        if columns:
            keys.append(("唯一键", columns))
    unique: List[Tuple[str, List[str]]] = []
    seen = set()
    for kind, columns in keys:
        marker = tuple(columns)
        if marker in seen:
            continue
        seen.add(marker)
        unique.append((kind, columns))
    return unique


def _document_duplicate_counts(ctx: AuditContext, columns: Sequence[str]) -> tuple:
    """文档数据库没有 GROUP BY 方言，直接在目标集合上做流式分组。"""
    indices = {column.name: index for index, column in enumerate(ctx.target.columns(ctx.name))}
    positions = [indices[name] for name in columns]
    logicals = [next(column.logical for column in ctx.target_columns if column.name == name) for name in columns]
    names = [column.name for column in ctx.target_columns]
    grouped: Dict[tuple, list] = {}
    for row in ctx.target.iter_rows(ctx.name, names):
        key = tuple(row[position] for position in positions)
        token = tuple(encode_value(value, logicals[index]) for index, value in enumerate(key))
        if token in grouped:
            grouped[token][1] += 1
        else:
            grouped[token] = [key, 1]
    duplicates = [(key, count) for key, count in grouped.values() if count > 1]
    duplicates.sort(key=lambda item: item[1], reverse=True)
    group_count = len(duplicates)
    row_count = sum(count for _key, count in duplicates)
    samples = [tuple(key) + (count,) for key, count in duplicates[:20]]
    return samples, group_count, row_count, row_count - group_count


def check_duplicates(ctx: AuditContext) -> dict:
    if not ctx.target_exists:
        return skip("duplicates", "目标库不存在该表")
    keys = _normalize_keys(ctx)
    if not keys:
        return skip("duplicates", "未配置业务唯一键，目标表也没有主键")
    target_map = {column.name: column for column in ctx.target_columns}
    valid: List[Tuple[str, List[str]]] = []
    skipped: List[str] = []
    for kind, columns in keys:
        missing = [name for name in columns if name not in target_map]
        if missing:
            skipped.append(f"{kind}({', '.join(columns)}) 缺少字段 {', '.join(missing)}")
            continue
        valid.append((kind, columns))
    if not valid:
        return make(
            "duplicates",
            "skip",
            "无法检查：" + "；".join(skipped),
            {"skipped_keys": skipped},
            severity="major",
        )

    details: List[dict] = []
    total_groups = 0
    total_extra = 0
    for kind, columns in valid:
        if getattr(ctx.target, "is_document", False):
            samples, group_count, row_count, extra_rows = _document_duplicate_counts(ctx, columns)
        else:
            quoted = ", ".join(ctx.target.quote(name) for name in columns)
            group_sql = (
                f"SELECT {quoted}, COUNT(*) AS dup_count FROM {ctx.target.quote_table(ctx.name)} "
                f"GROUP BY {quoted} HAVING COUNT(*) > 1 ORDER BY dup_count DESC"
            )
            group_sql = ctx.target.append_limit(group_sql, 20, has_order=True)
            try:
                samples = ctx.target.query(group_sql)
                count_sql = (
                    "SELECT COUNT(*), COALESCE(SUM(dup_count), 0) FROM ("
                    f"SELECT COUNT(*) AS dup_count FROM {ctx.target.quote_table(ctx.name)} "
                    f"GROUP BY {quoted} HAVING COUNT(*) > 1"
                    ") dup_src"
                )
                group_count, row_count = ctx.target.query(count_sql)[0]
            except Exception as exc:
                raise ConnectorError(f"唯一键检查失败（{', '.join(columns)}）：{exc}") from exc
            group_count = int(group_count or 0)
            row_count = int(row_count or 0)
            extra_rows = max(0, row_count - group_count)
        total_groups += group_count
        total_extra += extra_rows
        for row in samples:
            key_values = [
                {"column": name, "value": ctx.present(name, row[index])}
                for index, name in enumerate(columns)
            ]
            details.append(
                {
                    "kind": "duplicate_group",
                    "constraint": kind,
                    "columns": columns,
                    "key": key_values,
                    "count": int(row[-1]),
                }
            )

    metrics = {
        "keys_checked": len(valid),
        "duplicate_groups": total_groups,
        "duplicate_rows": total_extra,
        "skipped_keys": skipped,
    }
    if total_groups:
        return make(
            "duplicates",
            "fail",
            f"目标库存在 {total_groups} 组重复键，多出 {total_extra} 行（检查 {len(valid)} 个键）",
            metrics,
            details,
            severity="critical",
        )
    return make(
        "duplicates",
        "pass",
        f"未发现重复：{len(valid)} 个主键/唯一键全部唯一"
        + (f"（{len(skipped)} 个键被跳过）" if skipped else ""),
        metrics,
    )


# --------------------------------------------------------------------------- 7. 外键完整性
def _normalize_relations(ctx: AuditContext) -> List[dict]:
    raw = ctx.table.get("relations") or []
    if isinstance(raw, dict):
        raw = [raw]
    relations: List[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        columns = item.get("columns") or item.get("column")
        ref_columns = item.get("ref_columns") or item.get("ref_column")
        if isinstance(columns, str):
            columns = [columns]
        if isinstance(ref_columns, str):
            ref_columns = [ref_columns]
        ref_table = item.get("ref_table") or item.get("table")
        if not columns or not ref_table or not ref_columns:
            continue
        relations.append(
            {
                "columns": [str(name) for name in columns],
                "ref_table": str(ref_table),
                "ref_columns": [str(name) for name in ref_columns],
                "label": item.get("label")
                or f"{ctx.name}.{'+'.join(str(c) for c in columns)} → {ref_table}.{'+'.join(str(c) for c in ref_columns)}",
            }
        )
    return relations


def check_relations(ctx: AuditContext) -> dict:
    if not ctx.target_exists:
        return skip("relations", "目标库不存在该表")
    if getattr(ctx.target, "is_document", False):
        return skip("relations", "文档数据库没有外键约束，已跳过关系检查")
    relations = _normalize_relations(ctx)
    if not relations:
        return skip("relations", "未配置外键引用关系")

    target_tables = set(ctx.target.list_tables())
    details: List[dict] = []
    total_orphans = 0
    checked = 0
    warnings: List[str] = []
    for relation in relations:
        ref_table = relation["ref_table"]
        if ref_table not in target_tables:
            warnings.append(f"引用表 {ref_table} 不存在，跳过 {relation['label']}")
            continue
        child_columns = relation["columns"]
        ref_columns = relation["ref_columns"]
        if len(child_columns) != len(ref_columns):
            warnings.append(f"引用字段数量不匹配：{relation['label']}")
            continue
        try:
            ref_names = {column.name for column in ctx.target.columns(ref_table)}
        except Exception as exc:
            warnings.append(f"读取 {ref_table} 结构失败：{exc}")
            continue
        missing = [name for name in child_columns if name not in {c.name for c in ctx.target_columns}]
        missing += [name for name in ref_columns if name not in ref_names]
        if missing:
            warnings.append(f"{relation['label']} 缺少字段 {', '.join(missing)}")
            continue
        child_alias = "c"
        parent_alias = "p"
        join = " AND ".join(
            f"{child_alias}.{ctx.target.quote(left)} = {parent_alias}.{ctx.target.quote(right)}"
            for left, right in zip(child_columns, ref_columns)
        )
        not_null = " AND ".join(
            f"{child_alias}.{ctx.target.quote(name)} IS NOT NULL" for name in child_columns
        )
        base_from = (
            f"FROM {ctx.target.quote_table(ctx.name)} {child_alias} "
            f"LEFT JOIN {ctx.target.quote_table(ref_table)} {parent_alias} ON {join} "
            f"WHERE {not_null} AND {parent_alias}.{ctx.target.quote(ref_columns[0])} IS NULL"
        )
        count = int(ctx.target.scalar(f"SELECT COUNT(*) {base_from}") or 0)
        checked += 1
        total_orphans += count
        if count:
            sample_columns = ", ".join(
                f"{child_alias}.{ctx.target.quote(name)}" for name in child_columns
            )
            sample_sql = f"SELECT {sample_columns} {base_from}"
            rows = ctx.target.query(ctx.target.append_limit(sample_sql, 10, has_order=False))
            samples = [
                [
                    {"column": name, "value": ctx.present(name, row[index])}
                    for index, name in enumerate(child_columns)
                ]
                for row in rows
            ]
            details.append(
                {
                    "kind": "orphan_rows",
                    "relation": relation["label"],
                    "count": count,
                    "columns": child_columns,
                    "samples": samples,
                }
            )

    metrics = {
        "relations_checked": checked,
        "orphans": total_orphans,
        "warnings": warnings,
    }
    if not checked:
        return make(
            "relations",
            "skip",
            "没有可检查的外键关系：" + "；".join(warnings),
            metrics,
            severity="major",
        )
    if total_orphans:
        return make(
            "relations",
            "fail",
            f"目标库发现 {total_orphans} 条孤儿记录（{checked} 组关系）",
            metrics,
            details,
            severity="critical",
        )
    return make(
        "relations",
        "pass",
        f"外键完整性通过：{checked} 组关系均无孤儿记录"
        + (f"（{len(warnings)} 项跳过）" if warnings else ""),
        metrics,
    )


# --------------------------------------------------------------------------- 8. 逐行差异
def _compare_pk(left: Sequence[Any], right: Sequence[Any], logicals: Sequence[str]) -> int:
    for index in range(min(len(left), len(right))):
        a, b = left[index], right[index]
        if a is None and b is None:
            continue
        if a is None:
            return -1
        if b is None:
            return 1
        logical = logicals[index] if index < len(logicals) else "text"
        if isinstance(a, (int, float, decimal.Decimal)) and not isinstance(a, bool) and isinstance(
            b, (int, float, decimal.Decimal)
        ) and not isinstance(b, bool):
            da, db = decimal.Decimal(str(a)), decimal.Decimal(str(b))
            if da != db:
                return -1 if da < db else 1
            continue
        if logical in ("date", "datetime", "time"):
            ta = encode_value(a, logical)
            tb = encode_value(b, logical)
            if ta != tb:
                return -1 if ta < tb else 1
            continue
        sa, sb = str(a), str(b)
        if sa != sb:
            return -1 if sa < sb else 1
    return 0


def _new_diff_state() -> dict:
    return {
        "matched": 0,
        "changed": 0,
        "changed_fields": 0,
        "missing": 0,
        "extra": 0,
        "duplicate_source_keys": 0,
        "details": [],
        "truncated": False,
    }


def _diff_detail(state: dict, detail: dict, limit: int) -> None:
    if len(state["details"]) < limit * 3:
        state["details"].append(detail)
    else:
        state["truncated"] = True


def _diff_rows(
    ctx: AuditContext,
    source_row: Sequence[Any],
    target_row: Sequence[Any],
    column_index: Sequence[Tuple[str, int, int, str]],
    key: List[dict],
    state: dict,
    limit: int,
) -> None:
    fields = []
    for name, source_pos, target_pos, logical in column_index:
        left = source_row[source_pos] if source_pos < len(source_row) else None
        right = target_row[target_pos] if target_pos < len(target_row) else None
        if encode_value(left, logical) != encode_value(right, logical):
            state["changed_fields"] += 1
            if len(fields) < 30:
                fields.append(
                    {
                        "column": name,
                        "source": ctx.present(name, left),
                        "target": ctx.present(name, right),
                    }
                )
    if fields:
        state["changed"] += 1
        _diff_detail(
            state,
            {"kind": "changed", "key": key, "fields": fields},
            limit,
        )


def check_diff(ctx: AuditContext) -> dict:
    blocked = _both_tables(ctx, "diff")
    if blocked:
        return blocked
    pk_names = ctx.pk
    if not pk_names:
        return make(
            "diff",
            "skip",
            "表没有主键，无法按行对齐；请配置 pk 或依赖内容指纹/字段分布检查",
            {"pk": []},
            severity="minor",
        )
    target_map = {column.name: column for column in ctx.target_columns}
    source_map = {column.name: column for column in ctx.source_columns}
    missing_pk = [name for name in pk_names if name not in target_map or name not in source_map]
    if missing_pk:
        return make(
            "diff",
            "skip",
            f"主键字段在源库或目标库缺失：{', '.join(missing_pk)}",
            {"pk": pk_names},
            severity="major",
        )

    ignored = set(ctx.ignore_columns)
    pk_set = set(pk_names)
    compare_columns = [
        column
        for column in _common_columns(ctx)
        if column.name not in pk_set
    ]
    if not compare_columns:
        return skip("diff", "除主键外没有可比对字段", {"pk": pk_names})

    source_index = {column.name: index for index, column in enumerate(ctx.source_columns)}
    target_index = {column.name: index for index, column in enumerate(ctx.target_columns)}
    pk_source_idx = [source_index[name] for name in pk_names]
    pk_target_idx = [target_index[name] for name in pk_names]
    pk_logicals = [source_map[name].logical for name in pk_names]
    column_index = [
        (
            column.name,
            source_index[column.name],
            target_index[column.name],
            column.logical,
        )
        for column in compare_columns
    ]

    source_count = ctx.source.count(ctx.name)
    target_count = ctx.target.count(ctx.name)
    options = ctx.job.get("options") or {}
    max_rows = as_int(ctx.table.get("diff_max_rows") or options.get("diff_max_rows"), 50000)
    requested_mode = str(ctx.table.get("diff_mode") or "auto")
    if requested_mode == "indexed":
        mode = "indexed"
    elif requested_mode == "merge":
        mode = "merge"
    else:
        mode = "indexed" if max(source_count, target_count) <= max_rows else "merge"
    if mode == "merge" and max(source_count, target_count) > 3_000_000:
        return make(
            "diff",
            "skip",
            f"表过大（{_fmt_int(max(source_count, target_count))} 行），为避免长时间扫描已跳过逐行比对；"
            "可设置 diff_max_rows / diff_mode 调整",
            {"source_rows": source_count, "target_rows": target_count},
            severity="minor",
        )

    state = _new_diff_state()
    limit = ctx.sample_limit
    all_names = [column.name for column in ctx.source_columns]
    target_names = [column.name for column in ctx.target_columns]

    if mode == "indexed":
        source_rows_map: Dict[tuple, Sequence[Any]] = {}
        for row in ctx.source.iter_rows(ctx.name, all_names):
            key = tuple(row[index] for index in pk_source_idx)
            token = tuple(encode_value(value, pk_logicals[pos]) for pos, value in enumerate(key))
            if token in source_rows_map:
                state["duplicate_source_keys"] += 1
            source_rows_map[token] = row
        for target_row in ctx.target.iter_rows(ctx.name, target_names):
            key = tuple(target_row[index] for index in pk_target_idx)
            token = tuple(encode_value(value, pk_logicals[pos]) for pos, value in enumerate(key))
            source_row = source_rows_map.pop(token, None)
            if source_row is None:
                state["extra"] += 1
                _diff_detail(
                    state,
                    {
                        "kind": "extra_in_target",
                        "key": [
                            {"column": name, "value": ctx.present(name, key[pos])}
                            for pos, name in enumerate(pk_names)
                        ],
                    },
                    limit,
                )
                continue
            state["matched"] += 1
            payload = [
                {"column": name, "value": ctx.present(name, key[pos])}
                for pos, name in enumerate(pk_names)
            ]
            _diff_rows(ctx, source_row, target_row, column_index, payload, state, limit)
        state["missing"] = len(source_rows_map)
        for token, row in list(source_rows_map.items())[:limit]:
            _diff_detail(
                state,
                {
                    "kind": "missing_in_target",
                    "key": [
                        {
                            "column": name,
                            "value": ctx.present(
                                name,
                                row[pk_source_idx[pos]] if pk_source_idx[pos] < len(row) else None,
                            ),
                        }
                        for pos, name in enumerate(pk_names)
                    ],
                },
                limit,
            )
    else:
        source_iter = ctx.source.iter_rows_ordered(ctx.name, all_names, pk_names)
        target_iter = ctx.target.iter_rows_ordered(ctx.name, target_names, pk_names)
        source_row = next(source_iter, None)
        target_row = next(target_iter, None)
        previous_source = None
        previous_target = None
        while source_row is not None or target_row is not None:
            if source_row is None:
                state["extra"] += 1
                key_values = [target_row[index] for index in pk_target_idx]
                _diff_detail(
                    state,
                    {
                        "kind": "extra_in_target",
                        "key": [
                            {"column": name, "value": ctx.present(name, key_values[pos])}
                            for pos, name in enumerate(pk_names)
                        ],
                    },
                    limit,
                )
                target_row = next(target_iter, None)
                continue
            if target_row is None:
                state["missing"] += 1
                key_values = [source_row[index] for index in pk_source_idx]
                _diff_detail(
                    state,
                    {
                        "kind": "missing_in_target",
                        "key": [
                            {"column": name, "value": ctx.present(name, key_values[pos])}
                            for pos, name in enumerate(pk_names)
                        ],
                    },
                    limit,
                )
                source_row = next(source_iter, None)
                continue
            source_key = [source_row[index] for index in pk_source_idx]
            target_key = [target_row[index] for index in pk_target_idx]
            if previous_source is not None and _compare_pk(source_key, previous_source, pk_logicals) < 0:
                raise ConnectorError(
                    "源表按主键排序结果不稳定，无法进行有序合并；请提高 diff_max_rows 使用内存比对，"
                    "或检查该表排序规则"
                )
            if previous_target is not None and _compare_pk(target_key, previous_target, pk_logicals) < 0:
                raise ConnectorError(
                    "目标表按主键排序结果不稳定，无法进行有序合并；请提高 diff_max_rows 使用内存比对，"
                    "或检查该表排序规则"
                )
            comparison = _compare_pk(source_key, target_key, pk_logicals)
            payload = [
                {"column": name, "value": ctx.present(name, source_key[pos])}
                for pos, name in enumerate(pk_names)
            ]
            if comparison == 0:
                state["matched"] += 1
                _diff_rows(ctx, source_row, target_row, column_index, payload, state, limit)
                previous_source, previous_target = source_key, target_key
                source_row = next(source_iter, None)
                target_row = next(target_iter, None)
            elif comparison < 0:
                state["missing"] += 1
                _diff_detail(
                    state, {"kind": "missing_in_target", "key": payload}, limit
                )
                previous_source = source_key
                source_row = next(source_iter, None)
            else:
                state["extra"] += 1
                _diff_detail(state, {"kind": "extra_in_target", "key": payload}, limit)
                previous_target = target_key
                target_row = next(target_iter, None)

    metrics = {
        "mode": mode,
        "compared_rows": state["matched"],
        "changed_rows": state["changed"],
        "changed_fields": state["changed_fields"],
        "missing_in_target": state["missing"],
        "extra_in_target": state["extra"],
        "source_duplicate_keys": state["duplicate_source_keys"],
        "source_rows": source_count,
        "target_rows": target_count,
        "samples_truncated": state["truncated"],
        "pk": pk_names,
    }
    if state["missing"] or state["extra"] or state["changed"]:
        parts = []
        if state["missing"]:
            parts.append(f"缺失 {state['missing']:,} 行")
        if state["extra"]:
            parts.append(f"多出 {state['extra']:,} 行")
        if state["changed"]:
            parts.append(f"{state['changed']:,} 行内容不一致（{state['changed_fields']:,} 个字段）")
        severity = "critical" if state["missing"] or state["extra"] else "major"
        return make(
            "diff",
            "fail",
            "；".join(parts) + f"；已对齐 {state['matched']:,} 行",
            metrics,
            state["details"],
            severity=severity,
        )
    return make(
        "diff",
        "pass",
        f"逐行比对一致：对齐 {state['matched']:,} 行，{len(compare_columns)} 个字段无差异",
        metrics,
    )


# --------------------------------------------------------------------------- 9. 分区分布
def _partition_config(ctx: AuditContext) -> Optional[dict]:
    config = ctx.table.get("partition")
    if isinstance(config, str):
        config = {"column": config}
    if not isinstance(config, dict) or not config.get("column"):
        return None
    grain = str(config.get("grain") or "day").lower()
    if grain not in ("day", "week", "month", "year", "value"):
        grain = "day"
    return {"column": str(config["column"]), "grain": grain}


def _bucket_label(value: Any, grain: str) -> str:
    if value is None:
        return "(NULL)"
    if grain == "value":
        return str(display_value(value))
    parsed = coerce_datetime(value)
    if parsed is not None:
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
        if grain == "year":
            return parsed.strftime("%Y")
        if grain == "month":
            return parsed.strftime("%Y-%m")
        if grain == "week":
            return parsed.strftime("%G-W%V")
        return parsed.strftime("%Y-%m-%d")
    text = str(value)
    if grain == "year":
        return text[:4]
    if grain == "month":
        return text[:7]
    return text[:10]


def _python_bucket_counts(conn: BaseConnector, table: str, column: str, grain: str) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for row in conn.iter_rows(table, [column]):
        label = _bucket_label(row[0] if row else None, grain)
        counts[label] = counts.get(label, 0) + 1
    return counts


def _bucket_counts(conn: BaseConnector, table: str, column: str, grain: str) -> Dict[str, int]:
    if grain == "value":
        expression = conn.quote(column)
    else:
        expression = conn.partition_expr(column, grain)
    sql = (
        f"SELECT {expression}, COUNT(*) FROM {conn.quote_table(table)} "
        f"GROUP BY {expression} ORDER BY {expression}"
    )
    counts: Dict[str, int] = {}
    for bucket, count in conn.query(sql):
        label = "(NULL)" if bucket is None else str(bucket)
        counts[label] = int(count or 0)
    return counts


def check_partition(ctx: AuditContext) -> dict:
    blocked = _both_tables(ctx, "partition")
    if blocked:
        return blocked
    config = _partition_config(ctx)
    if not config:
        return skip("partition", "未配置分区列（partition.column）")
    column, grain = config["column"], config["grain"]
    source_names = {item.name for item in ctx.source_columns}
    target_names = {item.name for item in ctx.target_columns}
    if column not in source_names or column not in target_names:
        return skip(
            "partition",
            f"分区列 {column} 在源库或目标库中不存在",
            {"column": column, "grain": grain},
        )
    if getattr(ctx.source, "is_document", False) or getattr(ctx.target, "is_document", False):
        source_counts = _python_bucket_counts(ctx.source, ctx.name, column, grain)
        target_counts = _python_bucket_counts(ctx.target, ctx.name, column, grain)
    else:
        source_counts = _bucket_counts(ctx.source, ctx.name, column, grain)
        target_counts = _bucket_counts(ctx.target, ctx.name, column, grain)
    buckets = sorted(set(source_counts) | set(target_counts))
    diffs = []
    for bucket in buckets:
        left = source_counts.get(bucket, 0)
        right = target_counts.get(bucket, 0)
        if left != right:
            diffs.append(
                {
                    "bucket": bucket,
                    "source": left,
                    "target": right,
                    "delta": right - left,
                }
            )
    diffs.sort(key=lambda item: abs(item["delta"]), reverse=True)
    metrics = {
        "column": column,
        "grain": grain,
        "buckets": len(buckets),
        "mismatched_buckets": len(diffs),
        "missing_buckets": sum(1 for bucket in source_counts if bucket not in target_counts),
        "extra_buckets": sum(1 for bucket in target_counts if bucket not in source_counts),
        "max_delta": abs(diffs[0]["delta"]) if diffs else 0,
    }
    if diffs:
        top = diffs[0]
        return make(
            "partition",
            "fail",
            f"{len(diffs)} 个分区行数不一致，最大偏差 {top['delta']:+,} 行（{top['bucket']}）",
            metrics,
            diffs[:30],
            severity="major",
        )
    return make(
        "partition",
        "pass",
        f"分区分布一致：{len(buckets)} 个 {grain} 分区",
        metrics,
    )


# --------------------------------------------------------------------------- 全局：表清单
def check_inventory(
    source: BaseConnector,
    target: BaseConnector,
    job: dict,
) -> dict:
    options = job.get("options") or {}
    patterns = list(options.get("ignore_tables") or DEFAULT_IGNORE_TABLES)
    source_tables = [
        name
        for name in source.list_tables()
        if not any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)
    ]
    target_tables = [
        name
        for name in target.list_tables()
        if not any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)
    ]
    missing = sorted(set(source_tables) - set(target_tables))
    extra = sorted(set(target_tables) - set(source_tables))
    details = [{"kind": "missing_table", "table": name} for name in missing[:20]]
    details += [{"kind": "extra_table", "table": name} for name in extra[:20]]
    metrics = {
        "source_tables": len(source_tables),
        "target_tables": len(target_tables),
        "missing_tables": len(missing),
        "extra_tables": len(extra),
        "ignored_patterns": patterns,
    }
    if missing:
        return make(
            "inventory",
            "fail",
            f"目标库缺少 {len(missing)} 张表：{', '.join(missing[:6])}"
            + ("…" if len(missing) > 6 else ""),
            metrics,
            details,
            severity="critical",
        )
    if extra:
        return make(
            "inventory",
            "warn",
            f"表清单已覆盖，目标库多出 {len(extra)} 张表（可能是迁移临时表）",
            metrics,
            details,
            severity="minor",
        )
    return make(
        "inventory",
        "pass",
        f"表清单一致：源库与目标库各 {len(source_tables)} 张表",
        metrics,
    )


CHECK_FUNCTIONS = {
    "presence": check_presence,
    "schema": check_schema,
    "count": check_count,
    "hash": check_hash,
    "columns": check_columns,
    "duplicates": check_duplicates,
    "relations": check_relations,
    "diff": check_diff,
    "partition": check_partition,
}
