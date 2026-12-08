import os
import tempfile
import unittest

from migaudit.trace import RunLog, exception_event, sanitize


class TraceTest(unittest.TestCase):
    def test_exception_event_is_redacted_and_bilingual(self):
        try:
            raise ValueError("boom")
        except ValueError as exc:
            event = exception_event(
                exc,
                "run",
                "trace_test",
                {"password": "secret", "dsn": "mysql://user:secret@host/db", "table": "orders"},
            )
        self.assertEqual(event["trace_id"], "trace_test")
        self.assertEqual(event["code"], "EXECUTION_ERROR")
        self.assertTrue(event["zh"])
        self.assertTrue(event["en"])
        self.assertIn("ValueError", event["traceback"])
        self.assertEqual(event["context"]["password"], "***")
        self.assertNotIn("secret", event["context"]["dsn"])
        self.assertIn("***", event["context"]["dsn"])
        self.assertEqual(event["context"]["table"], "orders")

    def test_run_log_is_persisted_and_readable(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = RunLog(tmp, "run_trace_1")
            log.write("info", "run.start", job_name="x", password="secret")
            log.write("error", "diagnostic", message="boom")
            text = log.read()
        self.assertIn("run.start", text)
        self.assertIn("diagnostic", text)
        self.assertNotIn("secret", text)
        self.assertIn("boom", text)

    def test_sanitize_nested_secrets(self):
        payload = sanitize({"source": {"password": "p", "host": "h"}, "list": [{"token": "t"}]})
        self.assertEqual(payload["source"]["password"], "***")
        self.assertEqual(payload["list"][0]["token"], "***")
        self.assertEqual(payload["source"]["host"], "h")


if __name__ == "__main__":
    unittest.main()
