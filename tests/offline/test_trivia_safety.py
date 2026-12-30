"""Offline tests run actual class methods with all desktop imports excluded.

AST loading prevents importing pyautogui (which opens a display), config (which
loads credentials), or execution trackers (which write history) in this suite.
"""
import ast
from pathlib import Path
import unittest
from unittest.mock import Mock, patch, call, ANY
import yaml
from src.trivia_history import DAILY_LIMIT, HistoryError, Recent
from src.core.action_result import ActionResult
from src.utils.trivia_image_auth import is_trivia_page_url
from src.utils.trivia_matching import normalize_text, find_answer
from src.utils.trivia_reader import Question, ReadError, quiz_url

SOURCE = Path(__file__).resolve().parents[2] / 'src/automation/trivia_automation.py'
tree = ast.parse(SOURCE.read_text())
class_node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'TriviaAutomation')
module = ast.Module(body=[class_node], type_ignores=[])
namespace = dict(credentials=Mock(return_value=('tester','dummy')), AccountError=RuntimeError, chrome_handle=Mock(return_value=777), wait_for_session=Mock(return_value='unconfirmed'),
                 wait_for_login_window=lambda handle, **kwargs: handle,
                 try_image_login=Mock(return_value={'authenticated': False, 'reason': 'test'}), config=Mock(), sys=Mock(), AutomationBase=object, ActionResult=ActionResult,
                 is_trivia_page_url=is_trivia_page_url, remember_tab=Mock(return_value=(42,)),
                 finish_reward_tab=Mock(return_value=False),
                 normalize_text=normalize_text, find_answer=find_answer, ReadError=ReadError, quiz_url=quiz_url,
                 logger=Mock(), time=Mock(monotonic=Mock(return_value=100)), os=Mock(environ={}), pyautogui=Mock(), mouse=Mock())
namespace.update(AdblockRecovery=Mock(side_effect=lambda: Mock(recover=Mock(return_value=False),
                                                              restored=False, attempted=False)),
                 DAILY_LIMIT=DAILY_LIMIT, HistoryError=HistoryError, QuizHistory=Mock(
    return_value=Mock(recent=Mock(return_value=Recent()))))
exec(compile(module, str(SOURCE), 'exec'), namespace)
TriviaAutomation = namespace['TriviaAutomation']


class MatchingTests(unittest.TestCase):
    def test_database_has_unique_nonempty_questions_and_answers(self):
        path = SOURCE.parents[2] / 'config/trivia_database.yaml'
        # Inspect the mapping nodes before a dict can hide identical YAML keys.
        def entries(node):
            seen = set()
            for key, value in node.value:
                normalized = normalize_text(key.value)
                self.assertTrue(normalized, key.start_mark)
                self.assertNotIn(normalized, seen, key.start_mark)
                seen.add(normalized)
                yield key.value, value

        root = yaml.compose(path.read_text(encoding='utf-8'), Loader=yaml.SafeLoader)
        for quiz, data in entries(dict(entries(root))['trivias']):
            questions = dict(entries(data))['questions']
            self.assertTrue(questions.value, quiz)
            for question, answer in entries(questions):
                self.assertEqual(answer.tag, 'tag:yaml.org,2002:str', question)
                self.assertTrue(normalize_text(answer.value), question)

    def test_aquila_birdhouse_answer(self):
        path = SOURCE.parents[2] / 'config/trivia_database.yaml'
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
        questions = data['trivias']['pirate101_aquila_trivia']['questions']
        question = "Which type of Bird won’t you find in the Birdhouse of Pain?"
        self.assertEqual(find_answer(questions, question), 'Ebon Stymphalian')

    def test_unicode_and_whitespace(self):
        self.assertEqual(normalize_text('  Wizard’s\n NAME '), "wizard's name")

    def test_no_subset_match(self):
        self.assertIsNone(find_answer({'Which school does NOT heal?': 'Death'}, 'Which school does heal?'))

    def test_empty_never_matches(self):
        self.assertIsNone(find_answer({'': 'oops'}, ''))

    def test_ambiguous_normalized_question(self):
        self.assertIsNone(find_answer({'Question': 'one', ' question ': 'two'}, 'QUESTION'))

    def test_exact_normalized_match(self):
        self.assertEqual(find_answer({'What’s this?': 'A'}, "WHAT'S  THIS?"), 'A')


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.bot = TriviaAutomation.__new__(TriviaAutomation)
        self.bot.quiz_history = None
        self.bot.trivia_database = {'quiz': {'url_path': 'quiz', 'questions': {'question': 'answer'}}}
        self.bot.execution_tracker = Mock()
        self.bot.execution_tracker.start_execution.return_value = {'execution_id': 'test'}
        self.bot._open_chrome = Mock(return_value=ActionResult.success_result('open'))
        self.bot._handle_login_if_needed = Mock(return_value=ActionResult.success_result('login'))
        self.bot._interact_with_element = Mock(return_value=ActionResult.success_result('ok'))
        self.bot._handle_reward_claiming = Mock(return_value=ActionResult.failure_result('human check'))
        self.read = Mock(side_effect=lambda r, q, prev, n, selected=None: (
            Question(f'q{n}', (), (100, 100), (n, 200, n+100, 240) if selected else (),
                     "get my results!" if n == 12 else "next question!"), 2, 10, 130))
        self.click = Mock(side_effect=lambda x, y, guard, **kwargs: guard())
        self.reader = Mock()
        mocks = patch.dict(namespace, ChromeQuiz=self.reader, wait_for_question=self.read,
                           mouse=Mock(click=self.click), chrome_handle=Mock(return_value=777))
        mocks.start()
        self.addCleanup(mocks.stop)

    def test_regular_run_reads_all_questions_and_only_records_confirmed_rewards(self):
        self.bot.quiz_history = Mock()
        self.bot.quiz_history.recent.return_value = Recent(10)
        self.bot.trivia_window = 777
        self.bot.trivia_database = {str(i): {"url_path": str(i), "questions": {"q": "a"}} for i in range(10)}
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result('nav'))
        self.bot._handle_reward_claiming.return_value = ActionResult.success_result("reward")
        self.assertTrue(self.bot.execute().success)
        self.assertEqual(self.read.call_count, 240)
        self.assertEqual(self.click.call_count, 240)
        for c in self.click.call_args_list:
            self.assertEqual(c.kwargs, dict(guard=ANY, delay=0, speed=2.0, pause_after=False))
        self.assertEqual([c.args for c in self.click.call_args_list[1::2]],
                         [(n+50, 220) for n in range(1, 13)] * 10)
        self.assertEqual(self.reader.return_value.verify_target.call_count, 120)
        self.assertEqual(self.reader.return_value.verify_submit.call_count, 120)
        self.assertEqual(self.read.call_args_list[1].kwargs['selected'].text, 'q1')
        self.assertEqual(self.read.call_args_list[2].args[2], 'q1')
        self.assertIsNone(self.read.call_args_list[24].args[2])
        self.assertEqual(self.bot._handle_reward_claiming.call_count, 10)
        self.assertEqual(self.bot.quiz_history.record.call_args_list, [call(str(i)) for i in range(10)])
        clicks = [c.args[0] for c in self.bot._interact_with_element.call_args_list
                  if c.kwargs['action'] == 'click']
        self.assertEqual(clicks, [])

    def test_site_limit_stops_after_recording_even_before_local_ten(self):
        self.bot.trivia_window = 777
        self.bot.trivia_tab_id = (42,)
        self.bot.trivia_database = {"one": {"url_path": "one"}, "two": {"url_path": "two"}}
        self.bot.quiz_history = Mock()
        self.bot.quiz_history.recent.return_value = Recent(2)
        self.bot._find_and_complete_single_trivia = Mock(return_value=ActionResult.success_result(
            "verified", data={"trivia_name": "one"}))
        def finish(*args):
            self.bot.quiz_history.record.assert_called_once_with("one")
            return True
        with patch.dict(namespace, finish_reward_tab=Mock(side_effect=finish)):
            self.assertTrue(self.bot.execute().success)
            namespace["finish_reward_tab"].assert_called_once_with(777, (42,), {"url_path": "one"})
        self.bot._find_and_complete_single_trivia.assert_called_once()

    def test_results_after_eight_remaining_questions_starts_one_claim(self):
        def read(reader, questions, previous, n, selected=None):
            button = "get my results!" if n == 8 else "next question!"
            return Question(f'q{n}', (), (1, 2), (10, 20, 50, 60), button), 1, 0, 0
        self.read.side_effect = read
        self.bot._handle_reward_claiming.return_value = ActionResult.success_result("confirmed")
        self.assertTrue(self.bot._complete_single_trivia("quiz").success)
        self.assertEqual(self.click.call_count, 16)
        self.assertEqual(self.reader.return_value.verify_submit.call_count, 8)
        self.bot._handle_reward_claiming.assert_called_once()

    def test_checked_last_answer_is_not_toggled_or_reclaimed(self):
        final = Question('q', ('a', 'b', 'c', 'd'), (1, 2), (10, 20, 50, 60), "get my results!", True)
        self.read.side_effect = [(final, 1, 0, 0)] * 2
        self.reader.return_value.verify_submit.side_effect = ReadError("unstable")
        self.assertFalse(self.bot._complete_single_trivia("quiz").success)
        self.click.assert_called_once_with(30, 40, guard=ANY, delay=0, speed=2.0, pause_after=False)
        self.bot._handle_reward_claiming.assert_not_called()

    def test_early_run_only_replaces_history_on_the_first_confirmation(self):
        self.bot.retry_completed = True
        self.bot.trivia_window = 777
        self.bot.trivia_database = dict.fromkeys(("one", "two"))
        self.bot.quiz_history = Mock()
        self.bot.quiz_history.recent.return_value = Recent(2, frozenset(("one", "two")), 9000, 943)
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result("nav"))
        self.bot._complete_single_trivia = lambda name: TriviaAutomation._handle_reward_claiming(self.bot)
        self.assertTrue(self.bot.execute().success)
        self.assertEqual(self.bot.quiz_history.record.call_args_list,
                         [call("one", replace_batch_due=9000), call("two")])
        self.assertEqual(self.bot._navigate_to_trivia.call_count, 2)

    def test_early_run_preserves_history_when_site_says_come_back(self):
        self.bot.retry_completed = True
        self.bot.trivia_window = 777
        self.bot.quiz_history = Mock()
        self.bot.quiz_history.recent.return_value = Recent(1, frozenset({"quiz"}), 9000, 943)
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result("nav"))
        self.bot._handle_reward_claiming = TriviaAutomation._handle_reward_claiming.__get__(self.bot)
        self.bot._interact_with_element.side_effect = lambda key, **kw: (
            ActionResult.failure_result("absent") if key == "CLAIM_REWARD_1"
            else ActionResult.success_result("found"))
        result = self.bot.execute()
        self.assertTrue(result.success)
        self.assertEqual(result.data["completed_trivias"], [])
        self.bot._interact_with_element.assert_called_with("COME_BACK", action="check")
        self.assertEqual(self.bot.quiz_history.method_calls, [call.recent()])
        self.assertEqual(self.bot.execution_tracker.complete_execution.call_args.kwargs["trivia_count"], 0)

    def test_retry_flag_does_not_replay_a_partial_batch(self):
        self.bot.retry_completed = True
        self.bot.trivia_database = dict.fromkeys(("one", "two"))
        self.bot.quiz_history = Mock()
        self.bot.quiz_history.recent.return_value = Recent(2, frozenset({"one"}), 9000, 45)
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result("nav"))
        self.bot._complete_single_trivia = Mock(return_value=ActionResult.success_result("reward"))
        self.assertTrue(self.bot.execute().success)
        self.bot._navigate_to_trivia.assert_called_once_with("two")
        self.bot.quiz_history.record.assert_called_once_with("two")

    def test_rejects_stale_question_without_resubmitting_or_saving(self):
        self.bot.quiz_history = Mock()
        self.bot.quiz_history.recent.return_value = Recent(1)
        self.bot.trivia_window = 777
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result('nav'))
        q1 = (Question('q1', (), (1, 2), (0, 200, 100, 240), "next question!"), 2, 10, 130)
        self.read.side_effect = [q1, q1, ReadError('stale')]
        self.assertFalse(self.bot.execute().success)
        self.assertEqual(self.click.call_count, 2)
        self.reader.return_value.verify_submit.assert_called_once_with(q1[0], 50, 220)
        self.bot._handle_reward_claiming.assert_not_called()
        self.bot.quiz_history.record.assert_not_called()

    def test_switch_after_next_credits_only_the_verified_pending_quiz(self):
        self.bot.trivia_window, self.bot.trivia_tab_id = 777, (42,)
        self.bot.trivia_database = {key: {"url_path": key, "questions": {key: "a"}}
                                    for key in ("done", "first", "second")}
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result("nav"))
        self.bot._handle_reward_claiming.return_value = ActionResult.success_result("ok")
        first = (Question("first", (), (1, 2), (0, 200, 100, 240), "next question!"), 1, 0, 0)
        second = (Question("second", (), (3, 4), (0, 200, 100, 240), "get my results!"), 1, 0, 0)
        self.read.side_effect = [first, first, ReadError("page"), second, second]
        identify = Mock(return_value="second")
        with patch.dict(namespace, pending_quiz=identify):
            result = self.bot._find_and_complete_single_trivia({"done"}, set())
        self.assertEqual(result.data, {"trivia_name": "second"})
        self.assertEqual(set(identify.call_args.args[2]), {"first", "second"})
        self.assertEqual(self.read.call_args_list[3].args[1:], ({"second": "a"}, None, 1))
        self.bot._navigate_to_trivia.assert_called_once_with("first")
        self.bot._handle_reward_claiming.assert_called_once()

    def test_switch_is_bounded_and_never_retries_submit(self):
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result("nav"))
        q = (Question("q", (), (1, 2), (0, 200, 100, 240), "next question!"), 1, 0, 0)
        self.bot.trivia_database["other"] = {"url_path": "other", "questions": {"q": "a"}}
        identify = Mock(return_value="other")
        self.read.side_effect = [q, q, ReadError("page")]*2
        with patch.dict(namespace, pending_quiz=identify):
            self.assertFalse(self.bot._find_and_complete_single_trivia(set(), set()).success)
            identify.assert_called_once()
            self.read.side_effect = [q, q, q, q]
            self.reader.return_value.verify_submit.side_effect = [None, ReadError("page")]
            self.assertFalse(self.bot._find_and_complete_single_trivia(set(), set()).success)
            identify.assert_called_once()
        self.bot._handle_reward_claiming.assert_not_called()

    def test_changed_address_stops_before_selecting(self):
        self.read.side_effect = ReadError("page")
        result = self.bot._complete_single_trivia("quiz")
        self.assertFalse(result.success)
        self.assertIn("(page)", result.message)
        self.click.assert_not_called()
        self.bot._interact_with_element.assert_not_called()
        self.bot._handle_reward_claiming.assert_not_called()

    def test_failed_open_is_finalized(self):
        self.bot._open_chrome.return_value = ActionResult.failure_result('no browser')
        self.assertFalse(self.bot.execute().success)
        self.assertFalse(self.bot.execution_tracker.complete_execution.call_args.kwargs['success'])
        self.bot.execution_tracker.complete_execution.assert_called_once()

    def test_quiz_failure_not_success(self):
        self.bot._find_and_complete_single_trivia = Mock(return_value=ActionResult.failure_result('challenge'))
        self.assertFalse(self.bot.execute().success)
        self.assertFalse(self.bot.execution_tracker.complete_execution.call_args.kwargs['success'])

    def test_missing_result_data_stops(self):
        self.bot._find_and_complete_single_trivia = Mock(return_value=ActionResult.success_result('unknown'))
        self.assertFalse(self.bot.execute().success)

    def test_exception_finalizes_once(self):
        self.bot._open_chrome.side_effect = RuntimeError('secret should not appear')
        result = self.bot.execute()
        self.assertNotIn('secret', result.message)
        self.bot.execution_tracker.complete_execution.assert_called_once()

    def test_missing_answer_never_submits(self):
        self.bot.trivia_database = {}
        self.assertFalse(self.bot._complete_single_trivia('quiz').success)
        self.bot._interact_with_element.assert_not_called()

    def test_missing_choice_never_submits(self):
        self.read.side_effect = ReadError('missing')
        self.assertFalse(self.bot._complete_single_trivia('quiz').success)
        self.bot._interact_with_element.assert_not_called()

    def test_changed_target_stops_before_submission(self):
        self.reader.return_value.verify_target.side_effect = ReadError("unstable")
        self.assertFalse(self.bot._complete_single_trivia('quiz').success)
        self.bot._interact_with_element.assert_not_called()
        self.bot._handle_reward_claiming.assert_not_called()

    def test_early_click_never_repeated_when_late_choices_are_ambiguous(self):
        early = Question('q1', ('answer',), (1, 2), (), '')
        self.read.side_effect = [(early, 1, 10, 10), ReadError('ambiguous')]
        result = self.bot._complete_single_trivia('quiz')
        self.assertFalse(result.success)
        self.assertIn('ambiguous', result.message)
        self.click.assert_called_once_with(1, 2, guard=ANY, delay=0, speed=2.0, pause_after=False)
        self.bot._interact_with_element.assert_not_called()
        self.bot._handle_reward_claiming.assert_not_called()

    def test_reward_failure_propagates(self):
        self.assertFalse(self.bot._complete_single_trivia('quiz').success)
        self.bot._handle_reward_claiming.assert_called_once()

    def test_reward_timeout_needs_human(self):
        self.bot.confirm_reward = Mock(return_value=None)
        self.bot._interact_with_element.side_effect = [ActionResult.success_result('a'),
            ActionResult.success_result('b')] + [ActionResult.failure_result('absent')] * 10
        result = TriviaAutomation._handle_reward_claiming(self.bot)
        self.assertFalse(result.success)
        self.assertTrue(result.data['needs_human'])
        self.bot.confirm_reward.assert_called_once()

    def test_delayed_return_after_captcha_never_repeats_claim(self):
        success = ActionResult.success_result('found')
        self.bot._interact_with_element.side_effect = (
            [success, success] + [ActionResult.failure_result('absent')] * 11 + [success])

        def review(visible):
            self.assertFalse(visible())
            self.assertTrue(visible())
            return 'screen'

        self.bot.confirm_reward = review
        result = TriviaAutomation._handle_reward_claiming(self.bot)
        self.assertTrue(result.success)
        self.assertEqual(result.data['confirmation'], 'screen')
        clicks = [c for c in self.bot._interact_with_element.call_args_list if c.kwargs['action'] == 'click']
        self.assertEqual(clicks, [call('CLAIM_REWARD_1', action='click'), call('CLAIM_REWARD_2', action='click')])

    def test_last_reward_confirmed_by_user_saves_once_and_finishes_batch(self):
        self.bot.trivia_database = dict.fromkeys(str(i) for i in range(10))
        self.bot.quiz_history = Mock()
        self.bot.quiz_history.recent.return_value = Recent(10, frozenset(str(i) for i in range(9)))
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result('nav'))
        self.bot._complete_single_trivia = lambda name: TriviaAutomation._handle_reward_claiming(self.bot)
        self.bot._interact_with_element.side_effect = lambda key, action: (
            ActionResult.failure_result('absent') if key == 'TAKE_ANOTHER_QUIZ'
            else ActionResult.success_result('found'))

        def review(visible):
            self.bot.quiz_history.record.assert_not_called()
            return 'manual'

        self.bot.confirm_reward = review
        self.assertTrue(self.bot.execute().success)
        self.bot.quiz_history.record.assert_called_once_with('9')
        summary = self.bot.execution_tracker.complete_execution.call_args.kwargs
        self.assertTrue(summary['success'])
        self.assertEqual(summary['execution_summary']['previously_completed'], 9)
        self.assertEqual(summary['trivia_count'], 1)

    def test_missing_claim_never_offers_manual_credit(self):
        self.bot.confirm_reward = Mock()
        self.bot._interact_with_element.side_effect = [
            ActionResult.success_result('first'), ActionResult.failure_result('missing')]
        self.assertFalse(TriviaAutomation._handle_reward_claiming(self.bot).success)
        self.bot.confirm_reward.assert_not_called()

    def test_away_from_original_chrome_no_display_check_or_navigation(self):
        self.bot.trivia_window = 123
        self.bot.confirm_reward = Mock(return_value=None)
        self.bot._navigate_to_trivia = Mock()
        self.assertIsNone(self.bot._reward_confirmation())
        self.bot._interact_with_element.assert_not_called()
        self.assertFalse(self.bot._find_and_complete_single_trivia(set(), set()).success)
        self.bot._navigate_to_trivia.assert_not_called()

    def test_question_twelve_looks_for_reward_instead_of_button_edge(self):
        self.bot._handle_reward_claiming = TriviaAutomation._handle_reward_claiming.__get__(self.bot)
        self.assertTrue(self.bot._complete_single_trivia('quiz').success)
        self.assertEqual([c.args[0].button_name for c in self.reader.return_value.verify_submit.call_args_list],
                         ["next question!"] * 11 + ["get my results!"])
        self.assertEqual(self.bot._interact_with_element.call_args_list, [
            call('CLAIM_REWARD_1', action='click'), call('CLAIM_REWARD_2', action='click'),
            call('TAKE_ANOTHER_QUIZ', action='check')])

    def test_changed_submit_button_stops_without_retry_or_reward(self):
        self.reader.return_value.verify_submit.side_effect = ReadError("unstable")
        result = self.bot._complete_single_trivia('quiz')
        self.assertFalse(result.success)
        self.assertIn("(unstable)", result.message)
        self.reader.return_value.verify_submit.assert_called_once()
        self.assertEqual(self.click.call_count, 2)
        self.bot._interact_with_element.assert_not_called()
        self.bot._handle_reward_claiming.assert_not_called()

    def test_persists_only_new_confirmations_before_later_failure(self):
        self.bot.trivia_database = dict.fromkeys(['old', 'next', 'last'])
        self.bot.quiz_history = Mock()
        self.bot.quiz_history.recent.return_value = Recent(3, frozenset({'old'}))
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result('nav'))
        self.bot._complete_single_trivia = Mock(side_effect=[
            ActionResult.success_result('reward'), ActionResult.failure_result('no reward')])
        with patch.object(namespace['time'], 'monotonic', side_effect=[100, 140, 160]), \
                patch.dict(namespace['os'].environ, W101_TRIVIA_STARTED='95'):
            self.assertFalse(self.bot.execute().success)
        self.assertEqual(self.bot.quiz_history.record_time.call_args_list, [call('test', 45), call('test', 65)])
        self.assertEqual(self.bot._navigate_to_trivia.call_args_list, [call('next'), call('last')])
        self.bot.quiz_history.record.assert_called_once_with('next')
        self.assertEqual(self.bot.execution_tracker.complete_execution.call_args.kwargs['trivia_count'], 1)

    def test_reward_ui_not_balance_proof(self):
        result = TriviaAutomation._handle_reward_claiming(self.bot)
        self.assertTrue(result.success)
        self.assertFalse(result.data['reward_balance_verified'])

    def test_missing_banner_not_completed(self):
        self.bot._navigate_to_trivia = Mock(return_value=ActionResult.success_result('nav'))
        self.bot._interact_with_element.return_value = ActionResult.failure_result('missing')
        skipped = set()
        result = self.bot._find_and_complete_single_trivia(set(), skipped)
        self.assertFalse(result.success)
        self.assertTrue(result.data['needs_human'])
        self.assertEqual(skipped, set())

    def test_auth_logging_has_no_password_fragment(self):
        source = SOURCE.read_text()
        self.assertNotIn('password[:', source)
        self.assertNotIn('len(password)', source)

if __name__ == '__main__':
    unittest.main()

class AuthenticationAndInterruptTests(unittest.TestCase):
    setUp = WorkflowTests.setUp
    def test_manual_fallback_cannot_type_credentials(self):
        namespace['pyautogui'].reset_mock()
        namespace['mouse'].reset_mock()
        namespace['sys'].stdin.isatty.return_value = False
        result = TriviaAutomation._handle_login_if_needed(self.bot)
        self.assertFalse(result.success)
        self.assertFalse(result.data['authenticated'])
        self.assertEqual(namespace['pyautogui'].mock_calls, [])
        self.assertEqual(namespace['mouse'].mock_calls, [])
        self.assertFalse(hasattr(TriviaAutomation, '_enter_password'))

    def test_interrupt_persisted_as_failure(self):
        self.bot._find_and_complete_single_trivia = Mock(side_effect=KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            self.bot.execute()
        self.assertFalse(self.bot.execution_tracker.complete_execution.call_args.kwargs['success'])


class ManualContinuationTests(unittest.TestCase):
    setUp = WorkflowTests.setUp
    def test_restore_bubble_is_resolved_before_account_access(self):
        auth = Mock(return_value={'reason': 'verified'})
        credentials = Mock(return_value=('tester', 'dummy'))
        def resolve(handle, *, initial):
            self.assertTrue(initial)
            self.assertEqual(handle, 777)
            credentials.assert_not_called()
            return 812
        with patch.dict(namespace, wait_for_login_window=resolve, try_image_login=auth,
                        credentials=credentials):
            self.assertTrue(TriviaAutomation._handle_login_if_needed(self.bot).success)
        self.assertEqual(self.bot.trivia_window, 812)
        self.assertEqual(auth.call_args.args[-1], 812)

    def test_unresolved_restore_prompt_never_loads_credentials(self):
        auth, credentials = Mock(), Mock()
        with patch.dict(namespace, wait_for_login_window=Mock(return_value=None),
                        try_image_login=auth, credentials=credentials):
            self.assertFalse(TriviaAutomation._handle_login_if_needed(self.bot).success)
        credentials.assert_not_called()
        auth.assert_not_called()

    def test_waits_for_chrome_before_loading_credentials(self):
        focus = Mock(side_effect=[None, None, 812])
        auth = Mock(return_value={'reason': 'verified'})
        with patch.dict(namespace, chrome_handle=focus, try_image_login=auth):
            result = TriviaAutomation._handle_login_if_needed(self.bot)
        self.assertTrue(result.success)
        self.assertEqual(self.bot.trivia_window, 812)
        self.assertEqual(auth.call_args.args[-1], 812)

    def test_focus_race_before_any_input_only_retries_original_window(self):
        focus = Mock(return_value=812)
        wait = Mock(return_value=812)
        auth = Mock(side_effect=[{'reason': 'chrome_not_foreground'}, {'reason': 'verified'}])
        with patch.dict(namespace, chrome_handle=focus, try_image_login=auth, wait_for_login_window=wait):
            self.assertTrue(TriviaAutomation._handle_login_if_needed(self.bot).success)
        self.assertEqual(wait.call_args_list, [call(812, initial=True), call(812)])
        self.assertEqual([c.args[-1] for c in auth.call_args_list], [812, 812])

    def test_chrome_focus_timeout_sends_nothing(self):
        auth, credentials = Mock(), Mock()
        with patch.dict(namespace, chrome_handle=Mock(return_value=None), credentials=credentials,
                        try_image_login=auth):
            self.assertFalse(TriviaAutomation._handle_login_if_needed(self.bot).success)
        credentials.assert_not_called()
        auth.assert_not_called()

    def test_desktop_manual_mode_skips_credentials_and_still_checks_page(self):
        self.bot.manual_login = True
        self.bot.confirm_login = Mock(return_value=True)
        check = Mock(return_value="wrong_page")
        with patch.dict(namespace, try_image_login=Mock(), wait_for_session=check) as env:
            result = TriviaAutomation._handle_login_if_needed(self.bot)
            env['try_image_login'].assert_not_called()
        self.bot.confirm_login.assert_called_once()
        check.assert_called_once_with(777, None)
        self.assertFalse(result.success)
        self.assertFalse(result.data['authenticated'])

    def test_noninteractive_stops(self):
        namespace['sys'].stdin.isatty.return_value = False
        self.assertFalse(TriviaAutomation._handle_login_if_needed(self.bot).success)

    def test_declined_confirmation_stops(self):
        self.bot.manual_login = True
        namespace['sys'].stdin.isatty.return_value = True
        with patch('builtins.input', return_value='cancel'), patch('builtins.print'):
            self.assertFalse(TriviaAutomation._handle_login_if_needed(self.bot).success)

    def run_login(self, states, reason="image_login_submitted"):
        self.bot._handle_login_if_needed = TriviaAutomation._handle_login_if_needed.__get__(self.bot)
        quiz = self.bot._find_and_complete_single_trivia = Mock(return_value=ActionResult.success_result(
            'Quiz flow confirmed', data={'trivia_name': 'quiz'}))
        self.bot.confirm_login = Mock(side_effect=AssertionError("Unexpected manual sign-in"))
        self.bot.notify_captcha = Mock(side_effect=quiz.assert_not_called)
        auth = Mock(return_value={'authenticated': False, 'reason': reason})
        self.session = Mock(side_effect=states)
        with patch.dict(namespace, try_image_login=auth, wait_for_session=self.session):
            result = self.bot.execute()
        auth.assert_called_once()
        self.bot.confirm_login.assert_not_called()
        return result, quiz

    def test_no_challenge_never_prompts_or_submits_again(self):
        for state in ["unconfirmed", "signed_out", "unavailable", "wrong_page", "verified"]:
            with self.subTest(state=state):
                result, quiz = self.run_login([state])
                self.assertEqual(result.success, state == "verified")
                self.assertEqual(quiz.call_count, int(result.success))
                self.bot.notify_captcha.assert_not_called()
                self.session.assert_called_once_with(777, "tester")

    def test_adblock_before_logo_restarts_landing_check_once(self):
        recovery = Mock(recover=Mock(return_value=True), tab_id=(42,), restored=True, attempted=True)
        self.bot._interact_with_element.side_effect = [
            ActionResult.failure_result("missing"), ActionResult.success_result("logo")]
        with patch.dict(namespace, AdblockRecovery=Mock(return_value=recovery)):
            result, quiz = self.run_login(["verified"])
        self.assertTrue(result.success)
        recovery.recover.assert_called_once_with(777)
        self.assertEqual(self.bot._interact_with_element.call_count, 2)
        quiz.assert_called_once()

    def test_adblock_after_submit_rechecks_session_without_repeating_login(self):
        recovery = Mock(recover=Mock(return_value=True), restored=False, attempted=False)
        with patch.dict(namespace, AdblockRecovery=Mock(return_value=recovery)):
            result, quiz = self.run_login(["wrong_page", "verified"])
        self.assertTrue(result.success)
        self.assertEqual(recovery.tab_id, (42,))
        recovery.recover.assert_called_once_with(777)
        self.assertEqual(self.session.call_args_list, [call(777, "tester")]*2)
        quiz.assert_called_once()

    def test_tab_change_after_recovery_blocks_quiz_navigation(self):
        recovery = Mock(tab_id=(42,), restored=True, attempted=True)
        with patch.dict(namespace, AdblockRecovery=Mock(return_value=recovery),
                        remember_tab=Mock(side_effect=[(42,), (43,)])):
            result, quiz = self.run_login(["verified"])
        self.assertFalse(result.success)
        quiz.assert_not_called()

    def test_password_or_form_failure_is_not_a_captcha(self):
        result, quiz = self.run_login([], reason="image_login_stopped")
        self.assertFalse(result.success)
        self.bot.notify_captcha.assert_not_called()
        self.session.assert_not_called()
        quiz.assert_not_called()

    def test_captcha_waits_until_verified(self):
        result, quiz = self.run_login(["captcha", "verified"])
        self.assertTrue(result.success)
        self.bot.notify_captcha.assert_called_once()
        self.session.assert_called_with(777, "tester", allow_submit=True)
        quiz.assert_called_once()

    def test_unverified_after_challenge_never_starts_quiz(self):
        for state in ["wrong_page", "signed_out", "unavailable", "captcha", "unconfirmed"]:
            result, quiz = self.run_login(["captcha", state])
            self.assertFalse(result.success)
            self.bot.notify_captcha.assert_called_once()
            quiz.assert_not_called()

    def test_manual_account_verified(self):
        self.bot.manual_login = True
        self.bot.confirm_login = Mock(return_value=True)
        with patch.dict(namespace, wait_for_session=Mock(return_value="verified")):
            result = TriviaAutomation._handle_login_if_needed(self.bot)
        self.assertTrue(result.success)
        self.assertEqual(result.data['authentication_source'], 'operator_confirmation')


class ForegroundURLTests(unittest.TestCase):
    def check_url(self, url):
        return is_trivia_page_url(url)

    def test_exact_trivia_url(self):
        self.assertTrue(self.check_url('https://www.wizard101.com/game/trivia'))

    def test_wrong_origin_and_lookalikes(self):
        for url in ['http://www.wizard101.com/game/trivia',
                    'https://www.wizard101.com.evil.test/game/trivia',
                    'https://www.wizard101.com@evil.test/game/trivia',
                    'https://www.wizard101.com/game/trivia?token=secret', '', 'terminal text']:
            with self.subTest(url=url):
                self.assertFalse(self.check_url(url))


class ForegroundGuardTests(unittest.TestCase):
    def test_quiz_does_not_use_clipboard_or_fixed_positions(self):
        self.assertNotIn("pyperclip", SOURCE.read_text())
        self.assertNotIn("ANSWER_POSITIONS", SOURCE.read_text())

    def test_nonwindows_fails_closed(self):
        from src.utils.foreground_browser import is_chrome_foreground
        with patch('src.utils.foreground_browser.sys.platform', 'linux'):
            self.assertFalse(is_chrome_foreground())
