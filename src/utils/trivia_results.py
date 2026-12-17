"""Check the site's reward limit and close only the run's verified Chrome tab."""
import logging
import re

from src.utils.trivia_matching import normalize_text
from src.utils.trivia_reader import quiz_url
from src.utils.trivia_session import _in_document, _top_level, _window, chrome_handle, trivia_page

logger = logging.getLogger("w101_bot")
_LIMIT = re.compile(r"(?:^|[.!]\s+)you can take (\d+) more quiz(?:zes)? to earn crowns today[!.]?$")


def _active_tab(window):
    # Chrome's native tab strip, never an in-page tab or a coordinate.
    tabs = [tab for tab in window.descendants(control_type="TabItem", class_name="Tab")
            if tab.parent().element_info.class_name == "TabContainer"
            and tab.parent().parent().element_info.class_name == "TabStrip"
            and tab.iface_selection_item.CurrentIsSelected]
    return tabs[0] if len(tabs) == 1 else None


def remember_tab(handle):
    """Pin the tab on the verified trivia landing page before quiz navigation."""
    try:
        if handle and chrome_handle() == handle:
            window = _window(handle)
            tab = _active_tab(window)
            if tab and trivia_page(window) is not None and chrome_handle() == handle:
                return tuple(tab.element_info.runtime_id)
    except Exception:
        pass  # A missing tab identity disables automatic closing.
    return None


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
            close = [c for c in tab.children() if c.element_info.control_type == "Button"
                     and normalize_text(c.element_info.name) == "close"
                     and c.is_visible() and c.is_enabled()]
            if len(close) == 1:
                invoke = close[0].iface_invoke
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
