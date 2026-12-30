"""Offline lookup of public wiki facts. Keep this separate from fight history."""
from functools import lru_cache
import json
import re
from tempfile import NamedTemporaryFile
from pathlib import Path

from src.wizard_profiles import account_folder


def catalog_path():
    return account_folder() / "enemy-wiki.json"


def install(data):
    # A blocked, empty or partial response must not destroy the last good catalog.
    if (len(data["creatures"]) < 500 or len(data["spells"]) < 150
            or not any(row.get("spells") and row.get("health") for row in data["creatures"].values())):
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


def display_name(title):
    return re.sub(r"\s*\((?:creature|spell)\)$", "", title, flags=re.I).strip()


def token(text):
    return re.sub("[^a-z0-9]", "", text.casefold())


def _details(row, creatures, spells):
    details = []
    for name in row["spells"]:
        key = display_name(name).casefold()
        details.append(spells.get(name.casefold()) or spells.get(key + " (spell)")
                       or spells.get(key) or {"name": name})
    return dict(row, count=len(creatures), spell_count=len(spells),
                url=f"https://wizard101.fandom.com/wiki/Special:PermanentLink/{row['revision']}",
                details=details)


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
            return _details(row, creatures, spells)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


@lru_cache(maxsize=1)
def _index(path, timestamp):
    creatures, spells = _read(path, timestamp)
    index = {}
    for row in creatures.values():
        title = row["name"]
        name = token(display_name(title))
        if not name or not isinstance(row.get("locations"), list):
            continue
        plural = name[:-1]+"ies" if name.endswith("y") else name+"s"
        for zone in row["locations"]:
            location = token(zone)
            if location:
                for variant in {name, name+"s", plural, name+"es" if name.endswith(("s", "sh", "ch", "x")) else name}:
                    index.setdefault((variant, location), set()).add((title, zone))
    return index, creatures, spells


def resolve(objective):
    """Match one entire name and location, including names containing 'in'."""
    text = token(objective)
    match = re.fullmatch(r"defeat([a-z0-9]+?)(?:(\d{1,3})of(\d{1,3}))?", text)
    if not match or (match[2] and int(match[2]) >= int(match[3])):
        raise RuntimeError("Quest enemy unsupported")
    try:
        path = catalog_path()
        index, creatures, spells = _index(path, path.stat().st_mtime_ns)
        found = set()
        body = match[1]
        for split in re.finditer("in", body):
            subject = body[:split.start()].split("andcollect", 1)[0]
            location = body[split.end():]
            found.update(index.get((subject, location), ()))
        if len(found) != 1:
            raise RuntimeError("Quest enemy ambiguous" if found else "Quest enemy unsupported")
        title, zone = found.pop()
        return _details(creatures[title.casefold()], creatures, spells), zone
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise RuntimeError("Quest catalog unavailable") from None
