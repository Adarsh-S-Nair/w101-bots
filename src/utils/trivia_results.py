"""Verify Chrome tabs for Trivia startup and reward collection."""
import logging
import re
import time
from urllib.parse import urlsplit

from src.utils.trivia_matching import normalize_text
from src.utils.trivia_reader import quiz_url
from src.utils.trivia_session import _in_document, _top_level, _window, chrome_handle, trivia_page

logger = logging.getLogger("w101_bot")
_LIMIT = re.compile(r"(?:^|[.!]\s+)you can take (\d+) more quiz(?:zes)? to earn crowns today[!.]?$")


def _tabs(window):
    # Chrome's native tab strip, never an in-page tab or a coordinate.
    return [tab for tab in window.descendants(control_type="TabItem", class_name="Tab")
            if tab.parent().element_info.class_name == "TabContainer"
            and tab.parent().parent().element_info.class_name == "TabStrip"]


def _active_tab(window):
    tabs = [tab for tab in _tabs(window) if tab.iface_selection_item.CurrentIsSelected]
    return tabs[0] if len(tabs) == 1 else None


def _close_button(tab):
    close = [c for c in tab.children() if c.element_info.control_type == "Button"
             and normalize_text(c.element_info.name) == "close"
             and c.is_visible() and c.is_enabled()]
    return close[0] if len(close) == 1 else None


def remember_tab(handle):
    """Pin the tab on the verified trivia landing page before quiz navigation."""
    try:
        if handle and chrome_handle() == handle:
            window = _window(handle)
            tab = _active_tab(window)
            if (tab and trivia_page(window) is not None and tab.iface_selection_item.CurrentIsSelected
                    and chrome_handle() == handle):
                return tuple(tab.element_info.runtime_id)
    except Exception:
        pass  # A missing tab identity disables automatic closing.
    return None


def pending_quiz(handle, tab_id, pending):
    """Identify a configured, unfinished quiz in the original tab after Next."""
    if not handle or not tab_id or chrome_handle() != handle:
        return None
    try:
        window = _window(handle)
        tab = _active_tab(window)
        if not tab or tuple(tab.element_info.runtime_id) != tab_id:
            return None
        pages = [doc for doc in window.descendants(control_type="Document")
                 if doc.is_visible() and _top_level(doc)]
        if len(pages) != 1:
            return None
        address = pages[0].iface_value.CurrentValue.rstrip("/")
        matches = [name for name, quiz in pending.items() if quiz_url(quiz) == address]
        if (len(matches) == 1 and pages[0].is_visible()
                and pages[0].iface_value.CurrentValue.rstrip("/") == address
                and tab.iface_selection_item.CurrentIsSelected and chrome_handle() == handle):
            return matches[0]
    except Exception:
        # UIA can expose private page text in provider exceptions.
        return None


def _update_page(page):
    url = urlsplit(page.iface_value.CurrentValue)
    return (url.scheme == "https" and url.netloc == "adblockplus.org"
            and url.path in ("/whats-new", "/whats-new/"))


class AdblockRecovery:
    """One native tab close per startup. Never dismiss a browser window or use Ctrl+W."""

    def __init__(self):
        self.tab_id = None
        self.attempted = False
        self.restored = False

    def recover(self, handle, sleep=time.sleep):
        if self.attempted or not handle or chrome_handle() != handle:
            return False
        try:
            window = _window(handle)
            tabs = _tabs(window)
            selected = [t for t in tabs if t.iface_selection_item.CurrentIsSelected]
            if len(selected) != 1:
                return False
            ad = selected[0]
            # If the update arrived before the logo, the background tab has
            # only its native title. Require its exact URL after the close.
            others = [t for t in tabs if t is not ad]
            if self.tab_id:
                trivia = [t for t in others if tuple(t.element_info.runtime_id) == self.tab_id]
            else:
                trivia = [t for t in others if t.element_info.name.startswith("Check Out FREE Trivia Games")]
            if len(trivia) != 1:
                return False
            original = trivia[0]
            identity = tuple(original.element_info.runtime_id)
            ad_id = tuple(ad.element_info.runtime_id)
            if not identity or not ad_id or identity == ad_id:
                return False
            pages = [doc for doc in window.descendants(control_type="Document")
                     if doc.is_visible() and _top_level(doc)]
            if len(pages) != 1 or not _update_page(pages[0]):
                return False
            close = _close_button(ad)
            if close is None:
                return False
            invoke = close.iface_invoke
            if (not original.is_visible() or original.iface_selection_item.CurrentIsSelected
                    or not pages[0].is_visible() or not _update_page(pages[0])
                    or not ad.iface_selection_item.CurrentIsSelected
                    or tuple(ad.element_info.runtime_id) != ad_id or chrome_handle() != handle):
                return False
            # Invocation can succeed even when the provider reports an error.
            self.attempted = True
            invoke.Invoke()
            logger.info("Closed Adblock Plus update tab during Trivia startup")
            for _ in range(15):
                sleep(.2)
                if chrome_handle() != handle:
                    return False
                if remember_tab(handle) == identity:
                    self.tab_id = identity
                    self.restored = True
                    logger.info("Original Trivia tab verified, resuming startup")
                    return True
        except Exception:
            # Provider errors can contain page text or URLs with tracking data.
            logger.warning("Could not verify Adblock Plus tab recovery")
        return False


def remaining_quizzes(document):
    """Read only the result containing the visible Take Another Quiz link."""
    links = [link for link in document.descendants(control_type="Hyperlink")
             if normalize_text(link.element_info.name).removesuffix("!") == "take another quiz"
             and link.is_visible() and link.is_enabled() and _in_document(link, document)]
    if len(links) != 1:
        return None
    counts = []
    for item in links[0].parent().children():
        if item.element_info.control_type == "Text" and item.is_visible():
            match = _LIMIT.search(normalize_text(item.element_info.name))
            if match:
                counts.append(int(match[1]))
    return counts[0] if len(counts) == 1 else None


def finish_reward_tab(handle, tab_id, quiz):
    """Return whether the site says to stop, independent of close success."""
    exhausted = False
    try:
        if not handle or chrome_handle() != handle:
            return False
        window = _window(handle)
        pages = [doc for doc in window.descendants(control_type="Document")
                 if doc.is_visible() and _top_level(doc)]
        if len(pages) != 1 or pages[0].iface_value.CurrentValue.rstrip("/") != quiz_url(quiz):
            return False
        page = pages[0]
        if remaining_quizzes(page) != 0:
            return False
        exhausted = True
        logger.info("Trivia reward limit reached")
        tab = _active_tab(window)
        if tab_id and tab and tuple(tab.element_info.runtime_id) == tab_id:
            close = _close_button(tab)
            if close is not None:
                invoke = close.iface_invoke
                if (page.is_visible() and page.iface_value.CurrentValue.rstrip("/") == quiz_url(quiz)
                        and tab.iface_selection_item.CurrentIsSelected and chrome_handle() == handle):
                    invoke.Invoke()
                    logger.info("Requested trivia tab close")
                    return True
    except Exception:
        # A disappearing browser must never invalidate a saved reward or
        # expose accessibility text in logs. Never retry a close action.
        if not exhausted:
            logger.warning("Trivia reward limit unreadable")
    if exhausted:
        logger.warning("Skipped trivia tab close")
    return exhausted
