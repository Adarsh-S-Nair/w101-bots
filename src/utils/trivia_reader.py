"""Read-only Windows accessibility snapshots for the trivia reader."""
from dataclasses import dataclass
import re
import time

from src.utils.trivia_matching import find_answer, normalize_text
from src.utils.trivia_session import CHALLENGE_TEXT, _top_level, _window, chrome_handle


class ReadError(Exception):
    """A short diagnostic code. Never forward browser text or COM messages."""


def _center(rect):
    left, top, right, bottom = rect
    return (left + right) // 2, (top + bottom) // 2


@dataclass(frozen=True)
class Node:
    role: str
    name: str
    rect: tuple
    enabled: bool
    classes: str = ""

    @property
    def center(self):
        return _center(self.rect)


def quiz_url(quiz):
    return "https://www.wizard101.com/quiz/trivia/game/" + quiz["url_path"]


@dataclass(frozen=True)
class Question:
    text: str
    choices: tuple
    target: tuple
    button: tuple
    button_name: str
    already_checked: bool = False

    @property
    def final(self):
        return self.button_name.removesuffix("!") == "get my results"

    @property
    def button_center(self):
        if not self.button:
            raise ReadError("incomplete")
        return _center(self.button)


def match_question(nodes, questions, previous, number, *, revealing=False, selected=None,
                   allow_checked=False):
    """Allow a partial set only when aiming. Submission requires the whole group."""
    if not nodes or nodes[0].role != "Text" or not nodes[0].enabled:
        raise ReadError("incomplete")
    question = nodes[0].name
    if not question or question == previous:
        raise ReadError("stale")
    if selected and question != selected.text:
        raise ReadError("unstable")
    # The site can retain answers across attempts. Our counter is only an
    # upper bound on remaining questions, not the site's question number.
    button = nodes[-1] if nodes[-1].role == "Button" else None
    action = button.name.removesuffix("!") if button else ""
    final = action == "get my results"
    if button and not (final or (action == "next question" and number < 12)):
        raise ReadError("incomplete")
    if selected and selected.button and selected.final != final:
        raise ReadError("unstable")
    if not revealing and (not button or not button.enabled):
        raise ReadError("incomplete")
    pairs = nodes[1:-1] if button else nodes[1:]
    labels, targets, marked = [], [], []
    index = 0
    while index < len(pairs):
        link = pairs[index]
        index += 1
        classes = link.classes.split()
        if link.role != "Hyperlink":
            raise ReadError("incomplete")
        if "largecheckboxselected" in classes:
            if not selected and not (allow_checked and number == 1 and previous is None):
                raise ReadError("selection")
            marked.append(link.center)
        elif "largecheckbox" not in classes:
            raise ReadError("incomplete")
        # Chrome can expose the next checkbox before its text fades in.
        if index == len(pairs) or pairs[index].role == "Hyperlink":
            if revealing:
                continue
            raise ReadError("incomplete")
        label = pairs[index]
        index += 1
        if label.role != "Text":
            raise ReadError("incomplete")
        if not label.name or not link.enabled or not label.enabled:
            if revealing:
                continue
            raise ReadError("incomplete")
        if (link.rect[2] > label.rect[0] or link.rect[1] >= label.rect[3]
                or label.rect[1] >= link.rect[3]):
            raise ReadError("incomplete")
        labels.append(label.name)
        targets.append(link.center)
    # The enabled navigation button signals readiness. Every checkbox we
    # actually see must have a label, whatever the number of choices.
    ready = bool(button and button.enabled and labels and len(pairs) == 2 * len(labels))
    if (not revealing or marked) and not ready:
        raise ReadError("incomplete")
    # KingsIsle can display U+FFFD for the apostrophe in "Children's".
    # Only repair a possessive for comparison. Keep the original labels for
    # the submission guard and reject collisions with an intact spelling.
    comparable = [re.sub(r"(?<=[a-z])\ufffd(?=s\b)", "'", label) for label in labels]
    if len(set(comparable)) != len(labels) or len(set(targets)) != len(targets):
        raise ReadError("ambiguous")
    answer = normalize_text(find_answer(questions, question))
    if not answer:
        raise ReadError("unknown")
    if answer not in comparable:
        raise ReadError("missing" if ready else "incomplete")
    position = comparable.index(answer)
    target = targets[position]
    # Revealing other choices can move the checked row. Confirm the exact
    # label again and use the settled position for the final click guard.
    if (selected or marked) and marked != [target]:
        raise ReadError("selection")
    if selected and not set(selected.choices).issubset(labels):
        raise ReadError("unstable")
    if selected and selected.already_checked and tuple(labels) != selected.choices:
        raise ReadError("unstable")
    return Question(question, tuple(labels), target, button.rect if button else (),
                    button.name if button else "", bool(marked))


def check_selection(nodes, question, x, y):
    """Only the intended choice may be marked, on the same question and button."""
    left, top, right, bottom = question.button
    if (not question.choices or len(nodes) != 2 * len(question.choices) + 2
            or nodes[0].role != "Text" or nodes[0].name != question.text
            or tuple(n.name for n in nodes[2:-1:2]) != question.choices
            or any(n.role != "Text" for n in nodes[2:-1:2])
            or nodes[-1].role != "Button" or not all(n.enabled for n in nodes)
            or nodes[-1].name != question.button_name or nodes[-1].rect != question.button
            or not (left <= x < right and top <= y < bottom)):
        raise ReadError("unstable")
    selected = []
    for link in nodes[1:-1:2]:
        classes = link.classes.split()
        if link.role != "Hyperlink":
            raise ReadError("unstable")
        if "largecheckboxselected" in classes:
            selected.append(link.center)
        elif "largecheckbox" not in classes:
            raise ReadError("selection")
    if selected != [question.target]:
        raise ReadError("selection")


def wait_for_question(reader, questions, previous, number, *, selected=None, timeout=12,
                      clock=time.perf_counter, sleep=time.sleep):
    """Start each stroke on the first valid scan. Revalidate on arrival."""
    if selected is None:
        # Next can replace the document without changing the quiz URL.
        reader.reset_document()
    started = clock()
    scans = 0
    reason = "incomplete"
    while clock() - started < timeout:
        scan_start = clock()
        scans += 1
        try:
            current = match_question(
                reader.snapshot(), questions, previous, number, revealing=selected is None,
                selected=selected, allow_checked=selected is None)
        except ReadError as error:
            reason = str(error)
            if reason in ("window", "page", "challenge"):
                raise
        else:
            end = clock()
            return current, scans, round((end - scan_start) * 1000), round((end - started) * 1000)
        sleep(.05 if selected is None else .025)
    raise ReadError(reason)


class ChromeQuiz:
    """Scope every scan to one visible top-level document in the original window."""
    def __init__(self, handle, url):
        from pywinauto.uia_defines import IUIA

        self.handle = handle
        self.url = url
        self.guard()
        self.window = _window(handle)
        self.page = None
        uia = IUIA()
        api, ids = uia.iuia, uia.ui_automation_client
        self.ids = ids
        self.cache = api.CreateCacheRequest()
        for prop in ("ControlType", "Name", "BoundingRectangle", "IsEnabled", "IsOffscreen", "ClassName"):
            self.cache.AddProperty(getattr(ids, "UIA_" + prop + "PropertyId"))
        self.roles = {getattr(ids, "UIA_" + role + "ControlTypeId"): role
                      for role in ("Text", "Hyperlink", "Button", "CheckBox", "Document")}
        self.group = api.CreateAndCondition(
            api.CreatePropertyCondition(ids.UIA_ControlTypePropertyId, ids.UIA_GroupControlTypeId),
            api.CreatePropertyCondition(ids.UIA_ClassNamePropertyId, "darkerparchment_pattern"))
        self.all = api.CreateTrueCondition()

    def guard(self):
        if not self.handle or chrome_handle() != self.handle:
            raise ReadError("window")

    def reset_document(self):
        self.page = None

    def document(self):
        if self.page is None:
            pages = [d for d in self.window.descendants(control_type="Document")
                     if d.is_visible() and _top_level(d)]
            if len(pages) != 1:
                raise ReadError("transition")
            self.page = pages[0]
        if not self.page.is_visible():
            self.reset_document()
            raise ReadError("transition")
        address = self.page.iface_value.CurrentValue
        if not address or address == "about:blank":
            self.reset_document()
            raise ReadError("transition")
        if address.rstrip("/") != self.url:
            raise ReadError("page")
        return self.page

    def snapshot(self):
        self.guard()
        try:
            doc = self.document()
            groups = doc.element_info.element.FindAll(self.ids.TreeScope_Descendants, self.group)
            if groups.Length != 1:
                raise ReadError("incomplete")
            elements = groups.GetElement(0).FindAllBuildCache(
                self.ids.TreeScope_Children, self.all, self.cache)
            nodes = []
            for i in range(elements.Length):
                item = elements.GetElement(i)
                if item.CachedIsOffscreen:
                    continue
                role = self.roles.get(item.CachedControlType, "other")
                name = normalize_text(item.CachedName)
                if any(term in name for term in CHALLENGE_TEXT) or (
                        "captcha" in name and role in ("CheckBox", "Dialog", "Document")):
                    raise ReadError("challenge")
                rect = item.CachedBoundingRectangle
                if rect.right <= rect.left or rect.bottom <= rect.top:
                    continue
                nodes.append(Node(role, name, (rect.left, rect.top, rect.right, rect.bottom),
                                  bool(item.CachedIsEnabled), item.CachedClassName or ""))
            self.guard()
            self.document()
            return nodes
        except ReadError:
            raise
        except Exception:
            self.page = None
            raise ReadError("provider") from None

    def verify_target(self, question, questions, previous, number):
        # Other answers can appear during the glide. Re-match the exact answer
        # and its position without requiring unrelated choices to stay frozen.
        current = match_question(self.snapshot(), questions, previous, number, revealing=True)
        if current.text != question.text or current.target != question.target:
            raise ReadError("unstable")
        from pywinauto import Desktop
        hit = Desktop(backend="uia").from_point(*question.target)
        if (hit.element_info.control_type != "Hyperlink"
                or "largecheckbox" not in hit.element_info.class_name.split()
                or hit.top_level_parent().handle != self.handle):
            raise ReadError("unstable")
        self.guard()

    def verify_submit(self, question, x, y):
        """Confirm the pointer still lands on this question's own button."""
        nodes = self.snapshot()
        check_selection(nodes, question, x, y)
        from pywinauto import Desktop
        hit = Desktop(backend="uia").from_point(x, y)
        if (hit.element_info.control_type != "Button"
                or normalize_text(hit.element_info.name) != nodes[-1].name
                or not hit.is_visible() or not hit.is_enabled()
                or hit.top_level_parent().handle != self.handle):
            raise ReadError("unstable")
        self.guard()
