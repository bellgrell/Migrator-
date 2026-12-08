import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1] / "migaudit" / "web"


class I18nAssetsTest(unittest.TestCase):
    def test_language_switch_assets_are_wired(self):
        index = (ROOT / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "i18n.js").read_text(encoding="utf-8")
        self.assertIn('id="lang-toggle"', index)
        self.assertIn('/i18n.js', index)
        self.assertLess(index.index('/i18n.js'), index.index('/app.js'))
        self.assertIn("Data migration quality overview", script)
        self.assertIn("Data Migration Audit Platform", script)
        self.assertIn("localStorage", script)
        self.assertIn("MutationObserver", script)


if __name__ == "__main__":
    unittest.main()
