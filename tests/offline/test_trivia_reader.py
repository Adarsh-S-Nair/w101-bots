"""Trivia reader tests using synthetic Chrome accessibility snapshots."""
from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import yaml

from src.launcher_activity import parse_event
from src.utils.trivia_reader import (ChromeQuiz, Node, ReadError, check_selection,
                                     match_question, wait_for_question)


def group():
    nodes = [Node("Text", "which one?", (0, 0, 400, 40), True)]
    for i, name in enumerate(("red", "green", "blue", "yellow")):
        x, y = 10 + 200 * (i % 2), 60 + 60 * (i // 2)
        nodes.append(Node("Hyperlink", "", (x, y, x + 20, y + 20), True, "largecheckbox"))
        nodes.append(Node("Text", name, (x + 30, y, x + 130, y + 35), True))
    nodes.append(Node("Button", "next question!", (100, 200, 260, 240), True))
    return nodes


QUESTIONS = {"Which one?": "Blue"}


class ReaderTests(unittest.TestCase):
    def test_plano_charity_broken_apostrophe_from_chrome(self):
        path = Path(__file__).resolve().parents[2] / "config/trivia_database.yaml"
        questions = yaml.safe_load(path.read_text(encoding="utf-8"))["trivias"]["kingsisle_trivia"]["questions"]
        nodes = group()
        nodes[0] = replace(nodes[0], name="which plano charity has kingsisle donated to?")
        choices = ("arboretum and botanical society", "children\ufffds medical center at legacy in plano",
                   "boys and girls club", "aspca")
        for i, name in enumerate(choices):
            nodes[2*i+2] = replace(nodes[2*i+2], name=name)
        early = match_question(nodes[:5], questions, None, 5, revealing=True)
        self.assertEqual(early.target, nodes[3].center)
        match = match_question(nodes, questions, None, 5, revealing=True)
        self.assertEqual(match.target, nodes[3].center)
        self.assertEqual(match.choices, choices)
        nodes[3] = replace(nodes[3], classes="largecheckboxselected")
        confirmed = match_question(nodes, questions, None, 5, selected=match)
        check_selection(nodes, confirmed, *confirmed.button_center)
        nodes[4] = replace(nodes[4], name=choices[1].replace("\ufffd", "'"))
        with self.assertRaisesRegex(ReadError, "unstable"):
            check_selection(nodes, confirmed, *confirmed.button_center)

    def test_replacement_character_cannot_mask_another_letter_or_duplicate(self):
        nodes = group()
        nodes[6] = replace(nodes[6], name="bl\ufffde")
        with self.assertRaisesRegex(ReadError, "missing"):
            match_question(nodes, QUESTIONS, None, 1, revealing=True)
        nodes[4] = replace(nodes[4], name="wizard\ufffds")
        nodes[6] = replace(nodes[6], name="wizard's")
        with self.assertRaisesRegex(ReadError, "ambiguous"):
            match_question(nodes, {"Which one?": "wizard's"}, None, 1, revealing=True)

    def test_each_position_matches_on_first_scan_with_that_choice(self):
        full = group()
        for count in range(1, 5):
            with self.subTest(count=count):
                reader = Mock()
                reader.snapshot.side_effect = [full[:1+2*n] for n in range(1, count+1)]
                questions = {"Which one?": full[2*count].name}
                answer, scans, _, _ = wait_for_question(reader, questions, None, 1, sleep=Mock())
                self.assertEqual(scans, count)
                self.assertEqual(answer.target, full[2*count-1].center)
                self.assertEqual(len(answer.choices), count)
                self.assertFalse(answer.button)

    def test_reveal_can_have_a_pending_link_and_disabled_button(self):
        nodes = group()
        partial = nodes[:8] + [replace(nodes[-1], enabled=False)]
        match = match_question(partial, QUESTIONS, None, 1, revealing=True)
        self.assertEqual(match.choices, ('red', 'green', 'blue'))
        with self.assertRaises(ReadError):
            match_question(partial, QUESTIONS, None, 1)
        with self.assertRaisesRegex(ReadError, 'ambiguous'):
            match_question(nodes[:4] + [replace(nodes[4], name='red')], QUESTIONS,
                           None, 1, revealing=True)

    def test_extra_choices_during_glide_are_allowed_but_moved_target_is_not(self):
        nodes = group()
        match = match_question(nodes[:7], QUESTIONS, None, 1, revealing=True)
        reader = ChromeQuiz.__new__(ChromeQuiz)
        reader.guard = Mock()
        reader.handle = 111
        reader.snapshot = Mock(return_value=nodes)
        desktop = Mock()
        hit = desktop.return_value.from_point.return_value
        hit.element_info.control_type = "Hyperlink"
        hit.element_info.class_name = "largecheckbox"
        hit.top_level_parent.return_value.handle = reader.handle
        with patch.dict('sys.modules', pywinauto=Mock(Desktop=desktop)):
            reader.verify_target(match, QUESTIONS, None, 1)
            nodes[5] = replace(nodes[5], rect=(8, 120, 28, 140))
            with self.assertRaisesRegex(ReadError, "unstable"):
                reader.verify_target(match, QUESTIONS, None, 1)

    def test_waits_through_stale_partial_and_provider_errors(self):
        full = group()
        stale = [replace(full[0], name="old")] + full[1:]
        reader = Mock()
        reader.snapshot.side_effect = [stale, full[:5], ReadError("provider"), full[:7]]
        tick = [0.]
        def sleep(seconds):
            tick[0] += seconds
        result, scans, scan_ms, total_ms = wait_for_question(
            reader, QUESTIONS, "old", 2, clock=lambda: tick[0], sleep=sleep)
        self.assertEqual(result.target, (20, 130))
        self.assertEqual((scans, scan_ms, total_ms), (4, 0, 150))

    def test_submit_starts_on_first_enabled_button_with_all_four_and_selection(self):
        full = group()
        early = match_question(full[:7], QUESTIONS, None, 1, revealing=True)
        marked = full.copy()
        marked[5] = replace(marked[5], classes="largecheckboxselected")
        disabled = marked[:-1] + [replace(marked[-1], enabled=False)]
        reader = Mock()
        reader.snapshot.side_effect = [marked[:7], full, marked[:-1], disabled, marked]
        sleep = Mock()
        question, scans, _, _ = wait_for_question(
            reader, QUESTIONS, None, 1, selected=early, sleep=sleep)
        reader.reset_document.assert_not_called()
        self.assertEqual(scans, 5)
        self.assertEqual([c.args for c in sleep.call_args_list], [(.025,)] * 4)
        self.assertEqual(len(question.choices), 4)
        self.assertEqual(question.button_center, (180, 220))
        check_selection(marked, question, *question.button_center)
        moved = marked[:-1] + [replace(marked[-1], rect=(90, 200, 250, 240))]
        with self.assertRaisesRegex(ReadError, "unstable"):
            check_selection(moved, question, *question.button_center)

    def test_button_hit_must_be_visible_enabled_and_in_the_original_window(self):
        nodes = group()
        question = match_question(nodes, QUESTIONS, None, 1)
        nodes[5] = replace(nodes[5], classes="largecheckboxselected")
        reader = ChromeQuiz.__new__(ChromeQuiz)
        reader.guard = Mock()
        reader.handle = 111
        reader.snapshot = Mock(return_value=nodes)
        desktop = Mock()
        hit = desktop.return_value.from_point.return_value
        hit.element_info.control_type = "Button"
        hit.element_info.name = "Next Question!"
        with patch.dict("sys.modules", pywinauto=Mock(Desktop=desktop)):
            for visible, enabled, handle in [(False, True, 111), (True, False, 111),
                                             (True, True, 222), (True, True, 111)]:
                hit.is_visible.return_value = visible
                hit.is_enabled.return_value = enabled
                hit.top_level_parent.return_value.handle = handle
                if visible and enabled and handle == reader.handle:
                    reader.verify_submit(question, *question.button_center)
                    desktop.return_value.from_point.assert_called_with(180, 220)
                else:
                    with self.assertRaisesRegex(ReadError, "unstable"):
                        reader.verify_submit(question, *question.button_center)
            hit.element_info.name = "Claim Your Reward"
            with self.assertRaisesRegex(ReadError, "unstable"):
                reader.verify_submit(question, *question.button_center)

    def test_checked_answer_can_shift_as_later_choices_wrap(self):
        nodes = group()
        early = match_question(nodes[:7], QUESTIONS, None, 1, revealing=True)
        nodes[5] = replace(nodes[5], classes="largecheckboxselected", rect=(10, 140, 30, 160))
        nodes[6] = replace(nodes[6], rect=(40, 140, 140, 175))
        settled = match_question(nodes, QUESTIONS, None, 1, selected=early)
        self.assertNotEqual(early.target, settled.target)
        check_selection(nodes, settled, 150, 220)

    def test_late_duplicate_wrong_selection_or_question_change_blocks_submit(self):
        early = match_question(group()[:7], QUESTIONS, None, 1, revealing=True)
        for change in ("duplicate", "wrong selection", "different question"):
            nodes = group()
            index = 1 if change == "wrong selection" else 5
            nodes[index] = replace(nodes[index], classes="largecheckboxselected")
            if change == "duplicate":
                nodes[8] = replace(nodes[8], name="blue")
            if change == "different question":
                nodes[0] = replace(nodes[0], name="different")
            with self.subTest(change=change), self.assertRaises(ReadError):
                match_question(nodes, QUESTIONS, None, 1, selected=early)

    def test_resumed_quiz_can_reach_results_before_twelve_local_questions(self):
        nodes = group()
        with self.assertRaises(ReadError):
            match_question(nodes, QUESTIONS, None, 12)
        early = match_question(nodes[:7], QUESTIONS, "previous", 8, revealing=True)
        nodes[-1] = replace(nodes[-1], name="get my results!")
        self.assertEqual(match_question(nodes, QUESTIONS, None, 12).target, (20, 130))
        nodes[5] = replace(nodes[5], classes="largecheckboxselected")
        settled = match_question(nodes, QUESTIONS, "previous", 8, selected=early)
        self.assertTrue(settled.final)
        check_selection(nodes, settled, *settled.button_center)
        nodes[-1] = replace(nodes[-1], name="next question!")
        with self.assertRaisesRegex(ReadError, "unstable"):
            check_selection(nodes, settled, *settled.button_center)

    def test_three_choice_explorer_question_and_reopening_checked_next(self):
        path = Path(__file__).resolve().parents[2] / "config/trivia_database.yaml"
        questions = yaml.safe_load(path.read_text(encoding="utf-8"))["trivias"]["pirate101_explorer_trivia"]["questions"]
        full = group()
        nodes = full[:7] + full[-1:]
        nodes[0] = replace(nodes[0], name="who represents skull island on bestia?")
        for i, name in enumerate(("trista farnon", "abigail downton", "bjorn bjornstein")):
            nodes[2*i+2] = replace(nodes[2*i+2], name=name)
        early = match_question(nodes[:3], questions, "previous", 6, revealing=True)
        nodes[1] = replace(nodes[1], classes="largecheckboxselected")
        reader = Mock()
        reader.snapshot.return_value = nodes
        for n, previous in ((6, "previous"), (1, None)):
            if n == 1:
                early, *_ = wait_for_question(reader, questions, previous, n)
                self.assertTrue(early.already_checked)
            verified, scans, *_ = wait_for_question(reader, questions, previous, n,
                                                    selected=early, sleep=Mock())
            self.assertEqual(scans, 1)
            self.assertEqual(verified.target, nodes[1].center)
            self.assertFalse(verified.final)
            check_selection(nodes, verified, *verified.button_center)
        with self.assertRaisesRegex(ReadError, "selection"):
            match_question(nodes, questions, "previous", 6, revealing=True, allow_checked=True)
        for invalid in (nodes[:-1], nodes[-1:], nodes[:-1] + full[7:8] + nodes[-1:],
                        nodes[:-1] + [replace(nodes[-1], enabled=False)]):
            with self.assertRaises(ReadError):
                match_question(invalid, questions, None, 1, revealing=True, allow_checked=True)

    def test_first_enabled_button_is_ready_regardless_of_choice_count(self):
        for count in (1, 2, 3, 4, 5, 8):
            nodes = group()[:3]
            for i in range(1, count):
                y = 60 + 40 * i
                nodes.extend([Node("Hyperlink", "", (10, y, 30, y+20), True, "largecheckbox"),
                              Node("Text", f"choice {i}", (40, y, 130, y+20), True)])
            questions = {"which one?": nodes[-1].name}
            early = match_question(nodes, questions, None, 2, revealing=True)
            nodes[-2] = replace(nodes[-2], classes="largecheckboxselected")
            for button in ("next question!", "get my results!"):
                with self.subTest(count=count, button=button):
                    ready = nodes + [Node("Button", button, (10, 400, 180, 450), True)]
                    reader, sleep = Mock(), Mock()
                    reader.snapshot.return_value = ready
                    verified, scans, *_ = wait_for_question(reader, questions, None, 2,
                                                            selected=early, sleep=sleep)
                    self.assertEqual(scans, 1)
                    sleep.assert_not_called()
                    self.assertEqual(len(verified.choices), count)
                    check_selection(ready, verified, *verified.button_center)
        self.assertEqual(parse_event("Trivia match: visible=8 match_ms=10").code, "quiz.match")

    def test_choice_changes_during_button_glide_block_submission(self):
        full = group()
        early = match_question(full[:7], QUESTIONS, None, 1, revealing=True)
        full[5] = replace(full[5], classes="largecheckboxselected")
        three = full[:7] + full[-1:]
        verified = match_question(full, QUESTIONS, None, 1, selected=early)
        with self.assertRaisesRegex(ReadError, "unstable"):
            match_question(three, QUESTIONS, None, 1, selected=verified)
        short = match_question(three, QUESTIONS, None, 1, selected=early)
        with self.assertRaisesRegex(ReadError, "unstable"):
            check_selection(full, short, *short.button_center)
        wrong = three.copy()
        wrong[3] = replace(wrong[3], classes="largecheckboxselected")
        with self.assertRaisesRegex(ReadError, "selection"):
            check_selection(wrong, short, *short.button_center)

    def test_only_reuse_verified_selection_when_reopening_quiz(self):
        nodes = group()
        nodes[5] = replace(nodes[5], classes="largecheckboxselected")
        nodes[-1] = replace(nodes[-1], name="get my results!")
        reader = Mock()
        reader.snapshot.return_value = nodes
        resumed, *_ = wait_for_question(reader, QUESTIONS, None, 1)
        self.assertTrue(resumed.already_checked)
        self.assertTrue(resumed.final)
        verified, *_ = wait_for_question(reader, QUESTIONS, None, 1, selected=resumed)
        check_selection(nodes, verified, *verified.button_center)
        with self.assertRaisesRegex(ReadError, "selection"):
            match_question(nodes, QUESTIONS, None, 1, revealing=True)
        for i, changed in ((-1, dict(name="claim your reward")), (-1, dict(enabled=False)),
                           (1, dict(classes="largecheckboxselected")), (6, dict(name="orange"))):
            trial = nodes.copy()
            trial[i] = replace(trial[i], **changed)
            with self.subTest(changed=changed), self.assertRaises(ReadError):
                match_question(trial, QUESTIONS, None, 1, revealing=True, allow_checked=True)

    def test_unsafe_states_never_match(self):
        for index, changed in [
            (0, dict(name="unrelated")), (2, dict(name="blue")), (6, dict(name="pink")),
            (5, dict(classes="largecheckboxselected")), (5, dict(enabled=False)),
            (5, dict(rect=(10, 50, 30, 70))), (8, dict(name="")),
            (-1, dict(name="claim your reward")), (-1, dict(enabled=False))
        ]:
            with self.subTest(index=index, changed=changed), self.assertRaises(ReadError):
                nodes = group()
                nodes[index] = replace(nodes[index], **changed)
                match_question(nodes, QUESTIONS, None, 1)

    def test_focus_change_challenge_or_changed_page_aborts_immediately(self):
        for reason in ("window", "challenge", "page"):
            reader = Mock()
            reader.snapshot.side_effect = ReadError(reason)
            with self.assertRaisesRegex(ReadError, reason):
                wait_for_question(reader, QUESTIONS, None, 1)
            reader.snapshot.assert_called_once()

    def test_wrong_url_and_window_do_not_read_content(self):
        reader = ChromeQuiz.__new__(ChromeQuiz)
        reader.handle = 17
        reader.url = "https://www.wizard101.com/quiz/trivia/game/test"
        reader.page = Mock()
        reader.page.iface_value.CurrentValue = reader.url + "?other"
        with patch("src.utils.trivia_reader.chrome_handle", side_effect=[18, 17]):
            with self.assertRaisesRegex(ReadError, "window"):
                reader.snapshot()
            with self.assertRaisesRegex(ReadError, "page"):
                reader.snapshot()
        reader.page.element_info.element.FindAll.assert_not_called()

    def test_transition_reacquires_a_replaced_document_with_the_same_url(self):
        reader = ChromeQuiz.__new__(ChromeQuiz)
        reader.url = "https://www.wizard101.com/quiz/trivia/game/test"
        reader.window = Mock()
        old = reader.page = Mock()
        old.is_visible.return_value = False
        blank, new = Mock(), Mock()
        blank.iface_value.CurrentValue = "about:blank"
        new.iface_value.CurrentValue = reader.url
        reader.window.descendants.side_effect = [[], [blank], [new]]
        def snapshot():
            self.assertIs(reader.document(), new)
            return group()
        reader.snapshot = snapshot
        with patch("src.utils.trivia_reader._top_level", return_value=True):
            result, scans, _, _ = wait_for_question(reader, QUESTIONS, "old", 2, sleep=Mock())
        self.assertEqual(result.text, "which one?")
        self.assertEqual(scans, 3)
        old.is_visible.assert_not_called()
        self.assertIs(reader.page, new)

    def test_obsolete_page_is_discarded_during_a_scan(self):
        reader = ChromeQuiz.__new__(ChromeQuiz)
        reader.page = Mock()
        reader.page.is_visible.return_value = False
        with self.assertRaisesRegex(ReadError, "transition"):
            reader.document()
        self.assertIsNone(reader.page)

    def test_stale_question_times_out(self):
        reader = Mock()
        reader.snapshot.return_value = group()
        with self.assertRaisesRegex(ReadError, "stale"):
            wait_for_question(reader, QUESTIONS, "which one?", 2, timeout=1,
                              clock=iter((0, 0, 0, 1)).__next__, sleep=Mock())

    def test_verifies_exactly_one_selection_and_correct_button(self):
        question = match_question(group(), QUESTIONS, None, 1)
        for indexes in ((), (1,), (3, 5), (5,)):
            nodes = group()
            for i in indexes:
                nodes[i] = replace(nodes[i], classes="largecheckboxselected")
            if indexes == (5,):
                check_selection(nodes, question, 150, 220)
            else:
                with self.assertRaisesRegex(ReadError, "selection"):
                    check_selection(nodes, question, 150, 220)
        with self.assertRaisesRegex(ReadError, "unstable"):
            check_selection(nodes, question, 5, 5)
        nodes[-1] = replace(nodes[-1], name="claim your reward")
        with self.assertRaisesRegex(ReadError, "unstable"):
            check_selection(nodes, question, 150, 220)

    def test_activity_shows_read_and_wait_without_echoing_page_text(self):
        match = parse_event("Trivia match: visible=2 match_ms=1250")
        self.assertEqual(match.code, "quiz.match")
        self.assertIn("1250 ms", match.title)
        self.assertIn("visible when the match appeared · 2", match.detail)
        event = parse_event("Trivia selection: scans=4 scan_ms=11 ready_ms=365")
        self.assertEqual(event.code, "quiz.read")
        self.assertIn("365 ms", event.title)
        self.assertIn("11 ms", event.detail)
        self.assertIn("4 total scans", event.detail)
        event = parse_event("Trivia reader stopped (selection) private text")
        self.assertEqual(event.code, "quiz.reader")
        self.assertNotIn("private", repr(event))
