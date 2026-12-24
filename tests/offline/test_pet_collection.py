from dataclasses import asdict, replace
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np

from src.pet_builds import EXAMPLE
from src.pet_collection import Pet, assess, load_collection, merge_collection, rank, rank_collection
from src.pet_pool import check_pool
from src.pet_strategy import recommend
from src.utils.pet_scan import Unreadable, combine, scan
from src.utils.pet_menu import Menu, _number_mask, _pair, _read_number, locate, read_menu


ADULT = Pet("Scout", EXAMPLE.body, "Adult", 0, 525, (1,) * 5, EXAMPLE.caps,
            ("Fire-Dealer", "Pain-Giver"), "Locked")
EPIC = Pet("Zoe", EXAMPLE.body, "Epic", 2084, 2125, EXAMPLE.caps, EXAMPLE.caps,
           ("Fire-Giver", "Pain-Giver", "Spell-Proof", "Fire-Boon"), "Empty")
POOL = (*EPIC.talents[:3], "Rare", "Uncommon", "Epic", "Ultra-Rare", "Fire-Boon",
        "Ultra-Rare", "Ultra-Rare")


def full(pet):
    return replace(pet, socket="Unknown", pool=POOL if pet == EPIC else
                   (*pet.talents, *(("Rare",) * (10 - len(pet.talents)))))


class Book:
    def __init__(self, expanded, pets):
        self.expanded = expanded
        self.pets = pets
        self.index = 0
        self.clicks = []

    def read(self, expanded=None, previous=None):
        pet = self.pets[self.index]
        if expanded is not None and expanded != self.expanded:
            raise AssertionError("Unexpected view")
        return SimpleNamespace(expanded=self.expanded), full(pet) if self.expanded else pet

    def click(self, menu, action):
        self.clicks.append(action)
        if action == "toggle":
            self.expanded = not self.expanded
        elif action == "next":
            self.index = (self.index + 1) % len(self.pets)
        else:
            raise AssertionError(action)


class PetScanTests(unittest.TestCase):
    def test_unverified_controls_and_unrelated_pages_are_rejected(self):
        frame = np.zeros((1060, 1200, 3), np.uint8)
        with self.assertRaises(Unreadable):
            locate(frame)
        menu = Menu(frame, (0, 0), 1)
        for action in ("next", "toggle", "trash"):
            with self.assertRaises(Unreadable):
                menu.control(action)

    def test_both_start_views_return_to_first_pet(self):
        for expanded in (True, False):
            book = Book(expanded, [EPIC, ADULT])
            pets = list(scan(book, Mock(), limit=2))
            self.assertEqual(book.clicks, ["toggle", "next"] * 2)
            self.assertEqual((book.index, book.expanded), (0, expanded))
            self.assertEqual(pets[0], replace(EPIC, pool=POOL))
            self.assertEqual(pets[1].socket, "Locked")

    def test_cached_collection_stays_in_full_view_until_wrap(self):
        saved = [replace(EPIC, pool=POOL), replace(ADULT, pool=full(ADULT).pool)]
        for expanded in (True, False):
            book = Book(expanded, [EPIC, ADULT])
            pets = list(scan(book, Mock(), known=saved))
            self.assertEqual(pets, saved)
            self.assertEqual(book.clicks, ["next", "next"] if expanded else
                             ["toggle", "next", "next", "toggle"])
            self.assertEqual((book.index, book.expanded), (0, expanded))

    def test_socket_cache_requires_a_complete_match(self):
        saved = replace(EPIC, pool=POOL, socket="Fire-Dealer")
        for prior in (
                replace(saved, trained=(1, *saved.trained[1:])),
                replace(saved, xp=saved.xp - 1),
                replace(saved, xp=None, xp_max=None),
                replace(saved, xp_max=saved.xp_max + 1),
                replace(saved, pool=(*POOL[:-1], "Rare")),
                replace(saved, name="Other"),
                replace(saved, body="Other")):
            with self.subTest(prior=prior):
                book = Book(True, [EPIC, ADULT])
                pet = next(scan(book, Mock(), known=[prior]))
                self.assertEqual(book.clicks, ["toggle"])
                self.assertEqual(pet.socket, "Empty")

    def test_wrap_checks_pool_even_when_first_read_was_regular(self):
        book = Book(False, [EPIC, ADULT])
        known = replace(ADULT, pool=full(ADULT).pool)
        result = scan(book, Mock(), known=[known])
        next(result)
        next(result)
        book.pets[0] = replace(EPIC, socket="Fire-Dealer")  # Different pool in the fake book.
        with self.assertRaisesRegex(Unreadable, "talent pool"):
            next(result)

    def test_nineteenth_pet_saves_even_without_xp(self):
        previous = [replace(EPIC, name=f"Pet {n}") for n in range(18)]
        saved = [replace(pet, pool=full(pet).pool) for pet in previous]
        last = replace(ADULT, xp=None, xp_max=None)
        book = Book(True, [*previous, last])
        pets = list(scan(book, Mock(), known=saved))
        self.assertEqual(len(pets), 19)
        self.assertEqual(book.clicks, ["next"] * 18 + ["toggle", "next", "toggle"])
        self.assertEqual(book.index, 0)
        self.assertEqual(pets[-1], replace(last, pool=full(last).pool))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "pets.json")
            merge_collection(path, saved)
            merge_collection(path, pets)
            self.assertEqual(load_collection(path), pets)

    def test_refresh_changed_caps_and_keep_socket_if_starting_regular(self):
        prior = replace(EPIC, pool=POOL, caps=(319, *EPIC.caps[1:]))
        book = Book(True, [EPIC, ADULT])
        first = next(scan(book, Mock(), known=[prior]))
        self.assertEqual(book.clicks, ["toggle"])
        self.assertEqual(first.socket, EPIC.socket)
        book = Book(False, [EPIC, ADULT])
        first = next(scan(book, Mock(), known=[replace(EPIC, pool=POOL, socket="Mighty")]))
        self.assertEqual(first.socket, EPIC.socket)
        self.assertEqual(book.clicks, ["toggle"])

    def test_fresh_scan_alternates_then_restores_once_on_wrap(self):
        pets = [replace(EPIC, name=f"Pet {i}") for i in range(18)]
        jewel = replace(EPIC, name="Bubbles", age="Ultra", xp=None, xp_max=None,
                        xp_maxed=True, talents=(*EPIC.talents, "Mighty"), socket="Fire-Dealer")
        for expanded in (True, False):
            book = Book(expanded, [*pets, jewel])
            result = list(scan(book, Mock()))
            self.assertEqual(book.clicks, ["toggle", "next"] * 19 + ["toggle"])
            self.assertEqual((book.index, book.expanded), (0, expanded))
            self.assertEqual(result[-1].socket, "Fire-Dealer")
            self.assertNotIn("Fire-Dealer", result[-1].pool)
            self.assertTrue(result[-1].xp_maxed)

    def test_socket_is_not_a_sixth_natural_talent(self):
        frame = np.zeros((1060, 1200, 3), np.uint8)
        frame[359:397, 35:290] = (60, 70, 170)
        frame[810:980, 60:480] = (90, 160, 180)
        for i in range(5):
            frame[425+i*66:440+i*66, 100:260] = (0, 255, 255)
        frame[740:777, 60:488] = (0, 60, 0)
        frame[750:770, 170:320] = (0, 130, 255)
        menu = Menu(frame, (0, 0), 1)
        header = "Doctor Bubbles\nSun Serpent\nULTRA.\nMAX\n6/6\nMAX (255)\nMAX (250)\nMAX (260)\nMAX (260)\nMAX (250)"
        talents = "Fire-Giver\nFire Assailant\nPain-Giver\nCritical Striker\nCritical Hitter"
        with patch("src.utils.pet_menu._text", side_effect=[header, "FIRE-DEALER", talents]):
            pet = read_menu(menu)
        self.assertEqual(pet.talents, tuple(talents.splitlines()))
        self.assertEqual(pet.socket, "Fire-Dealer")
        self.assertEqual(pet.experience_label, "Max XP")
        self.assertEqual(Pet.decode(asdict(pet)), pet)
        with patch("src.utils.pet_menu._text", side_effect=[header, "", talents]):
            self.assertEqual(read_menu(menu).socket, "Unknown")
        with patch("src.utils.pet_menu._text", side_effect=[header, "SOCKET", "6/6"] * 2):
            frame[740:777, 60:488] = (0, 0, 0)
            with self.assertRaisesRegex(Unreadable, "talent count"):
                read_menu(menu)

    def test_xp_missing_in_one_view_or_rescan(self):
        unknown = replace(ADULT, xp=None, xp_max=None)
        self.assertEqual(combine(unknown, full(ADULT)).xp, ADULT.xp)
        self.assertEqual(combine(ADULT, full(unknown)).xp, ADULT.xp)
        with self.assertRaises(Unreadable):
            combine(ADULT, replace(full(ADULT), xp=1))
        with self.assertRaises(ValueError):
            replace(ADULT, xp=None)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "pets.json")
            merge_collection(path, [ADULT])
            self.assertEqual(merge_collection(path, [unknown]), [ADULT])
            older = replace(unknown, age="Ancient", talents=(*ADULT.talents, "Mighty"))
            self.assertEqual(merge_collection(path, [older]), [older])

    def test_missing_xp_line_does_not_shift_stats_or_hide_other_errors(self):
        frame = np.zeros((1060, 1200, 3), np.uint8)
        frame[359:397, 35:290] = (60, 70, 170)
        for i in (0, 1):
            frame[425+i*66:440+i*66, 100:260] = (0, 255, 255)
        menu = Menu(frame, (0, 0), 1)
        header = "Scout\nEnchanted Armament\nAdult\n2/5\n1/255\n1/250\n1/260\n1/260\n1/250"
        talents = "\n".join(full(ADULT).pool)
        with patch("src.utils.pet_menu._text", side_effect=[header, header, "", talents] * 2):
            pet = read_menu(menu)
        self.assertIsNone(pet.xp)
        self.assertEqual(pet.caps, (255, 250, 260, 260, 250))
        self.assertEqual(pet.pool, full(ADULT).pool)
        bad = header.replace("1/255", "1/???")
        with patch("src.utils.pet_menu._text", side_effect=[bad, bad, "", ""] * 2):
            with self.assertRaisesRegex(Unreadable, "Strength"):
                read_menu(menu)

    def test_no_further_clicks_on_page_disagreement(self):
        book = Mock()
        book.read.side_effect = [(SimpleNamespace(expanded=False), EPIC),
                                 (SimpleNamespace(expanded=True), full(ADULT))]
        with self.assertRaises(Unreadable):
            list(scan(book, Mock()))
        self.assertEqual(book.click.call_count, 1)
        with self.assertRaises(Unreadable):
            combine(replace(EPIC, talents=(*EPIC.talents[:3], "Mighty")), full(EPIC))

    def test_stuck_arrow_keeps_one_verified_record(self):
        book = Book(False, [ADULT])
        result = scan(book, Mock())
        self.assertEqual(next(result).key, ADULT.key)
        with self.assertRaises(Unreadable):
            next(result)
        self.assertEqual(book.clicks.count("next"), 1)

    def test_stat_formats(self):
        self.assertEqual(_pair("MAX (254)"), (254, 254))
        self.assertEqual(_pair("1 / 249"), (1, 249))
        with self.assertRaises(Unreadable):
            _pair("254")

    def test_number_mask_removes_bar_edges_without_clipping_digits(self):
        digits = np.zeros((42, 224), np.uint8)
        digits[7:35, 80:96] = 255
        digits[3:37, 120:124] = 255
        crop = digits.copy()
        crop[:2, :220] = 255
        crop[-1, :173] = 255
        crop[5:38, -2:] = 255
        self.assertTrue(np.array_equal(_number_mask(crop), digits))
        self.assertTrue(crop[0, 0])  # Other crops can share the original mask.

    @patch("src.utils.pet_menu._text", return_value="245/295")
    def test_retry_invalid_strength_in_isolation(self, read):
        field = np.zeros((42, 224), np.uint8)
        self.assertEqual(_read_number("Strength", "__ 245/295,", field), (245, 295))
        read.assert_called_once_with(field)
        self.assertEqual(_read_number("Power", "MAX (245)", field), (245, 245))
        self.assertEqual(read.call_count, 1)

    @patch("src.utils.pet_menu._text")
    def test_missing_teen_digit_retries_enlarged_count_and_requires_a_valid_read(self, read):
        field = np.zeros((37, 77), np.uint8)
        field[5:31, 18:31] = 255
        read.side_effect = ["/5", "1/5"]
        self.assertEqual(_read_number("talent count", "/5", field), (1, 5))
        self.assertEqual([c.args[0].shape for c in read.call_args_list], [(37, 77), (74, 154)])
        for retry in ("/5", "1/6", "7/5"):
            read.side_effect = ["/5", retry]
            with self.assertRaisesRegex(Unreadable, "talent count"):
                _read_number("talent count", "/5", field)
        # A legible different count must reach the age check unchanged.
        read.side_effect = ["2/5"]
        self.assertEqual(_read_number("talent count", "/5", field), (2, 5))

    @patch("src.utils.pet_menu._text", return_value="2?5/295")
    def test_unclear_or_impossible_number_stops_with_field_name(self, read):
        for label, raw in (("Strength", "245/295]"), ("Intellect", "271/16"),
                           ("XP", "32/?125"), ("talent count", "4/6")):
            with self.subTest(label=label), self.assertRaisesRegex(Unreadable, label):
                _read_number(label, raw, np.zeros((42, 224), np.uint8))


class PetStrategyTests(unittest.TestCase):
    def test_possible_slots_are_not_known_talents(self):
        pet = replace(EPIC, pool=POOL)
        plan = recommend(rank([pet, ADULT], EXAMPLE), EXAMPLE)
        self.assertEqual(plan.parent.pet, ADULT)
        self.assertEqual(plan.route, "kiosk")
        self.assertIn("Mighty", plan.search)
        self.assertEqual(plan.pair.missing, ("Mighty",))
        chosen = recommend(rank([pet, ADULT], EXAMPLE), EXAMPLE, pet)
        self.assertEqual(chosen.parent.pet, pet)
        self.assertEqual(chosen.search, ("Mighty", "Fire-Dealer"))
        self.assertEqual(chosen.parent.fit.slots, (("Fire-Dealer", (7,)), ("Mighty", (9, 10))))
        self.assertEqual(chosen.parent.fit.gap, 0)
        self.assertEqual(len(chosen.parent.matches), 3)

    def test_compatible_talents_cannot_share_one_slot(self):
        pool = ("Rare",) * 9 + ("Ultra-Rare",)
        fit = check_pool(pool, ("Fire-Dealer", "Mighty"))
        self.assertEqual(fit.gap, 1)
        self.assertIsNone(check_pool(pool, ("Unknown Talent",)))
        self.assertIsNone(check_pool(("Spell-Proof", "Fire-Giver") + pool[2:], ("Mighty",)))

    def test_pool_breaks_visible_tie_only_with_comparable_scans(self):
        zoe = replace(EPIC, pool=POOL)
        other = replace(EPIC, name="Amber", pool=(*POOL[:8], "Rare", "Common"))
        self.assertEqual(assess(other, EXAMPLE).fit.gap, 1)
        self.assertEqual([r.place for r in rank([zoe, other, replace(EPIC, name="Scout")],
                                                EXAMPLE)], [1, 1, 1])
        results = rank([other, zoe], EXAMPLE)
        self.assertEqual([(r.pet.name, r.place) for r in results], [("Zoe", 1), ("Amber", 2)])
        equal = replace(zoe, name="Also", pool=(*POOL[:9], "Rare"))
        self.assertEqual([r.place for r in rank([zoe, equal], EXAMPLE)], [1, 1])

    def test_pair_uses_confirmed_natural_talents_and_adequate_caps(self):
        partner = replace(ADULT, name="Partner", talents=("Mighty", "Fire-Dealer"),
                          caps=(319, *ADULT.caps[1:]))
        plan = recommend(rank([EPIC, ADULT, partner], EXAMPLE), EXAMPLE)
        self.assertEqual(plan.route, "pair")
        self.assertEqual({plan.pair.first.pet, plan.pair.second.pet}, {EPIC, partner})
        self.assertEqual(plan.search, ())
        for invalid in (replace(partner, body="Sun Serpent"),
                        replace(partner, caps=(319, 200, 200, 200, 200)),
                        replace(ADULT, caps=partner.caps, socket="Mighty")):
            self.assertEqual(recommend(rank([EPIC, invalid], EXAMPLE), EXAMPLE).route, "kiosk")

    def test_avoid_an_unnecessary_hatch(self):
        ready = replace(ADULT, age="Mega", talents=EXAMPLE.talents, caps=(319, *ADULT.caps[1:]))
        for pet, route in [(ready, "complete"), (replace(ADULT, socket="Unknown"), "verify"),
                           (replace(ADULT, body="Sun Serpent"), "fresh"),
                           (replace(ADULT, caps=(200,) * 5), "fresh"),
                           (replace(ADULT, age="Teen", talents=("Pain-Giver",)), "train")]:
            self.assertEqual(recommend(rank([pet], EXAMPLE), EXAMPLE).route, route)


class GalleryTests(unittest.TestCase):
    def test_epic_progress_includes_naturally_learned_jewel_and_compares_pools(self):
        lexie = replace(EPIC, name="Plucky Lexie",
                        talents=("Fire-Giver", "Spell-Proof", "Fire-Dealer", "Armor Breaker"),
                        pool=("Rare", "Fire-Giver", "Ultra-Rare", "Spell-Proof", "Uncommon",
                              "Epic", "Fire-Dealer", "Common", "Armor Breaker", "Ultra-Rare"))
        lucky = replace(EPIC, name="Princess Lucky", socket="Unknown", caps=(320, 249, 260, 260, 250),
                        talents=("Fire-Giver", "Pain-Giver", "Spell-Proof", "Mighty"),
                        pool=("Rare", *POOL[:3], "Rare", "Ultra-Rare", "Common", "Mighty", "Epic", "Ultra-Rare"))
        entries = rank_collection([ADULT, EPIC, lexie, lucky], EXAMPLE)
        self.assertEqual([e.pet for e in entries], [lucky, lexie, EPIC, ADULT])
        self.assertEqual([len(e.matches) for e in entries], [4, 4, 3, 2])
        self.assertEqual([e.place for e in entries], [1, 2, 3, 4])
        self.assertIn("Armor Breaker", entries[1].matches)
        self.assertEqual(entries[1].outside, ())
        self.assertEqual(entries[0].fit.gap, 0)
        self.assertEqual(entries[1].fit.gap, 1)

    def test_goal_change_body_and_socket(self):
        other = replace(EPIC, body="Sun Serpent")
        goal = replace(EXAMPLE, body=other.body, jewel="Fire-Boon")
        self.assertEqual(rank_collection([other, ADULT], EXAMPLE)[0].pet, ADULT)
        best = rank_collection([other, ADULT], goal)[0]
        self.assertEqual(best.pet, other)
        self.assertEqual(len(best.matches), 4)
        with_jewel = replace(EPIC, name="Zelda", socket="Fire-Dealer")
        entries = rank_collection([EPIC, with_jewel], EXAMPLE)
        self.assertEqual(entries[0].pet, with_jewel)
        self.assertEqual(entries[0].matches, entries[1].matches)
        self.assertEqual([r.place for r in rank_collection([EPIC, with_jewel], replace(EXAMPLE, jewel=""))],
                         [1, 1])


class PetGuideTests(unittest.TestCase):
    def test_equal_parents_share_a_rank_and_visibility_only_sorts_the_tie(self):
        other = replace(EPIC, name="Amber", xp=0)
        known = replace(EPIC, pool=POOL)
        lower = replace(ADULT, talents=("Fire-Dealer", "Fire-Boon"))
        teen = replace(ADULT, name="Young", age="Teen", talents=("Fire-Dealer",))
        different = replace(ADULT, body="Sun Serpent")
        results = rank([teen, other, different, lower, known], EXAMPLE)
        self.assertEqual([r.pet for r in results], [known, other, lower, teen, different])
        self.assertEqual([r.place for r in results], [1, 1, 2, 0, 0])
        self.assertEqual(rank([different, teen], EXAMPLE)[0].place, 0)

    def test_rank_follows_the_goal(self):
        low = replace(ADULT, name="Low", caps=(200,) * 5)
        self.assertEqual([r.place for r in rank([low, EPIC, ADULT], EXAMPLE)], [1, 2, 3])
        self.assertEqual(rank([low, EPIC, ADULT], EXAMPLE)[0].pet, ADULT)
        goal = replace(EXAMPLE, talents=(*EPIC.talents, "Mighty"))
        self.assertEqual(rank([ADULT, EPIC], goal)[0].pet, EPIC)

    def test_rank_uses_caps_and_excludes_jewel(self):
        best, other = rank([EPIC, ADULT], EXAMPLE)
        self.assertTrue(best.base)
        self.assertFalse(best.short)
        self.assertEqual(best.advice(EXAMPLE, None)[0], "Keep as a parent")
        self.assertEqual(best.advice(EXAMPLE, ADULT)[0], "Train one stage")
        self.assertEqual(other.missing, ("Fire-Dealer", "Mighty"))
        self.assertEqual(other.outside, ("Fire-Boon",))
        self.assertEqual(other.advice(EXAMPLE, None)[0], "Stop training")
        self.assertTrue(assess(replace(ADULT, caps=(200,) * 5), EXAMPLE).short)
        self.assertTrue(assess(full(ADULT), EXAMPLE).uncertain)

    def test_mighty_is_not_counted_twice(self):
        pet = replace(ADULT, caps=(319, *ADULT.caps[1:]), talents=("Mighty", "Pain-Giver"))
        self.assertEqual(pet.base_caps(), EXAMPLE.caps)
        self.assertTrue(assess(pet, EXAMPLE).base)

    def test_merge_preserves_other_pets_and_view_details(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "pets.json")
            merge_collection(path, [EPIC, ADULT])
            merge_collection(path, [full(EPIC)])
            merge_collection(path, [EPIC])
            expected = [replace(EPIC, pool=POOL), ADULT]
            self.assertEqual(load_collection(path), expected)
            with self.assertRaises(ValueError):
                merge_collection(path, [replace(EPIC, xp=0)])
            self.assertEqual(load_collection(path), expected)
            path.write_text("corrupt", encoding="utf-8")
            with self.assertRaises(ValueError):
                merge_collection(path, [ADULT])
            self.assertEqual(path.read_text(encoding="utf-8"), "corrupt")

    def test_conflicts_preserve_original_and_save_new_pets(self):
        old = replace(EPIC, pool=POOL)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "pets.json")
            merge_collection(path, [old])
            for changed in (
                    replace(old, pool=(*POOL[:-1], "Rare")),
                    replace(old, pool=(POOL[1], POOL[0], *POOL[2:])),
                    replace(old, caps=(old.caps[0] + 1, *old.caps[1:])),
                    replace(old, trained=(1, *old.trained[1:])),
                    replace(old, talents=("Mighty", *old.talents[1:]), pool=("Mighty", *POOL[1:]))):
                with self.subTest(changed=changed):
                    conflicts = {}
                    merged = merge_collection(path, [changed, ADULT], conflicts=conflicts)
                    self.assertIn(old.key, conflicts)
                    self.assertEqual(merged, [old, ADULT])
                    self.assertEqual(load_collection(path), merged)

    def test_verified_training_and_newly_revealed_slots_update_in_place(self):
        pool = ("Pain-Giver", "Fire-Dealer", "Ultra-Rare", *(("Rare",) * 7))
        adult = replace(ADULT, pool=pool)
        trained = replace(adult, trained=(10,) * 5, xp=100)
        ancient = replace(trained, age="Ancient", xp=1, xp_max=1050, socket="Empty",
                          caps=(trained.caps[0] + 65, *trained.caps[1:]),
                          talents=(*trained.talents, "Mighty"),
                          pool=(*pool[:2], "Mighty", *pool[3:]))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "pets.json")
            merge_collection(path, [adult])
            with self.assertRaisesRegex(ValueError, "stats"):
                merge_collection(path, [replace(trained, xp=0)])
            self.assertEqual(merge_collection(path, [trained]), [trained])
            with self.assertRaisesRegex(ValueError, "slot"):
                merge_collection(path, [replace(ancient, pool=(*pool[:3], "Mighty", *pool[4:]))])
            self.assertEqual(merge_collection(path, [ancient]), [ancient])
            self.assertEqual(merge_collection(path, [ancient]), [ancient])
            self.assertEqual(load_collection(path), [ancient])

    def test_rejects_corrupt_fields(self):
        for bad in (dict(pool=POOL[:9]), dict(talents="abcd"), dict(caps=(1,) * 5)):
            with self.assertRaises(ValueError):
                Pet.decode({**asdict(EPIC), **bad})
