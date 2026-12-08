import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from migaudit.server import create_server


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        cls.data_dir = os.path.join(cls.root, "data")
        cls.source = os.path.join(cls.root, "source.db")
        cls.target = os.path.join(cls.root, "target.db")
        for path in (cls.source, cls.target):
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT, amount REAL)")
            conn.commit()
            conn.close()
        conn = sqlite3.connect(cls.source)
        conn.executemany("INSERT INTO items VALUES (?,?,?)", [(1, "alpha", 1.5), (2, "beta", 2.5)])
        conn.commit()
        conn.close()
        conn = sqlite3.connect(cls.target)
        # 行顺序不同，但内容一致
        conn.executemany("INSERT INTO items VALUES (?,?,?)", [(2, "beta", 2.5), (1, "alpha", 1.5)])
        conn.commit()
        conn.close()

        cls.server = create_server(port=0, base_dir=cls.root, data_dir=cls.data_dir)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls.job_id = None
        cls.run_id = None
        # 等待服务就绪
        for _ in range(50):
            try:
                cls.request("GET", "/api/health")
                break
            except Exception:
                time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        cls.tmp.cleanup()

    @classmethod
    def request(cls, method, path, payload=None):
        data = None
        headers = {}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(cls.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as response:
                body = response.read()
                return response.status, dict(response.headers), body
        except urllib.error.HTTPError as exc:
            body = exc.read()
            return exc.code, dict(exc.headers), body

    def json(self, method, path, payload=None):
        status, headers, body = self.request(method, path, payload)
        return status, headers, json.loads(body.decode("utf-8")) if body else {}


    def test_01b_auto_detect_sqlite(self):
        status, _, data = self.json(
            "POST",
            "/api/connections/detect",
            {"connection": {"path": self.source}},
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["candidates"][0]["type"], "sqlite")
        self.assertTrue(data["candidates"][0]["ok"])

    def test_01_health_meta_and_static(self):
        status, _, data = self.json("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["app"], "MigraAudit")

        status, _, meta = self.json("GET", "/api/meta")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(meta["checks"]), 9)
        self.assertTrue(any(item["id"] == "diff" for item in meta["checks"]))

        status, headers, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("MigraAudit", body.decode("utf-8"))

        status, headers, body = self.request("GET", "/app.js")
        self.assertEqual(status, 200)
        self.assertIn("javascript", headers.get("Content-Type", ""))

        status, _, body = self.request("GET", "/api/does-not-exist")
        self.assertEqual(status, 404)
        error_data = json.loads(body.decode("utf-8"))
        self.assertIn("error", error_data)
        self.assertTrue(error_data.get("trace_id"))
        self.assertEqual(error_data.get("error_code"), "API_ERROR")

    def test_02_connection_test_and_discover(self):
        status, _, data = self.json(
            "POST", "/api/connections/test", {"connection": {"type": "sqlite", "path": self.source}}
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["tables"], 1)
        self.assertEqual(data["dialect"], "sqlite")

        status, _, data = self.json(
            "POST", "/api/connections/test", {"connection": {"type": "sqlite", "path": "/nope.db"}}
        )
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertIn("不存在", data["error"])

        status, _, data = self.json(
            "POST", "/api/discover", {"connection": {"type": "sqlite", "path": self.source}}
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["tables"][0]["name"], "items")
        self.assertEqual(data["tables"][0]["primary_key"], ["id"])

    def test_03_create_and_validate_job(self):
        job = {
            "name": "API 冒烟审计",
            "source": {"type": "sqlite", "path": self.source},
            "target": {"type": "sqlite", "path": self.target},
            "options": {"inventory": True, "ignore_tables": []},
            "tables": [
                {
                    "name": "items",
                    "pk": ["id"],
                    "checks": ["presence", "schema", "count", "hash", "columns", "diff"],
                }
            ],
        }
        status, _, data = self.json("POST", "/api/jobs", job)
        self.assertEqual(status, 201, data)
        self.assertEqual(data["name"], "API 冒烟审计")
        self.assertEqual(len(data["config"]["tables"]), 1)
        self.__class__.job_id = data["id"]

        status, _, fetched = self.json("GET", f"/api/jobs/{self.job_id}")
        self.assertEqual(status, 200)
        self.assertEqual(fetched["id"], self.job_id)

        bad = {"name": "bad", "source": {"type": "sqlite"}, "target": {"type": "sqlite", "path": self.target}}
        status, _, data = self.json("POST", "/api/jobs", bad)
        self.assertEqual(status, 400)
        self.assertIn("path", data["error"])

    def test_04_run_and_poll(self):
        self.assertIsNotNone(self.job_id)
        status, _, data = self.json("POST", f"/api/jobs/{self.job_id}/run")
        self.assertEqual(status, 202, data)
        run_id = data["run_id"]
        self.__class__.run_id = run_id

        final = None
        for _ in range(150):
            status, _, run = self.json("GET", f"/api/runs/{run_id}")
            self.assertEqual(status, 200)
            if run["status"] != "running":
                final = run
                break
            time.sleep(0.05)
        self.assertIsNotNone(final, "run did not finish")
        self.assertEqual(final["status"], "passed", final.get("error"))
        self.assertTrue(final["result"])
        self.assertEqual(final["summary"]["tables"], 1)
        self.assertEqual(final["summary"]["failed"], 0)
        self.assertEqual(final["summary"]["checks"], 8)
        diagnostics = final["result"].get("diagnostics") or {}
        self.assertEqual(diagnostics.get("trace_id"), run_id)
        self.assertTrue(diagnostics.get("log_path"))
        self.assertEqual(diagnostics.get("error_count"), 0)

        status, headers, body = self.request("GET", f"/api/runs/{run_id}/log")
        self.assertEqual(status, 200)
        self.assertIn("run.start", body.decode("utf-8"))

        status, _, data = self.json("GET", f"/api/runs?job_id={self.job_id}")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["runs"]), 1)
        self.assertEqual(data["runs"][0]["id"], run_id)

    def test_05_exports(self):
        self.assertIsNotNone(self.run_id)
        status, headers, body = self.request("GET", f"/api/runs/{self.run_id}/export?format=html")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        text = body.decode("utf-8")
        self.assertIn("API 冒烟审计", text)
        self.assertIn("<!doctype html>", text.lower())

        status, headers, body = self.request("GET", f"/api/runs/{self.run_id}/export?format=csv")
        self.assertEqual(status, 200)
        self.assertIn("text/csv", headers.get("Content-Type", ""))
        self.assertTrue(body.startswith("\ufeff".encode("utf-8")))

        status, _, body = self.request("GET", f"/api/runs/{self.run_id}/export?format=json")
        self.assertEqual(status, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data["status"], "passed")

        status, _, data = self.json("GET", f"/api/runs/{self.run_id}/export?format=xml")
        self.assertEqual(status, 400)

    def test_06_dashboard(self):
        status, _, data = self.json("GET", "/api/dashboard")
        self.assertEqual(status, 200)
        self.assertEqual(data["kpis"]["jobs"], 1)
        self.assertEqual(data["kpis"]["runs"], 1)
        self.assertEqual(data["kpis"]["pass_rate"], 100.0)
        self.assertGreaterEqual(len(data["recent_runs"]), 1)
        self.assertEqual(data["severity"]["critical"], 0)

    def test_99_delete_job_cascades_runs(self):
        self.assertIsNotNone(self.job_id)
        status, _, _ = self.json("DELETE", f"/api/jobs/{self.job_id}")
        self.assertEqual(status, 200)
        status, _, _ = self.json("GET", f"/api/jobs/{self.job_id}")
        self.assertEqual(status, 404)
        status, _, data = self.json("GET", "/api/runs")
        self.assertEqual(status, 200)
        self.assertEqual(data["runs"], [])
        status, _, _ = self.json("DELETE", f"/api/jobs/{self.job_id}")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
