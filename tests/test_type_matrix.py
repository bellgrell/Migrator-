import os
import sqlite3
import tempfile
import unittest

from migaudit.engine import run_audit


DDL = """CREATE TABLE edge_types (
    id INTEGER PRIMARY KEY,
    null_text TEXT,
    empty_text TEXT,
    unicode_text TEXT,
    amount REAL,
    created_at TIMESTAMP,
    payload BLOB,
    flag INTEGER,
    json_doc TEXT
)"""


def build(path, unicode_value="中文-β"):
    conn = sqlite3.connect(path)
    conn.execute(DDL)
    conn.execute(
        "INSERT INTO edge_types VALUES (?,?,?,?,?,?,?,?,?)",
        (1, None, "", unicode_value, 12.345, "2024-05-01 10:00:00", b"\x00\x01\x02", 1, '{"a":1}'),
    )
    conn.commit()
    conn.close()


def job(source, target):
    return {
        "name": "type matrix",
        "source": {"type": "sqlite", "path": source},
        "target": {"type": "sqlite", "path": target},
        "options": {"inventory": True, "parallel_tables": 2},
        "tables": [{
            "name": "edge_types",
            "pk": ["id"],
            "checks": ["presence", "schema", "count", "hash", "columns", "diff"],
        }],
    }


class TypeMatrixTest(unittest.TestCase):
    def test_null_empty_unicode_blob_timestamp_are_stable(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source.db")
            target = os.path.join(tmp, "target.db")
            build(source)
            build(target)
            result = run_audit(job(source, target), base_dir=tmp)
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertEqual(result["summary"]["failed"], 0)
        self.assertEqual(result["tables"][0]["status"], "passed")

    def test_unicode_change_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source.db")
            target = os.path.join(tmp, "target.db")
            build(source)
            build(target, unicode_value="中文-γ")
            result = run_audit(job(source, target), base_dir=tmp)
        self.assertEqual(result["status"], "failed")
        checks = {item["id"]: item for item in result["tables"][0]["checks"]}
        self.assertEqual(checks["diff"]["status"], "fail")
        self.assertIn("changed", [item.get("kind") for item in checks["diff"]["details"]])


if __name__ == "__main__":
    unittest.main()
