import json
import os
import sqlite3
import tempfile
import unittest

from migaudit.engine import run_audit
from migaudit.report import render_csv, render_html


SCHEMA = [
    """CREATE TABLE users (
        id INTEGER PRIMARY KEY, name TEXT, email TEXT, score REAL, created_at TEXT)""",
    """CREATE TABLE orders (
        id INTEGER PRIMARY KEY, user_id INTEGER, amount REAL, status TEXT,
        created_at TEXT, updated_at TEXT)""",
    """CREATE TABLE products (id INTEGER PRIMARY KEY, sku TEXT, stock INTEGER)""",
    """CREATE TABLE metrics (id INTEGER PRIMARY KEY, value INTEGER)""",
    """CREATE TABLE clean (
        id INTEGER PRIMARY KEY, name TEXT, created_at TIMESTAMP, updated_at TEXT)""",
]


def connect(path):
    conn = sqlite3.connect(path)
    for ddl in SCHEMA:
        conn.execute(ddl)
    return conn


def seed_source(path):
    conn = connect(path)
    conn.executemany(
        "INSERT INTO users VALUES (?,?,?,?,?)",
        [
            (1, "Alice", "a@x.com", 1.5, "2024-01-01 10:00:00"),
            (2, "Bob", "b@x.com", 2.5, "2024-01-02 10:00:00"),
            (3, "Carol", "c@x.com", 3.5, "2024-01-03 10:00:00"),
            (4, "Dan", "d@x.com", 4.5, "2024-01-04 10:00:00"),
        ],
    )
    conn.executemany(
        "INSERT INTO orders VALUES (?,?,?,?,?,?)",
        [
            (1, 1, 10.0, "paid", "2024-01-01 10:00:00", "2024-01-01 10:00:00"),
            (2, 2, 20.0, "paid", "2024-01-02 10:00:00", "2024-01-02 10:00:00"),
            (3, 3, 30.0, "paid", "2024-01-03 10:00:00", "2024-01-03 10:00:00"),
            (4, 4, 40.0, "paid", "2024-01-04 10:00:00", "2024-01-04 10:00:00"),
            (5, 1, 50.0, "paid", "2024-01-05 10:00:00", "2024-01-05 10:00:00"),
            (6, 2, 60.0, "paid", "2024-01-06 10:00:00", "2024-01-06 10:00:00"),
        ],
    )
    conn.executemany(
        "INSERT INTO products VALUES (?,?,?)",
        [(1, "SKU-1", 5), (2, "SKU-2", 10)],
    )
    conn.executemany(
        "INSERT INTO metrics VALUES (?,?)",
        [(i, i * 10) for i in range(1, 11)],
    )
    conn.executemany(
        "INSERT INTO clean VALUES (?,?,?,?)",
        [
            (1, "alpha", "2024-05-01 10:00:00", "2024-05-01 10:00:00"),
            (2, "beta", "2024-05-02T10:00:00", "2024-05-02 10:00:00"),
            (3, "gamma", "2024-05-03 10:00:00", "2024-05-03 10:00:00"),
        ],
    )
    conn.execute("CREATE TABLE archive_only (id INTEGER PRIMARY KEY, note TEXT)")
    conn.execute("INSERT INTO archive_only VALUES (1, 'to be migrated')")
    conn.commit()
    conn.close()


def seed_target(path):
    conn = connect(path)
    conn.executemany(
        "INSERT INTO users VALUES (?,?,?,?,?)",
        [
            (1, "Alice", "a@x.com", 1.5, "2024-01-01 10:00:00"),
            (2, "Bobby", "b@x.com", 2.5, "2024-01-02 10:00:00"),
            (4, "Dan", "d@x.com", 4.5, "2024-01-04 10:00:00"),
            (99, "Ghost", "ghost@x.com", 0.0, "2024-01-09 10:00:00"),
            (100, "Duplicate", "a@x.com", 0.0, "2024-01-09 10:00:00"),
        ],
    )
    conn.executemany(
        "INSERT INTO orders VALUES (?,?,?,?,?,?)",
        [
            (1, 1, 10.0, "paid", "2024-01-01 10:00:00", "2024-06-01 00:00:00"),
            (2, 2, 25.0, "paid", "2024-01-02 10:00:00", "2024-06-01 00:00:00"),
            (3, 3, 30.0, "paid", "2024-01-03 10:00:00", "2024-06-01 00:00:00"),
            (4, 4, 40.0, "paid", "2024-01-04 10:00:00", "2024-06-01 00:00:00"),
            (98, 1, 98.0, "paid", "2024-01-07 10:00:00", "2024-06-01 00:00:00"),
            (99, 777, 99.0, "paid", "2024-01-08 10:00:00", "2024-06-01 00:00:00"),
        ],
    )
    # products 的目标表故意缺 sku 列，并修改 stock
    conn.execute("DROP TABLE products")
    conn.execute("CREATE TABLE products (id INTEGER PRIMARY KEY, stock INTEGER)")
    conn.executemany("INSERT INTO products VALUES (?,?)", [(1, 7), (2, 10)])
    conn.executemany(
        "INSERT INTO metrics VALUES (?,?)",
        [(i, i * 10) for i in range(1, 13)],
    )
    # clean 表：行顺序不同、时间字符串格式不同、updated_at 全被刷新
    conn.executemany(
        "INSERT INTO clean VALUES (?,?,?,?)",
        [
            (3, "gamma", "2024-05-03T10:00:00", "2024-07-01 00:00:00"),
            (1, "alpha", "2024-05-01T10:00:00", "2024-07-01 00:00:00"),
            (2, "beta", "2024-05-02 10:00:00", "2024-07-01 00:00:00"),
        ],
    )
    conn.execute("CREATE TABLE target_notes (id INTEGER PRIMARY KEY, note TEXT)")
    conn.commit()
    conn.close()


class AuditEngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        cls.source = os.path.join(cls.root, "source.db")
        cls.target = os.path.join(cls.root, "target.db")
        seed_source(cls.source)
        seed_target(cls.target)
        cls.job = {
            "name": "单元测试迁移审计",
            "source": {"type": "sqlite", "path": cls.source},
            "target": {"type": "sqlite", "path": cls.target},
            "options": {
                "sample_limit": 10,
                "redact": True,
                "inventory": True,
                "ignore_tables": ["*_staging", "*_tmp", "*_temp", "*_backup", "*_bak", "sqlite_*"],
            },
            "tables": [
                {
                    "name": "users",
                    "pk": ["id"],
                    "unique_keys": [["email"]],
                    "checks": ["presence", "schema", "count", "hash", "columns", "duplicates", "diff"],
                },
                {
                    "name": "orders",
                    "pk": ["id"],
                    "ignore_columns": ["updated_at"],
                    "diff_max_rows": 2,
                    "partition": {"column": "created_at", "grain": "day"},
                    "relations": [
                        {"columns": ["user_id"], "ref_table": "users", "ref_columns": ["id"]}
                    ],
                    "checks": [
                        "presence", "schema", "count", "hash", "columns",
                        "duplicates", "relations", "diff", "partition",
                    ],
                },
                {
                    "name": "products",
                    "pk": ["id"],
                    "checks": ["presence", "schema", "count", "hash", "columns", "diff"],
                },
                {
                    "name": "metrics",
                    "pk": ["id"],
                    "tolerance": {"abs": 2, "pct": 0},
                    "checks": ["count"],
                },
                {
                    "name": "clean",
                    "pk": ["id"],
                    "ignore_columns": ["updated_at"],
                    "checks": ["presence", "schema", "count", "hash", "columns", "diff"],
                },
            ],
        }
        cls.result = run_audit(cls.job, base_dir=cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def table(self, name):
        return next(item for item in self.result["tables"] if item["name"] == name)

    def check(self, table_name, check_id):
        return next(item for item in self.table(table_name)["checks"] if item["id"] == check_id)

    def test_overall_status(self):
        self.assertEqual(self.result["status"], "failed")
        self.assertEqual(self.result["summary"]["tables"], 5)
        self.assertGreater(self.result["summary"]["failed"], 0)
        self.assertEqual(self.result["summary"]["errored"], 0)

    def test_inventory_detects_missing_and_extra(self):
        inventory = next(item for item in self.result["global_checks"] if item["id"] == "inventory")
        self.assertEqual(inventory["status"], "fail")
        self.assertEqual(inventory["metrics"]["missing_tables"], 1)
        details = json.dumps(inventory["details"], ensure_ascii=False)
        self.assertIn("archive_only", details)
        self.assertIn("target_notes", details)
        self.assertEqual(inventory["metrics"]["extra_tables"], 1)

    def test_users_diff_and_duplicates(self):
        diff = self.check("users", "diff")
        self.assertEqual(diff["status"], "fail")
        self.assertEqual(diff["metrics"]["missing_in_target"], 1)
        self.assertEqual(diff["metrics"]["extra_in_target"], 2)
        self.assertEqual(diff["metrics"]["changed_rows"], 1)
        duplicate = self.check("users", "duplicates")
        self.assertEqual(duplicate["status"], "fail")
        self.assertEqual(duplicate["metrics"]["duplicate_groups"], 1)
        count = self.check("users", "count")
        self.assertEqual(count["status"], "fail")

    def test_ignore_columns_and_hash_are_consistent(self):
        orders = self.check("orders", "diff")
        self.assertEqual(orders["metrics"]["mode"], "merge")
        self.assertEqual(orders["metrics"]["missing_in_target"], 2)
        self.assertEqual(orders["metrics"]["extra_in_target"], 2)
        self.assertEqual(orders["metrics"]["changed_rows"], 1)
        self.assertEqual(orders["metrics"]["changed_fields"], 1)
        changed = [detail for detail in orders["details"] if detail["kind"] == "changed"]
        fields = [field["column"] for detail in changed for field in detail["fields"]]
        self.assertNotIn("updated_at", fields)
        self.assertIn("amount", fields)

    def test_clean_table_has_no_false_positive(self):
        clean = self.table("clean")
        self.assertEqual(clean["status"], "passed", [c["message"] for c in clean["checks"]])
        for check in clean["checks"]:
            self.assertEqual(check["status"], "pass", check["message"])

    def test_tolerance_passes(self):
        count = self.check("metrics", "count")
        self.assertEqual(count["status"], "pass")
        self.assertEqual(count["metrics"]["delta"], 2)
        self.assertTrue(count["metrics"]["within_tolerance"])

    def test_schema_drift_and_relations(self):
        schema = self.check("products", "schema")
        self.assertEqual(schema["status"], "fail")
        self.assertIn("sku", schema["message"])
        relations = self.check("orders", "relations")
        self.assertEqual(relations["status"], "fail")
        self.assertEqual(relations["metrics"]["orphans"], 2)
        partition = self.check("orders", "partition")
        self.assertEqual(partition["status"], "fail")
        self.assertGreaterEqual(partition["metrics"]["mismatched_buckets"], 2)
        buckets = {detail["bucket"] for detail in partition["details"]}
        self.assertIn("2024-01-05", buckets)
        self.assertIn("2024-01-08", buckets)

    def test_redaction(self):
        dumped = json.dumps(self.result, ensure_ascii=False)
        self.assertNotIn("a@x.com", dumped)
        duplicates = self.check("users", "duplicates")
        self.assertIn("**", json.dumps(duplicates, ensure_ascii=False))

    def test_reports_render(self):
        html = render_html(self.result)
        self.assertIn("单元测试迁移审计", html)
        self.assertIn("migraaudit", html.lower())
        self.assertIn("字段级差异样本", html)
        csv_text = render_csv(self.result)
        self.assertTrue(csv_text.startswith("\ufeff"))
        self.assertIn("逐行差异比对", csv_text)


if __name__ == "__main__":
    unittest.main()
