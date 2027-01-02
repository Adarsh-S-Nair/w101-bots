import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from src.automation import quest_trials as trials
from src.navigation import patrol_body, policy
from src.navigation.camera import FloorCamera
from src.navigation.learned import LearnedNavigator
from src.navigation.local_map import Track
from tests.offline.test_questing import FakeGame, talk_prompt
from tools.train_policy import batch


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.votes = np.zeros((180, 430, 4), np.float32)

    def choose(self, heading, *tracks):
        return policy.decide(self.votes, FloorCamera(), heading, tracks, 0)

    def test_contact_features_do_not_depend_on_species_colors(self):
        patch = np.random.default_rng(21).integers(0, 256, (520, 240, 3), dtype=np.uint8)
        first = patrol_body.contact_features(patch)
        second = patrol_body.contact_features(patch[:, :, ::-1])
        np.testing.assert_allclose(first, second)
        self.assertEqual(first.shape[1], patrol_body.contact_model().getVarCount())

    def test_model_steers_toward_open_goal(self):
        self.assertEqual(self.choose(0)[0], 0)
        for sign in [-1, 1]:
            action, _, _ = self.choose(sign*45)
            self.assertTrue(policy.WALK[action])
            self.assertGreater(sign*policy.YAW[action], 0)

    def test_history_only_changes_the_scores_of_opposing_turns(self):
        def decision(previous):
            return policy.decide(self.votes, FloorCamera(), 0, [], 0, previous_turn=previous,
                                 residual=np.array([0, 0, -.15, 0, 0], np.float32))

        _, unsafe, baseline = decision(0)
        for previous in (-12, 65):
            _, mask, scores = decision(previous)
            np.testing.assert_array_equal(unsafe, mask)
            opposing = previous*policy.YAW < 0
            np.testing.assert_allclose(scores[~opposing], baseline[~opposing])
            self.assertTrue(np.all(scores[opposing] < baseline[opposing]))

    def test_mirrored_patrol_diverts_learned_scores_even_before_guard(self):
        for sign in [-1, 1]:
            action, unsafe, scores = self.choose(0, Track(sign*.55, 1.2, 0, radius=.86))
            self.assertTrue(unsafe[0])
            self.assertFalse(unsafe[action])
            self.assertEqual(action, scores.argmax())
            self.assertLess(sign*policy.YAW[action], 0)

    def test_crossing_velocity_changes_the_decision(self):
        track = Track(1.25, .88, 0, radius=.6)
        self.assertEqual(self.choose(0, track)[0], 0)
        track.vx = -1.5
        action, unsafe, _ = self.choose(0, track)
        self.assertTrue(unsafe[0])
        self.assertFalse(unsafe[action])

    def test_guard_overrides_unsafe_top_score(self):
        scores = np.zeros(36)
        scores[0] = 100
        scores[27] = 1
        with patch.object(policy, "predict", return_value=scores):
            action, unsafe, _ = self.choose(0, Track(.2, .8, 0))
        self.assertTrue(unsafe[policy.WALK].all())
        self.assertFalse(policy.WALK[action])

    def test_unseen_rollouts_reduce_early_contacts(self):
        x, _, failed, progress = batch(np.random.default_rng(10101), 512)
        predicted = policy.predict(x, policy.weights()).argmax(1)
        first = failed[:, :, :4].any(axis=2)
        rows = np.arange(len(x))
        self.assertLess(first[rows, predicted].sum(), first[rows, progress.argmax(1)].sum() / 2)

    def test_camera_to_action_with_shipped_models(self):
        game = FakeGame()
        navigator = LearnedNavigator()
        with patch("src.navigation.learned._ranks", return_value=[(1000, 360, 26, 220)]), \
                patch("src.navigation.terrain._bridge_deck", side_effect=AssertionError):
            for now in [0, .3]:
                moving, yaw = navigator.step(game.frame(), now, 10, now > 0)
                self.assertIn(yaw, policy.YAW)
                self.assertIsInstance(moving, bool)
                self.assertTrue(navigator.patrols.tracks)


class LearnedTrialTests(unittest.TestCase):
    def test_only_full_questing_interacts_after_learned_arrival(self):
        from src.navigation import hud
        quest = trials.quest
        expected = hud.model_id(hud.weights(hud.LIVE))
        for full in (False, True):
            game = FakeGame()
            game.allowed_keys = quest.QuestGame.allowed_keys
            prompt = talk_prompt()
            prompt[:, 3160:] = game.world[:, 3160:]
            with self.subTest(full=full), patch.object(game, "frame", return_value=prompt), \
                    patch.object(quest, "choose_realm"), patch.object(quest, "load_model"), \
                    patch.object(quest, "prepare"), patch.object(quest, "_conversation") as dialogue, \
                    patch.object(quest, "_next_objective", return_value=(None, None)), \
                    patch.object(quest, "_follow_objective", side_effect=AssertionError), \
                    patch.object(trials.read, "objective", return_value="talktozeke"), \
                    patch.object(trials.read, "unrelated_prompt", return_value=False), \
                    patch.object(trials.read, "talk_target", return_value="zeke"), \
                    patch.object(trials.read, "heading", return_value=None), \
                    patch.object(trials.read, "distance", return_value=None), \
                    patch("src.navigation.learned.LearnedNavigator", wraps=LearnedNavigator) as navigator, \
                    patch.object(trials.logger, "info") as info:
                if full:
                    quest.start_questing(game, steps=1)
                    dialogue.assert_called_once_with(game, "zeke")
                    self.assertEqual(game.keys, ["x"])
                    self.assertEqual(game.allowed_keys, quest.QuestGame.allowed_keys)
                else:
                    trials.run_trials(game, 8, learned=True)
                    dialogue.assert_not_called()
                    self.assertEqual(game.keys, [])
                    self.assertNotIn("x", game.allowed_keys)
                navigator.assert_called_once_with(hud=True)
                info.assert_any_call("Quest movement policy=hud_live version=%s", expected)

    def test_full_quest_handoff_rejects_a_changed_speaker_and_restores_keys(self):
        game = FakeGame()
        game.allowed_keys = trials.quest.QuestGame.allowed_keys

        def arrive(trial, objective):
            self.assertNotIn("x", game.allowed_keys)
            trial.arrival_speaker = "zeke"
            return "arrived"

        with patch.object(trials, "_follow_learned", side_effect=arrive), \
                patch.object(trials.read, "objective", return_value="talktozeke"), \
                patch.object(trials.read, "talk_target", return_value="another"), \
                self.assertRaisesRegex(RuntimeError, "talk unverified"):
            trials.follow_talk(game, trials.read.caption(game.frame()), "talktozeke")
        self.assertEqual(game.allowed_keys, trials.quest.QuestGame.allowed_keys)
        self.assertFalse(game.keys)

    def test_tracker_moves_before_reagent_prompt_and_drops_before_it_closes(self):
        game = FakeGame()
        normal = game.frame().copy()
        raised = normal.copy()
        raised[889:1098] = normal[1140:1349]
        raised[1140:1349] = 0
        dropping = normal.copy()
        dropping[1138:1302, 1400:2050] = talk_prompt()[1138:1302, 1400:2050]
        self.assertTrue(trials.read.prompt_open(dropping))
        self.assertFalse(trials.read.prompt_open(raised))
        trial = trials.Trial(game, trials.read.caption(normal))
        trial.learned = True
        trial.stall_limit = 1
        with patch.object(game, "frame", side_effect=[normal, raised, normal]), \
                patch.object(trials.quest, "_can_exit", return_value=True), \
                patch.object(trials.read, "distance", return_value=None), \
                patch.object(trials.read, "talk_target", side_effect=AssertionError), \
                patch.object(LearnedNavigator, "step", side_effect=[(True, 0), (True, 0), RuntimeError("end")]), \
                self.assertRaisesRegex(RuntimeError, "end"):
            trials._follow_learned(trial, "talktotarget")
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)
        with patch.object(game, "frame", return_value=dropping), \
                patch.object(trials.quest, "_can_exit", return_value=True):
            trial.frame()
            self.assertIs(trial.tracker_raised, False)

    def test_transient_caption_loss_releases_and_rechecks_but_changed_goal_stops(self):
        game = FakeGame()
        normal = game.frame().copy()
        blank = normal.copy()
        blank[1312:1349] = 0
        trial = trials.Trial(game, trials.read.caption(normal))
        trial.learned = True
        trial.stall_limit = 1
        frames = iter([normal] + [blank]*8 + [normal] + [blank]*30)

        def capture():
            if trial.check_transition:
                self.assertFalse(game.forward)
            return next(frames)

        with patch.object(game, "frame", side_effect=capture), \
                patch.object(trials.quest, "_can_exit", return_value=True), \
                patch.object(trials.read, "distance", return_value=None), \
                patch.object(trials.read, "objective", return_value="talktoother"), \
                patch.object(LearnedNavigator, "step", return_value=(True, 0)) as step, \
                self.assertRaisesRegex(RuntimeError, "original objective"):
            trials._follow_learned(trial, "talktotarget")
        self.assertEqual(step.call_count, 2)
        self.assertEqual(game.keys, ["w", "w"])
        self.assertFalse(game.forward)

    def test_recover_original_text_in_other_slot_after_prompt_flicker(self):
        game = FakeGame()
        normal = game.frame().copy()
        trial = trials.Trial(game, trials.read.caption(normal))
        trial.learned = True
        trial.expected_objective = "talktotarget"
        missing = normal.copy()
        missing[1312:1349] = 0
        raised = missing.copy()
        raised[1061:1098] = normal[1312:1349]
        raised[1061:1098, 1490:1600] = 0  # partial mask needs OCR
        with patch.object(game, "frame", side_effect=[missing, missing, raised]), \
                patch.object(trials.quest, "_can_exit", return_value=True), \
                patch.object(trials.read, "prompt_open", side_effect=[True, False, False]), \
                patch.object(trials.read, "objective", side_effect=[None, "talktotarget"]):
            for _ in range(2):
                with self.assertRaises(trials.RouteLost):
                    trial.frame()
                game.wait(.16)
            self.assertIs(trial.frame(), raised)
        self.assertIs(trial.tracker_raised, True)
        self.assertFalse(trial.check_transition)
        self.assertTrue(trials.read.same_caption(trial.caption, trials.read.caption(normal)))

    def test_finish_holds_only_forward_until_dim_arrow_disappears(self):
        game = FakeGame()
        prompt = talk_prompt()
        with patch.object(game, "frame", return_value=prompt), \
                patch.object(trials.quest, "_exit_hazard", return_value=False), \
                patch.object(trials.read, "heading", side_effect=[0, 4, -3, None, None]) as heading, \
                patch.object(trials.read, "talk_target", return_value="target"):
            self.assertTrue(trials._finish_straight(game, prompt, "target", "talktotarget"))
        self.assertTrue(all(c.kwargs["dim"] for c in heading.call_args_list))
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)

    def test_finish_releases_on_changed_prompt_or_hazard_and_bounds_stuck_arrow(self):
        prompt = talk_prompt()
        for stop in ("lost", "hazard", "timeout"):
            game = FakeGame()
            with self.subTest(stop=stop), \
                    patch.object(game, "frame", return_value=game.world if stop == "lost" else prompt), \
                    patch.object(trials.read, "heading", return_value=0), \
                    patch.object(trials.quest, "_exit_hazard", side_effect=lambda _: stop == "hazard" and game.forward):
                if stop == "lost":
                    self.assertFalse(trials._finish_straight(game, prompt, "target", "talktotarget"))
                else:
                    with self.assertRaisesRegex(RuntimeError, "final approach"):
                        trials._finish_straight(game, prompt, "target", "talktotarget")
                self.assertEqual(game.keys, ["w"])
                self.assertFalse(game.forward)
                self.assertLess(game.now, 1.3)

    def test_passes_unrelated_scroll_swaps_without_releasing_forward(self):
        game = FakeGame()
        raised = talk_prompt()
        raised[:, 3160:] = game.world[:, 3160:]
        trial = trials.Trial(game, trials.read.caption(raised))
        trial.learned = True
        trial.stall_limit = 1
        names = ["oliviadawnwillow", "woodenchest", "mistwood", "worldgate",
                 "cerennightchant", "cerennightchant"]

        def confirm(frame, objective):
            self.assertFalse(game.forward)
            return "cerennightchant"

        with patch.object(game, "frame", return_value=raised), \
                patch.object(trials.read, "_prompt_text", side_effect=names), \
                patch.object(trials.read, "talk_target", side_effect=confirm) as verify, \
                patch.object(trials.read, "heading", side_effect=[0]*4+[None, None]), \
                patch.object(trials.read, "distance", return_value=4), \
                patch.object(LearnedNavigator, "step", return_value=(True, 0)) as step:
            result = trials._follow_learned(trial, "talktocerennightchantinunicornway")
        self.assertEqual(result, "arrived")
        self.assertEqual(verify.call_count, 3)
        self.assertEqual(step.call_count, 4)
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)

    def test_target_must_be_stable_even_when_the_scroll_never_closes(self):
        game = FakeGame()
        trial = trials.Trial(game, trials.read.caption(game.frame()))
        trial.stall_limit = 1
        with patch.object(trial, "frame", return_value=talk_prompt()), \
                patch.object(trials.read, "_prompt_text", return_value="target"), \
                patch.object(trials.read, "talk_target", side_effect=["target", None, "target", "target", "target"]), \
                patch.object(trials.read, "heading", side_effect=[0, None, None]), \
                patch.object(trials.read, "distance", return_value=None), \
                patch.object(LearnedNavigator, "step", return_value=(True, 0)) as step:
            self.assertEqual(trials._follow_learned(trial, "talktotarget"), "arrived")
        self.assertEqual(step.call_count, 1)
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)

    def test_passive_scroll_does_not_override_combat_or_open_book(self):
        game = FakeGame()
        trial = trials.Trial(game, trials.read.caption(game.frame()))
        with patch.object(trials.read, "prompt_open", return_value=True), \
                patch.object(trials.quest.combat, "choosing", return_value=True) as duel, \
                patch.object(trials.quest.pve_reader, "book_open", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                trial.frame()
            duel.return_value = False
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                trial.frame()
        self.assertFalse(game.keys)

    def test_turn_context_uses_executed_commands_and_clears_on_wait(self):
        game = FakeGame()
        trial = trials.Trial(game, trials.read.caption(game.frame()))
        trial.stall_limit = 1
        steps = [(False, 65), (True, -12), (False, 0), RuntimeError("end")]
        with patch.object(trials.read, "heading", return_value=0), \
                patch.object(trials.read, "distance", return_value=None), \
                patch.object(LearnedNavigator, "step", side_effect=steps) as step, \
                self.assertRaisesRegex(RuntimeError, "end"):
            trials._follow_learned(trial, "talktotarget")
        self.assertEqual([c.kwargs["previous_turn"] for c in step.call_args_list], [0, 65, -12, 0])
        self.assertFalse(game.forward)

    def test_oscillating_distance_exhausts_budget_despite_one_bad_read(self):
        game = FakeGame()
        trial = trials.Trial(game, trials.read.caption(game.frame()))
        trial.stall_limit = 2
        job = MagicMock()
        job.done.return_value = True
        # First window includes a spurious low value. Then improve, retreat
        # and return to the best distance. Going back cannot reset the budget.
        job.result.side_effect = [1, 90, 90, 90] + [80]*4 + [90]*4 + [80]*7
        with patch.object(trials, "ThreadPoolExecutor") as pool, \
                patch.object(trial, "frame", return_value=game.frame()), \
                patch.object(trials.read, "heading", return_value=0), \
                patch.object(LearnedNavigator, "step", return_value=(True, 0)), \
                self.assertRaisesRegex(RuntimeError, "stalled"):
            pool.return_value.__enter__.return_value.submit.return_value = job
            trials._follow_learned(trial, "talktotarget")
        self.assertGreaterEqual(game.now, 12)
        self.assertFalse(game.forward)

    def test_continuous_forward_and_release_before_confirming_talk(self):
        game = FakeGame()
        # The same caption is visible in the raised slot when the prompt opens.
        game.world[1065:1082, 1490:1900] = (0, 255, 255)

        def speaker(*args):
            self.assertFalse(game.forward)
            return "target"

        with patch.object(trials.quest, "_can_exit", return_value=True), \
                patch.object(trials.quest, "_follow_objective", side_effect=AssertionError), \
                patch.object(trials, "load_model", side_effect=AssertionError), \
                patch.object(trials.read, "objective", return_value="talktotarget"), \
                patch.object(trials.read, "prompt_open", side_effect=lambda f: game.now >= .09), \
                patch.object(trials.read, "talk_target", side_effect=speaker) as verify, \
                patch.object(trials.read, "heading", side_effect=[0, 0, None, None]), \
                patch.object(trials.read, "distance", return_value=15), \
                patch("src.navigation.learned.LearnedNavigator", wraps=LearnedNavigator) as factory, \
                patch.object(LearnedNavigator, "step", return_value=(True, 0)) as step:
            trials.run_trials(game, 1, learned=True)
        factory.assert_called_once_with(hud=True)
        self.assertEqual(step.call_count, 2)
        self.assertEqual(verify.call_count, 3)
        self.assertEqual(game.keys, ["w"])
        self.assertFalse(game.forward)

    def test_lost_arrow_releases_forward_and_expires(self):
        game = FakeGame()
        trial = trials.Trial(game, trials.read.caption(game.frame()))
        trial.stall_limit = 1
        with patch.object(trials.read, "heading", side_effect=lambda *a, **kw: 0 if not game.now else None), \
                patch.object(trials.read, "distance", return_value=None), \
                patch.object(LearnedNavigator, "step", return_value=(True, 0)), \
                self.assertRaisesRegex(RuntimeError, "observation unavailable"):
            trials._follow_learned(trial, "talktotarget")
        self.assertFalse(game.forward)
        self.assertEqual(game.keys, ["w"])

    def test_interruption_unwinds_forward(self):
        game = FakeGame()
        trial = trials.Trial(game, trials.read.caption(game.frame()))
        trial.stall_limit = 1
        with patch.object(trials.read, "heading", return_value=0), \
                patch.object(trials.read, "distance", return_value=None), \
                patch.object(LearnedNavigator, "step", side_effect=[(True, 0), RuntimeError("stop")]), \
                self.assertRaisesRegex(RuntimeError, "stop"):
            trials._follow_learned(trial, "talktotarget")
        self.assertFalse(game.forward)
        self.assertEqual(game.keys, ["w"])
