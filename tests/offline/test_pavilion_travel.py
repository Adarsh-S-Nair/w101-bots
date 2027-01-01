"""Synthetic HUDs and timed travel. Nothing connects to the game."""
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

import cv2 as cv
import numpy as np

from src.navigation import pavilion_travel as travel
from src.navigation.engine import MissingPlayerMarker
from src.utils.pet_training import prepare_training
from tests.offline.test_questing import hud as quest_arrow


def stamp(frame, name, x, y):
    icon = travel._art().get(name)
    if icon is None:
        icon = travel._icon(name, 1)
    h, w = icon.shape[:2]
    frame[y:y+h, x:x+w] = icon


def hud(house=False):
    frame = np.zeros((1440, 3440, 3), np.uint8)
    stamp(frame, "spellbook", 3275, 1280)
    stamp(frame, "go_home", 3060, 1320)
    stamp(frame, "social", 3346, 141)
    if house:
        stamp(frame, "place_object", 3310, 1060)
    return frame


def players(rows=(2, 4), selection=None):
    frame = hud()
    for name, x, y in [("friendly", 1523, 171), ("tab", 1029, 301),
                       ("next", 1879, 1192), ("close", 2378, 1196)]:
        stamp(frame, name, x, y)
    for row in rows:
        stamp(frame, "pavilion", 1173, 457+round(150.7*row))
        cv.putText(frame, "Player "+str(row), (1300, 430+round(150.7*row)), cv.FONT_HERSHEY_SIMPLEX,
                   .8, (0, 255, 255), 2)
    if selection is not None:
        frame[448:482, 1536:1900] = 210
        cv.putText(frame, "Player "+str(selection), (1650, 476), cv.FONT_HERSHEY_SIMPLEX, .9, (0, 0, 0), 2)
        stamp(frame, "close", 1876, 911)
        stamp(frame, "selected", 1100, 440+round(150.7*selection))
        stamp(frame, "go", 1597, 574)
        stamp(frame, "menu", 1556, 775)
    return frame


class Game:
    area = (-75, 20, 3440, 1440)

    def __init__(self):
        self.time = 0
        self.actions = []
        self.hud = hud()
        self.listing = players()
        self.popup = players(selection=2)
        self.loading = np.zeros_like(self.hud)
        self.started = None

    def clock(self):
        return self.time

    def wait(self, duration):
        self.time += duration

    def move(self, target, seconds):
        self.cursor = target

    def _click_at_cursor(self, target):
        assert self.cursor == target

    def _confirm_release(self, name):
        self.actions.append(name)
        self.started = self.time

    def frame(self):
        if not self.actions:
            return self.hud
        elapsed = self.time - self.started
        if self.actions[-1] == "Social":
            return self.hud if elapsed < .85 else self.listing
        if self.actions[-1] == "Pet Pavilion row" or elapsed < 3:
            return self.popup
        return self.loading if elapsed < 4 else self.hud


class HatcheryGame(Game):
    """Map open indoors, short left turn, loading screen, outdoor map at the tent."""

    def __init__(self):
        super().__init__()
        self.indoor = hud()
        self.indoor[172:1210, 984:2250] = 210
        masks = travel.PAVILION.masks
        for label, x, y in travel.PAVILION.anchors:
            mask = masks[label]
            h, w = mask.shape
            u, v = 984+x-w//2, 172+y-h//2
            self.indoor[v:v+h, u:u+w][mask > 0] = 0
        self.outdoor = self.indoor.copy()
        cv.fillConvexPoly(self.outdoor, np.int32([(1937, 697), (1911, 707), (1911, 687)]), (0, 250, 77))
        cv.circle(self.outdoor, (1910, 697), 7, (255, 255, 255), -1)
        mask = masks["purreau"]
        h, w = mask.shape
        self.indoor[100:100+h, 2500:2500+w, 1] = mask
        cv.putText(self.hud, "Talk To Sybil", (1610, 1337), 0, .85, (15, 237, 255), 2)
        self.opened = True
        self.walking = False
        self.angle = -42

    def hold(self, key, seconds):
        self.actions.append(key)
        if key == "m":
            self.opened = not self.opened
        elif key == "a":
            self.angle = 0
        self.wait(seconds)

    @contextmanager
    def pressed(self, key):
        assert key == "w" and not self.opened and self.angle == 0
        self.actions.append(key)
        self.walking = True
        self.started = self.time
        try:
            yield
        finally:
            self.walking = False

    def frame(self):
        if self.started is None:
            return self.indoor if self.opened else quest_arrow(self.hud, self.angle)
        if self.time - self.started < .2:
            return self.hud
        if self.time - self.started < 1:
            return self.loading
        assert not self.walking
        if self.opened:
            return self.outdoor
        if self.actions[-1] == "m":
            from tests.offline.test_pet_training import prompt
            return prompt()
        return self.hud


class HatcheryTests(unittest.TestCase):
    def doorway(self):
        scene = hud()
        cv.putText(scene, "Talk To Sybil", (1610, 1337), 0, .85, (15, 237, 255), 2)
        door = cv.resize(travel.PAVILION.masks["hatchery_door"], None, fx=4, fy=4)
        h, w = door.shape
        scene[236:236+h, 1470:1470+w][door > 120] = (130, 200, 225)
        scroll = cv.resize(travel.PAVILION.masks["scroll_suffix"], None, fx=.82, fy=.82,
                           interpolation=cv.INTER_AREA)
        h, w = scroll.shape
        scene[470:470+h, 1878:1878+w][scroll > 115] = 255
        return scene

    def test_faint_arrow_then_disappearing_door_keeps_one_forward_hold_until_loading(self):
        game = HatcheryGame()
        game.indoor[:, 2400:2800] = 0
        game.angle = 0
        dim = quest_arrow(self.doorway(), -4, distance=503)
        arrow = dim[1140:1310, 1560:1880]
        arrow[:] = np.where(arrow[:, :, 1:2] > 180, (46, 80, 82), (47, 47, 47))
        self.assertIsNone(travel.quest_reader.heading(dim))
        self.assertAlmostEqual(travel.quest_reader.heading(dim, dim=True), -4, delta=2)
        self.assertTrue(travel._door_ahead(dim))
        self.assertFalse(travel._door_ahead(np.roll(dim, -400, axis=1)))
        self.assertTrue(travel._hatchery_landmark(dim))

        def frame():
            if game.opened:
                return game.indoor
            if game.started is None or game.time - game.started < .15:
                return dim
            if game.time - game.started < .85:
                self.assertTrue(game.walking)
                return game.hud  # Same quest, no visible arrow or arch.
            if game.time - game.started < 1.5:
                return game.loading
            self.assertFalse(game.walking)
            return game.hud

        game.frame = frame
        self.assertTrue(travel.leave_hatchery(game, Mock()))
        self.assertEqual(game.actions, ["m", "w"])
        self.assertFalse(game.walking)

    def test_aligned_walk_holds_w_through_total_fade_without_ever_seeing_arch(self):
        game = HatcheryGame()
        game.opened, game.angle = False, 0
        aligned = quest_arrow(game.hud.copy(), 0)
        caption = travel.quest_reader.caption(aligned)
        self.assertIsNone(travel.quest_reader.heading(game.hud, dim=True))
        self.assertFalse(travel._door_ahead(game.hud))

        def frame():
            if not game.actions:
                return aligned
            self.assertTrue(game.walking)
            return game.hud if game.time < 3 else game.loading

        game.frame = frame
        travel._follow_hatchery_arrow(game, caption)
        self.assertEqual(game.actions, ["w"])
        self.assertFalse(game.walking)
        self.assertAlmostEqual(game.time, 3, delta=.08)

    def test_retry_at_close_offset_door_without_visible_arrow(self):
        game = HatcheryGame()
        game.opened, game.angle = False, 0
        scene = game.hud.copy()
        # At the right leaf, the enlarged fanlight was centered around x=1316.
        mask = cv.resize(travel.PAVILION.masks["hatchery_door"], None, fx=7.2, fy=7.2)
        h, w = mask.shape
        x, y = 1316-w//2, 246-h//2
        scene[y:y+h, x:x+w][mask > 120] = (130, 200, 225)
        self.assertTrue(travel._door_ahead(scene))
        game.frame = lambda: scene if game.time < .4 else game.loading
        travel._follow_hatchery_arrow(game, travel.quest_reader.caption(scene))
        self.assertEqual(game.actions, ["w"])
        self.assertFalse(game.walking)

    def test_no_initial_arrow_or_door_never_starts_forward(self):
        game = HatcheryGame()
        game.opened, game.angle = False, 0
        game.frame = lambda: game.hud
        with self.assertRaisesRegex(RuntimeError, "exit arrow"):
            travel._follow_hatchery_arrow(game, travel.quest_reader.caption(game.hud))
        self.assertEqual(game.actions, [])

    def test_doorway_without_loading_releases_w_at_overall_timeout(self):
        game = HatcheryGame()
        game.opened, game.angle = False, 0
        scene = self.doorway()
        game.frame = lambda: scene
        with self.assertRaisesRegex(RuntimeError, "Didn't see the Pavilion load"):
            travel._follow_hatchery_arrow(game, travel.quest_reader.caption(scene))
        self.assertFalse(game.walking)
        self.assertEqual(game.actions, ["w"])
        self.assertAlmostEqual(game.time, 10, delta=.08)

    def test_indoor_map_to_arrow_then_fresh_outdoor_marker_and_play_prompt(self):
        game = HatcheryGame()
        with patch("src.utils.pet_training.equip_target") as equip, \
                patch("src.utils.pet_training.enter_gobblers") as enter:
            prepare_training(game, Mock(), Mock(), Mock())
        self.assertEqual(game.actions, ["m", "a", "w", "m", "m"])
        self.assertFalse(game.walking)
        equip.assert_called_once()
        enter.assert_called_once()

    def test_no_second_exit_or_equipment_without_outdoor_marker(self):
        game = HatcheryGame()
        game.outdoor = game.indoor
        with patch("src.utils.pet_training.equip_target") as equip, self.assertRaises(MissingPlayerMarker):
            prepare_training(game, Mock(), Mock(), Mock())
        self.assertEqual(game.actions, ["m", "a", "w", "m"])
        equip.assert_not_called()

    def test_missing_marker_alone_does_not_authorize_walking(self):
        game = HatcheryGame()
        game.indoor[:, 2400:2800] = 0
        with self.assertRaisesRegex(RuntimeError, "landmark"):
            travel.leave_hatchery(game, Mock())
        self.assertEqual(game.actions, ["m"])

    def test_scroll_behind_map_also_identifies_hatchery(self):
        game = HatcheryGame()
        game.indoor[:, 2400:2800] = 0
        mask = travel.PAVILION.masks["scroll_suffix"]
        h, w = mask.shape
        game.hud[432:432+h, 1200:1200+w] = mask[:, :, None]
        self.assertTrue(travel.leave_hatchery(game, Mock()))
        self.assertEqual(game.actions, ["m", "a", "w"])

    def test_late_outdoor_marker_prevents_exit(self):
        game = HatcheryGame()
        game.indoor = game.outdoor
        self.assertFalse(travel.leave_hatchery(game, Mock()))
        self.assertFalse(game.actions)

    def test_lost_caption_and_interruption_release_forward(self):
        for interrupted in (False, True):
            game = HatcheryGame()
            game.opened, game.angle = False, 0
            initial = game.frame().copy()
            missing = hud()

            def frame():
                if not game.actions:
                    return initial
                if interrupted:
                    raise RuntimeError("Lost focus")
                return missing

            game.frame = frame
            with self.assertRaisesRegex(RuntimeError, "Lost focus" if interrupted else "exit arrow"):
                travel._follow_hatchery_arrow(game, travel.quest_reader.caption(initial))
            self.assertEqual(game.actions, ["w"])
            self.assertFalse(game.walking)


class PavilionTravelTests(unittest.TestCase):
    def test_world_gate_needs_both_labels_at_a_house(self):
        frame = hud(house=True)
        frame[1130:1300, 1380:2050] = 220
        for name, x, y in (("gate", 1409, 1139), ("interact", 1474, 1204)):
            ink = travel._art()[name]
            h, w = ink.shape
            frame[y:y+h, x:x+w][ink > 0] = 0
            self.assertEqual(travel._gate(frame), name == "interact")
        frame[1060:1140, 3310:3385] = 0
        self.assertFalse(travel._gate(frame))

    def test_house_does_not_try_social_before_wizard_city(self):
        game = Game()
        game.hud = hud(house=True)
        with patch.object(travel, "_wizard_city", side_effect=RuntimeError("no gate")), \
                patch.object(travel, "_social") as social, self.assertRaisesRegex(RuntimeError, "no gate"):
            travel.reach_pavilion(game, Mock())
        social.assert_not_called()

    def test_world_without_pavilion_takes_one_home_trip(self):
        game = Game()
        game.home = Mock()
        actions = []
        game.home.side_effect = lambda: actions.append("home")
        def social(*args, wizard_city=False):
            actions.append("city" if wizard_city else "local")
            return wizard_city
        with patch.object(travel, "_map_probe", return_value=False), \
                patch.object(travel, "_social", side_effect=social), \
                patch.object(travel, "_arrival"), \
                patch.object(travel, "_wizard_city", side_effect=lambda *a: actions.append("gate")):
            travel.reach_pavilion(game, Mock())
        self.assertEqual(actions, ["local", "home", "gate", "city"])

    def test_uncertain_gate_never_uses_x(self):
        game = Game()
        game.hud = hud(house=True)
        game.interact = Mock()
        game.hold = Mock()
        with patch.object(travel, "_house_start"), self.assertRaisesRegex(RuntimeError, "prompt"):
            travel._wizard_city(game, 1, Mock())
        game.interact.assert_not_called()
        game.hold.assert_called_once_with("s", 1.)

    def test_outside_stays_at_same_point_on_hover_but_inside_is_rejected(self):
        frame = hud()
        stamp(frame, "teleport", 3100, 572)
        stamp(frame, "outside_button", 3105, 647)
        point = travel._house_button(frame, "outside_button", 1)
        self.assertEqual(point, (3225, 676))
        frame[647:707, 3105:3346] = (90, 100, 210)
        stamp(frame, "outside_hover", 3153, 656)
        self.assertEqual(travel._house_button(frame, "outside_button", 1), point)
        frame[647:707, 3105:3346] = 0
        stamp(frame, "outside_button", 3105, 736)
        self.assertIsNone(travel._house_button(frame, "outside_button", 1))

    def test_resume_teleport_prompt_without_toggling_housing_or_opening_social(self):
        game = Game()
        opened = hud()
        stamp(opened, "house_start", 3325, 995)
        prompt = opened.copy()
        stamp(prompt, "teleport", 3100, 572)
        stamp(prompt, "outside_button", 3105, 647)
        game.hold = lambda key, duration: game.actions.append(key)
        game.frame = lambda: prompt if not game.actions else opened if game.actions[-1] == "Outside" else hud(True)
        with patch.object(travel, "_gate", side_effect=[False, True, True]), \
                patch.object(travel, "_social") as social, self.assertRaisesRegex(RuntimeError, "gate ready"):
            game.interact = Mock(side_effect=RuntimeError("gate ready"))
            travel.reach_pavilion(game, Mock())
        self.assertEqual(game.actions, ["Outside", "h"])
        social.assert_not_called()

    def test_ordinary_city_map_closes_before_house_route(self):
        game = Game()
        frame = hud(True)
        stamp(frame, "city_map", 1578, 168)
        stamp(frame, "commons", 1706, 427)
        game.hold = Mock()
        game.frame = Mock(side_effect=[frame, hud(True)])
        with patch.object(travel, "_wizard_city", side_effect=RuntimeError("gate ready")), \
                self.assertRaisesRegex(RuntimeError, "gate ready"):
            travel.reach_pavilion(game, Mock())
        game.hold.assert_called_once_with("m", .07)

    @staticmethod
    def spiral(city=False, checked=False):
        frame = np.zeros((1440, 3440, 3), np.uint8)
        stamp(frame, "spiral_title", 1566, 168)
        stamp(frame, "worlds", 1982, 326)
        stamp(frame, "world_back", 1997, 1075)
        stamp(frame, "world_go", 2040, 1211)
        if city:
            stamp(frame, "world_tree_icon", 1950, 403)
            stamp(frame, "wizard_city", 2100, 436)
            frame[1080:1110, 2110:2125] = 255
        if checked:
            frame[455:521, 2003:2069][travel._art()["world_check"] > 0] = (75, 210, 0)
        return frame

    def test_active_go_requires_wizard_city_label_tree_and_check(self):
        self.assertIsNone(travel.Spiral(self.spiral(False, True), 1).go())
        self.assertIsNone(travel.Spiral(self.spiral(True, False), 1).go())
        frame = self.spiral(True, True)
        self.assertEqual(travel.Spiral(frame, 1).go(), (2147, 1230))
        frame[403:455, 1950:2058] = 0
        self.assertIsNone(travel.Spiral(frame, 1).go())
        stamp(frame, "world_tree_icon", 1950, 403)
        frame[1211:1249, 2040:2254] = 100
        self.assertIsNone(travel.Spiral(frame, 1).go())

    def test_resume_spiral_turn_page_and_select_once(self):
        game = Game()
        stages = [self.spiral(), self.spiral(True), self.spiral(True, True)]
        game.frame = lambda: stages[len(game.actions)]
        with patch.object(travel, "_arrival") as arrival, patch.object(travel, "_social") as social:
            travel.reach_pavilion(game, Mock())
        self.assertEqual(game.actions, ["Previous world page", "Wizard City", "Go to World"])
        arrival.assert_called_once()
        social.assert_called_once()

    def test_unconfirmed_world_stops_without_go(self):
        game = Game()
        frame = self.spiral(True)
        game.frame = lambda: frame
        with self.assertRaisesRegex(RuntimeError, "green check"):
            travel._select_wizard_city(game, 1, Mock())
        self.assertEqual(game.actions, ["Wizard City"])

    def test_recheck_location_after_hover_before_click(self):
        game = Game()
        game.frame = lambda: players(rows=(4,))
        with self.assertRaisesRegex(RuntimeError, "changed"):
            travel._click(game, (1245, 772), lambda f: travel.Social(f, 1).row_point(2), "Pavilion")
        self.assertEqual(game.actions, [])

    def test_map_probe_returns_early_but_still_waits_for_slow_maps(self):
        for misses in (0, 2):
            game = Game()
            game.hold = Mock()
            game.frame = Mock(return_value=game.hud)
            with patch.object(travel, "PAVILION") as area:
                area.locate.side_effect = [None] * misses + [True]
                self.assertTrue(travel._map_probe(game, game.hud, Mock()))
            self.assertAlmostEqual(game.clock(), .35 * (misses + 1))
            game.hold.assert_called_once_with("m", .07)

    def test_idle_map_toggle_does_not_send_blind_travel_inputs(self):
        game = Game()
        game.hold = Mock()
        with patch.object(travel, "PAVILION") as area, self.assertRaisesRegex(RuntimeError, "opened"):
            area.locate.return_value = None
            travel._map_probe(game, game.hud, Mock())
        game.hold.assert_called_once_with("m", .07)
        self.assertFalse(game.actions)

    def test_only_a_selected_pavilion_location_enables_go(self):
        frame = players(selection=2)
        for scale in (1, .75, .5):
            panel = travel.Social(cv.resize(frame, None, fx=scale, fy=scale), scale)
            self.assertEqual([i for i in range(5) if panel.matches(i)], [2, 4])
            self.assertEqual([i for i in range(5) if panel.go(i)], [2])
            self.assertIsNone(panel.control("next"))
        self.assertIsNone(travel.Social(players(), 1).go(2))

    def test_waits_for_slow_list_and_teleport_without_repeating(self):
        game = Game()
        self.assertTrue(travel._social(game, 1, Mock()))
        self.assertEqual(game.actions, ["Social", "Pet Pavilion row", "Go to Player"])
        self.assertGreater(game.time - game.started, 4)

    def test_social_zoom_keeps_the_same_center_at_each_interface_scale(self):
        for scale in (1, .75, .5, 1.25, .625, .875):
            for width in range(round(70*scale), round(84*scale)+1):
                with self.subTest(scale=scale, width=width):
                    frame = np.zeros((320, 240, 3), np.uint8)
                    x, y = 240-round(59*scale), round(176*scale)
                    left, top = x-width//2, y-width//2
                    icon = travel._art()["social_hover" if width >= 77*scale else "social"]
                    frame[top:top+width, left:left+width] = cv.resize(icon, (width, width))
                    found = travel._social_button(frame, scale, hovering=True)
                    self.assertIsNotNone(found)
                    self.assertLessEqual(np.linalg.norm(np.subtract(found, (x, y))), 2)
                    self.assertIsNone(travel._social_button(frame//2, scale, hovering=True))

    def test_social_rechecks_a_missing_hover_frame_without_repeating_click(self):
        game = Game()
        missing = game.hud.copy()
        missing[:250, -165:] = 0
        zoom = missing.copy()
        zoom[138:215, 3343:3420] = cv.resize(travel._art()["social_hover"], (77, 77))
        original = game.frame
        frames = iter([game.hud, missing, zoom])
        game.frame = lambda: original() if game.actions else next(frames)
        self.assertTrue(travel._social(game, 1, Mock()))
        self.assertEqual(game.actions, ["Social", "Pet Pavilion row", "Go to Player"])

    def test_social_never_clicks_a_moved_missing_or_covered_icon(self):
        game = Game()
        missing = game.hud.copy()
        missing[:250, -165:] = 0
        moved = missing.copy()
        stamp(moved, "social_hover", 3320, 134)
        for changed in (moved, game.loading, game.listing, hud(house=True)):
            game.frame = Mock(side_effect=[game.hud, changed, game.hud])
            with self.assertRaisesRegex(RuntimeError, "Social changed"):
                travel._social(game, 1, Mock())
            self.assertEqual(game.frame.call_count, 2)
        game.frame = Mock(side_effect=[game.hud, missing, missing, missing])
        with self.assertRaisesRegex(RuntimeError, "No click sent"):
            travel._social(game, 1, Mock())
        self.assertEqual(game.actions, [])

    def test_move_to_go_removes_highlight_without_changing_player(self):
        game = Game()
        hover = game.popup.copy()
        hover[741:760, 1100:1440] = 0
        hover[574:615, 1597:1847, 0] = hover[574:615, 1597:1847, 1]
        self.assertIsNone(travel.Social(hover, 1).go(2))
        original = game.frame

        def frame():
            if not game.actions:
                return hover
            if game.actions == ["Close player menu"]:
                return game.listing
            if game.actions[-1] == "Pet Pavilion row" and game.cursor == (1647, 614):
                return hover
            return original()

        game.frame = frame
        self.assertTrue(travel._social(game, 1, Mock()))
        self.assertEqual(game.actions, ["Close player menu", "Pet Pavilion row", "Go to Player"])

    def test_hover_rejects_changed_player_location_menu_or_control(self):
        game = Game()
        before = travel.Social(game.popup, 1)
        point = before.go(2)
        for field in ((448, 482, 1536, 1900), (705, 739, 1100, 1475),
                      (758, 787, 1173, 1317), (775, 863, 1556, 1880), (574, 615, 1597, 1847)):
            with self.subTest(field=field):
                change = game.popup.copy()
                top, bottom, left, right = field
                change[top:bottom, left:right] = 100
                game.frame = lambda: change
                with self.assertRaisesRegex(RuntimeError, "changed before the click"):
                    travel._click(game, point, lambda f: travel.Social(f, 1).go(2, before_hover=before),
                                  "Go to Player")
                self.assertFalse(game.actions)

    def test_wrong_selection_or_changed_location_never_teleports(self):
        game = Game()
        game.popup = players(rows=(4,), selection=2)
        with self.assertRaisesRegex(RuntimeError, "selected"):
            travel._social(game, 1, Mock())
        self.assertEqual(game.actions, ["Social", "Pet Pavilion row"])

    def test_no_teleport_retry_after_timeout(self):
        game = Game()
        game.loading = game.hud
        with patch.object(travel, "spellbook_scale", return_value=1), self.assertRaisesRegex(
                RuntimeError, "loading screen"):
            travel._social(game, 1, Mock())
        self.assertEqual(game.actions.count("Go to Player"), 1)

    def test_quest_field_is_ignored_and_page_must_change(self):
        game = Game()
        game.listing = players(rows=())
        stamp(game.listing, "world_tree", 1144, 457)
        stamp(game.listing, "pavilion", 2000, 457)
        original = game.frame
        game.frame = lambda: game.listing if "Next page" in game.actions else original()
        with self.assertRaisesRegex(RuntimeError, "readable page"):
            travel._social(game, 1, Mock())
        self.assertEqual(game.actions, ["Social", "Next page"])

    def test_housing_cannot_open_social_and_gardening_blocks_travel(self):
        game = Game()
        game.hud = hud(house=True)
        with self.assertRaisesRegex(RuntimeError, "outside housing"):
            travel._social(game, 1, Mock())
        stamp(game.hud, "gardening", 1403, 30)
        with self.assertRaisesRegex(RuntimeError, "Gardening"):
            travel.reach_pavilion(game, Mock())
        self.assertEqual(game.actions, [])

    def test_already_in_pavilion_leaves_map_open(self):
        game = Game()
        game.hold = Mock()
        with patch.object(travel, "PAVILION") as area:
            area.locate.side_effect = [None, True]
            travel.reach_pavilion(game, Mock())
        game.hold.assert_called_once_with("m", .07)
        self.assertFalse(game.actions)

    def test_unverified_arrival_prevents_equip(self):
        game = Game()
        with patch.object(travel, "_map_probe", return_value=False), \
                patch("src.utils.pet_training.navigate", side_effect=RuntimeError("wrong map")), \
                patch("src.utils.pet_training.equip_target") as equip, self.assertRaisesRegex(
                    RuntimeError, "wrong map"):
            prepare_training(game, Mock(), Mock(), Mock())
        equip.assert_not_called()
        self.assertEqual(game.actions.count("Go to Player"), 1)
