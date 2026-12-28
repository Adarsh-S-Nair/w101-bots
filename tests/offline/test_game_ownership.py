from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.utils import game_ownership as owner
from src.utils.game_session import GameSession


class OwnershipTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name, "bot-client.json")
        self.client = GameSession("client", 42)
        for target, value in [("_path", self.file), ("detect_game", self.client)]:
            item = patch.object(owner, target, return_value=value)
            item.start()
            self.addCleanup(item.stop)
        process = patch.object(owner.psutil, "Process")
        self.process = process.start().return_value
        self.addCleanup(process.stop)
        self.process.ppid.return_value = 10
        self.process.create_time.return_value = 12345.5

    def test_only_a_child_of_the_bot_patcher_is_saved(self):
        self.assertFalse(owner.remember_client(self.client, 11))
        self.assertIsNone(owner.remembered_client())
        self.assertTrue(owner.remember_client(self.client, 10))
        self.assertEqual(owner.remembered_client(), self.client)
        self.process.create_time.return_value += 1
        self.assertIsNone(owner.remembered_client())

    def test_ambiguous_game_blocks_and_failed_exit_retains_record(self):
        self.assertTrue(owner.remember_client(self.client, 10))
        with patch.object(owner, "detect_game", return_value=GameSession("multiple")):
            with self.assertRaises(RuntimeError):
                owner.remembered_client()
        with patch.object(owner.psutil, "pid_exists", return_value=True):
            owner.forget_client(self.client)
        self.assertEqual(owner.remembered_client(), self.client)
        with patch.object(owner.psutil, "pid_exists", return_value=False):
            owner.forget_client(self.client)
        self.assertFalse(self.file.exists())

    def test_manually_closed_game_is_no_longer_owned(self):
        self.assertTrue(owner.remember_client(self.client, 10))
        self.process.create_time.side_effect = owner.psutil.NoSuchProcess(42)
        with patch.object(owner.psutil, "pid_exists", return_value=False):
            self.assertIsNone(owner.remembered_client())
        self.assertFalse(self.file.exists())

    def test_damaged_record_cannot_authorize_exit_or_continue(self):
        self.file.write_text('{"pid":42}', encoding="ascii")
        with self.assertRaises(RuntimeError):
            owner.remembered_client()
