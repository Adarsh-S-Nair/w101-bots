"""No live Windows input, capture, or saved launcher state."""
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.energy import Energy, Gear, TrainingBudget, garden_action, training
from src.garden_status import PlantReading


REMY = SimpleNamespace(name="Princess Remy", age="Ancient", xp=291, xp_max=1050)
LUCKY = SimpleNamespace(name="Princess Lucky", age="Epic", xp=239, xp_max=2125)


class PlannerTests(unittest.TestCase):
    def test_training_batch_checks_live_post_equip_energy_and_remaining_ticks(self):
        now = 1000
        due = now + 50 * 450
        forecast = Energy(cap=261).observe(181, now).forecast(due, LUCKY, now=now, action="replant")
        budget = TrainingBudget.from_plan(forecast, LUCKY, 9)
        self.assertEqual(budget.remaining(0, 181, 218, now), 9)
        self.assertEqual(budget.remaining(0, 176, 218, now), 8)
        self.assertEqual(budget.remaining(0, 128, 128, now), 0)
        self.assertEqual(budget.remaining(8, 101, 218, now), 1)
        self.assertEqual(budget.remaining(8, 101, 218, now + 4*450), 0)
        self.assertEqual(budget.remaining(9, 200, 218, now), 0)
        for runs in (0, 10, True, -1):
            with self.assertRaises(ValueError):
                TrainingBudget.from_plan(forecast, LUCKY, runs)
        with self.assertRaises(ValueError):
            TrainingBudget.from_plan(dict(forecast, warning="unknown"), LUCKY, 1)

    def test_runs_now_keep_replant_covered_at_both_rates(self):
        for rate, runs, balance in ((450, 11, 139), (600, 7, 147)):
            state = Energy(cap=261, rate=rate).observe(121, 1000)
            visit = 1000 + 16 * 3600
            plan = state.forecast(visit, LUCKY, now=1000, action="replant")["pet"]
            self.assertEqual((plan["runsNow"], plan["spendNow"], plan["atVisit"]),
                             (runs, runs * 10, balance))
            self.assertLess(balance - 10, 138)
            self.assertTrue(plan["split"])

    def test_care_estimates_known_spells_and_budgets_for_future_needs(self):
        state = Energy(cap=180, reserve=45).observe(72, 1000)
        scan = PlantReading(1000, stage="Young", needs=("Water",), pests="Present")
        for reading, due, reserve, runs in (
                (scan, 950, 25, 5),
                (replace(scan, needs=("Music", "Water")), 1000, 40, 4),
                (replace(scan, needs=("None currently",)), 1000, 10, 7),
                (replace(scan, pests=None), 1000, 45, 3),
                (replace(scan, needs=("None currently",), pests="None currently"), 1000+5*450, 45, 4)):
            result = state.forecast(due, REMY, now=1000, action=garden_action(reading), reading=reading)
            self.assertEqual((result["reserve"], result["pet"]["runsNow"]), (reserve, runs))
            self.assertEqual(result["careBudget"], 45)

    def test_spending_opens_refill_room_and_never_banks_time_at_cap(self):
        state = Energy(cap=150, reserve=150).observe(150, 1000)
        due = 1000 + 10 * 450
        for now, runs in ((1000, 1), (1001, 0)):
            plan = state.forecast(due, LUCKY, now=now, action="care")["pet"]
            self.assertEqual((plan["runsNow"], plan["atVisit"]), (runs, 150))
        partial = state.observe(149, 1000).forecast(due+450, LUCKY, now=1100, action="care")
        self.assertEqual(partial["pet"]["runsNow"], 1)

    def test_runs_limited_by_energy_on_hand_goal_and_age_costs(self):
        state = Energy(cap=200, reserve=30).observe(13, 1000)
        baby = SimpleNamespace(name="Scout", age="Baby", xp=80, xp_max=125)
        for snack, runs, cost in ((40, 4, 12), (45, 3, 10)):
            plan = replace(state, snack=snack).forecast(90000, baby, now=1000, action="care",
                                                       target="Adult")["pet"]
            self.assertEqual((plan["runsNow"], plan["spendNow"]), (runs, cost))
        near = state.forecast(90000, LUCKY, xp=2124, now=1000, action="care")["pet"]
        self.assertEqual((near["runsNow"], near["atVisit"]), (1, 200))

    def test_shortfalls_and_unknowns_do_not_recommend_spending(self):
        state = Energy(cap=120).observe(90, 1000)
        for due, action in ((90000, "replant"), (1000, "replant")):
            result = state.forecast(due, LUCKY, now=1000, action=action)
            self.assertGreater(result["short"], 0)
            self.assertEqual(result["pet"]["runsNow"], 0)
        for s, due, action in ((state, None, "care"), (state, 90000, None),
                               (Energy(cap=261), 90000, "care"), (replace(state, cap=0), 90000, "care")):
            self.assertNotIn("runsNow", s.forecast(due, LUCKY, now=1000, action=action)["pet"])

    def test_garden_budget_follows_next_visit_instead_of_last_spend(self):
        clear = PlantReading(1000, stage="Mature", needs=("None currently",),
                             pests="None currently", progress=1)
        self.assertEqual(garden_action(clear), "replant")
        self.assertEqual(garden_action(PlantReading(1000, stage="Elder")), "replant")
        self.assertEqual(garden_action(replace(clear, stage="Young")), "care")
        self.assertEqual(garden_action(replace(clear, needs=("Music",))), "care")
        self.assertEqual(garden_action(replace(clear, pests="Present")), "care")
        self.assertIsNone(garden_action(clear, missed=True))
        self.assertIsNone(garden_action(None))
        self.assertIsNone(garden_action(replace(clear, progress=None)))
        self.assertIsNone(garden_action(replace(clear, pests=None)))

    def test_replant_reserve_protects_training_and_reports_shortfall(self):
        s = Energy(cap=261, reserve=45).observe(200, 1000)
        care = s.forecast(1000, REMY, now=1000, action="care")
        replant = s.forecast(1000, REMY, now=1000, action="replant")
        self.assertEqual((care["reserve"], replant["reserve"], replant["careBudget"]), (45, 138, 45))
        self.assertTrue(care["pet"]["safe"])
        self.assertFalse(replant["pet"]["safe"])
        self.assertEqual(replant["pet"]["afterGarden"], 1000 + (136 + 138 - 200) * s.rate)
        capped = Energy(cap=120).observe(110, 1000).forecast(50000, now=1000, action="replant")
        self.assertEqual((capped["garden"], capped["short"]), (120, 18))
        self.assertEqual(Energy(plants=36).forecast(action="replant")["reserve"], 72)
        for invalid in (True, 0, 1.5, 1000):
            with self.assertRaises(ValueError):
                Energy(plants=invalid)

    def test_multi_age_target_carries_xp_and_charges_each_age(self):
        baby = SimpleNamespace(name="Scout", age="Baby", xp=5, xp_max=125)
        plan = training(baby, target="Ancient")
        self.assertEqual(plan["target"], "Ancient")
        self.assertEqual(plan["nextStage"], "Teen")
        self.assertEqual(plan["count"], 3 + 6 + 11)
        self.assertEqual(plan["cost"], 3 * 2 + 6 * 4 + 11 * 6)
        self.assertEqual(plan["total"], 125)

    def test_training_cost_rotation_and_next_age(self):
        plan = training(REMY)
        self.assertEqual((plan["target"], plan["count"], plan["cost"]), ("Epic", 17, 136))
        self.assertEqual(training(REMY, 45, 1005)["count"], 1)
        self.assertEqual(training(REMY, 40, 1005)["count"], 2)
        self.assertIsNone(training(None))
        self.assertIsNone(training(SimpleNamespace(age="Ultra")))

    def test_zero_is_a_valid_reading_and_projection_is_capped(self):
        s = Energy(cap=151)
        self.assertIsNone(s.forecast(now=1000)["current"])
        s = s.observe(0, 1000).observe(0, 1100)
        self.assertEqual(s.forecast(now=1450)["current"], 1)
        self.assertEqual(s.forecast(now=100000)["current"], 151)
        self.assertEqual(s.observe(0, 1500).forecast(now=1550)["current"], 0)
        self.assertEqual(s.observe(170, 1600).cap, 0)

    def test_full_orb_deadline_is_independent_of_the_training_and_garden_budgets(self):
        for rate in (450, 600):
            s = Energy(cap=261, rate=rate)
            self.assertIsNone(s.forecast(now=1000)["fullAt"])
            s = s.observe(110, 1000).observe(110, 1050)
            full = 1000 + 151 * rate
            self.assertEqual(s.forecast(now=1050)["fullAt"], full)
            result = s.forecast(3000, LUCKY, now=full - 1)
            self.assertEqual(result["fullAt"], full)
            self.assertEqual(result["current"], 260)
            self.assertIsNone(s.forecast(now=full)["fullAt"])
            self.assertIsNone(replace(s, cap=0).forecast(now=1050)["fullAt"])
            self.assertEqual(s.observe(100, 1100).forecast(now=1100)["fullAt"], 1100 + 161 * rate)

    def test_rates_and_shortfall(self):
        s = Energy(cap=151).observe(33, 1000)
        for rate in (450, 600):
            result = replace(s, rate=rate).forecast(1000+6*rate, REMY, now=1000)
            self.assertEqual(result["pet"]["ready"], 1000+103*rate)
            self.assertEqual(result["short"], 1)
            self.assertFalse(result["pet"]["safe"])
        self.assertEqual(s.forecast(1, now=1000)["garden"], 33)
        self.assertIsNone(s.forecast(now=900)["current"])

    def test_spending_before_visit_and_over_cap_training(self):
        s = Energy(cap=151).observe(151, 1000)
        self.assertFalse(s.forecast(1000+24*450, REMY, now=1000)["pet"]["safe"])
        self.assertTrue(s.forecast(1000+25*450, REMY, now=1000)["pet"]["safe"])
        self.assertNotIn("afterGarden", s.forecast(1000+25*450, REMY, now=1000)["pet"])
        self.assertEqual(s.forecast(1000+24*450, REMY, now=1000)["pet"]["afterGarden"], 1000+49*450)
        low = s.observe(33, 2000)
        self.assertEqual(low.forecast(2000+7*450, REMY, now=2000)["pet"]["afterGarden"], 2000+143*450)
        self.assertFalse(s.forecast(1000+25*450, REMY, now=1200)["pet"]["safe"])
        plan = s.forecast(pet=REMY, xp=19, now=1000)["pet"]
        self.assertTrue(plan["split"])
        self.assertIsNone(plan["ready"])

    def test_mega_counts_down_across_refills_without_claiming_the_orb_can_hold_it(self):
        for rate in (450, 600):
            s = Energy(cap=261, rate=rate).observe(109, 1000)
            now = 1000 + rate + 90
            plan = s.forecast(pet=LUCKY, now=now, target="Mega")["pet"]
            self.assertEqual((plan["count"], plan["cost"], plan["remaining"]), (42, 420, 310))
            self.assertIsNone(plan["ready"])
            self.assertEqual(plan["finish"], 1000 + 311 * rate)
            self.assertEqual(s.forecast(pet=LUCKY, now=now + rate)["pet"]["remaining"], 309)
            full = s.forecast(pet=LUCKY, now=200000)["pet"]
            self.assertEqual(full["finish"], 200000 + 159 * rate)
            one_session = s.forecast(pet=LUCKY, xp=2000, now=now)["pet"]
            self.assertEqual(one_session["remaining"], 0)
            self.assertNotIn("finish", one_session)
        self.assertNotIn("finish", Energy(cap=9).observe(8, 1000).forecast(pet=LUCKY, now=1000)["pet"])

    def test_mega_reserves_only_the_garden_energy_that_affects_the_deadline(self):
        s = Energy(cap=261, reserve=40).observe(110, 1000)
        finish = 1000 + 310 * s.rate
        with_visit = finish + 40 * s.rate
        for visit in (1000, finish - 1, with_visit - 1):
            plan = s.forecast(visit, LUCKY, now=1000)["pet"]
            self.assertEqual((plan["finish"], plan["afterGarden"]), (finish, with_visit))
        self.assertNotIn("afterGarden", s.forecast(with_visit, LUCKY, now=1000)["pet"])
        short = s.observe(8, 1000).forecast(1001, LUCKY, now=1000)["pet"]
        self.assertTrue(short["gardenShort"])
        self.assertNotIn("afterGarden", short)

    def test_storage_and_invalid_settings(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "energy.json"
            s = Energy(rate=600, cap=155, enabled=False).observe(1, 4000)
            s.save(path)
            self.assertEqual(s, Energy.load(path))
            path.write_text('{"rate":1}')
            self.assertFalse(Energy.load(path).enabled)
            with self.assertRaises(ValueError):
                replace(s, cap=True)


@unittest.skipUnless(find_spec("PySide6"), "Requires Qt")
class MonitorTests(unittest.TestCase):
    def test_gear_presets_survive_readings_switches_and_restart(self):
        from src.launcher_energy import EnergyMonitor
        with TemporaryDirectory() as folder:
            path = Path(folder)
            Energy(cap=151).save(path / "energy.json")
            monitor = EnergyMonitor()
            monitor.start(path)
            self.assertEqual(monitor.snapshot()["cap"], 151)
            monitor.configure({"gear": "energy"})
            self.assertEqual(monitor.snapshot()["cap"], 0)
            monitor.configure({"cap": 261})
            monitor.accept((1, 35), 1000)
            monitor.accept((1, 35), 1005)
            monitor.configure({"reserve": 45})
            self.assertEqual(monitor.snapshot()["cap"], 261)
            monitor.stop()
            self.assertEqual(Gear.load(path), Gear(active="energy", regular=151, energy=261))
            other = EnergyMonitor()
            other.start(path)
            self.assertEqual(other.snapshot()["cap"], 261)
            other.configure({"gear": "regular"})
            self.assertEqual(other.snapshot()["cap"], 151)
            other.accept((1, 170), 1100)
            other.accept((1, 170), 1105)
            self.assertEqual(other.snapshot()["cap"], 0)
            self.assertEqual(other.snapshot()["maximum"], 151)
            self.assertIn("exceeds", other.snapshot()["warning"])
            other.configure({"gear": "energy"})
            self.assertEqual(other.snapshot()["cap"], 261)
            self.assertFalse(other.snapshot()["warning"])
            other.stop()

    def test_invalid_preset_does_not_change_the_selected_maximum(self):
        from src.launcher_energy import EnergyMonitor
        monitor = EnergyMonitor()
        monitor.configure({"cap": 261})
        for invalid in ({"cap": False}, {"cap": -1}, {"cap": 1000}, {"gear": "other"}):
            with self.assertRaises(ValueError):
                monitor.configure(invalid)
        self.assertEqual(monitor.snapshot()["cap"], 261)

    def test_first_sample_reports_reason_and_confirms_promptly(self):
        from src.launcher_energy import EnergyMonitor
        monitor = EnergyMonitor()
        monitor.reset("background")
        self.assertEqual(monitor.snapshot()["monitor"], "background")
        self.assertEqual(monitor.receive((42, 34), 103), 1.1)
        self.assertEqual(monitor.snapshot()["monitor"], "confirming")
        self.assertEqual(monitor.state.seen, 0)
        self.assertEqual(monitor.receive((42, 34), 104), 5.0)
        self.assertEqual(monitor.snapshot()["monitor"], "observed")
        self.assertEqual(monitor.state.value, 34)
        self.assertEqual(monitor.state.seen, 104)

    def test_confirm_same_client_reject_gaps_and_avoid_repeat_writes(self):
        from src.launcher_energy import EnergyMonitor
        monitor = EnergyMonitor()
        with TemporaryDirectory() as folder:
            monitor.path = Path(folder) / "energy.json"
            monitor.accept((1, 33), 1000)
            monitor.accept((2, 33), 1005)
            monitor.accept((2, 34), 1010)
            monitor.accept(None, 1015)
            monitor.accept((2, 34), 1020)
            monitor.accept((2, 34), 1100)
            self.assertFalse(monitor.path.exists())
            monitor.accept((2, 34), 1105)
            monitor.accept((2, 34), 1110)
            self.assertEqual(Energy.load(monitor.path).seen, 1105)
            self.assertEqual(monitor.state.seen, 1110)
            monitor.configure({"enabled": False})
            self.assertFalse(monitor.enabled)
            self.assertIsNone(monitor.pending)
            self.assertFalse(Energy.load(monitor.path).enabled)


@unittest.skipUnless(find_spec("cv2"), "Requires OpenCV")
class ReaderTests(unittest.TestCase):
    def test_scaled_orbs_and_negative_controls(self):
        import cv2
        import numpy as np
        from src.utils.energy_reader import playing, _reference
        panel = np.zeros((300, 320, 3), np.uint8)
        glyph = _reference("energy_digits.png")[:, 44:66]
        for x in (97, 121):
            panel[199:226, x:x+19, 1:] = cv2.resize(glyph, (19, 27))[:, :, None]
        self.assertIsNone(playing(panel))
        cv2.circle(panel, (110, 128), 68, (0, 0, 230), -1)
        cv2.circle(panel, (211, 186), 50, (230, 0, 0), -1)
        for scale in (.5, .75, 1, 1.5):
            self.assertEqual(playing(cv2.resize(panel, None, fx=scale, fy=scale)), 33)

    def test_garden_anchor_and_text_scale(self):
        import cv2
        import numpy as np
        from src.utils.energy_reader import gardening, _reference
        panel = np.zeros((210, 400, 3), np.uint8)
        glyphs = np.hsplit(_reference("energy_digits.png"), 8)
        for x, i, w in [(258, 0, 12), (273, 4, 18), (293, 0, 12)]:
            panel[28:54, x:x+w, 1:] = cv2.resize(glyphs[i], (w, 26))[:, :, None]
        self.assertIsNone(gardening(panel))
        panel[94:121, 243:324, 1:] = _reference("energy_refill_mask.png")[:, :, None]
        for scale in (.5, .75, 1, 1.5):
            self.assertEqual(gardening(cv2.resize(panel, None, fx=scale, fy=scale)), 151)

    def test_shared_hud_capture_stops_after_first_readable_orb(self):
        from unittest.mock import Mock
        from src.utils import energy_reader as reader
        frame = Mock(width=3440, height=1440)
        frame.session.pid = 42
        with patch.object(reader, "playing", return_value=0), patch.object(reader, "gardening") as garden:
            self.assertEqual(reader.read_game(frame), (42, 0))
            frame.capture.assert_called_once()
            garden.assert_not_called()
        with patch.object(reader, "playing", return_value=None), patch.object(reader, "gardening", return_value=151):
            self.assertEqual(reader.read_game(frame), (42, 151))
            self.assertEqual(frame.capture.call_count, 3)
