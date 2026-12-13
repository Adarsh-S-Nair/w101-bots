"""Image login tests use mocked desktop, no account/browser/secret access."""
import sys
import unittest
from itertools import chain, repeat
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from src.utils.trivia_image_auth import ImageLogin, try_image_login, type_character
from src.utils.trivia_auth import UnsafeLoginState

class KeyboardTests(unittest.TestCase):
    def test_windows_literal_key_events(self):
        keyboard = Mock()
        with patch.dict(sys.modules, {"pywinauto.keyboard": keyboard}):
            for char in "A+%{}é🐈":
                type_character(char)
        units = [ord(c.args[0]) for c in keyboard.KeyAction.call_args_list]
        self.assertEqual(units, [65, 43, 37, 123, 125, 233, 0xd83d, 0xdc08])
        self.assertEqual(keyboard.KeyAction.return_value.run.call_count, len(units))

    def test_cannot_rebind_login_to_a_different_chrome_window(self):
        with patch("src.utils.trivia_image_auth.chrome_handle", return_value=42), \
                patch("src.utils.trivia_image_auth.sys.platform", "win32"):
            result = try_image_login("tester", "dummy", "unused", 19)
        self.assertEqual(result["reason"], "chrome_not_foreground")


class ImageLoginTests(unittest.TestCase):
    def setUp(self):
        self.gui = Mock()
        typing = patch("src.utils.trivia_image_auth.type_character")
        self.write = typing.start()
        self.addCleanup(typing.stop)
        self.gui.ImageNotFoundException = LookupError
        self.box = SimpleNamespace(left=100, top=100)
        self.gui.locateAllOnScreen.side_effect = self.gui.ImageNotFoundException
        self.element = SimpleNamespace(CurrentHasKeyboardFocus=True, CurrentIsPassword=True, SetFocus=Mock())
        self.control = SimpleNamespace(element_info=SimpleNamespace(
            runtime_id=[1], control_type='Edit', element=self.element))
        self.desktop = Mock()
        self.desktop.from_point.return_value = self.control
        self.foreground = Mock(return_value=True)
        self.login = ImageLogin(self.gui, self.desktop, Mock(), self.foreground,
                                Path('assets/templates/trivia/login_field.png'), sleep=Mock())
        self.document = SimpleNamespace(
            element_info=SimpleNamespace(control_type='Document', runtime_id=[9]),
            iface_value=SimpleNamespace(CurrentValue='https://www.wizard101.com/game/trivia'),
            parent=Mock(return_value=None),
        )
        self.login.auth.document = Mock(return_value=self.document)

    def mock_login_form(self, *, mock_fields=True):
        self.login.unique = Mock(side_effect=[self.box, SimpleNamespace(left=135, top=231)])
        submit = Mock(element_info=SimpleNamespace(control_type='Button', name='Login'))
        self.login.auth.ancestors = Mock(return_value=[submit, self.document])
        if mock_fields:
            self.login.field_target = Mock()
            self.login.field = Mock()
            self.login.document_id = (9,)
            self.desktop.from_point.return_value = submit
        return submit

    def fill_field(self, password=True):
        region = self.login.PASSWORD if password else self.login.USER
        control = self.login.field_target(self.box, region, password)
        self.login.field(control, 'dummy', password)

    def test_password_uses_exact_focus_no_clipboard(self):
        with self.assertLogs('w101_bot', level='INFO') as logs:
            self.fill_field()
        self.assertEqual(logs.output, [
            'INFO:w101_bot:Looking for password field',
            'INFO:w101_bot:Entering password',
        ])
        self.assertEqual([c.args[0] for c in self.write.call_args_list], list('dummy'))
        self.element.SetFocus.assert_not_called()
        self.gui.click.assert_not_called()
        self.gui.hotkey.assert_called_once_with('ctrl', 'a', _pause=False)
        pauses = [c.args[0] for c in self.login.sleep.call_args_list]
        self.assertEqual(len(pauses), 4)
        self.assertTrue(all(0.075 <= seconds <= 0.115 for seconds in pauses))

    def tab_form(self, *, tab_works):
        submit = self.mock_login_form(mock_fields=False)
        user = Mock(element_info=SimpleNamespace(control_type="Edit", element=SimpleNamespace(
            CurrentIsPassword=False, SetFocus=Mock(), CurrentHasKeyboardFocus=True)))
        user.iface_value.CurrentIsReadOnly = False
        self.control.iface_value = Mock(CurrentIsReadOnly=False)
        self.desktop.from_point.side_effect = [user, self.control, submit]
        self.element.CurrentHasKeyboardFocus = False

        def tab(key, **kwargs):
            self.assertEqual(key, "tab")
            self.assertEqual([c.args[0] for c in self.write.call_args_list], list("user"))
            user.element_info.element.CurrentHasKeyboardFocus = False
            self.element.CurrentHasKeyboardFocus = tab_works

        self.gui.press.side_effect = tab
        return user

    def test_writable_fields_type_each_key_with_tab_and_varied_pauses(self):
        user = self.tab_form(tab_works=True)
        times = [0.075, 0.11, 0.095, 0.15, 0.13, 0.08, 0.09, 0.115]
        with patch("src.utils.trivia_image_auth.random.uniform", side_effect=times) as delay:
            result = self.login.run("user", "A!+9")
        self.assertEqual(result["reason"], "image_login_submitted")
        self.assertEqual([c.args[0] for c in self.write.call_args_list], list("userA!+9"))
        self.assertEqual(self.login.sleep.call_args_list, [call(t) for t in times])
        self.assertEqual(delay.call_args_list.count(call(0.075, 0.115)), 6)
        user.element_info.element.SetFocus.assert_called_once_with()
        self.element.SetFocus.assert_not_called()
        self.gui.press.assert_called_once_with("tab", _pause=False)
        self.gui.click.assert_called_once_with(209, 242)
        user.iface_value.SetValue.assert_not_called()
        self.control.iface_value.SetValue.assert_not_called()

    def test_tab_lands_elsewhere_never_types_password_or_clicks(self):
        self.tab_form(tab_works=False)
        with self.assertRaises(UnsafeLoginState):
            self.login.run("user", "dummy")
        self.assertEqual(self.login.stage, "image_password_focus")
        self.assertEqual([c.args[0] for c in self.write.call_args_list], list("user"))
        self.element.SetFocus.assert_not_called()
        self.gui.click.assert_not_called()

    def test_lost_focus_during_pause_before_tab(self):
        user = self.tab_form(tab_works=True)
        def lose_focus(seconds):
            if self.write.call_count == 4:
                user.element_info.element.CurrentHasKeyboardFocus = False
        self.login.sleep.side_effect = lose_focus
        with self.assertRaises(UnsafeLoginState):
            self.login.run("user", "dummy")
        self.gui.press.assert_not_called()
        self.gui.click.assert_not_called()

    def test_readonly_field_never_types(self):
        self.control.iface_value = Mock(CurrentIsReadOnly=True)
        with self.assertRaises(UnsafeLoginState):
            self.fill_field()
        self.write.assert_not_called()
        self.gui.click.assert_not_called()

    def test_username_logs_entry_and_leaves_address_bar_alone(self):
        self.element.CurrentIsPassword = False
        with self.assertLogs('w101_bot', level='INFO') as logs:
            self.fill_field(password=False)
        self.assertEqual(logs.output, [
            'INFO:w101_bot:Looking for username field',
            'INFO:w101_bot:Entering username',
        ])
        self.gui.hotkey.assert_called_once_with('ctrl', 'a', _pause=False)

    def test_username_waits_for_control_and_keyboard_focus(self):
        self.element.CurrentIsPassword = False
        self.element.CurrentHasKeyboardFocus = False
        container = SimpleNamespace(element_info=SimpleNamespace(control_type='Group'))
        self.desktop.from_point.side_effect = chain([container], repeat(self.control))

        def advance(seconds):
            if self.element.SetFocus.called and not self.element.CurrentHasKeyboardFocus:
                self.write.assert_not_called()
                self.gui.hotkey.assert_not_called()
                self.element.CurrentHasKeyboardFocus = True

        self.login.sleep.side_effect = advance
        self.fill_field(password=False)

        self.assertEqual(self.login.sleep.call_args_list[:2], [call(0.1)] * 2)
        self.element.SetFocus.assert_called_once_with()
        self.gui.press.assert_called_once_with('tab', _pause=False)
        self.assertEqual(self.write.call_count, 5)

    def test_wrong_field_type_never_enters_secret(self):
        self.element.CurrentIsPassword = False
        with self.assertRaises(UnsafeLoginState):
            self.fill_field()
        self.assertEqual(self.login.stage, 'image_password_target')
        self.element.SetFocus.assert_not_called()
        self.gui.click.assert_not_called()
        self.write.assert_not_called()

    def test_unfocused_field_never_enters_secret(self):
        self.element.CurrentHasKeyboardFocus = False
        with self.assertRaises(UnsafeLoginState):
            self.fill_field()
        self.assertEqual(self.login.stage, 'image_password_focus')
        self.element.SetFocus.assert_not_called()
        self.gui.hotkey.assert_not_called()
        self.write.assert_not_called()

    def test_focus_loss_mid_typing_stops(self):
        self.write.side_effect = lambda *args, **kwargs: setattr(
            self.element, 'CurrentHasKeyboardFocus', False)
        with self.assertRaises(UnsafeLoginState):
            self.fill_field()
        self.write.assert_called_once_with('d')

    def test_wrong_page_stops_before_focus(self):
        self.document.iface_value.CurrentValue = 'https://www.wizard101.com/game'
        with self.assertRaises(UnsafeLoginState):
            self.fill_field()
        self.element.SetFocus.assert_not_called()
        self.write.assert_not_called()

    def test_nested_form_checks_top_level_page(self):
        self.document.iface_value.CurrentValue = 'https://www.wizard101.com/login'
        self.document.parent.return_value = SimpleNamespace(
            element_info=SimpleNamespace(control_type='Document'),
            iface_value=SimpleNamespace(CurrentValue='https://www.wizard101.com/game/trivia'),
            parent=Mock(return_value=None),
        )
        self.assertEqual(self.login.page_document_id(self.control), (9,))

    def test_ambiguous_image_stops(self):
        self.gui.locateAllOnScreen.side_effect = None
        self.gui.locateAllOnScreen.return_value = [self.box, self.box]
        with self.assertRaises(UnsafeLoginState): self.login.unique(Mock())
        self.gui.click.assert_not_called()

    def test_unsupported_characters_stop_without_gui(self):
        self.assertEqual(self.login.run('dummy', 'secret\n')['reason'],
                         'unsupported_credential_characters')
        self.gui.click.assert_not_called()

    def test_login_returns_after_click_without_waiting(self):
        self.mock_login_form()
        self.login.auth.wait_for_sign_in = Mock()
        result = self.login.run('dummy', 'dummy')
        self.assertEqual(result, {'authenticated': False, 'reason': 'image_login_submitted'})
        self.login.auth.wait_for_sign_in.assert_not_called()
        self.login.sleep.assert_not_called()
        self.gui.click.assert_called_once_with(209, 242)
        self.gui.locateAllOnScreen.assert_not_called()

    def test_run_resolves_password_before_typing_username(self):
        submit = self.mock_login_form(mock_fields=False)
        user_element = SimpleNamespace(CurrentHasKeyboardFocus=True, CurrentIsPassword=False, SetFocus=Mock())
        user_control = SimpleNamespace(element_info=SimpleNamespace(control_type='Edit', element=user_element))
        self.desktop.from_point.side_effect = [user_control, self.control, submit]

        def write(character, **kwargs):
            self.assertGreaterEqual(self.desktop.from_point.call_count, 2)

        self.write.side_effect = write
        self.assertEqual(self.login.run('user', 'dummy')['reason'], 'image_login_submitted')
        self.assertEqual(self.desktop.from_point.call_args_list, [call(213, 186), call(213, 214), call(209, 242)])
        self.assertEqual([c.args[0] for c in self.write.call_args_list], list('userdummy'))
        self.element.SetFocus.assert_not_called()
        self.gui.click.assert_called_once_with(209, 242)

    def test_login_coordinates_must_point_to_a_login_control(self):
        submit = self.mock_login_form()
        submit.element_info.control_type = 'CheckBox'
        with self.assertRaises(UnsafeLoginState):
            self.login.run('dummy', 'dummy')
        self.gui.click.assert_not_called()

    def test_moved_submit_stops(self):
        self.mock_login_form()
        self.login.unique = Mock(side_effect=[self.box, SimpleNamespace(left=500, top=500)])
        with self.assertRaises(UnsafeLoginState): self.login.run('dummy', 'dummy')
        self.gui.click.assert_not_called()

    def test_untrusted_field_document_never_types(self):
        self.login.auth.document.side_effect = UnsafeLoginState()
        with self.assertRaises(UnsafeLoginState):
            self.fill_field()
        self.write.assert_not_called()

    def test_different_password_document_never_types(self):
        self.login.document_id = (8,)
        with self.assertRaises(UnsafeLoginState):
            self.fill_field()
        self.write.assert_not_called()

    def test_document_change_mid_typing_stops(self):
        self.write.side_effect = lambda *args, **kwargs: setattr(
            self.login.auth.document.return_value.element_info, 'runtime_id', [11])
        with self.assertRaises(UnsafeLoginState):
            self.fill_field()
        self.write.assert_called_once_with('d')
