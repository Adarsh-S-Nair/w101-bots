"""Use a fake provider, never the operator's Windows account or environment."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from src import trivia_account as account


class AccountTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.marker = Path(tmp.name, "managed")
        self.provider = Mock(CRED_TYPE_GENERIC=1, CRED_PERSIST_LOCAL_MACHINE=2)
        self.legacy = SimpleNamespace(USERNAME="legacy", PASSWORD="local")
        for name, value in (("_marker", self.marker), ("_provider", self.provider)):
            mocked = patch.object(account, name, return_value=value)
            mocked.start()
            self.addCleanup(mocked.stop)
        missing = OSError()
        missing.winerror = 1168
        self.provider.CredRead.side_effect = missing

    def test_legacy_only_before_account_management(self):
        self.assertEqual(account.credentials(self.legacy), ("legacy", "local"))
        account.save_account("tester", "private")
        record = self.provider.CredWrite.call_args.args[0]
        self.assertEqual(record["Persist"], 2)
        self.assertEqual(record["CredentialBlob"], "private")
        self.assertEqual(self.marker.read_bytes(), b"")
        self.provider.CredRead.side_effect = None
        self.provider.CredRead.return_value = dict(UserName="tester", CredentialBlob="private".encode("utf-16-le"))
        self.assertEqual(account.account_name(), "tester")
        self.assertEqual(account.credentials(self.legacy), ("tester", "private"))

    def test_delete_disables_environment_fallback(self):
        account.remove_account()
        self.provider.CredDelete.assert_called_once_with(account.TARGET, 1, 0)
        self.assertEqual(account.account_name(), "")
        with self.assertRaises(account.AccountError):
            account.credentials(self.legacy)

    def test_provider_error_never_discloses_or_falls_back(self):
        self.provider.CredRead.side_effect = OSError("private")
        with self.assertRaises(account.AccountError) as failure:
            account.credentials(self.legacy)
        self.assertNotIn("private", str(failure.exception))
        self.provider.CredWrite.side_effect = OSError("private")
        with self.assertRaises(account.AccountError) as failure:
            account.save_account("tester", "private")
        self.assertNotIn("private", str(failure.exception))

    def test_invalid_credentials_never_written(self):
        for user, secret in [(" ", "value"), ("me", ""), ("me", "secret\n")]:
            with self.assertRaises(account.AccountError):
                account.save_account(user, secret)
        self.provider.CredWrite.assert_not_called()
