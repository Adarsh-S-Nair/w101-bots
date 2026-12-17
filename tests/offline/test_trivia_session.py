"""Fake Chrome accessibility trees. No real browser or credentials."""
import unittest
from unittest.mock import Mock, patch

from src.utils.trivia_session import TRIVIA_URL, page_state, wait_for_login_window, wait_for_session


def node(role, name="", parent=None):
    item = Mock()
    item.element_info.control_type = role
    item.element_info.name = name
    item.element_info.runtime_id = [id(item)]
    item.is_visible.return_value = item.is_enabled.return_value = True
    item.parent.return_value = parent
    return item


class RestorePromptTests(unittest.TestCase):
    def setUp(self):
        self.browser = node("Window")
        self.document = node("Document", parent=self.browser)
        self.document.iface_value.CurrentValue = TRIVIA_URL
        self.browser.descendants.return_value = [self.document]
        self.pane = node("Pane", "Restore pages?")
        self.pane.element_info.handle = 27
        self.frame = node("Pane")
        self.frame.element_info.class_name = "BubbleFrameView"
        self.warning = node("Text", "Chrome didn't shut down correctly.")
        self.close = node("Button", "Close")
        self.close.element_info.class_name = "ImageButton"
        self.restore = node("Button", "Restore")
        self.restore.element_info.class_name = "MdTextButton"
        for control in (self.pane, self.close, self.restore):
            control.element_info.process_id = 3
        self.pane.descendants.return_value = [self.frame, self.warning, self.close, self.restore]
        self.prompt = Mock(return_value=(19, 27))
        self.focus = Mock(return_value=19)
        def dismiss():
            self.prompt.return_value = None
            self.focus.return_value = 19
        self.close.iface_invoke.Invoke.side_effect = dismiss

    def wait(self, handle=19, **kwargs):
        with patch("src.utils.trivia_session.restore_prompt", self.prompt), \
                patch("src.utils.trivia_session.chrome_handle", self.focus), \
                patch("src.utils.trivia_session._window", side_effect={19: self.browser, 27: self.pane}.get):
            result = wait_for_login_window(handle, attempts=4, sleep=Mock(), **kwargs)
        self.restore.iface_invoke.Invoke.assert_not_called()
        return result

    def test_popup_in_front_at_start_returns_its_verified_owner(self):
        self.focus.return_value = 27
        self.assertEqual(self.wait(27, initial=True), 19)
        self.close.iface_invoke.Invoke.assert_called_once_with()

    def test_popup_after_username_focus_keeps_window_binding(self):
        self.focus.return_value = 27
        self.assertEqual(self.wait(19), 19)
        self.close.iface_invoke.Invoke.assert_called_once_with()

    def test_no_binding_change_once_fields_have_been_found(self):
        self.focus.return_value = 27
        self.assertIsNone(self.wait(27))
        self.close.iface_invoke.Invoke.assert_not_called()

    def test_no_action_in_unrelated_window_or_after_window_switch(self):
        self.focus.side_effect = [19, 777, 777, 777, 777]
        self.assertIsNone(self.wait())
        self.close.iface_invoke.Invoke.assert_not_called()

    def test_rejects_web_content_and_unknown_or_changed_prompts(self):
        for field, name, value in (
                (self.pane.element_info, "name", "Save password?"),
                (self.document.iface_value, "CurrentValue", "https://www.wizard101.com/game/other"),
                (self.close.element_info, "process_id", 99),
                (self.close.element_info, "class_name", "OtherButton"),
                (self.warning.element_info, "name", "Other text"),
                (self.restore.element_info, "name", "Confirm")):
            with self.subTest(name=name), patch.object(field, name, value):
                self.assertIsNone(self.wait())
                self.close.iface_invoke.Invoke.assert_not_called()
        for extra in (self.document, self.close):
            with self.subTest(extra=extra):
                self.pane.descendants.return_value.append(extra)
                self.assertIsNone(self.wait())
                self.close.iface_invoke.Invoke.assert_not_called()
                self.pane.descendants.return_value.pop()

    def test_ambiguous_invoke_result_only_attempted_once(self):
        self.close.iface_invoke.Invoke.side_effect = RuntimeError("private UI text")
        with self.assertLogs("w101_bot", level="WARNING") as logs:
            self.assertIsNone(self.wait())
        self.assertNotIn("private UI text", str(logs.output))
        self.close.iface_invoke.Invoke.assert_called_once_with()

    def test_different_window_never_resumes_login(self):
        self.prompt.return_value = None
        self.focus.side_effect = [None, 777, 777, 19]
        self.assertEqual(self.wait(), 19)
        self.assertEqual(self.focus.call_count, 4)
        self.close.iface_invoke.Invoke.assert_not_called()


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.page = node("Document")
        self.page.iface_value.CurrentValue = TRIVIA_URL
        self.window = Mock()
        self.window.descendants.return_value = [self.page]
        self.user = node("Text", "tester", self.page)
        self.logout = node("Hyperlink", "Log Out", self.page)
        self.page.descendants.return_value = [self.user, self.logout]
        self.captcha = node("CheckBox", "I’m not a robot", self.page)
        self.submit = node("Button", "Login", self.page)
        self.username = node("Edit", "Username", self.page)
        self.username.element_info.element.CurrentIsPassword = False
        self.username.iface_value.CurrentValue = "tester"
        self.password = node("Edit", "Password", self.page)
        self.password.element_info.element.CurrentIsPassword = True
        self.form = [self.username, self.password, self.submit]

    def wait(self, **kwargs):
        with patch("src.utils.trivia_session._window", return_value=self.window), \
                patch("src.utils.trivia_session.chrome_handle", return_value=19):
            return wait_for_session(19, "tester", sleep=Mock(), attempts=5, **kwargs)

    def test_requires_account_and_logout(self):
        self.assertEqual(self.wait(), "verified")
        self.assertEqual(page_state(self.window, "someone else"), "account_missing")
        self.page.descendants.return_value = [self.user]
        self.assertEqual(self.wait(), "logout_missing")
        self.page.descendants.return_value = [self.logout]
        self.assertEqual(page_state(self.window, None), "verified")
        self.assertEqual(self.wait(), "account_missing")

    def test_account_greeting_and_image_link_must_match_the_full_username(self):
        account = node("Hyperlink", "Welcome back, Tester!", self.page)
        action = node("Hyperlink", "", self.page)
        image = node("Image", "Log  Out!", action)
        self.page.descendants.return_value = [account, action, image]
        self.assertEqual(self.wait(), "verified")
        account.element_info.name = "Welcome back, Tester2!"
        self.assertEqual(self.wait(), "account_missing")

    def test_account_and_logout_require_same_trusted_document(self):
        frame = node("Document", parent=self.page)
        frame.iface_value.CurrentValue = "https://www.wizard101.com/account"
        self.user.parent.return_value = frame
        self.assertEqual(self.wait(), "unconfirmed")
        self.logout.parent.return_value = frame
        self.assertEqual(self.wait(), "verified")
        frame.iface_value.CurrentValue = "https://www.wizard101.com.example.org/account"
        self.assertEqual(self.wait(), "unconfirmed")

    def test_image_label_requires_an_actual_action(self):
        graphic = node("Image", "Logout button", self.page)
        self.page.descendants.return_value = [self.user, graphic]
        graphic.iface_invoke = None
        self.assertEqual(self.wait(), "logout_missing")
        graphic.iface_invoke = Mock()
        self.assertEqual(self.wait(), "verified")
        graphic.iface_invoke.Invoke.assert_not_called()

    def test_challenge_overrides_positive_markers(self):
        self.page.descendants.return_value.append(self.captcha)
        self.assertEqual(self.wait(), "captcha")
        self.captcha.is_visible.return_value = False
        self.assertEqual(self.wait(), "verified")

    def test_badge_is_not_an_interactive_captcha(self):
        badge = node("Document", "reCAPTCHA", self.page)
        badge.iface_value.CurrentValue = "https://www.google.com/recaptcha/api2/anchor"
        self.page.descendants.return_value.extend([badge, node("Text", "Protected by reCAPTCHA", self.page)])
        self.assertEqual(self.wait(), "verified")

    def test_user_checks_box_then_second_login_is_clicked_once(self):
        self.page.descendants.return_value = self.form + [self.captcha]
        self.captcha.get_toggle_state.return_value = 0
        self.assertEqual(self.wait(), "captcha")
        self.submit.iface_invoke.Invoke.assert_not_called()
        def user_action(_seconds):
            if self.captcha.get_toggle_state.call_count >= 4:
                self.captcha.get_toggle_state.return_value = 1
        def on_submit():
            self.assertEqual(self.captcha.get_toggle_state.return_value, 1)
            self.page.descendants.return_value = [self.user, self.logout]
        self.submit.iface_invoke.Invoke.side_effect = on_submit
        with patch("src.utils.trivia_session._window", return_value=self.window), \
                patch("src.utils.trivia_session.chrome_handle", return_value=19):
            self.assertEqual(wait_for_session(19, "tester", allow_submit=True,
                                              sleep=user_action, attempts=5), "verified")
        self.submit.iface_invoke.Invoke.assert_called_once()
        self.captcha.click.assert_not_called()
        self.captcha.toggle.assert_not_called()

    def test_no_extra_click_when_site_finishes_sign_in_itself(self):
        self.assertEqual(self.wait(allow_submit=True), "verified")
        self.submit.iface_invoke.Invoke.assert_not_called()

    def test_active_challenge_remains_interruptible(self):
        self.page.descendants.return_value = self.form + [self.captcha]
        self.captcha.get_toggle_state.return_value = 0
        with patch("src.utils.trivia_session._window", return_value=self.window), \
                patch("src.utils.trivia_session.chrome_handle", return_value=19), \
                self.assertRaises(KeyboardInterrupt):
            wait_for_session(19, "tester", allow_submit=True,
                             sleep=Mock(side_effect=KeyboardInterrupt()))
        self.submit.iface_invoke.Invoke.assert_not_called()

    def test_nested_challenge_and_wrong_document(self):
        frame = node("Document", parent=self.page)
        frame.iface_value.CurrentValue = "https://www.google.com/recaptcha/api2/bframe"
        self.page.descendants.return_value.append(frame)
        self.assertEqual(self.wait(), "captcha")
        frame.iface_value.CurrentValue = "https://example.org/"
        self.logout.parent.return_value = frame
        self.assertEqual(self.wait(), "logout_missing")

    def test_wrong_url_or_window_stops(self):
        self.page.iface_value.CurrentValue = TRIVIA_URL + "?wrong"
        self.assertEqual(self.wait(), "wrong_page")
        with patch("src.utils.trivia_session.chrome_handle", return_value=99), \
                self.assertLogs("w101_bot", level="WARNING"):
            self.assertEqual(wait_for_session(19, "tester", sleep=Mock(), focus_attempts=3), "wrong_window")

    def test_focus_loss_longer_than_old_timeout_resumes_only_in_original_window(self):
        # One positive check, twenty polls with another window in front, then
        # two fresh positive checks. No typing, submission or window switching.
        handles = [19, 19] + [99] * 20 + [19] * 4
        with patch("src.utils.trivia_session.chrome_handle", side_effect=handles), \
                patch("src.utils.trivia_session._window", return_value=self.window) as lookup, \
                self.assertLogs("w101_bot", level="INFO") as logs:
            result = wait_for_session(19, "tester", sleep=Mock(), attempts=2)
        self.assertEqual(result, "verified")
        self.assertEqual(lookup.call_count, 3)
        self.assertTrue(all(c.args == (19,) for c in lookup.call_args_list))
        self.assertEqual(sum("Waiting for the original Chrome window" in s for s in logs.output), 1)
        self.assertEqual(sum("Original Chrome window is back" in s for s in logs.output), 1)
        self.submit.iface_invoke.Invoke.assert_not_called()
        self.window.set_focus.assert_not_called()

    def test_challenge_after_focus_recovery_still_requires_user(self):
        self.page.descendants.return_value = self.form + [self.captcha]
        self.captcha.get_toggle_state.return_value = 0
        with patch("src.utils.trivia_session.chrome_handle", side_effect=[None] * 20 + [19, 19]), \
                patch("src.utils.trivia_session._window", return_value=self.window), \
                self.assertLogs("w101_bot", level="WARNING"):
            self.assertEqual(wait_for_session(19, "tester", sleep=Mock()), "captcha")
        self.captcha.click.assert_not_called()
        self.submit.iface_invoke.Invoke.assert_not_called()

    def test_missing_window_never_verifies_or_submits(self):
        with patch("src.utils.trivia_session._window") as lookup:
            self.assertEqual(wait_for_session(None, "tester", sleep=Mock()), "wrong_window")
            lookup.assert_not_called()

    def test_late_challenge_cancels_transient_success(self):
        self.page.descendants.side_effect = [[self.user, self.logout], [self.captcha]]
        self.assertEqual(self.wait(), "captcha")

    def test_unavailable_fails_closed(self):
        self.window.descendants.side_effect = ValueError("private text")
        self.assertEqual(self.wait(), "unavailable")

    def test_only_explicit_finish_and_clear_form_can_submit(self):
        self.page.descendants.return_value = self.form
        self.assertEqual(self.wait(), "signed_out")
        self.submit.iface_invoke.Invoke.assert_not_called()
        self.page.descendants.return_value = self.form + [self.captcha]
        self.assertEqual(self.wait(), "captcha")
        self.submit.iface_invoke.Invoke.assert_not_called()
        self.page.descendants.return_value = self.form
        self.assertEqual(self.wait(allow_submit=True), "signed_out")
        self.submit.iface_invoke.Invoke.assert_called_once()
        self.assertNotIn("iface_value", self.password._mock_children)

    def test_finish_login_waits_for_real_success(self):
        self.page.descendants.return_value = self.form
        def signed_in():
            self.page.descendants.return_value = [self.user, self.logout]
        self.submit.iface_invoke.Invoke.side_effect = signed_in
        self.assertEqual(self.wait(allow_submit=True), "verified")
        self.submit.iface_invoke.Invoke.assert_called_once()

    def test_ambiguous_or_changed_form_never_submits(self):
        self.page.descendants.return_value = self.form + [self.submit]
        self.assertEqual(self.wait(allow_submit=True), "signed_out")
        self.page.descendants.return_value = self.form
        self.username.iface_value.CurrentValue = "other"
        self.assertEqual(self.wait(allow_submit=True), "signed_out")
        self.submit.iface_invoke.Invoke.assert_not_called()
