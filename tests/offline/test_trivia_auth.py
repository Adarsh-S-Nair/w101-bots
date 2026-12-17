"""Synthetic UIA controls only; no browser, credentials, or network used."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from src.utils.trivia_auth import ChromeLogin, UnsafeLoginState, trusted_url, try_auto_login

class Control:
    def __init__(self, name, role, parent=None, password=False):
        self._parent = parent
        self.element_info = SimpleNamespace(name=name, control_type=role, runtime_id=[id(self)])
        element = SimpleNamespace(CurrentIsPassword=password, CurrentIsKeyboardFocusable=True,
                                  CurrentHasKeyboardFocus=False)
        element.SetFocus = lambda: setattr(element, 'CurrentHasKeyboardFocus', True)
        self.element_info.element = element
        self.iface_value = SimpleNamespace(CurrentValue='', CurrentIsReadOnly=False, SetValue=Mock())
        self.iface_invoke = SimpleNamespace(Invoke=Mock())
    def parent(self): return self._parent
    def is_visible(self): return True
    def is_enabled(self): return True

class AutoLoginTests(unittest.TestCase):
    def setUp(self):
        self.doc = Control('Wizard101', 'Document')
        self.doc.iface_value.CurrentValue = 'https://www.wizard101.com/game/trivia'
        self.user = Control('Username', 'Edit', self.doc)
        self.password = Control('Password', 'Edit', self.doc, password=True)
        self.submit = Control('Login', 'Button', self.doc)
        self.account = Control('test-user', 'Text', self.doc)
        self.logout = Control('Logout', 'Hyperlink', self.doc)
        self.window = Mock()
        self.window.descendants.return_value = [self.doc, self.user, self.password, self.submit]
        self.submit.iface_invoke.Invoke.side_effect = lambda: setattr(
            self.window.descendants, 'return_value', [self.doc, self.account, self.logout])
        self.foreground = Mock(return_value=True)
        self.login = ChromeLogin(self.window, self.foreground, sleep=Mock())

    def test_verified_login(self):
        result = self.login.run('test-user', 'dummy-not-a-real-secret')
        self.assertTrue(result['authenticated'])
        self.password.iface_value.SetValue.assert_called_once_with('dummy-not-a-real-secret')
        self.submit.iface_invoke.Invoke.assert_called_once()

    def test_session_requires_positive_account_identity(self):
        self.window.descendants.return_value = [self.doc, self.logout]
        self.assertFalse(self.login.run('test-user','dummy')['authenticated'])
        self.password.iface_value.SetValue.assert_not_called()

    def test_existing_session_does_not_fill(self):
        self.window.descendants.return_value = [self.doc, self.account, self.logout]
        self.assertTrue(self.login.run('test-user','dummy')['authenticated'])
        self.password.iface_value.SetValue.assert_not_called()

    def test_wrong_origin_never_fills(self):
        self.doc.iface_value.CurrentValue = 'https://evil.test/login'
        self.assertFalse(self.login.run('test-user','dummy')['authenticated'])
        self.password.iface_value.SetValue.assert_not_called()

    def test_waits_for_expected_account_and_foreground_window(self):
        self.submit.iface_invoke.Invoke.side_effect = None
        checkbox = Control('Confirm account', 'CheckBox', self.doc)
        other_account = Control('other-user', 'Text', self.doc)
        states = iter([
            (True, [self.doc, checkbox]),
            (True, [self.doc, other_account, self.logout]),
            (False, [self.doc, self.account, self.logout]),
            (True, [self.doc, self.account, self.logout]),
        ])

        def advance(_):
            self.foreground.return_value, self.window.descendants.return_value = next(states)

        self.login.sleep.side_effect = advance
        self.assertTrue(self.login.run('test-user', 'dummy')['authenticated'])
        self.assertEqual(self.login.sleep.call_count, 4)
        self.submit.iface_invoke.Invoke.assert_called_once()
        checkbox.iface_invoke.Invoke.assert_not_called()

    def test_ambiguous_form_never_fills(self):
        self.window.descendants.return_value.append(Control('Password', 'Edit', self.doc, True))
        self.assertFalse(self.login.run('test-user','dummy')['authenticated'])
        self.user.iface_value.SetValue.assert_not_called()

    def test_password_must_be_password_control(self):
        self.password.element_info.element.CurrentIsPassword = False
        with self.assertRaises(UnsafeLoginState): self.login.run('test-user','dummy')
        self.user.iface_value.SetValue.assert_not_called()

    def test_focus_must_be_confirmed(self):
        self.password.element_info.element.SetFocus = lambda: None
        with self.assertRaises(UnsafeLoginState): self.login.run('test-user','dummy')
        self.password.iface_value.SetValue.assert_not_called()

    def test_origin_change_before_secret_stops(self):
        self.user.iface_value.SetValue.side_effect = lambda _: setattr(self.doc.iface_value, 'CurrentValue', 'https://evil.test')
        with self.assertRaises(UnsafeLoginState): self.login.run('test-user','dummy')
        self.password.iface_value.SetValue.assert_not_called()

    def test_readonly_password_never_fills(self):
        self.password.iface_value.CurrentIsReadOnly = True
        with self.assertRaises(UnsafeLoginState): self.login.run('test-user','dummy')
        self.user.iface_value.SetValue.assert_not_called()

    def test_foreground_loss_stops(self):
        self.foreground.return_value = False
        with self.assertRaises(UnsafeLoginState): self.login.run('test-user','dummy')
        self.user.iface_value.SetValue.assert_not_called()

    def test_different_frame_stops(self):
        other_doc = Control('Login iframe', 'Document')
        other_doc.iface_value.CurrentValue = self.doc.iface_value.CurrentValue
        other_doc.element_info.runtime_id = [2]
        self.password._parent = other_doc
        with self.assertRaises(UnsafeLoginState): self.login.run('test-user','dummy')
        self.user.iface_value.SetValue.assert_not_called()

    def test_no_positive_result_never_claims_success(self):
        self.submit.iface_invoke.Invoke.side_effect = None
        result = self.login.run('test-user','dummy')
        self.assertFalse(result['authenticated'])
        self.assertEqual(result['reason'], 'sign_in_unconfirmed')
        self.submit.iface_invoke.Invoke.assert_called_once()

    def test_origin_allowlist(self):
        for url in ['http://www.wizard101.com', 'https://www.wizard101.com.evil.test',
                    'https://www.wizard101.com@evil.test', 'https://www.wizard101.com:8443']:
            self.assertFalse(trusted_url(url))

    def test_provider_errors_do_not_escape(self):
        with patch('src.utils.trivia_auth.sys.platform', 'win32'), patch(
            'src.utils.trivia_auth.is_chrome_foreground', side_effect=ValueError('dummy-secret')):
            result = try_auto_login('test-user', 'dummy-secret')
        self.assertNotIn('dummy-secret', str(result))
        self.assertFalse(result['authenticated'])


class CrossDocumentTests(unittest.TestCase):
    setUp = AutoLoginTests.setUp

    def test_account_and_logout_in_different_docs_not_authenticated(self):
        other = Control('other', 'Document')
        other.iface_value.CurrentValue = self.doc.iface_value.CurrentValue
        other.element_info.runtime_id = [2]
        self.logout._parent = other
        self.window.descendants.return_value = [self.doc, other, self.account, self.logout]
        self.assertFalse(self.login.run('test-user', 'dummy')['authenticated'])

    def test_document_changes_before_secret_stops(self):
        other = Control('other', 'Document')
        other.iface_value.CurrentValue = self.doc.iface_value.CurrentValue
        other.element_info.runtime_id = [2]
        self.user.iface_value.SetValue.side_effect = lambda _: setattr(self.password, '_parent', other)
        with self.assertRaises(UnsafeLoginState): self.login.run('test-user', 'dummy')
        self.password.iface_value.SetValue.assert_not_called()
        self.submit.iface_invoke.Invoke.assert_not_called()

class ScopedSubmitTests(unittest.TestCase):
    setUp = AutoLoginTests.setUp

    def form(self):
        form = Control('Sign in', 'Group', self.doc)
        for item in (self.user, self.password, self.submit):
            item._parent = form
        self.window.descendants.return_value.append(form)
        return form

    def test_header_login_link_does_not_make_form_ambiguous(self):
        self.form()
        header = Control('Login', 'Hyperlink', self.doc)
        self.window.descendants.return_value.append(header)
        self.assertTrue(self.login.run('test-user', 'dummy')['authenticated'])
        header.iface_invoke.Invoke.assert_not_called()
        self.submit.iface_invoke.Invoke.assert_called_once()

    def test_two_submits_in_same_form_stop_without_filling(self):
        form = self.form()
        self.window.descendants.return_value.append(Control('Login', 'Button', form))
        result = self.login.run('test-user', 'dummy')
        self.assertEqual(result['reason'], 'ambiguous_or_unavailable_submit')
        self.user.iface_value.SetValue.assert_not_called()

    def test_multiple_unscoped_submits_still_stop(self):
        self.window.descendants.return_value.append(Control('Login', 'Hyperlink', self.doc))
        self.assertFalse(self.login.run('test-user', 'dummy')['authenticated'])
        self.user.iface_value.SetValue.assert_not_called()

    def test_multiple_forms_still_stop(self):
        self.form()
        other = Control('Other form', 'Group', self.doc)
        self.window.descendants.return_value.extend([
            other, Control('Username', 'Edit', other),
            Control('Password', 'Edit', other, password=True), Control('Login', 'Button', other)])
        self.assertEqual(self.login.run('test-user', 'dummy')['reason'],
                         'ambiguous_or_unavailable_fields')
        self.user.iface_value.SetValue.assert_not_called()

    def test_missing_form_submit_does_not_select_header_link(self):
        self.form()
        self.window.descendants.return_value.remove(self.submit)
        header = Control('Login', 'Hyperlink', self.doc)
        self.window.descendants.return_value.append(header)
        self.assertEqual(self.login.run('test-user', 'dummy')['reason'],
                         'ambiguous_or_unavailable_submit')
        header.iface_invoke.Invoke.assert_not_called()
        self.user.iface_value.SetValue.assert_not_called()


class DiscoveryDiagnosticTests(unittest.TestCase):
    setUp = AutoLoginTests.setUp

    def test_unavailable_document_url_is_counted_without_values(self):
        del self.doc.iface_value
        result = self.login.run('test-user', 'dummy-secret')
        self.assertEqual(result['discovery_counts']['document_url_unavailable'], 2)
        self.assertEqual(result['discovery_counts']['trusted_edits'], 0)
        self.assertNotIn('test-user', str(result))
        self.assertNotIn('dummy-secret', str(result))
        self.user.iface_value.SetValue.assert_not_called()

    def test_wrong_origin_is_counted_without_url(self):
        self.doc.iface_value.CurrentValue = 'https://private.example/account'
        result = self.login.run('test-user', 'dummy-secret')
        self.assertEqual(result['discovery_counts']['origin_mismatch'], 2)
        self.assertNotIn('private.example', str(result))
        self.user.iface_value.SetValue.assert_not_called()

    def test_unmatched_labels_are_not_returned(self):
        self.user.element_info.name = 'private-label-value'
        result = self.login.run('test-user', 'dummy-secret')
        self.assertEqual(result['discovery_counts']['visible_edits'], 2)
        self.assertEqual(result['discovery_counts']['trusted_edits'], 2)
        self.assertEqual(result['discovery_counts']['username_matches'], 0)
        self.assertEqual(result['discovery_counts']['password_matches'], 1)
        self.assertNotIn('private-label-value', str(result))
        self.assertTrue(all(type(v) is int for v in result['discovery_counts'].values()))
        self.password.iface_value.SetValue.assert_not_called()

    def test_no_document_has_separate_count(self):
        self.user._parent = None
        result = self.login.run('test-user', 'dummy-secret')
        self.assertEqual(result['discovery_counts']['document_not_found'], 1)
        self.user.iface_value.SetValue.assert_not_called()


class SafeStageDiagnosticTests(unittest.TestCase):
    def test_foreground_exception_has_only_fixed_diagnostics(self):
        with patch('src.utils.trivia_auth.sys.platform', 'win32'), patch(
                'src.utils.trivia_auth.is_chrome_foreground', side_effect=ValueError('private-value')):
            result = try_auto_login('private-user', 'private-password')
        self.assertEqual(result['failure_stage'], 'foreground_check')
        self.assertEqual(result['error_category'], 'other_error')
        self.assertNotIn('private', str(result))

    def test_login_failure_reports_internal_stage_without_exception(self):
        import sys
        fake_desktop = Mock()
        fake_user32 = Mock()
        def fail(login, username, password):
            login.stage = 'password_entry'
            raise AttributeError('private-password')
        with patch('src.utils.trivia_auth.sys.platform', 'win32'), patch(
                'src.utils.trivia_auth.is_chrome_foreground', return_value=True), patch.dict(
                sys.modules, {'pywinauto': SimpleNamespace(Desktop=fake_desktop)}), patch(
                'ctypes.WinDLL', return_value=fake_user32, create=True), patch.object(
                ChromeLogin, 'run', fail):
            result = try_auto_login('private-user', 'private-password')
        self.assertEqual(result['failure_stage'], 'password_entry')
        self.assertEqual(result['error_category'], 'accessibility_shape')
        self.assertNotIn('private', str(result))


class DocumentSubstageTests(unittest.TestCase):
    setUp = AutoLoginTests.setUp

    def test_parent_provider_failure_has_fixed_counter(self):
        self.user.parent = Mock(side_effect=RuntimeError('private-provider-data'))
        result = self.login.run('test-user', 'dummy-secret')
        self.assertEqual(result['discovery_counts']['document_ancestor_unavailable'], 1)
        self.assertNotIn('private-provider-data', str(result))
        self.user.iface_value.SetValue.assert_not_called()

    def test_malformed_document_url_has_fixed_counter(self):
        self.doc.iface_value.CurrentValue = 'https://[private-invalid-url'
        result = self.login.run('test-user', 'dummy-secret')
        self.assertEqual(result['discovery_counts']['document_url_malformed'], 2)
        self.assertNotIn('private-invalid-url', str(result))
        self.password.iface_value.SetValue.assert_not_called()


class AccessibilityReadinessTests(unittest.TestCase):
    setUp = AutoLoginTests.setUp

    def test_shell_only_stops_after_bounded_wait(self):
        self.window.descendants.return_value = [Control('address bar', 'Edit')]
        result = self.login.run('test-user', 'dummy')
        self.assertEqual(result['reason'], 'web_accessibility_unavailable')
        self.assertEqual(result['discovery_counts']['visible_documents'], 0)
        self.assertEqual(result['discovery_counts']['document_not_found'], 1)
        self.assertEqual(self.login.sleep.call_count, 10)
        self.user.iface_value.SetValue.assert_not_called()

    def test_delayed_web_tree_is_used_only_after_appearing(self):
        full_tree = self.window.descendants.return_value
        self.window.descendants.return_value = [Control('address bar', 'Edit')]
        self.login.sleep.side_effect = lambda _: setattr(self.window.descendants, 'return_value', full_tree)
        controls = self.login.ready_controls()
        self.assertIn(self.user, controls)
        self.assertEqual(self.login.sleep.call_count, 1)
        self.user.iface_value.SetValue.assert_not_called()
