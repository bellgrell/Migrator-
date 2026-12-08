"""跨数据库的值规范化与行内容指纹。

不同数据库返回的 Python 类型并不一致（例如 1 / Decimal("1.00") / True），
直接比较会产生大量假差异。这里把值映射到统一的、带类型标签的字节序列：

    N             NULL
    D1.23         数值（bool 归一为 0/1）
    S文本          字符串
    T2024-...     日期时间（统一为 UTC 朴素时间）
    B0aff        二进制
    Uxxxx         UUID
    J{...}        规范化 JSON

由此计算"多重集指纹"：对每行做 128 位哈希，累加求和 + 异或，与行顺序无关。
即使源库与目标库的物理存储顺序不同，只要数据一致，指纹就一致。
"""
from __future__ import annotations

import datetime as dt
import decimal
import hashlib
import json
import math
import re
import uuid as uuidlib
from dataclasses import dataclass
from typing import Any, Optional, Sequence, Tuple

MASK128 = (1 << 128) - 1

TYPE_ALIASES = {
    "bool": "bool",
    "boolean": "bool",
    "bit": "bool",
    "tinyint(1)": "bool",
    "smallint": "int",
    "integer": "int",
    "int": "int",
    "bigint": "int",
    "int2": "int",
    "int4": "int",
    "int8": "int",
    "tinyint": "int",
    "mediumint": "int",
    "serial": "int",
    "bigserial": "int",
    "smallserial": "int",
    "numeric": "decimal",
    "decimal": "decimal",
    "dec": "decimal",
    "number": "decimal",
    "money": "decimal",
    "real": "float",
    "float": "float",
    "double": "float",
    "float4": "float",
    "float8": "float",
    "double precision": "float",
    "date": "date",
    "datetime": "datetime",
    "timestamp": "datetime",
    "timestamptz": "datetime",
    "time": "time",
    "timetz": "time",
    "uuid": "uuid",
    "json": "json",
    "jsonb": "json",
    "blob": "binary",
    "bytea": "binary",
    "binary": "binary",
    "varbinary": "binary",
    "image": "binary",
    "raw": "binary",
    "char": "text",
    "character": "text",
    "varchar": "text",
    "nvarchar": "text",
    "text": "text",
    "clob": "text",
    "citext": "text",
    "enum": "text",
    "set": "text",
    "name": "text",
    "longtext": "text",
    "mediumtext": "text",
    "tinytext": "text",
    "string": "text",
    "varchar2": "text",
    "nvarchar2": "text",
    "nchar": "text",
    "ntext": "text",
    "nclob": "text",
    "long": "text",
    "xml": "text",
    "long raw": "binary",
    "binary_double": "float",
    "binary_float": "float",
    "bfile": "binary",
    "datetime2": "datetime",
    "datetimeoffset": "datetime",
    "smalldatetime": "datetime",
    "uniqueidentifier": "uuid",
    "rowversion": "binary",
    "objectid": "objectid",
    "object": "json",
    "document": "json",
    "array": "json",
    "decimal128": "decimal",
    "bindata": "binary",
}

_LOGICAL_LABELS = {
    "bool": "布尔",
    "int": "整数",
    "decimal": "数值",
    "float": "浮点",
    "date": "日期",
    "datetime": "时间",
    "time": "时间",
    "uuid": "UUID",
    "json": "JSON",
    "binary": "二进制",
    "text": "文本",
    "objectid": "ObjectId",
}


def logical_label(logical: str) -> str:
    return _LOGICAL_LABELS.get(logical, logical or "未知")


def classify_type(raw_type: Optional[str]) -> str:
    """把各数据库的物理类型映射为逻辑类型。"""
    raw = re.sub(r"\s+", " ", (raw_type or "").strip().lower())
    if not raw:
        return "text"
    if raw.startswith("tinyint(1)"):
        return "bool"
    if raw.startswith("number"):
        if re.match(r"number\s*\(\s*\d+\s*,\s*0\s*\)", raw):
            return "int"
        return "decimal"
    if raw.startswith("objectid") or raw.startswith("object_id"):
        return "objectid"
    if raw.startswith("decimal128"):
        return "decimal"
    if raw.startswith("object") or raw.startswith("document") or raw.startswith("array"):
        return "json"
    if raw.startswith("timestamp") or raw.startswith("datetime"):
        return "datetime"
    if raw.startswith("time") and not raw.startswith("timestamp"):
        return "time"
    for prefix in (
        "timestamp without time zone",
        "timestamp with time zone",
        "time without time zone",
        "time with time zone",
    ):
        if raw.startswith(prefix):
            return "datetime" if prefix.startswith("timestamp") else "time"
    if raw.startswith("character varying"):
        return "text"
    if raw.startswith("double precision"):
        return "float"
    base = re.split(r"[ (]", raw)[0]
    if base in TYPE_ALIASES:
        return TYPE_ALIASES[base]
    if "int" in base:
        return "int"
    if "char" in base or "text" in base:
        return "text"
    if "bool" in base:
        return "bool"
    if "date" in base or "time" in base:
        return "datetime"
    if "json" in base:
        return "json"
    if "bin" in base or "blob" in base:
        return "binary"
    return "text"


# --------------------------------------------------------------------------- 标量规范化
def _decimal_token(value: Any) -> str:
    try:
        dec = decimal.Decimal(str(value))
    except (decimal.InvalidOperation, ValueError, TypeError):
        return str(value)
    if dec.is_nan():
        return "NaN"
    if dec.is_infinite():
        return "-Infinity" if dec < 0 else "Infinity"
    if dec == 0:
        return "0"
    normalized = dec.normalize()
    if normalized == normalized.to_integral_value():
        return format(normalized.quantize(decimal.Decimal(1)), "f")
    text = format(normalized, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


_DT_FORMATS = (
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d",
    "%d/%m/%Y %H:%M:%S",
    "%Y%m%d%H%M%S",
)


def _to_datetime(value: Any) -> Optional[dt.datetime]:
    if isinstance(value, dt.datetime):
        return value
    if isinstance(value, dt.date):
        return dt.datetime(value.year, value.month, value.day)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in _DT_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def coerce_datetime(value: Any) -> Optional[dt.datetime]:
    """公开的时间解析入口，供检查层做 Python 分桶。"""
    return _to_datetime(value)


def _datetime_token(value: Any) -> Optional[str]:
    if isinstance(value, dt.time):
        return value.isoformat()
    parsed = _to_datetime(value)
    if parsed is None:
        return None
    if parsed.tzinfo is not None:
        # 跨库迁移通常以 UTC 存储；带时区的时间统一折算为 UTC。
        parsed = parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
    token = parsed.isoformat(sep="T")
    if token.endswith("T00:00:00") and isinstance(value, str) and len(value.strip()) == 10:
        # 纯日期仍保留日期语义，避免 date/timestamp 之间误判
        return token
    return token


def _json_token(value: Any) -> Optional[str]:
    if isinstance(value, (dict, list, int, float, bool)) or value is None:
        try:
            return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
        except (TypeError, ValueError):
            return None
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (ValueError, TypeError):
            return None
        return json.dumps(parsed, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return None


def encode_value(value: Any, logical: str = "text") -> bytes:
    """把单个值编码为可比较的带标签字节串。"""
    if value is None:
        return b"N"

    if isinstance(value, uuidlib.UUID):
        return b"U" + str(value).lower().encode("ascii")

    kind = type(value).__name__
    if kind == "ObjectId":
        return b"O" + str(value).lower().encode("ascii")
    if kind == "Decimal128":
        try:
            return b"D" + _decimal_token(value.to_decimal()).encode("ascii")
        except Exception:
            return b"S" + str(value).encode("utf-8")
    if kind == "Binary":
        try:
            return b"B" + bytes(value.bytes).hex().encode("ascii")
        except Exception:
            return b"S" + str(value).encode("utf-8")
    if kind == "Timestamp":
        return b"M" + f"{getattr(value, 'time', '')}:{getattr(value, 'inc', '')}".encode("ascii")
    if hasattr(value, "read") and callable(getattr(value, "read")) and not isinstance(value, (str, bytes, bytearray)):
        try:
            value = value.read()
        except Exception:
            pass
        if value is None:
            return b"N"

    if logical == "bool":
        if isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in ("1", "t", "true", "y", "yes", "on"):
                return b"D1"
            if lowered in ("0", "f", "false", "n", "no", "off"):
                return b"D0"
        if isinstance(value, (bytes, bytearray, memoryview)):
            raw = bytes(value)
            return b"D0" if raw in (b"", b"\x00") else b"D1"
        return b"D1" if bool(value) else b"D0"

    if isinstance(value, bool):
        return b"D1" if value else b"D0"

    if logical == "uuid":
        try:
            return b"U" + str(uuidlib.UUID(str(value))).lower().encode("ascii")
        except (ValueError, AttributeError, TypeError):
            return b"U" + str(value).strip().lower().encode("utf-8")

    if isinstance(value, (bytes, bytearray, memoryview)):
        return b"B" + bytes(value).hex().encode("ascii")

    if isinstance(value, (int, float, decimal.Decimal)) and not isinstance(value, bool):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            label = "nan" if math.isnan(value) else ("inf" if value > 0 else "-inf")
            return b"F" + label.encode("ascii")
        return b"D" + _decimal_token(value).encode("ascii")

    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        token = _datetime_token(value)
        if token is not None:
            return b"T" + token.encode("ascii")
        return b"S" + str(value).encode("utf-8", "surrogatepass")

    if isinstance(value, str):
        if logical in ("datetime", "date", "time"):
            token = _datetime_token(value)
            if token is not None:
                return b"T" + token.encode("ascii")
        if logical == "json":
            token = _json_token(value)
            if token is not None:
                return b"J" + token.encode("utf-8")
        return b"S" + value.encode("utf-8", "surrogatepass")

    if isinstance(value, (dict, list, tuple)):
        token = _json_token(value)
        if token is not None:
            return b"J" + token.encode("utf-8")
    return b"S" + str(value).encode("utf-8", "surrogatepass")


def values_equal(left: Any, right: Any, logical: str = "text") -> bool:
    return encode_value(left, logical) == encode_value(right, logical)


def display_value(value: Any, limit: int = 160) -> Any:
    """把值转换为可 JSON 化、适合展示的短字符串。"""
    if value is None:
        return None
    if isinstance(value, uuidlib.UUID):
        return str(value)
    kind = type(value).__name__
    if kind == "ObjectId":
        return str(value)
    if kind == "Decimal128":
        try:
            return _decimal_token(value.to_decimal())
        except Exception:
            return str(value)
    if kind == "Binary":
        try:
            return "0x" + bytes(value.bytes).hex()
        except Exception:
            return str(value)
    if kind == "Timestamp":
        return f"{getattr(value, 'time', '')}:{getattr(value, 'inc', '')}"
    if hasattr(value, "read") and callable(getattr(value, "read")) and not isinstance(value, (str, bytes, bytearray)):
        try:
            return display_value(value.read(), limit=limit)
        except Exception:
            pass
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        text = "0x" + raw.hex()
        return text if len(text) <= limit else text[: limit - 1] + "…"
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return _decimal_token(value)
    if isinstance(value, float):
        return _decimal_token(value)
    if isinstance(value, (dict, list, tuple)):
        text = json.dumps(value, ensure_ascii=False, default=str)
        return text if len(text) <= limit else text[: limit - 1] + "…"
    text = str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --------------------------------------------------------------------------- 行指纹
def row_digest(values: Sequence[Any], logicals: Sequence[str]) -> int:
    hasher = hashlib.blake2b(digest_size=16)
    count = min(len(values), len(logicals))
    for index in range(count):
        token = encode_value(values[index], logicals[index])
        hasher.update(len(token).to_bytes(8, "big"))
        hasher.update(token)
    return int.from_bytes(hasher.digest(), "big")


@dataclass
class MultisetHash:
    """顺序无关的行多重集指纹。"""

    count: int = 0
    total: int = 0
    xor: int = 0

    def add(self, digest: int) -> None:
        self.count += 1
        self.total = (self.total + digest) & MASK128
        self.xor ^= digest

    def merge(self, other: "MultisetHash") -> None:
        self.count += other.count
        self.total = (self.total + other.total) & MASK128
        self.xor ^= other.xor

    def signature(self) -> dict:
        return {
            "count": self.count,
            "sum": format(self.total, "032x"),
            "xor": format(self.xor, "032x"),
        }

    def matches(self, other: "MultisetHash") -> bool:
        return (
            self.count == other.count
            and self.total == other.total
            and self.xor == other.xor
        )


def close_numbers(left: Any, right: Any, rel: float = 1e-9, abs_tol: float = 1e-9) -> bool:
    """数值近似比较，用于 SUM/AVG 等统计量。"""
    if left is None and right is None:
        return True
    if left is None or right is None:
        return False
    try:
        a = decimal.Decimal(str(left))
        b = decimal.Decimal(str(right))
    except (decimal.InvalidOperation, ValueError):
        return str(left) == str(right)
    if a.is_nan() or b.is_nan():
        return a.is_nan() and b.is_nan()
    diff = abs(a - b)
    if diff <= decimal.Decimal(str(abs_tol)):
        return True
    scale = max(abs(a), abs(b))
    if scale == 0:
        return True
    return diff <= scale * decimal.Decimal(str(rel))


def order_key(values: Sequence[Any], logicals: Sequence[str]) -> Tuple[bytes, ...]:
    """用于有序合并的键（要求两库排序规则一致；不一致时引擎会降级）。"""
    return tuple(encode_value(value, logicals[index]) for index, value in enumerate(values))
