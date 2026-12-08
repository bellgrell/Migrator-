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


class Phase4Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        cls.source = os.path.join(cls.root, "source.db")
        cls.target = os.path.join(cls.root, "target.db")
        for path in (cls.source, cls.target):
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
            conn.execute("INSERT INTO items VALUES (1, 'a')")
            conn.commit()
            conn.close()
        old = os.environ.get("MIGAUDIT_SCHEDULER")
        os.environ["MIGAUDIT_SCHEDULER"] = "0"
        try:
            cls.server = create_server(port=0, base_dir=cls.root, data_dir=os.path.join(cls.root, "data"))
        finally:
            if old is None:
                os.environ.pop("MIGAUDIT_SCHEDULER", None)
            else:
                os.environ["MIGAUDIT_SCHEDULER"] = old
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.port}"
        for _ in range(40):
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
    def request(cls, method, path, payload=None, token=None):
        data = None
        headers = {}
        if token:
            headers["X-API-Token"] = token
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(cls.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_scheduler_users_and_audit(self):
        status, job = self.request("POST", "/api/jobs", {
            "config": {
                "name": "phase4",
                "source": {"type": "sqlite", "path": self.source},
                "target": {"type": "sqlite", "path": self.target},
                "options": {"inventory": True},
                "tables": [{"name": "items", "pk": ["id"], "checks": ["presence", "count"]}],
            }
        })
        self.assertEqual(status, 201, job)

        status, admin = self.request("POST", "/api/users", {"username": "admin1", "role": "admin"})
        self.assertEqual(status, 201, admin)
        admin_token = admin["token"]
        self.assertTrue(admin_token)

        status, _ = self.request("GET", "/api/meta")
        self.assertEqual(status, 401)

        status, viewer = self.request("POST", "/api/users", {"username": "viewer1", "role": "viewer"}, token=admin_token)
        self.assertEqual(status, 201, viewer)
        viewer_token = viewer["token"]
        status, _ = self.request("GET", "/api/meta", token=viewer_token)
        self.assertEqual(status, 200)
        status, _ = self.request("POST", "/api/jobs", {"config": {}}, token=viewer_token)
        self.assertEqual(status, 403)

        status, schedule = self.request("POST", "/api/schedules", {
            "job_id": job["id"], "interval_minutes": 5, "enabled": True, "name": "五分钟"
        }, token=admin_token)
        self.assertEqual(status, 201, schedule)
        status, listing = self.request("GET", "/api/schedules", token=admin_token)
        self.assertEqual(status, 200)
        self.assertEqual(len(listing["schedules"]), 1)

        status, run = self.request("POST", f"/api/schedules/{schedule['id']}/run", {}, token=admin_token)
        self.assertEqual(status, 202, run)
        for _ in range(100):
            status, detail = self.request("GET", f"/api/runs/{run['run_id']}", token=admin_token)
            if detail["status"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(detail["status"], "passed", detail.get("error"))
        self.assertEqual(detail["result"].get("actor"), "admin1")

        status, events = self.request("GET", "/api/audit/events", token=admin_token)
        self.assertEqual(status, 200)
        actions = {item["action"] for item in events["events"]}
        self.assertTrue({"user.create", "schedule.create", "schedule.run"} <= actions)


if __name__ == "__main__":
    unittest.main()
