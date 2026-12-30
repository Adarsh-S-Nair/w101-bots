"""Offline lookup of public wiki facts. Keep this separate from fight history."""
from functools import lru_cache
import json
from tempfile import NamedTemporaryFile
from pathlib import Path

from src.wizard_profiles import account_folder


def catalog_path():
    return account_folder() / "enemy-wiki.json"


def install(data):
    # A blocked, empty or partial response must not destroy the last good catalog.
    if (len(data["creatures"]) < 500 or len(data["spells"]) < 150
            or not data["creatures"].get("Lost Soul", {}).get("spells")):
        raise ValueError("Incomplete creature or spell catalog")
    path = catalog_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as file:
        json.dump(data, file, ensure_ascii=False, separators=(",", ":"))
    Path(file.name).replace(path)
    _read.cache_clear()


@lru_cache(maxsize=1)
def _read(path, timestamp):
    data = json.loads(path.read_text(encoding="utf8"))
    return ({name.casefold(): row for name, row in data["creatures"].items()},
            {name.casefold(): row for name, row in data["spells"].items()})


def names():
    path = catalog_path()
    try:
        creatures, _ = _read(path, path.stat().st_mtime_ns)
        return sorted((row["name"] for row in creatures.values()), key=str.casefold)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def lookup(name):
    path = catalog_path()
    try:
        creatures, spells = _read(path, path.stat().st_mtime_ns)
        row = creatures.get(name.casefold())
        if row and isinstance(row.get("spells"), list):
            return dict(row, count=len(creatures), spell_count=len(spells),
                        url=f"https://wizard101.fandom.com/wiki/Special:PermanentLink/{row['revision']}",
                        details=[spells.get(s.casefold(), {"name": s}) for s in row["spells"]])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
