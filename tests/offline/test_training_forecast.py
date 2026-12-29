"""Offline tests for the Guide's energy-ready times."""
from dataclasses import replace
from itertools import islice
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.energy import Energy, garden_action
from src.garden_auto import next_visit
from src.garden_status import PlantReading
from src.mega_snacks import projected_feeds
from src.training_forecast import _visits, milestones, recent_gains, save_gains


LUCKY = SimpleNamespace(name="Princess Lucky", body="Enchanted Armament", age="Epic", xp=1564, xp_max=2125)
GARDEN = PlantReading(100000, stage="Mature", progress=2, needs=("None currently",), pests="None currently",
                      likes=("This house", "King Parsley", "Litter", "Sandwich Station", "Garden Gnomes", "Pixie"))


class ForecastTests(unittest.TestCase):
    def test_tray_repeats_largest_stack_then_breaks_ties_left_to_right(self):
        counts = {"Captain Canteloupe": 9, "Fancy Yogurt": 11, "Golden Wheat Bread": 9}
        feeds = projected_feeds(40, (50, 41, 52), counts)
        self.assertEqual(list(islice(feeds, 5)), [
            ("Fancy Yogurt", 52), ("Fancy Yogurt", 52), ("Captain Canteloupe", 45),
            ("Fancy Yogurt", 52), ("Golden Wheat Bread", 41)])
        self.assertEqual(counts["Fancy Yogurt"], 11)

    @patch("src.launcher_energy.time.time", return_value=100000)
    def test_tray_projects_each_feed_and_level_before_falling_back_to_average(self, clock):
        from src.energy import Gear
        from src.launcher_energy import EnergyMonitor

        pet = SimpleNamespace(name="Happy Nikki", body="Enchanted Armament", age="Adult", xp=481, xp_max=525)
        monitor = EnergyMonitor()
        monitor.gear = Gear(regular=218)
        monitor.pet, monitor.target = pet, "Epic"
        monitor.due, monitor.garden_action, monitor.reading = next_visit(GARDEN), "care", GARDEN
        with TemporaryDirectory() as directory:
            monitor.path = Path(directory) / "energy.json"
            save_gains(monitor.path.parent, pet, [41, 50, 41, 50, 45, 41, 50])
            counts = {"Fancy Yogurt": 91, "Captain Canteloupe": 91, "Golden Wheat Bread": 92}
            monitor.state = Energy(rate=600).observe(6, clock.return_value)
            with patch("src.launcher_energy.last_verified_counts", return_value=counts):
                plan = monitor.snapshot()["pet"]
                self.assertEqual(plan["nextSnack"], dict(name="Golden Wheat Bread", xp=41))
                self.assertEqual(plan["gainNow"], 41)
                self.assertEqual(plan["milestones"]["Ancient"]["runs"], 2)
                monitor.state = Energy(rate=600).observe(12, clock.return_value)
                self.assertEqual(monitor.snapshot()["pet"]["gainNow"], 91)
            plan = monitor.snapshot()["pet"]
            self.assertNotIn("nextSnack", plan)
            self.assertEqual(plan["milestones"]["Ancient"]["runs"], 1)

    @patch("src.launcher_energy.time.time", return_value=100000)
    def test_xp_preview_and_next_age_use_same_feed_history_without_repricing_runs(self, clock):
        from src.energy import Gear
        from src.launcher_energy import EnergyMonitor

        pet = SimpleNamespace(name="Happy Nikki", body="Enchanted Armament", age="Adult", xp=33, xp_max=525)
        monitor = EnergyMonitor()
        monitor.gear = Gear(regular=218)
        monitor.pet, monitor.target = pet, "Epic"
        monitor.due, monitor.garden_action, monitor.reading = next_visit(GARDEN), "care", GARDEN
        with TemporaryDirectory() as directory:
            monitor.path = Path(directory) / "energy.json"
            monitor.state = Energy(rate=600).observe(66, clock.return_value)
            fallback = monitor.snapshot()["pet"]
            self.assertEqual(fallback["gainNow"], 490)
            self.assertEqual(fallback["milestones"]["Ancient"]["runs"], 12)

            save_gains(monitor.path.parent, pet, [41, 50, 41, 50, 45, 41, 50])
            for energy, runs, gain in ((66, 11, 499), (60, 10, 454), (0, 0, 0)):
                monitor.state = Energy(rate=600).observe(energy, clock.return_value)
                plan = monitor.snapshot()["pet"]
                eta = plan["milestones"]["Ancient"]
                self.assertEqual((plan["runsNow"], plan["gainNow"]), (runs, gain))
                self.assertEqual(plan["runCosts"], fallback["runCosts"][:runs])
                self.assertEqual((eta["runs"], eta["energy"]), (11, 66))
                self.assertEqual(plan["xp"] + gain >= plan["total"], eta["at"] == clock.return_value)

    def test_current_epic_bar_with_partial_tick_and_care(self):
        now = 106600
        state = Energy(rate=600, cap=218, value=2, anchor=104800, seen=104916)
        e = state.forecast(next_visit(GARDEN), LUCKY, now=now, action="care", reading=GARDEN)
        eta = milestones(e, GARDEN, LUCKY, now, (45,)*7 + (41, 41))["Mega"]
        self.assertEqual((eta["average"], eta["runs"], eta["energy"]), (44.1, 13, 130))
        self.assertEqual((eta["garden"], eta["visits"], eta["replants"]), (40, 1, 0))
        self.assertEqual(eta["first"], state.anchor + 8*600)
        self.assertEqual(eta["at"], state.anchor + (130+40-2)*600)
        self.assertEqual(e["pet"]["runsNow"], 0)

    def test_seedling_check_is_free_and_rates_change_deadline(self):
        reading = replace(GARDEN, stage="Seedling")
        now = reading.observed_at
        for rate in (450, 600):
            state = Energy(cap=218, rate=rate).observe(0, now)
            pet = SimpleNamespace(**{**vars(LUCKY), "xp": 2100})
            e = state.forecast(next_visit(reading), pet, now=now, reading=reading, action="care")
            eta = milestones(e, reading, pet, now)["Mega"]
            self.assertIn("youngCheck", e)
            self.assertEqual((eta["garden"], eta["at"]), (0, now+10*rate))
            self.assertIsNone(eta["average"])

    def test_one_follow_up_between_mature_and_replant_each_cycle(self):
        for reading in (GARDEN, replace(GARDEN, mature_since=100000-86400, progress=36)):
            e = Energy().forecast(next_visit(reading), action=garden_action(reading), reading=reading)
            visits = list(_visits(e, reading))
            self.assertEqual(visits[0][0], int(next_visit(reading)))
            costs = [cost for _, cost, _ in visits]
            if not reading.mature_since:
                self.assertEqual(costs.pop(0), 40)
            self.assertEqual(costs[:7], [138, 40, 40, 138, 40, 40, 138])

    def test_epic_to_mega_finishes_before_second_replant(self):
        state = Energy(cap=218, rate=600).observe(0, 100000)
        pet = SimpleNamespace(**{**vars(LUCKY), "xp": 0})
        e = state.forecast(next_visit(GARDEN), pet, now=100000, action=garden_action(GARDEN), reading=GARDEN)
        eta = milestones(e, GARDEN, pet, 100000, (40,))["Mega"]
        self.assertEqual((eta["replants"], eta["visits"], eta["garden"]), (1, 4, 138 + 3*40))
        self.assertEqual(eta["at"], 100000 + (540 + eta["garden"])*600)

    def test_ancient_to_mega_budgets_two_replants(self):
        state = Energy(cap=218, rate=600).observe(0, 100000)
        pet = SimpleNamespace(**{**vars(LUCKY), "age": "Ancient", "xp": 0, "xp_max": 1050})
        e = state.forecast(next_visit(GARDEN), pet, now=100000, action=garden_action(GARDEN),
                           reading=GARDEN, target="Mega")
        eta = milestones(e, GARDEN, pet, 100000, (40,))["Mega"]
        self.assertEqual((eta["replants"], eta["visits"], eta["garden"]), (2, 7, 2*138 + 5*40))
        self.assertEqual(eta["at"], 100000 + (746 + eta["garden"])*600)

    def test_full_orb_restarts_clock_and_next_age_precedes_guide_goal(self):
        pet = SimpleNamespace(name="Test", age="Baby", xp=85, xp_max=125)
        state = Energy(cap=20, rate=450, plants=5, reserve=0).observe(20, 99000)
        e = state.forecast(next_visit(GARDEN), pet, now=100000, action="care", reading=GARDEN, target="Adult")
        times = milestones(e, GARDEN, pet, 100000, (45,))
        self.assertEqual((times["Teen"]["energy"], times["Teen"]["at"]), (2, 100000))
        self.assertEqual((times["Adult"]["energy"], times["Adult"]["at"]), (26, 100000+6*450))

    def test_close_replant_requires_saving_extra_at_care(self):
        state = Energy(cap=218, rate=600).observe(30, 100000)
        pet = SimpleNamespace(**{**vars(LUCKY), "xp": 2100})
        e = state.forecast(100000 + 144*600, pet, now=100000, action="care", reading=GARDEN)
        with patch("src.training_forecast._durations", return_value=(3, 11, 25)), \
                patch("src.training_forecast.stage_check_at", side_effect=lambda t, h: t + h*3600):
            eta = milestones(e, replace(GARDEN, progress=0), pet, 100000)
        # 174 energy at care plus 6 before replant must cover 40 + 138.
        self.assertEqual(eta["Mega"]["garden"], 178)
        self.assertEqual(eta["Mega"]["at"], 100000 + (178+10-30)*600)

    def test_missing_overdue_or_unsafe_budget_has_no_eta(self):
        for state, due in ((Energy(cap=218), 110000), (Energy(cap=218).observe(80, 100000), 100000),
                           (Energy(cap=30).observe(30, 100000), 110000),
                           (Energy(enabled=False, cap=218).observe(80, 100000), 110000)):
            e = state.forecast(due, LUCKY, now=100000, action="care", reading=GARDEN)
            self.assertEqual(milestones(e, GARDEN, LUCKY, 100000), {})

    def test_recent_normal_rewards_survive_preview_and_are_specific_to_each_pet(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            save_gains(folder, LUCKY, [40]*20 + [41, 45, 100])
            (folder / "pet-train-latest.jsonl").write_text("{}")
            other = SimpleNamespace(**{**vars(LUCKY), "body": "Other"})
            self.assertEqual(recent_gains(folder, other), ())
            save_gains(folder, other, [50])
            self.assertEqual(recent_gains(folder, LUCKY), (40,)*18 + (41, 45))
            self.assertEqual(recent_gains(folder, other), (50,))

    def test_legacy_report_requires_matching_bar(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / "pet-train-latest.jsonl"
            start = dict(event="batch_requested", runs=2, cost=10)
            rows = [start, dict(event="step", message="Princess Lucky equipped · 1,478 / 2,125 XP"),
                    dict(event="feed_verified", run=1, xp=1523), dict(event="feed_verified", run=2, xp=1564),
                    dict(event="finish", level="success")]

            def write():
                path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
                return recent_gains(folder, LUCKY)

            self.assertEqual(write(), (45, 41))
            rows[-2]["xp"] = 1565
            self.assertFalse(write())
            rows[-2]["xp"] = 1564
            rows[-1]["level"] = "error"
            self.assertFalse(write())
