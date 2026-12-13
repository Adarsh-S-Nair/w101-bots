"""Shared Wizard101 sign-in for browser and game bots."""
import os
from pathlib import Path

# Keep both original storage keys so existing accounts and removals carry over.
TARGET = "W101 Bot Launcher/Trivia"


class AccountError(Exception):
    """Only fixed, display-safe messages leave the credential provider."""


def _provider():
    try:
        import win32cred
        return win32cred
    except ImportError:
        raise AccountError("Windows Credential Manager requires pywin32.") from None


def _marker():
    # A nonsecret switch outside the synced project prevents a deleted account
    # from falling back to an older .env password on this PC.
    if not os.environ.get("LOCALAPPDATA"):
        raise AccountError("Windows user storage is unavailable.")
    return Path(os.environ["LOCALAPPDATA"]) / "W101 Bot Launcher" / "trivia-managed"


def _read():
    store = _provider()
    try:
        return store.CredRead(TARGET, store.CRED_TYPE_GENERIC, 0)
    except Exception as exc:
        if getattr(exc, "winerror", None) == 1168:  # ERROR_NOT_FOUND
            return None
        raise AccountError("Windows couldn’t read the saved account.") from None


def account_name():
    record = _read()
    if record is not None:
        return record["UserName"]
    return "" if _marker().exists() else None


def credentials(legacy):
    """Resolve both fields together in the worker, never via launcher arguments."""
    record = _read()
    if record is None:
        if _marker().exists():
            raise AccountError("Wizard101 account unavailable. Open Settings to add one.")
        return legacy.USERNAME, legacy.PASSWORD
    try:
        return record["UserName"], record["CredentialBlob"].decode("utf-16-le")
    except (KeyError, AttributeError, UnicodeError):
        raise AccountError("Save the account again in Settings.") from None


def save_account(username, password):
    username = username.strip()
    if not username or not password:
        raise AccountError("Enter both a username and a password.")
    if len(username) > 256 or len(password) > 512 or not (username + password).isprintable():
        raise AccountError("Check the length and characters in both fields.")
    store = _provider()
    marker = _marker()
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        store.CredWrite({
            "Type": store.CRED_TYPE_GENERIC,
            "TargetName": TARGET,
            "UserName": username,
            # pywin32 encodes text on write and returns UTF-16 bytes on read.
            "CredentialBlob": password,
            "Persist": store.CRED_PERSIST_LOCAL_MACHINE,
        }, 0)
        marker.touch()
    except Exception:
        raise AccountError("Windows couldn’t finish saving. Reopen Settings to check.") from None


def remove_account():
    store = _provider()
    try:
        marker = _marker()
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
        store.CredDelete(TARGET, store.CRED_TYPE_GENERIC, 0)
    except Exception as exc:
        if getattr(exc, "winerror", None) != 1168:
            raise AccountError("Windows couldn’t remove the saved account.") from None
