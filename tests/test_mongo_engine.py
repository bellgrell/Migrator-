import datetime as dt
import unittest
from unittest import mock

from migaudit.connectors import MongoConnector
from migaudit.engine import run_audit

try:  # pragma: no cover - 仅作为可选集成依赖
    import mongomock
    HAS_MONGOMOCK = True
except ImportError:  # pragma: no cover
    HAS_MONGOMOCK = False


@unittest.skipUnless(HAS_MONGOMOCK, "安装 mongomock 后可运行文档数据库集成测试")
class MongoEngineTest(unittest.TestCase):
    def setUp(self):
        self.client = mongomock.MongoClient()
        self.source = self.client["migra_doc_src"]
        self.target = self.client["migra_doc_tgt"]
        self.source.users.drop()
        self.target.users.drop()

        def document(i, name=None, email=None):
            return {
                "_id": i,
                "name": name or f"用户{i}",
                "email": email or f"u{i}@example.com",
                "balance": i * 1.5,
                "active": i % 2 == 0,
                "created_at": dt.datetime(2024, 5, (i % 10) + 1, 10, 0),
                "profile": {"city": "上海", "tags": ["a", "b"]},
            }

        self.source.users.insert_many([document(i) for i in range(1, 11)])
        target_docs = [document(i) for i in range(1, 11) if i != 2]
        target_docs[2] = document(4, name="改名用户")
        target_docs.append(document(900))
        target_docs.append(document(901, email="u4@example.com"))
        self.target.users.insert_many(target_docs)

        def fake_connect(connector):
            connector._client = self.client
            connector._db = self.client[connector.database]
            connector._conn = self.client

        def fake_close(connector):
            connector._client = None
            connector._db = None
            connector._conn = None

        self.patches = [
            mock.patch.object(MongoConnector, "connect", fake_connect),
            mock.patch.object(MongoConnector, "close", fake_close),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()

    def test_document_audit(self):
        job = {
            "name": "MongoDB 集成测试",
            "source": {"type": "mongodb", "host": "127.0.0.1", "database": "migra_doc_src"},
            "target": {"type": "mongodb", "host": "127.0.0.1", "database": "migra_doc_tgt"},
            "options": {"sample_limit": 5, "inventory": True, "ignore_tables": []},
            "tables": [
                {
                    "name": "users",
                    "pk": ["_id"],
                    "unique_keys": [["email"]],
                    "partition": {"column": "created_at", "grain": "day"},
                    "checks": [
                        "presence", "schema", "count", "hash", "columns",
                        "duplicates", "relations", "diff", "partition",
                    ],
                }
            ],
        }
        result = run_audit(job)
        self.assertEqual(result["status"], "failed", result.get("error"))
        table = result["tables"][0]
        checks = {item["id"]: item for item in table["checks"]}
        self.assertEqual(checks["presence"]["status"], "pass")
        self.assertEqual(checks["schema"]["status"], "pass")
        self.assertEqual(checks["count"]["status"], "fail")
        self.assertEqual(checks["hash"]["status"], "fail")
        self.assertEqual(checks["columns"]["status"], "fail")
        self.assertEqual(checks["duplicates"]["status"], "fail")
        self.assertEqual(checks["duplicates"]["metrics"]["duplicate_groups"], 1)
        self.assertEqual(checks["diff"]["metrics"]["missing_in_target"], 1)
        self.assertEqual(checks["diff"]["metrics"]["extra_in_target"], 2)
        self.assertEqual(checks["diff"]["metrics"]["changed_rows"], 1)
        self.assertEqual(checks["partition"]["status"], "fail")
        self.assertEqual(checks["relations"]["status"], "skip")


if __name__ == "__main__":
    unittest.main()
