import os
import tempfile
import unittest

from migaudit.connectors import safe_test_connection
from migaudit.diagnostics import bilingual_error


class DiagnosticsTest(unittest.TestCase):
    def test_common_errors_have_both_languages(self):
        cases = [
            ("OperationalError: (1045, \"Access denied\")", "auth_failed"),
            ("No module named 'pymysql'", "driver_missing"),
            ("ORA-12514: TNS:listener does not know of service", "database_missing"),
            ("Connection timed out", "timeout"),
            ("unable to open database file", "sqlite_file"),
            ("something unexpected", "unknown"),
        ]
        for raw, expected in cases:
            info = bilingual_error(raw)
            self.assertEqual(info["error_code"], expected)
            self.assertTrue(info["error_zh"])
            self.assertTrue(info["error_en"])
            self.assertIn(raw, info["error"])

    def test_failed_connection_exposes_bilingual_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = os.path.join(tmp, "missing.db")
            result = safe_test_connection({"type": "sqlite", "path": missing})
        self.assertFalse(result["ok"])
        self.assertEqual(result["error_code"], "sqlite_file")
        self.assertIn("SQLite", result["error_zh"])
        self.assertIn("SQLite", result["error_en"])


if __name__ == "__main__":
    unittest.main()
