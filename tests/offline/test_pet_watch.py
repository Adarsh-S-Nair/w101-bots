"""Passive Pets page detection and training progress. No desktop access."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import cv2
import numpy as np

from src.pet_collection import load_collection, merge_collection
from src.utils import game_capture, pet_watch as watch
from src.utils.game_session import GameSession, detect_game, passive_client
from src.utils.pet_menu import locate
from tests.offline.test_pet_navigation import panel
from tests.offline.test_pet_strategy import LEXIE


class PageTests(TestCase):
    def test_discovery_skips_launchers_and_multiple_clients(self):
        api = Mock()
        rows = [(1, 8, "WizardLauncher.exe", None)]
        api.WTSEnumerateProcesses.return_value = rows
        with patch.dict("sys.modules", win32ts=api):
            self.assertEqual(passive_client().kind, "launcher")
            rows.append((1, 9, "WizardGraphicalClient.exe", None))
            self.assertEqual(passive_client(), GameSession("client", 9))
            self.assertEqual(detect_game(), GameSession("client", 9))
            rows.append((1, 10, "Wizard101GraphicalClient.exe", None))
            self.assertEqual(passive_client().kind, "multiple")
            self.assertEqual(detect_game().kind, "multiple")

    def test_discovery_double_checks_empty_or_failed_snapshot(self):
        api, system = Mock(), Mock()
        api.WTSEnumerateProcesses.side_effect = [[], OSError()]
        system.process_iter.return_value = [Mock(pid=12, info={"name": "WizardGraphicalClient.exe"})]
        with patch.dict("sys.modules", win32ts=api, psutil=system):
            for _ in range(2):
                self.assertEqual(detect_game(), GameSession("client", 12))

    def test_only_one_focused_client_can_be_captured(self):
        gui = Mock()
        with patch.dict("sys.modules", win32gui=gui), patch.object(game_capture, "passive_client") as detect, \
                patch.object(game_capture, "game_area", return_value=None), patch.object(game_capture, "_grab") as grab:
            for kind in ("closed", "multiple", "launcher", "client"):
                detect.return_value = GameSession(kind)
                self.assertIsNone(game_capture.observe_window()[1])
            grab.assert_not_called()

    def test_skip_on_focus_loss_between_strip_and_book(self):
        gui = Mock()
        gui.GetForegroundWindow.side_effect = [21, 21, 21, 21, 22]
        gui.WindowFromPoint.return_value = 21
        frame = panel("talents")
        area = (0, 0, *frame.shape[1::-1])
        def grab(window, rect):
            x, y, width, height = rect
            return frame[y:y+height, x:x+width]
        with patch.dict("sys.modules", win32gui=gui), patch.object(game_capture, "passive_client", return_value=GameSession("client")), \
                patch.object(game_capture, "game_area", return_value=area), \
                patch.object(game_capture, "_grab", side_effect=grab) as capture:
            _, game = game_capture.observe_window()
            self.assertIsNone(watch.PageReader().sample(game))
            self.assertEqual(capture.call_count, 1)

    def test_relative_tab_search_ignores_derby_and_gameplay(self):
        for tab in ("talents", "derby", None):
            for w, h, scale in ((3440, 1440, 1), (1600, 900, .75)):
                frame = np.zeros((h, w, 3), np.uint8)
                if tab:
                    book = cv2.resize(panel(tab), None, fx=scale, fy=scale)
                    rows, cols = book.shape[:2]
                    x, y = (w-cols)//2, (h-rows)//2
                    frame[y:y+rows, x:x+cols] = book
                    # A clipped blue spell card can have the same ratio as Derby.
                    frame[h//4-80:h//4+32, w//2-120:w//2+57] = (180, 100, 40)
                def capture(rect):
                    x, y, width, height = rect
                    return frame[y:y+height, x:x+width]
                with self.subTest(tab=tab, width=w):
                    menu = watch.visible_menu(w, h, capture)
                    self.assertEqual(menu is not None, tab == "talents")

    def test_debounce_arrows_skip_animation_and_notice_xp(self):
        reader = watch.PageReader()
        game = Mock(width=1390, height=1120)
        menu = locate(panel("talents"))
        with patch.object(watch, "visible_menu", return_value=menu) as book, \
                patch.object(watch, "read_menu", return_value=LEXIE) as ocr:
            self.assertIsNone(reader.sample(game))
            menu.image[80:100, 730:890] = 155  # next pet
            self.assertIsNone(reader.sample(game))
            ocr.assert_not_called()
            self.assertEqual(reader.sample(game)[0], LEXIE)
            menu.image[45:220, 50:215] = 45  # animated portrait
            self.assertIsNone(reader.sample(game))
            self.assertEqual(ocr.call_count, 1)
            menu.image[310:335, 1010:1030] = 50
            ocr.return_value = replace(LEXIE, xp=50)
            self.assertIsNone(reader.sample(game))
            self.assertEqual(reader.sample(game)[0].xp, 50)
            book.return_value = None
            self.assertIsNone(reader.sample(game))
            book.return_value = menu
            self.assertIsNone(reader.sample(game))
            self.assertEqual(reader.sample(game)[0].xp, 50)

    def test_unreadable_xp_has_bounded_retries(self):
        reader = watch.PageReader()
        game = Mock(width=1390, height=1120)
        with patch.object(watch, "visible_menu", return_value=locate(panel("talents"))), \
                patch.object(watch, "read_menu", return_value=replace(LEXIE, xp=None, xp_max=None)) as ocr:
            self.assertIsNone(reader.sample(game))
            for _ in range(2):
                with self.assertRaises(ValueError):
                    reader.sample(game)
            self.assertIsNone(reader.sample(game))
            self.assertEqual(ocr.call_count, 2)

    def test_regular_level_up_then_full_view_validates_previous_slots(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "pet-collection.json")
            merge_collection(path, [LEXIE])
            ancient = replace(LEXIE, age="Ancient", talents=("Fire-Giver", *LEXIE.talents),
                              xp=19, xp_max=1050, pool=(), socket="Empty")
            latest = merge_collection(path, [ancient])[0]
            self.assertEqual(latest.prior_pool, LEXIE.pool)
            self.assertFalse(latest.pool)
            revealed = ("Rare", "Fire-Giver", *LEXIE.pool[2:])
            full = replace(ancient, pool=revealed, socket="Unknown", xp=291)
            with self.assertRaisesRegex(ValueError, "slot"):
                merge_collection(path, [replace(full, pool=("Common", *revealed[1:]))])
            self.assertEqual(load_collection(path), [latest])
            self.assertEqual(merge_collection(path, [full]), [replace(full, socket="Empty")])
