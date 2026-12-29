"""Exercise the read-only Pet Snacks route with no game, mouse or keyboard."""
from unittest import TestCase
from unittest.mock import Mock, patch

import numpy as np

from src.automation.garden_snacks import SnackBook
from src.utils import snack_book as book
from src.utils.pet_menu import Unreadable


class SnackBookTests(TestCase):
    def setUp(self):
        self.pages = [{}, {"Captain Canteloupe": 88}, {}, {}, {"Fancy Yogurt": 87},
                      {"Golden Wheat Bread": 88}, {}]
        self.index = 3
        self.actions = []
        self.ui = SnackBook(lambda: self.index, Mock(), Mock(), (0, 0))
        self.ui.press = self.press

    def press(self, control, check):
        self.assertTrue(check(self.index))
        self.actions.append(control)
        self.index += 1 if control == "next" else -1

    def simulate(self):
        def arrow(i, direction):
            return i > 0 if direction == "previous" else i < len(self.pages) - 1

        return patch.multiple(book, snacks_open=lambda i: True, page_mark=lambda i: i,
                              can_turn=arrow, read_cards=lambda i: self.pages[i])

    def test_rewind_then_read_until_complete_even_when_cards_move(self):
        with self.simulate():
            counts = self.ui.scan()
            self.assertEqual(self.actions, ["previous"]*3 + ["next"]*5)
            self.assertEqual(list(counts.values()), [87, 88, 88])
            self.assertEqual(list(counts)[0], "Fancy Yogurt")
            self.pages[6] = self.pages[5]
            self.pages[5] = {}
            self.assertEqual(self.ui.scan(), counts)
            self.assertEqual(self.index, 6)

    def test_missing_duplicate_or_stuck_page_cannot_produce_an_inventory(self):
        with self.simulate():
            self.pages[3] = self.pages[1]
            with self.assertRaises(Unreadable):
                self.ui.scan()
            self.pages[3] = self.pages[1] = {}
            with self.assertRaises(Unreadable):
                self.ui.scan()
            self.ui.press = Mock()
            with self.assertRaises(Unreadable):
                self.ui.scan()
            self.ui.press.assert_called_once()

    def test_unreadable_page_closes_verified_book_and_returns_no_partial_counts(self):
        with patch("src.automation.garden_snacks._farm", side_effect=[True, False, True]), \
                patch("src.automation.garden_snacks._toggle") as toggle, \
                patch.object(book, "pets_open", return_value=True), patch.object(book, "can_close", return_value=True), \
                patch.object(book, "snacks_open", return_value=True):
            self.ui.press = Mock()
            self.ui.scan = Mock(side_effect=Unreadable("Incomplete scan"))
            self.assertIsNone(self.ui.check())
            self.assertEqual([c.args[0] for c in self.ui.press.call_args_list], ["cracker", "close"])
            toggle.assert_called_once_with(self.ui.wait, "i")

    def test_label_and_badge_at_every_card_position(self):
        refs = book.references()
        frame = np.full((1440, 3440, 3), 145, dtype=np.uint8)
        frame[164:205, 1604:1832] = (255 - refs["title"])[:, :, None]
        for x in (1218, 1524, 1831, 2137):
            for y in (431, 808):
                card = frame.copy()
                card[y-11:y+11, x-87:x+87] = refs["Golden Wheat Bread"][:, :, None]
                card[y+267:y+301, x+108:x+154] = (80, 230, 230)
                for dx in (118, 127, 136):
                    card[y+276:y+292, x+dx:x+dx+7] = 0
                with patch.object(book, "_text", return_value="11"):
                    self.assertEqual(book.read_cards(card), {"Golden Wheat Bread": 111})
