"""Fail-closed Windows UIA login using existing local environment credentials.

Never uses pixel coordinates, global typing, credential clipboard, password reads,
or pywinauto's logging set_edit_text wrapper. No Chrome flags are changed.
"""
import sys
import time
from urllib.parse import urlparse
from src.utils.foreground_browser import is_chrome_foreground


def trusted_url(value):
    parsed = urlparse(value)
    return parsed.scheme == 'https' and parsed.netloc == 'www.wizard101.com'


def label(control):
    return control.element_info.name.strip().strip('*').strip().rstrip(':').casefold()


class UnsafeLoginState(Exception):
    pass


class DocumentUrlUnavailable(UnsafeLoginState):
    pass


class DocumentOriginMismatch(UnsafeLoginState):
    pass


class DocumentAncestorUnavailable(UnsafeLoginState):
    pass


class DocumentNotFound(UnsafeLoginState):
    pass


class DocumentUrlMalformed(UnsafeLoginState):
    pass


class ChromeLogin:
    SIGN_IN_WAIT_SECONDS = 120

    def __init__(self, window, foreground_matches, sleep=time.sleep):
        self.window = window
        self.foreground_matches = foreground_matches
        self.sleep = sleep
        self.stage = "not_started"

    def document(self, control):
        for _ in range(32):
            try:
                role = control.element_info.control_type
            except Exception:
                raise DocumentAncestorUnavailable() from None
            if role == 'Document':
                try:
                    url = control.iface_value.CurrentValue
                except Exception:
                    raise DocumentUrlUnavailable() from None
                try:
                    valid = isinstance(url, str) and trusted_url(url)
                except Exception:
                    raise DocumentUrlMalformed() from None
                if not isinstance(url, str):
                    raise DocumentUrlMalformed()
                if not valid:
                    raise DocumentOriginMismatch()
                return control
            try:
                control = control.parent()
            except Exception:
                raise DocumentAncestorUnavailable() from None
            if control is None:
                break
        raise DocumentNotFound()

    def guard(self, control):
        if not self.foreground_matches() or not control.is_visible() or not control.is_enabled():
            raise UnsafeLoginState()
        self.document(control)

    def controls(self):
        if not self.foreground_matches():
            raise UnsafeLoginState()
        controls = []
        self.discovery_counts = dict(visible_edits=0, trusted_edits=0,
                                     visible_documents=0, trusted_documents=0,
                                     document_url_unavailable=0, origin_mismatch=0,
                                     document_ancestor_unavailable=0, document_not_found=0,
                                     document_url_malformed=0, other_document_failure=0)
        for item in self.window.descendants():
            if item.is_visible() and item.is_enabled():
                is_edit = item.element_info.control_type == 'Edit'
                is_document = item.element_info.control_type == 'Document'
                if is_document:
                    self.discovery_counts['visible_documents'] += 1
                if is_edit:
                    self.discovery_counts['visible_edits'] += 1
                try:
                    self.document(item)
                except Exception as error:
                    if is_edit:
                        key = ('document_url_unavailable' if isinstance(error, DocumentUrlUnavailable)
                               else 'origin_mismatch' if isinstance(error, DocumentOriginMismatch)
                               else 'document_ancestor_unavailable' if isinstance(error, DocumentAncestorUnavailable)
                               else 'document_not_found' if isinstance(error, DocumentNotFound)
                               else 'document_url_malformed' if isinstance(error, DocumentUrlMalformed)
                               else 'other_document_failure')
                        self.discovery_counts[key] += 1
                    continue
                if is_edit:
                    self.discovery_counts['trusted_edits'] += 1
                if is_document:
                    self.discovery_counts['trusted_documents'] += 1
                controls.append(item)
        return controls

    def ready_controls(self):
        """Bounded wait for Chrome web accessibility; never use browser toolbar fields."""
        for attempt in range(11):
            controls = self.controls()
            if self.discovery_counts['trusted_documents'] and (
                    self.discovery_counts['trusted_edits'] or any(
                        c.element_info.control_type in ('Button', 'Hyperlink')
                        and label(c) in ('logout', 'log out', 'sign out') for c in controls)):
                return controls
            if attempt < 10:
                self.sleep(0.5)
        return controls

    def signed_in(self, controls, username):
        # Account identity and logout must be positive signals in the SAME document.
        accounts, logouts = set(), set()
        for control in controls:
            if (control.element_info.control_type == 'Text'
                    and control.element_info.name.strip() == username):
                accounts.add(tuple(self.document(control).element_info.runtime_id))
            elif (control.element_info.control_type in ('Button', 'Hyperlink')
                    and label(control) in ('logout', 'log out', 'sign out')):
                logouts.add(tuple(self.document(control).element_info.runtime_id))
        return bool(accounts & logouts)

    def wait_for_sign_in(self, username):
        """Poll the sign-in state while the user finishes signing in."""
        deadline = time.monotonic() + self.SIGN_IN_WAIT_SECONDS
        for _ in range(self.SIGN_IN_WAIT_SECONDS * 2):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.sleep(min(0.5, remaining))
            if not self.foreground_matches():
                continue
            try:
                authenticated = self.signed_in(self.controls(), username)
            except UnsafeLoginState:
                # The tab can navigate or lose focus while the user is signing in.
                continue
            if authenticated and self.foreground_matches():
                return True
        return False

    def ancestors(self, control):
        chain = []
        for _ in range(32):
            if control is None:
                break
            chain.append(control)
            if control.element_info.control_type == 'Document':
                self.document(control)
                return chain
            control = control.parent()
        raise UnsafeLoginState()

    def scoped_submit(self, user, secret, submits):
        identity = lambda c: tuple(c.element_info.runtime_id)
        secret_ancestors = {identity(c) for c in self.ancestors(secret)}
        submit_ancestors = [(c, {identity(a) for a in self.ancestors(c)}) for c in submits]
        for ancestor in self.ancestors(user):
            key = identity(ancestor)
            if key not in secret_ancestors:
                continue
            candidates = [c for c, ancestors in submit_ancestors if key in ancestors]
            return candidates[0] if len(candidates) == 1 else None
        return None

    def guard_form(self, controls, expected_document):
        for control in controls:
            self.guard(control)
            if tuple(self.document(control).element_info.runtime_id) != expected_document:
                raise UnsafeLoginState()

    def enter(self, control, value, password):
        self.guard(control)
        element = control.element_info.element
        if bool(element.CurrentIsPassword) != password or not element.CurrentIsKeyboardFocusable:
            raise UnsafeLoginState()
        pattern = control.iface_value
        if pattern.CurrentIsReadOnly:
            raise UnsafeLoginState()
        element.SetFocus()
        self.guard(control)
        if not element.CurrentHasKeyboardFocus:
            raise UnsafeLoginState()
        # Call the UIA pattern directly: set_edit_text/type_keys can log the value.
        pattern.SetValue(value)

    def run(self, username, password):
        if not username:
            return {'authenticated': False, 'reason': 'missing_local_username'}
        self.stage = "web_accessibility_readiness"
        controls = self.ready_controls()
        self.stage = "existing_account_verification"
        if self.signed_in(controls, username):
            return {'authenticated': True, 'reason': 'existing_verified_session'}
        if not password:
            return {'authenticated': False, 'reason': 'missing_local_password'}
        self.stage = "field_matching"
        edits = [c for c in controls if c.element_info.control_type == 'Edit']
        users = [c for c in edits if label(c) == 'username']
        passwords = [c for c in edits if label(c) == 'password']
        submits = [c for c in controls if c.element_info.control_type in ('Button', 'Hyperlink')
                   and label(c) == 'login']
        if len(users) != 1 or len(passwords) != 1:
            counts = dict(self.discovery_counts, username_matches=len(users), password_matches=len(passwords))
            reason = ('web_accessibility_unavailable' if not counts['trusted_documents']
                      else 'ambiguous_or_unavailable_fields')
            return {'authenticated': False, 'reason': reason, 'discovery_counts': counts}
        user, secret = users[0], passwords[0]
        if self.document(user).element_info.runtime_id != self.document(secret).element_info.runtime_id:
            raise UnsafeLoginState()
        self.stage = "submit_scope"
        submit = self.scoped_submit(user, secret, submits)
        if submit is None:
            return {'authenticated': False, 'reason': 'ambiguous_or_unavailable_submit'}
        # Require all controls in exactly the same trusted document, not sibling frames.
        docs = [self.document(c).element_info.runtime_id for c in (user, secret, submit)]
        if docs[0] != docs[1] or docs[0] != docs[2]:
            raise UnsafeLoginState()
        self.stage = "field_capability_validation"
        # Validate all capabilities before filling either field.
        if bool(user.element_info.element.CurrentIsPassword) or not secret.element_info.element.CurrentIsPassword:
            raise UnsafeLoginState()
        if user.iface_value.CurrentIsReadOnly or secret.iface_value.CurrentIsReadOnly:
            raise UnsafeLoginState()
        self.stage = "submit_capability_validation"
        invoke = submit.iface_invoke
        expected_document = tuple(docs[0])
        self.guard_form((user, secret, submit), expected_document)
        self.stage = "username_entry"
        self.enter(user, username, False)
        self.guard_form((user, secret, submit), expected_document)
        self.stage = "password_entry"
        self.enter(secret, password, True)
        self.guard_form((user, secret, submit), expected_document)
        self.stage = "submit_invocation"
        invoke.Invoke()
        self.stage = "sign_in_verification"
        if self.wait_for_sign_in(username):
            return {'authenticated': True, 'reason': 'verified_account_and_logout'}
        return {'authenticated': False, 'reason': 'sign_in_unconfirmed'}


def try_auto_login(username, password):
    """Return only non-secret status. Never propagate provider exception strings."""
    stage = "foreground_check"
    login = None
    try:
        if sys.platform != 'win32' or not is_chrome_foreground():
            return {'authenticated': False, 'reason': 'chrome_not_foreground'}
        stage = "accessibility_import"
        import ctypes
        from ctypes import wintypes
        from pywinauto import Desktop
        stage = "window_binding"
        user32 = ctypes.WinDLL('user32', use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
        handle = user32.GetForegroundWindow()
        window = Desktop(backend='uia').window(handle=handle).wrapper_object()
        login = ChromeLogin(window, lambda: is_chrome_foreground() and
                            user32.GetForegroundWindow() == handle)
        return login.run(username, password)
    except Exception as error:
        # Provider strings and arbitrary class names can contain private data.
        # Emit only known categories and stage constants set by this module.
        if isinstance(error, UnsafeLoginState):
            category = "safety_guard"
        elif isinstance(error, ImportError):
            category = "dependency_unavailable"
        elif type(error).__name__ in ("NoPatternInterfaceError", "COMError", "ElementNotAvailable"):
            category = "accessibility_provider"
        elif isinstance(error, (AttributeError, TypeError)):
            category = "accessibility_shape"
        else:
            category = "other_error"
        return {'authenticated': False, 'reason': 'safe_ui_access_unavailable',
                'failure_stage': login.stage if login is not None else stage,
                'error_category': category}
