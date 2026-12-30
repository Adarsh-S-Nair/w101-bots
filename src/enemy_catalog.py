"""Offline lookup of public wiki facts. Keep this separate from fight history."""
from datetime import datetime
from functools import lru_cache
import json
import re
from tempfile import NamedTemporaryFile
from pathlib import Path

from src.wizard_profiles import account_folder


BASELINE = Path(__file__).resolve().parents[1] / "assets" / "enemy-wiki.json"
MINIMUM = (500, 150)


def catalog_path():
    """Writable account-wide refresh target, separate from the Git checkout."""
    return account_folder() / BASELINE.name


def _validate(data):
    creatures, spells = data["creatures"], data["spells"]
    if (len(creatures) < MINIMUM[0] or len(spells) < MINIMUM[1]
            or not any(row.get("spells") and row.get("health") for row in creatures.values())):
        raise ValueError("Incomplete creature or spell catalog")
    for section, fields in ((creatures, ("spells", "locations", "minions")), (spells, ("types",))):
        for title, row in section.items():
            if (not title or row["name"] != title or type(row["revision"]) is not int
                    or any(not isinstance(row[key], list) or
                           not all(isinstance(s, str) for s in row[key]) for key in fields)):
                raise ValueError("Invalid wiki record")
    updated = datetime.fromisoformat(data["updated"].replace("Z", "+00:00"))
    if updated.tzinfo is None:
        raise ValueError("Missing catalog time zone")
    return updated


def install(data, *, baseline=False):
    """Only explicit maintainer refreshes may replace the tracked snapshot."""
    _validate(data)
    path = BASELINE if baseline else catalog_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    file = NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8", newline="\n")
    temp = Path(file.name)
    try:
        with file as out:
            json.dump(data, out, ensure_ascii=False, indent=2, sort_keys=True)
            out.write("\n")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    _load.cache_clear()
    return path


def _stamp(path):
    try:
        stat = path.stat()
        return path, stat.st_mtime_ns, stat.st_size
    except OSError:
        return path, None, None


def _catalog():
    return _load(_stamp(BASELINE), _stamp(catalog_path()))


@lru_cache(maxsize=1)
def _load(*sources):
    # Compare import times, not checkout times. Prefer the repository on ties
    # so a reviewed baseline correction replaces an identical local import.
    newest = None
    for path, timestamp, _ in sources:
        if timestamp is None:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf8"))
            updated = _validate(data)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
        if newest is None or updated > newest:
            newest, selected = updated, data
    if newest is None:
        raise ValueError("No usable enemy guide")
    creatures = {name.casefold(): row for name, row in selected["creatures"].items()}
    spells = {name.casefold(): row for name, row in selected["spells"].items()}
    return creatures, spells, _index(creatures)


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
    try:
        creatures, _, _ = _catalog()
        return sorted((row["name"] for row in creatures.values()), key=str.casefold)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []


def lookup(name):
    try:
        creatures, spells, _ = _catalog()
        row = creatures.get(name.casefold())
        if row and isinstance(row.get("spells"), list):
            return _details(row, creatures, spells)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _index(creatures):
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
    return index


def resolve(objective):
    """Match one entire name and location, including names containing 'in'."""
    text = token(objective)
    match = re.fullmatch(r"defeat([a-z0-9]+?)(?:(\d{1,3})of(\d{1,3}))?", text)
    if not match or (match[2] and int(match[2]) >= int(match[3])):
        raise RuntimeError("Quest enemy unsupported")
    try:
        creatures, spells, index = _catalog()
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
