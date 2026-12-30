"""Small offline catalog. Never depend on the user's launcher data for tests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from src import enemy_catalog
from src.quest_combat import ATTACKS, Enemy


STARTER_HITS = tuple(a for a in ATTACKS.values() if a.cost == 1)
LOST_SOUL = Enemy("Lost Soul", 55, 1, STARTER_HITS)
SKELETAL_PIRATE = Enemy("Skeletal Pirate", 80, 1, STARTER_HITS)


def creature(name, hp, spells, zone="Unicorn Way", **fields):
    return dict(name=name, health=hp, locations=[zone], spells=spells, **{"revision": 1, "minions": [], **fields})


def catalog(test):
    temp = TemporaryDirectory()
    test.addCleanup(temp.cleanup)
    root = Path(temp.name)
    folder = patch.multiple(enemy_catalog, account_folder=lambda: root, MINIMUM=(1, 1),
                            BASELINE=root / "bundled" / "enemy-wiki.json")
    folder.start()
    test.addCleanup(folder.stop)
    rows = [
        creature("Lost Soul", 65, ["Thunder Snake", "Imp", "Dark Sprite", "Frost Beetle"],
                 page=25494, revision=165327, natural_school="Ice", damage_per_pip=90),
        creature("Skeletal Pirate (Creature)", 95, ["Scarab", "Blood Bat", "Fire Cat", "Imp"],
                 page=2316, revision=165326, natural_school="Death", damage_per_pip=90),
        creature("Copper Wisp (Creature)", 87, ["Spark", "Flash"], "Tin Mine"),
        creature("Copper Wisp", 325, ["Spark"], "Tin Tower"),
        creature("Hollow Fairy", 120, ["Imp", "Unmodeled Effect"], "Tin Mine"),
    ]
    spells = [
        dict(name="Spark (Spell)", revision=1, school="Storm", accuracy=90, range=[65, 105], pips="1", types=["Damage"]),
        dict(name="Flash", revision=1, school="Life", accuracy=100, range=[220, 220], pips="2", types=["Damage"]),
    ]
    path = enemy_catalog.catalog_path()
    path.write_text(json.dumps(dict(updated="2026-01-01T00:00:00Z", creatures={r["name"]: r for r in rows},
                                    spells={s["name"]: s for s in spells})), encoding="utf8")
    return path
