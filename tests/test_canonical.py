import datetime as dt
import decimal
import unittest

from migaudit.canonical import (
    MultisetHash,
    classify_type,
    close_numbers,
    display_value,
    encode_value,
    row_digest,
)
from migaudit.util import mask_value



class CanonicalTests(unittest.TestCase):
    def test_classify_types(self):
        assert classify_type("INTEGER") == "int"
        assert classify_type("tinyint(1)") == "bool"
        assert classify_type("BOOLEAN") == "bool"
        assert classify_type("numeric(12,2)") == "decimal"
        assert classify_type("double precision") == "float"
        assert classify_type("timestamp without time zone") == "datetime"
        assert classify_type("character varying(120)") == "text"
        assert classify_type("jsonb") == "json"
        assert classify_type("bytea") == "binary"


    def test_numeric_equivalence_across_types(self):
        assert encode_value(1) == encode_value(decimal.Decimal("1.000"))
        assert encode_value(1.23) == encode_value(decimal.Decimal("1.2300"))
        assert encode_value(True) == encode_value(1)
        assert encode_value(False) == encode_value(0)
        assert encode_value(0.0) == encode_value(-0.0)


    def test_null_and_text_are_distinct(self):
        assert encode_value(None) != encode_value("")
        assert encode_value("1") != encode_value(1)
        assert encode_value("2024-01-01") != encode_value(None)


    def test_datetime_formats_normalize(self):
        expected = dt.datetime(2024, 1, 2, 10, 30, 0)
        assert encode_value("2024-01-02 10:30:00", "datetime") == encode_value(expected, "datetime")
        assert encode_value("2024-01-02T10:30:00", "datetime") == encode_value(expected, "datetime")
        assert encode_value("2024-01-02 10:30:00.000000", "datetime") == encode_value(expected, "datetime")
        assert encode_value(dt.date(2024, 1, 2), "date") == encode_value("2024-01-02", "date")


    def test_timezone_normalized_to_utc(self):
        aware = "2024-01-02T12:30:00+02:00"
        naive_utc = dt.datetime(2024, 1, 2, 10, 30, 0)
        assert encode_value(aware, "datetime") == encode_value(naive_utc, "datetime")


    def test_json_key_order_ignored(self):
        assert encode_value('{"b": 2, "a": 1}', "json") == encode_value('{"a": 1, "b": 2}', "json")
        assert encode_value({"b": 2, "a": 1}, "json") == encode_value({"a": 1, "b": 2}, "json")


    def test_multiset_hash_order_independent(self):
        logicals = ["int", "text"]
        rows = [(1, "alpha"), (2, "beta"), (3, "gamma")]
        first = MultisetHash()
        second = MultisetHash()
        for row in rows:
            first.add(row_digest(row, logicals))
        for row in reversed(rows):
            second.add(row_digest(row, logicals))
        assert first.matches(second)
        assert first.count == 3
        assert first.signature()["sum"] == second.signature()["sum"]


    def test_multiset_hash_detects_changes(self):
        logicals = ["int", "text"]
        left = MultisetHash()
        right = MultisetHash()
        left.add(row_digest((1, "alpha"), logicals))
        left.add(row_digest((2, "beta"), logicals))
        right.add(row_digest((1, "alpha"), logicals))
        right.add(row_digest((2, "BETA"), logicals))
        assert not left.matches(right)


    def test_close_numbers(self):
        assert close_numbers(1.0, 1.0000000001)
        assert close_numbers(100, decimal.Decimal("100.0000000001"))
        assert not close_numbers(1, 2)
        assert close_numbers(None, None)
        assert not close_numbers(None, 0)


    def test_display_and_mask(self):
        assert display_value(b"\x01\xff") == "0x01ff"
        assert len(display_value("x" * 300)) <= 161
        masked = mask_value("13800138000")
        assert masked.startswith("13") and masked.endswith("00") and "*" in masked
        assert "13800138000" not in masked


if __name__ == "__main__":
    unittest.main()
