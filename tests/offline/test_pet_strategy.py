"""Breeding decisions after each rescan. No game, saved collection or OCR needed."""
from dataclasses import replace
import unittest

from src.pet_builds import EXAMPLE
from src.pet_collection import Pet, rank
from src.pet_family import Family, Kiosk
from src.pet_strategy import recommend


DEALER, GIVER, PAIN, PROOF, MIGHTY = EXAMPLE.talents
LEXIE = Pet("Plucky Lexie", EXAMPLE.body, "Adult", 10, 525, (49, 1, 116, 71, 153),
            (254, 249, 259, 259, 250), (PROOF, DEALER), "Locked",
            ("Rare", "Uncommon", "Ultra-Rare", PROOF, "Uncommon", "Epic",
             DEALER, "Common", "Epic", "Ultra-Rare"))


def pet(name, *talents):
    age = ("Baby", "Teen", "Adult", "Ancient", "Epic", "Mega")[len(talents)]
    caps = (319 if MIGHTY in talents else 254, 249, 259, 259, 250)
    return Pet(name, EXAMPLE.body, age, 0, 525, (1,) * 5, caps, talents,
               "Locked" if len(talents) < 3 else "Empty")


B = pet("B", GIVER, MIGHTY)
C = pet("C", PROOF, DEALER, PAIN)
BREAKER = EXAMPLE.jewel
LEO = Kiosk("Young Leo", "Sparkling Elf", pool=(
    "Rare", "Uncommon", PAIN, PROOF, "Rare", DEALER, "Common", MIGHTY, BREAKER, "Ultra-Rare"))
EPIC_LEXIE = replace(pet(LEXIE.name, GIVER, PROOF, DEALER, BREAKER), xp=26, xp_max=2125,
                     pool=("Rare", GIVER, "Ultra-Rare", PROOF, "Uncommon", "Epic",
                           DEALER, "Common", BREAKER, "Ultra-Rare"))
NIKKI = replace(pet("Happy Nikki", GIVER, PAIN, PROOF, DEALER), xp=20, xp_max=2125,
                caps=(254, 249, 259, 260, 250),
                pool=("Rare", GIVER, PAIN, PROOF, "Uncommon", "Epic", DEALER, "Common", "Ultra-Rare", "Epic"))
LUCKY = replace(pet("Princess Lucky", GIVER, PAIN, PROOF, MIGHTY), socket="Unknown",
                xp=239, xp_max=2125, caps=(320, 249, 260, 260, 250),
                pool=("Rare", GIVER, PAIN, PROOF, "Rare", "Ultra-Rare", "Common",
                      MIGHTY, "Epic", "Ultra-Rare"))


def guide(*pets, selected=None):
    return recommend(rank(pets, EXAMPLE), EXAMPLE, selected)


class BreedingTests(unittest.TestCase):
    def test_kiosk_protects_one_highest_base_even_with_more_than_two_candidates(self):
        verified = replace(LUCKY, socket="Empty")
        for lucky, trainee, backup in ((LUCKY, LUCKY, EPIC_LEXIE), (verified, EPIC_LEXIE, verified)):
            pets = [lucky, C, EPIC_LEXIE, B]
            plan = recommend(rank(pets, EXAMPLE), EXAMPLE, donors=(LEO,))
            self.assertEqual((plan.route, plan.target, plan.parent.pet), ("train", "Mega", trainee))
            self.assertEqual([r.pet for r in plan.backups], [backup])
            self.assertEqual(plan.donor, LEO)
        self.assertIsNone(LUCKY.base_caps())
        # The socket can supply Mighty if Lexie learns Pain-Giver.
        lexie = rank([EPIC_LEXIE], EXAMPLE)[0]
        self.assertTrue(lexie.base)
        self.assertTrue(lexie.can_reach(5))
        self.assertEqual(lexie.fit.gap, 1)

    def test_kiosk_fallback_and_rebuilding_after_a_miss(self):
        missed = pet(LUCKY.name, *LUCKY.talents, "Armor Piercer")
        remy = pet("Remy", GIVER, DEALER, MIGHTY, "Armor Piercer")
        zoe = pet("Zoe", GIVER, PAIN, PROOF, "Fire-Boon")
        pets = [EPIC_LEXIE, missed, remy, zoe]
        retry = recommend(rank(pets, EXAMPLE), EXAMPLE, donors=(LEO,))
        self.assertEqual((retry.route, retry.parent.pet, retry.donor, retry.target),
                         ("kiosk", EPIC_LEXIE, LEO, "Epic"))
        for other, target in ((pet("Baby"), "Adult"), (B, "Ancient"), (C, "Epic")):
            plan = recommend(rank([*pets, other], EXAMPLE), EXAMPLE, donors=(LEO,))
            self.assertEqual((plan.route, plan.parent.pet, plan.target), ("train", other, target))
            self.assertEqual([r.pet for r in plan.backups], [EPIC_LEXIE])

    def test_verify_hidden_sole_backup_and_never_ignore_bad_caps(self):
        for other in (C, pet("Remy", GIVER, DEALER, MIGHTY, "Armor Piercer")):
            plan = recommend(rank([LUCKY, other], EXAMPLE), EXAMPLE, donors=(LEO,))
            self.assertEqual((plan.route, plan.parent.pet), ("verify", LUCKY))
        low = replace(LUCKY, caps=(300, 230, 220, 200, 200))
        plan = recommend(rank([EPIC_LEXIE, low], EXAMPLE), EXAMPLE, donors=(LEO,))
        self.assertEqual(plan.route, "kiosk")

    def test_fifth_match_identifies_the_remaining_jewel_without_another_hatch(self):
        for gained, jewel in ((DEALER, BREAKER), (BREAKER, DEALER)):
            mega = pet(LUCKY.name, *LUCKY.talents, gained)
            for age in ("Mega", "Ultra"):
                ranked = rank([EPIC_LEXIE, replace(mega, age=age)], EXAMPLE)
                plan = recommend(ranked, EXAMPLE, donors=(LEO,))
                self.assertEqual(plan.route, "complete")
                self.assertIn(jewel, plan.parent.advice(EXAMPLE, None)[1])
            hidden = replace(mega, socket="Unknown")
            plan = recommend(rank([EPIC_LEXIE, hidden], EXAMPLE), EXAMPLE, donors=(LEO,))
            self.assertEqual(plan.route, "verify")

    def test_only_a_fully_matching_donor_replaces_a_second_backup(self):
        pets = [EPIC_LEXIE, replace(LUCKY, socket="Empty")]
        for donor in (Kiosk("Unknown", "Elf"), replace(LEO, pool=(*LEO.pool[:8], "Fire-Boon", "Rare"))):
            plan = recommend(rank(pets, EXAMPLE), EXAMPLE, donors=(donor,))
            self.assertEqual(plan.route, "pair")
        goal = replace(EXAMPLE, jewel="")
        self.assertFalse(rank([EPIC_LEXIE], goal)[0].base)

    def test_keep_nikki_if_lexie_fails_and_finish_if_she_learns_pain_giver(self):
        family = Family().record(EXAMPLE, EPIC_LEXIE, LEO, NIKKI, "2026-12-19")
        settings = dict(donors=family.donors(EXAMPLE), generations=family.generations(EXAMPLE))
        for outcome, route, parent in (("Fire-Boon", "kiosk", NIKKI), (PAIN, "complete", None)):
            mega = pet(LEXIE.name, *EPIC_LEXIE.talents, outcome)
            plan = recommend(rank([mega, NIKKI], EXAMPLE), EXAMPLE, **settings)
            self.assertEqual((plan.route, plan.parent.pet), (route, parent or mega))
            if plan.route == "kiosk":
                self.assertEqual(plan.donor, LEO)
            else:
                self.assertEqual(plan.parent.missing, (MIGHTY,))

    def test_generation_breaks_ties_but_never_overrides_better_pool_or_caps(self):
        for child, protected in ((replace(NIKKI, name="Child", xp=1000), "Child"),
                                 (replace(NIKKI, name="Child", caps=LEXIE.caps), NIKKI.name),
                                 (replace(EPIC_LEXIE, name="Child", caps=NIKKI.caps), NIKKI.name)):
            family = Family().record(EXAMPLE, NIKKI, LEO, child, "2026-12-20")
            family = family.record(EXAMPLE, EPIC_LEXIE, LEO, NIKKI, "2026-12-19")
            depths = family.generations(EXAMPLE)
            self.assertEqual((depths[NIKKI.key], depths[child.key]), (1, 2))
            self.assertEqual(family.generations(replace(EXAMPLE, name="Other")), {})
            plan = recommend(rank([NIKKI, child], EXAMPLE), EXAMPLE,
                             donors=family.donors(EXAMPLE), generations=depths)
            self.assertEqual(plan.backups[0].pet.name, protected)
            self.assertNotEqual(plan.parent.pet.name, protected)

    def test_project_protects_the_better_pool_with_one_backup_and_a_known_donor(self):
        donor = Kiosk("Visitor", "Other", pool=("Rare", "Uncommon", PAIN, PROOF, "Rare",
                                                DEALER, "Common", MIGHTY, "Armor Breaker", "Ultra-Rare"))
        first = replace(pet("A", GIVER, PROOF, DEALER), xp=400,
                        pool=("Rare", GIVER, "Ultra-Rare", PROOF, "Uncommon",
                              "Epic", DEALER, "Common", "Epic", "Ultra-Rare"))
        second = replace(pet("B", GIVER, DEALER, MIGHTY),
                         pool=("Rare", GIVER, "Ultra-Rare", "Epic", "Rare", DEALER,
                               "Common", MIGHTY, "Epic", "Ultra-Rare"))
        family = Family().record(EXAMPLE, first, donor, second, "2026-12-16")
        donors = family.donors(EXAMPLE)
        ranked = rank([second, first], EXAMPLE)
        plan = recommend(ranked, EXAMPLE, donors=donors)
        self.assertEqual((plan.route, plan.target, plan.parent.pet), ("train", "Epic", first))
        self.assertEqual([r.pet for r in plan.backups], [second])
        self.assertEqual(recommend(ranked, EXAMPLE, second, donors=donors).route, "keep")
        self.assertEqual(recommend(ranked, EXAMPLE).route, "pair")
        self.assertFalse(family.donors(replace(EXAMPLE, name="Unrelated")))
        wrong = Family().record(EXAMPLE, first, donor, replace(second, body="Other"), "2026-12-16")
        self.assertFalse(wrong.donors(EXAMPLE))
        failed = pet("A", GIVER, PROOF, DEALER, "Fire-Boon")
        retry = recommend(rank([second, failed], EXAMPLE), EXAMPLE, donors=donors)
        self.assertEqual((retry.route, retry.parent.pet, retry.donor), ("kiosk", second, donor))
        promoted = replace(second, age="Epic", talents=(*second.talents, PROOF),
                           pool=(*second.pool[:3], PROOF, *second.pool[4:]))
        next_plan = recommend(rank([first, promoted], EXAMPLE), EXAMPLE, donors=donors)
        self.assertEqual(next_plan.backups[0].pet, promoted)
        self.assertEqual(next_plan.parent.pet, first)

    def test_start_with_kiosk_then_train_young_pet_before_another_hatch(self):
        plan = guide(LEXIE)
        self.assertEqual((plan.route, plan.search), ("kiosk", (MIGHTY, GIVER)))
        for young in [pet("B"), pet("B", MIGHTY)]:
            plan = guide(LEXIE, young)
            self.assertEqual((plan.route, plan.target, plan.parent.pet), ("train", "Adult", young))
            self.assertEqual([r.pet for r in plan.backups], [LEXIE])
        self.assertEqual(guide(LEXIE, pet("B", "Fire-Boon")).route, "kiosk")

    def test_two_adults_can_hatch_with_an_unconfirmed_fifth_talent(self):
        partner = replace(B, pool=("Rare", GIVER, "Ultra-Rare", "Epic", "Rare",
                                   "Ultra-Rare", "Common", MIGHTY, "Epic", "Ultra-Rare"))
        plan = guide(LEXIE, partner)
        self.assertEqual((plan.route, plan.target), ("pair", "Ancient"))
        self.assertEqual(plan.pair.missing, (PAIN,))
        self.assertEqual({r.pet for r in plan.pair.members}, {LEXIE, partner})
        self.assertEqual(guide(LEXIE, partner, selected=partner).parent.pet, partner)
        for young in [pet("C"), pet("C", PROOF)]:
            plan = guide(young, LEXIE, partner)
            self.assertEqual((plan.route, plan.target, plan.parent.pet), ("train", "Ancient", young))
            self.assertEqual({r.pet for r in plan.backups}, {LEXIE, partner})

    def test_incompatible_pools_need_outside_talents(self):
        blocked = replace(LEXIE, pool=("Rare", "Uncommon", "Rare", *LEXIE.pool[3:]))
        other = replace(B, pool=("Rare", GIVER, "Rare", "Epic", "Rare", "Rare",
                                 "Common", MIGHTY, "Epic", "Ultra-Rare"))
        plan = guide(blocked, other)
        self.assertEqual(plan.route, "kiosk")
        self.assertIn(PAIN, plan.search)

    def test_preserve_complementary_pair_and_promote_the_surplus_adult(self):
        for entries in [(LEXIE, B, C), (C, B, LEXIE)]:
            plan = guide(*entries)
            self.assertEqual((plan.route, plan.parent.pet, plan.target), ("train", LEXIE, "Ancient"))
            self.assertEqual({r.pet for r in plan.backups}, {B, C})
            for protected in (B, C):
                self.assertEqual(guide(*entries, selected=protected).route, "keep")
        # A different Ancient makes Lexie the more complementary backup.
        other = pet("D", GIVER, MIGHTY, PAIN)
        plan = guide(LEXIE, B, other)
        self.assertEqual(plan.parent.pet, B)
        self.assertEqual({r.pet for r in plan.backups}, {LEXIE, other})

    def test_failed_promotion_returns_to_the_preserved_pair(self):
        failed = pet(LEXIE.name, PROOF, DEALER, "Fire-Boon")
        plan = guide(failed, B, C)
        self.assertEqual((plan.route, plan.target), ("pair", "Ancient"))
        self.assertEqual({r.pet for r in plan.pair.members}, {B, C})
        self.assertEqual(guide(failed, B, C, selected=failed).route, "stop")

    def test_advance_to_epic_then_mega_and_finish_after_one_success(self):
        a = pet("A", GIVER, MIGHTY, PROOF)
        plan = guide(a, C)
        self.assertEqual((plan.route, plan.target), ("pair", "Epic"))
        e = pet("E", PAIN, PROOF, DEALER, GIVER)
        plan = guide(e, a, C)
        self.assertEqual((plan.route, plan.target, plan.parent.pet), ("train", "Epic", C))
        self.assertEqual({r.pet for r in plan.backups}, {a, e})
        f = pet("F", PAIN, PROOF, DEALER, MIGHTY)
        plan = guide(e, f)
        self.assertEqual((plan.route, plan.target), ("pair", "Mega"))
        self.assertEqual(guide(e, f, pet("G", "Fire-Boon")).route, "pair")
        plan = guide(e, f, pet("G", GIVER, PAIN, MIGHTY, DEALER))
        self.assertEqual((plan.route, plan.target, len(plan.backups)), ("train", "Mega", 2))
        final = pet("Final", *EXAMPLE.talents)
        self.assertEqual(guide(e, f, final).route, "complete")

    def test_do_not_risk_only_two_good_parents_or_use_bad_scans_as_backups(self):
        for extra in (replace(B, name="X", socket="Unknown"), replace(B, name="X", body="Other"),
                      replace(LEXIE, name="X", caps=(200,) * 5), pet("X", DEALER, "Fire-Boon"),
                      replace(LEXIE, pool=()), replace(B, xp=5)):
            with self.subTest(extra=extra):
                self.assertNotEqual(guide(LEXIE, B, extra).route, "train")

    def test_skip_training_when_missing_talents_cannot_fit_the_target_stage(self):
        blocked = replace(LEXIE, pool=(PROOF, DEALER) + ("Rare",) * 8)
        self.assertEqual(guide(blocked, B, C).route, "pair")


if __name__ == "__main__":
    unittest.main()
