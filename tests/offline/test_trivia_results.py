"""No real browser, keystrokes or window management."""
import unittest
from unittest.mock import Mock, patch

from src.utils import trivia_results as results
from src.utils.trivia_session import TRIVIA_URL


def control(role, name="", parent=None, classes=""):
    item = Mock()
    item.element_info.name = name
    item.element_info.control_type = role
    item.element_info.class_name = classes
    item.is_visible.return_value = item.is_enabled.return_value = True
    item.parent.return_value = parent
    return item


class AdblockRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.window = control("Window")
        strip = control("Tab", parent=self.window, classes="TabStrip")
        container = control("Tab", parent=strip, classes="TabContainer")
        self.trivia = control("TabItem", "Check Out FREE Trivia Games Online", container, "Tab")
        self.ad = control("TabItem", "What’s new in Adblock Plus", container, "Tab")
        self.trivia.element_info.runtime_id = (1, 11)
        self.ad.element_info.runtime_id = (1, 22)
        self.trivia.iface_selection_item.CurrentIsSelected = False
        self.ad.iface_selection_item.CurrentIsSelected = True
        self.close = control("Button", "Close", self.ad)
        self.ad.children.return_value = [self.close]
        self.doc = control("Document", parent=self.window)
        self.doc.iface_value.CurrentValue = "https://adblockplus.org/whats-new?s=ipmnt&campaign=example"
        self.tabs = [self.trivia, self.ad]
        self.window.descendants.side_effect = lambda control_type, **kw: (
            [self.doc] if control_type == "Document" else self.tabs)
        self.invoke = self.close.iface_invoke.Invoke
        self.invoke.side_effect = self.restore
        self.recovery = results.AdblockRecovery()
        self.recovery.tab_id = (1, 11)
        for name, value in (("_window", self.window), ("chrome_handle", 777)):
            mock = patch.object(results, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)

    def restore(self):
        self.tabs.remove(self.ad)
        self.trivia.iface_selection_item.CurrentIsSelected = True
        self.doc.iface_value.CurrentValue = TRIVIA_URL

    def recover(self):
        return self.recovery.recover(777, sleep=lambda _: None)

    def test_pending_quiz_requires_exact_url_and_original_tab(self):
        pending = {"second": {"url_path": "second"}}
        url = results.quiz_url(pending["second"])
        self.restore()
        self.doc.iface_value.CurrentValue = url
        self.assertEqual(results.pending_quiz(777, (1, 11), pending), "second")
        self.assertIsNone(results.pending_quiz(777, (1, 22), pending))
        self.assertIsNone(results.pending_quiz(778, (1, 11), pending))
        for wrong in (url+"?other", url+"-extra", url.replace("https:", "http:"), TRIVIA_URL):
            self.doc.iface_value.CurrentValue = wrong
            self.assertIsNone(results.pending_quiz(777, (1, 11), pending))

    def test_close_only_verified_ad_once_then_check_trivia(self):
        self.assertTrue(self.recover())
        self.assertFalse(self.recover())
        self.invoke.assert_called_once_with()
        self.trivia.children.assert_not_called()

    def test_early_update_requires_a_unique_trivia_tab(self):
        self.recovery.tab_id = None
        self.trivia.element_info.name = "Unrelated tab"
        self.assertFalse(self.recover())
        self.invoke.assert_not_called()
        self.trivia.element_info.name = "Check Out FREE Trivia Games Online"
        self.assertTrue(self.recover())
        self.assertEqual(self.recovery.tab_id, (1, 11))

    def test_reject_lookalikes_and_embedded_pages(self):
        for url in ("https://adblockplus.org/", "https://adblockplus.org/whats-new-other",
                    "http://adblockplus.org/whats-new", "https://adblockplus.org.example/whats-new",
                    "https://adblockplus.org@elsewhere.example/whats-new", TRIVIA_URL):
            self.doc.iface_value.CurrentValue = url
            self.assertFalse(self.recover())
        self.doc.iface_value.CurrentValue = "https://adblockplus.org/whats-new"
        self.doc.parent.return_value = control("Document", parent=self.window)
        self.assertFalse(self.recover())
        self.invoke.assert_not_called()

    def test_wrong_original_ambiguous_controls_and_focus_race_do_not_close(self):
        self.recovery.tab_id = (1, 22)
        self.assertFalse(self.recover())
        self.recovery.tab_id = (1, 11)
        self.ad.children.return_value = [self.close, self.close]
        self.assertFalse(self.recover())
        self.ad.children.return_value = [self.close]
        results.chrome_handle.side_effect = [777, 888]
        self.assertFalse(self.recover())
        self.invoke.assert_not_called()

    def test_no_retry_after_uncertain_close_or_wrong_return_tab(self):
        self.invoke.side_effect = RuntimeError("private data")
        with self.assertLogs("w101_bot", level="WARNING") as logs:
            self.assertFalse(self.recover())
        self.assertNotIn("private", str(logs.output))
        self.assertFalse(self.recover())
        self.invoke.assert_called_once_with()

    def test_same_url_different_return_tab_does_not_resume(self):
        def switch():
            self.restore()
            self.trivia.element_info.runtime_id = (1, 33)
        self.invoke.side_effect = switch
        self.assertFalse(self.recover())
        self.invoke.assert_called_once_with()


class RewardTabTests(unittest.TestCase):
    def setUp(self):
        self.quiz = {"url_path": "pirate101-explorer-trivia"}
        window = control("Window")
        self.doc = control("Document", parent=window)
        self.doc.element_info.runtime_id = (1, 11)
        self.doc.iface_value.CurrentValue = TRIVIA_URL
        cell = control("Group", parent=self.doc)
        self.link = control("Hyperlink", "TAKE ANOTHER QUIZ!", cell)
        self.message = control("Text", ". You can take 0 more quizzes to earn Crowns today!", cell)
        cell.children.return_value = [self.message, self.link]
        self.doc.descendants.return_value = [self.link]
        strip = control("Tab", parent=window, classes="TabStrip")
        container = control("Tab", parent=strip, classes="TabContainer")
        self.tab = control("TabItem", parent=container, classes="Tab")
        self.tab.element_info.runtime_id = (42, 112)
        self.tab.iface_selection_item.CurrentIsSelected = True
        self.close = control("Button", "Close", self.tab)
        self.tab.children.return_value = [self.close]
        window.descendants.side_effect = lambda control_type, **kw: (
            [self.doc] if control_type == "Document" else [self.tab])
        mock_window = patch.object(results, "_window", return_value=window)
        mock_window.start()
        self.addCleanup(mock_window.stop)
        foreground = patch.object(results, "chrome_handle", return_value=777)
        self.focus = foreground.start()
        self.addCleanup(foreground.stop)
        self.identity = results.remember_tab(777)
        self.assertEqual(self.identity, (42, 112))
        self.doc.iface_value.CurrentValue = results.quiz_url(self.quiz)

    def finish(self):
        return results.finish_reward_tab(777, self.identity, self.quiz)

    def test_verified_limit_invokes_only_the_tab_close(self):
        self.assertTrue(self.finish())
        self.close.iface_invoke.Invoke.assert_called_once_with()
        self.link.iface_invoke.Invoke.assert_not_called()

    def test_never_close_on_partial_or_unrecognized_results(self):
        for text in ("You can take 10 more quizzes to earn Crowns today!",
                     "You can take 1 more quiz to earn Crowns today!",
                     "0 more quizzes", "0 Crowns today", ""):
            self.message.element_info.name = text
            self.assertFalse(self.finish())
        self.close.iface_invoke.Invoke.assert_not_called()

    def test_hidden_or_conflicting_counter_does_not_close(self):
        self.message.is_visible.return_value = False
        self.assertFalse(self.finish())
        self.message.is_visible.return_value = True
        self.link.parent().children.return_value.append(self.message)
        self.assertFalse(self.finish())
        self.close.iface_invoke.Invoke.assert_not_called()

    def test_wrong_page_or_missing_return_link_never_closes(self):
        self.doc.iface_value.CurrentValue = results.quiz_url(self.quiz) + "?other"
        self.assertFalse(self.finish())
        self.doc.iface_value.CurrentValue = results.quiz_url(self.quiz)
        self.link.is_visible.return_value = False
        self.assertFalse(self.finish())
        self.close.iface_invoke.Invoke.assert_not_called()

    def test_stop_at_zero_even_when_tab_identity_or_focus_changes(self):
        self.focus.side_effect = [777, 999]
        self.assertTrue(self.finish())
        self.focus.side_effect = None
        self.tab.element_info.runtime_id = (42, 113)
        self.assertTrue(self.finish())
        self.identity = None
        self.assertTrue(self.finish())
        self.close.iface_invoke.Invoke.assert_not_called()

    def test_close_failure_does_not_retry_or_continue_quizzing(self):
        self.close.iface_invoke.Invoke.side_effect = RuntimeError("private UI text")
        with self.assertLogs("w101_bot", level="WARNING") as logs:
            self.assertTrue(self.finish())
        self.assertNotIn("private", str(logs.output))
        self.close.iface_invoke.Invoke.assert_called_once()
