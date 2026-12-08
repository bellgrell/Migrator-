import unittest

from migaudit.canonical import classify_type, display_value, encode_value
from migaudit.connectors import (
    DamengConnector,
    MSSQLConnector,
    MongoConnector,
    OpenGaussConnector,
    OracleConnector,
    create_connector,
)
from migaudit.engine import normalize_job


class ObjectId:
    def __init__(self, value="65f1a2b3c4d5e6f7a8b9c0d1"):
        self.value = value

    def __str__(self):
        return self.value


class Binary:
    def __init__(self, raw=b"\x01\x02"):
        self.bytes = raw


class Decimal128:
    def __init__(self, value="12.3400"):
        self.value = value

    def to_decimal(self):
        import decimal
        return decimal.Decimal(self.value)


class NewConnectorTest(unittest.TestCase):
    def test_new_type_classification(self):
        self.assertEqual(classify_type("NUMBER(10,0)"), "int")
        self.assertEqual(classify_type("NUMBER(12,2)"), "decimal")
        self.assertEqual(classify_type("VARCHAR2(200)"), "text")
        self.assertEqual(classify_type("NVARCHAR(100)"), "text")
        self.assertEqual(classify_type("DATETIME2(7)"), "datetime")
        self.assertEqual(classify_type("UNIQUEIDENTIFIER"), "uuid")
        self.assertEqual(classify_type("ObjectId"), "objectid")
        self.assertEqual(classify_type("decimal128"), "decimal")

    def test_bson_values_are_canonical(self):
        object_id = encode_value(ObjectId("65f1a2b3c4d5e6f7a8b9c0d1"))
        self.assertTrue(object_id.startswith(b"O"))
        self.assertIn(b"65f1a2b3c4d5e6f7a8b9c0d1", object_id)
        self.assertTrue(encode_value(Binary(b"\x01\x02")).startswith(b"B"))
        self.assertTrue(encode_value(Decimal128("12.34")).startswith(b"D"))
        self.assertEqual(display_value(ObjectId()), "65f1a2b3c4d5e6f7a8b9c0d1")

    def test_factory_supports_all_declared_engines(self):
        base = {"host": "127.0.0.1", "user": "audit", "database": "db"}
        cases = {
            "oracle": OracleConnector,
            "mssql": MSSQLConnector,
            "dameng": DamengConnector,
            "mongodb": MongoConnector,
        }
        for kind, cls in cases.items():
            connector = create_connector({"type": kind, **base})
            self.assertIsInstance(connector, cls)
            self.assertEqual(connector.dialect, kind)
        self.assertIsInstance(create_connector({"type": "opengauss", **base}), OpenGaussConnector)

    def test_identifier_quoting_and_limits(self):
        oracle = create_connector({"type": "oracle", "host": "x", "user": "u", "database": "ORCL"})
        self.assertEqual(oracle.quote("a"), '"a"')
        self.assertIn("FETCH FIRST 5 ROWS ONLY", oracle.append_limit("SELECT * FROM t", 5))
        mssql = create_connector({"type": "mssql", "host": "x", "user": "u", "database": "db"})
        self.assertEqual(mssql.quote("a]b"), "[a]]b]")
        self.assertIn("OFFSET 0 ROWS FETCH NEXT 5 ROWS ONLY", mssql.append_limit("SELECT * FROM t ORDER BY 1", 5))
        dameng = create_connector({"type": "dameng", "host": "x", "user": "u"})
        self.assertEqual(dameng.quote("a"), '"a"')

    def test_normalize_job_accepts_new_kinds(self):
        mongo = {
            "name": "mongo",
            "source": {"type": "mongodb", "host": "127.0.0.1", "database": "src"},
            "target": {"type": "mongodb", "host": "127.0.0.1", "database": "tgt"},
            "tables": [],
        }
        normalized = normalize_job(mongo)
        self.assertEqual(normalized["source"]["type"], "mongodb")
        oracle = {
            "name": "oracle",
            "source": {"type": "oracle", "host": "127.0.0.1", "user": "u", "database": "ORCL"},
            "target": {"type": "opengauss", "host": "127.0.0.1", "user": "u", "database": "db"},
            "tables": [],
        }
        normalized = normalize_job(oracle)
        self.assertEqual(normalized["source"]["type"], "oracle")
        self.assertEqual(normalized["target"]["type"], "opengauss")
        with self.assertRaises(ValueError):
            normalize_job({
                "name": "bad",
                "source": {"type": "mongodb", "host": "127.0.0.1"},
                "target": {"type": "mongodb", "host": "127.0.0.1", "database": "tgt"},
            })


if __name__ == "__main__":
    unittest.main()
