import unittest

try:
    import reportlab  # noqa: F401
    HAS_PDF = True
except Exception:
    HAS_PDF = False

from migaudit.report import render_pdf


RUN = {
    "id": "run_pdf_test",
    "job_name": "PDF 测试",
    "status": "failed",
    "started_at": "2024-05-01T10:00:00Z",
    "finished_at": "2024-05-01T10:00:01Z",
    "duration_ms": 1000,
    "summary": {
        "tables": 1, "checks": 2, "passed": 1, "warned": 0,
        "failed": 1, "errored": 0, "skipped": 0,
        "source_rows": 2, "target_rows": 1,
        "verdict": "发现 1 项失败、0 项警告",
    },
    "global_checks": [{
        "id": "preflight", "name": "运行环境", "status": "pass",
        "severity": "info", "message": "sqlite → sqlite，只读模式",
        "metrics": {}, "details": [], "duration_ms": 0,
    }],
    "tables": [{
        "name": "items", "status": "failed", "source_rows": 2, "target_rows": 1,
        "duration_ms": 10,
        "checks": [{
            "id": "count", "name": "行数核对", "status": "fail",
            "severity": "critical", "message": "源 2 行 / 目标 1 行",
            "metrics": {"source_rows": 2, "target_rows": 1},
            "details": [], "duration_ms": 0,
        }],
    }],
    "diagnostics": {"trace_id": "run_pdf_test", "events": []},
}


@unittest.skipUnless(HAS_PDF, "reportlab not installed")
class PdfReportTest(unittest.TestCase):
    def test_pdf_starts_with_header(self):
        payload = render_pdf(RUN)
        self.assertTrue(payload.startswith(b"%PDF-"))
        self.assertGreater(len(payload), 1000)


if __name__ == "__main__":
    unittest.main()
