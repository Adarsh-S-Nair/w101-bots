from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from src.pet_builds import EXAMPLE, MAX_CAPS, bonuses, load_builds, save_builds, summary


class PetBuildTests(unittest.TestCase):
    def test_armament_display_maximum_and_rounding(self):
        values = bonuses(EXAMPLE.caps, EXAMPLE.slots)
        self.assertEqual([v.value for v in values], [11, 7, 7, 11, 65, 4])
        self.assertTrue(all(v.value == v.maximum for v in values))
        self.assertEqual(values[0].raw, 105300)
        self.assertLess(values[0].raw, values[0].limit)
        # 1400 weighted points is precisely the 10.5 / 3.5 boundary.
        edge = bonuses((252, 249, 259, 259, 248), EXAMPLE.slots)
        self.assertEqual((edge[0].value, edge[5].value), (11, 4))
        low = bonuses((251, 249, 259, 259, 248), EXAMPLE.slots)
        self.assertEqual((low[0].value, low[5].value), (10, 3))

    def test_triple_double_with_and_without_mighty_jewel(self):
        talents = EXAMPLE.talents[:4] + ("Spell-Defying",)
        plain = bonuses(MAX_CAPS, talents + ("",))
        self.assertEqual([v.value for v in plain[:-1]], [10, 6, 6, 10, 5])
        self.assertIsNone(plain[-1])
        boosted = bonuses(MAX_CAPS, talents + ("Mighty",))
        self.assertEqual([v.value for v in boosted], [11, 7, 7, 11, 6, 65])
        self.assertIn("+17% resist", summary(boosted, EXAMPLE.body))

    def test_stat_dependencies(self):
        slots = ("Death-Dealer", "Armor Breaker", "Sharp-Shot", "Defender",
                 "Mana Bounty", "Health Gift")
        base = bonuses(MAX_CAPS, slots)
        self.assertEqual([v.value for v in base], [10, 3, 6, 30, 127, 129])
        for attribute, affected in enumerate(("01", "234", "125", "0345", "012345")):
            caps = list(MAX_CAPS)
            caps[attribute] -= 10
            values = bonuses(caps, slots)
            self.assertEqual("".join(str(i) for i, v in enumerate(values) if v.raw < v.limit),
                             affected)

    def test_energy_and_mixed_schools(self):
        slots = ("Energy", "Big Energy", "Huge Energy", "Ultra Energy", "Fire-Dealer",
                 "Ice-Dealer")
        values = bonuses(MAX_CAPS, slots)
        self.assertEqual(summary(values, "Dapper Corgi"), "+58 energy")
        self.assertEqual(summary(values, EXAMPLE.body), "+50 energy")

    def test_build_validation_and_atomic_replace(self):
        for changes in (dict(name=""), dict(body=" "), dict(caps=(255, 250, 260, 260, 251)),
                        dict(caps=(1,)), dict(talents=("A",)), dict(jewel="fire-dealer")):
            with self.assertRaises(ValueError):
                replace(EXAMPLE, **changes).validate()
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "local", "pet-builds.json")
            self.assertEqual(load_builds(path), [])
            save_builds(path, [EXAMPLE])
            with patch.object(Path, "replace", side_effect=OSError), self.assertRaises(OSError):
                save_builds(path, [])
            self.assertEqual(load_builds(path), [EXAMPLE])
            for data in ('{}', '[null]', '[{"caps": [], "talents": []}]'):
                path.write_text(data, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_builds(path)
