import os
import sqlite3
import tempfile
import unittest

from migaudit.engine import run_audit


class ParallelTableTest(unittest.TestCase):
    def test_parallel_tables_preserve_order_and_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = os.path.join(tmp, "source.db")
            target = os.path.join(tmp, "target.db")
            for path in (source, target):
                conn = sqlite3.connect(path)
                for index in range(6):
                    conn.execute(f"CREATE TABLE t{index} (id INTEGER PRIMARY KEY, value TEXT)")
                    conn.executemany(
                        f"INSERT INTO t{index} VALUES (?,?)",
                        [(row, f"v{row}") for row in range(1, 31)],
                    )
                conn.commit()
                conn.close()
            job = {
                "name": "parallel",
                "source": {"type": "sqlite", "path": source},
                "target": {"type": "sqlite", "path": target},
                "options": {"parallel_tables": 4, "inventory": True},
                "tables": [
                    {"name": f"t{index}", "pk": ["id"], "checks": ["presence", "count", "hash", "diff"]}
                    for index in range(6)
                ],
            }
            result = run_audit(job, base_dir=tmp)
        self.assertEqual(result["status"], "passed", result.get("error"))
        self.assertEqual(len(result["tables"]), 6)
        self.assertEqual([table["name"] for table in result["tables"]], [f"t{i}" for i in range(6)])
        for table in result["tables"]:
            self.assertEqual(table["status"], "passed")
            self.assertEqual(table["source_rows"], 30)
            self.assertTrue(any(check["id"] == "diff" and check["status"] == "pass" for check in table["checks"]))


if __name__ == "__main__":
    unittest.main()
