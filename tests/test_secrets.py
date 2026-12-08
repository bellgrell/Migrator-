import json
import os
import stat
import tempfile
import unittest

from migaudit.secrets import (
    SecretBox,
    encrypt_job_config,
    migrate_jobs,
    redact_job_config,
    resolve_job_config,
)
from migaudit.store import Store


def job_config(password="secret"):
    return {
        "name": "secret test",
        "source": {"type": "mysql", "host": "h", "user": "u", "password": password},
        "target": {"type": "opengauss", "host": "h", "user": "u", "password": password},
        "tables": [{"name": "t", "pk": ["id"], "checks": ["presence"]}],
    }


class SecretTest(unittest.TestCase):
    def test_encrypt_resolve_and_redact(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SecretBox(tmp)
            encrypted = encrypt_job_config(job_config(), box)
            self.assertNotIn("password", encrypted["source"])
            self.assertTrue(encrypted["source"]["password_enc"].startswith("enc:v1:"))
            self.assertEqual(resolve_job_config(encrypted, box)["source"]["password"], "secret")
            redacted = redact_job_config(encrypted)
            self.assertNotIn("password", redacted["source"])
            self.assertNotIn("password_enc", redacted["source"])
            self.assertTrue(redacted["source"]["password_saved"])
            key_path = os.path.join(tmp, ".secret.key")
            self.assertTrue(os.path.isfile(key_path))
            self.assertEqual(stat.S_IMODE(os.stat(key_path).st_mode), 0o600)


    def test_mongodb_uri_credentials_are_encrypted(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SecretBox(tmp)
            config = job_config()
            config["source"] = {
                "type": "mongodb", "database": "shop",
                "uri": "mongodb://user:pass@host:27017/?authSource=admin",
            }
            encrypted = encrypt_job_config(config, box)
            self.assertNotIn("uri", encrypted["source"])
            self.assertTrue(encrypted["source"]["uri_enc"].startswith("enc:v1:"))
            resolved = resolve_job_config(encrypted, box)
            self.assertIn("user:pass@host", resolved["source"]["uri"])
            redacted = redact_job_config(encrypted)
            self.assertNotIn("uri", redacted["source"])
            self.assertTrue(redacted["source"]["uri_saved"])

    def test_blank_password_keeps_existing_ciphertext(self):
        with tempfile.TemporaryDirectory() as tmp:
            box = SecretBox(tmp)
            first = encrypt_job_config(job_config(), box)
            second = encrypt_job_config(
                {"name": "x", "source": {"type": "mysql", "host": "h", "user": "u"}, "target": {"type": "opengauss", "host": "h", "user": "u"}, "tables": []},
                box,
                previous=first,
            )
            self.assertEqual(second["source"]["password_enc"], first["source"]["password_enc"])
            self.assertEqual(resolve_job_config(second, box)["source"]["password"], "secret")

    def test_migrate_existing_plaintext_jobs(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "migaudit.db"))
            job = store.save_job(job_config())
            box = SecretBox(tmp)
            self.assertEqual(migrate_jobs(store, box), 1)
            stored = store.get_job(job["id"])["config"]
            self.assertNotIn("password", stored["source"])
            self.assertIn("password_enc", stored["source"])

    def test_master_key_environment(self):
        from cryptography.fernet import Fernet
        with tempfile.TemporaryDirectory() as tmp:
            key = Fernet.generate_key().decode()
            old = os.environ.get("MIGAUDIT_MASTER_KEY")
            os.environ["MIGAUDIT_MASTER_KEY"] = key
            try:
                box = SecretBox(tmp)
                token = box.encrypt("x")
                self.assertEqual(box.decrypt(token), "x")
                self.assertFalse(os.path.exists(os.path.join(tmp, ".secret.key")))
            finally:
                if old is None:
                    os.environ.pop("MIGAUDIT_MASTER_KEY", None)
                else:
                    os.environ["MIGAUDIT_MASTER_KEY"] = old


if __name__ == "__main__":
    unittest.main()
