import os
import sqlite3
import tempfile
import unittest

from migaudit.engine import run_audit


class ColumnMappingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.source = os.path.join(self.tmp.name, "source.db")
        self.target = os.path.join(self.tmp.name, "target.db")
        source = sqlite3.connect(self.source)
        target = sqlite3.connect(self.target)
        source.execute("CREATE TABLE people (_id INTEGER PRIMARY KEY, name TEXT, email TEXT)")
        target.execute("CREATE TABLE people (person_id INTEGER PRIMARY KEY, full_name TEXT, email TEXT)")
        rows = [(1, "Alice", "a@example.com"), (2, "Bob", "b@example.com"), (3, "Carol", "c@example.com")]
        source.executemany("INSERT INTO people VALUES (?,?,?)", rows)
        target.executemany(
            "INSERT INTO people VALUES (?,?,?)",
            [(row[0], row[1], row[2]) for row in reversed(rows)],
        )
        source.commit()
        target.commit()
        source.close()
        target.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_column_mapping_makes_heterogeneous_names_comparable(self):
        job = {
            "name": "字段映射测试",
            "source": {"type": "sqlite", "path": self.source},
            "target": {"type": "sqlite", "path": self.target},
            "options": {"inventory": False},
            "tables": [
                {
                    "name": "people",
                    "pk": ["_id"],
                    "column_map": {"_id": "person_id", "name": "full_name"},
                    "checks": ["presence", "schema", "count", "hash", "columns", "diff"],
                }
            ],
        }
        result = run_audit(job)
        table = result["tables"][0]
        checks = {item["id"]: item for item in table["checks"]}
        self.assertEqual(result["status"], "passed", [c["message"] for c in table["checks"]])
        self.assertEqual(checks["schema"]["status"], "pass")
        self.assertEqual(checks["schema"]["metrics"]["pk_match"], True)
        self.assertEqual(checks["hash"]["status"], "pass")
        self.assertEqual(checks["diff"]["metrics"]["compared_rows"], 3)
        self.assertEqual(checks["diff"]["metrics"]["missing_in_target"], 0)


if __name__ == "__main__":
    unittest.main()
