"""Wizard-scoped storage. Child bot processes inherit a fixed folder key."""
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
from tempfile import mkdtemp


PROFILE_ENV = "W101_WIZARD_KEY"
EXPECTED_ENV = "W101_EXPECTED_WIZARD"
SCHOOLS = {"PYROMANCER": "Fire", "THAUMATURGE": "Ice", "DIVINER": "Storm",
           "CONJURER": "Myth", "THEURGIST": "Life", "NECROMANCER": "Death",
           "SORCERER": "Balance"}


def account_folder():
    return Path(os.getenv("LOCALAPPDATA", Path.home())) / "W101 Bot Launcher"


def data_folder():
    key = os.getenv(PROFILE_ENV, "")
    root = account_folder()
    if not key:
        return root
    if not re.fullmatch(r"[a-z]+-[a-z]{2,48}", key):
        raise ValueError("Invalid wizard key")
    return root / "wizards" / key


@dataclass(frozen=True)
class Wizard:
    name: str
    school: str
    level: int
    portrait: str = ""
    badge: str = ""

    def __post_init__(self):
        if (not re.fullmatch(r"[A-Za-z]{2,24}(?: [A-Za-z]{2,24})?", self.name)
                or self.school not in SCHOOLS.values() or type(self.level) != int or not 1 <= self.level <= 999):
            raise ValueError("Unreadable wizard")

    @property
    def key(self):
        return self.school.lower() + "-" + self.name.lower().replace(" ", "")


class Profiles:
    def __init__(self):
        self.path = account_folder() / "wizards.json"
        self.entries = {}
        self.owner = self.active = ""
        self.crowns = None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for item in data["wizards"]:
                wizard = Wizard(**item)
                self.entries[wizard.key] = wizard
            self.owner, self.active = data["owner"], data["active"]
            self.crowns = data.get("crowns")
            if self.owner not in self.entries or self.active not in self.entries:
                raise ValueError("Unknown wizard")
        except FileNotFoundError:
            pass

    @property
    def requires_identity(self):
        # Retiring the last secondary profile must not disable identity checks.
        return len(self.entries) > 1 or (self.path.parent / "archived-wizards").is_dir()

    def bind(self):
        # Existing files stay in place for the original wizard. Never copy
        # an inventory, garden schedule or energy estimate into a new wizard.
        os.environ[PROFILE_ENV] = "" if self.active == self.owner else self.active
        if self.requires_identity:
            os.environ[EXPECTED_ENV] = self.active
        else:
            os.environ.pop(EXPECTED_ENV, None)
        folder = data_folder()
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def folder(self, key):
        if key not in self.entries:
            raise ValueError("Unknown wizard")
        root = self.path.parent
        return root if key == self.owner else root / "wizards" / key

    def remember(self, wizard, crowns=None, *, select=False):
        # Bootstrap the first profile. Only an explicit choice can replace it.
        active = wizard.key if select or not self.active else self.active
        old = self.entries.get(wizard.key)
        if old and not wizard.portrait:
            wizard = Wizard(old.name, wizard.school, wizard.level, old.portrait, old.badge)
        if crowns is None:
            crowns = self.crowns
        if old == wizard and self.active == active and self.crowns == crowns:
            return
        entries = {**self.entries, wizard.key: wizard}
        owner = self.owner or wizard.key
        self._save(entries, owner, active, crowns)

    def _save(self, entries, owner, active, crowns):
        payload = dict(owner=owner, active=active, crowns=crowns,
                       wizards=[asdict(item) for item in entries.values()])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(self.path)
        self.entries, self.owner, self.active, self.crowns = entries, owner, active, crowns

    def archive_deleted(self, target):
        """Retire an exact disposable profile, preserving its history and opt-in."""
        key = target.key
        saved = self.entries.get(key)
        root = self.path.parent
        opt_in = root / "disposable-wizard.json"
        if (target.level > 2 or key == self.owner or self.owner not in self.entries
                or not saved or saved.level != target.level or saved.name.upper() != target.name.upper()
                or json.loads(opt_in.read_text(encoding="utf-8")) != dict(
                    name=target.name, school=target.school, level=target.level)):
            raise ValueError("Deletion target changed")
        latest = Profiles()
        if (latest.entries != self.entries or latest.active != self.active
                or latest.owner != self.owner or latest.crowns != self.crowns):
            raise ValueError("Wizard roster changed")
        source = self.folder(key)
        archives = root / "archived-wizards"
        archives.mkdir(exist_ok=True)
        if (source.resolve() != root.resolve() / "wizards" / key
                or archives.resolve() != root.resolve() / "archived-wizards"):
            raise ValueError("Unexpected wizard directory")
        dest = Path(mkdtemp(prefix=key+"-", dir=archives))
        (dest / "profile.json").write_text(json.dumps(asdict(saved)), encoding="utf-8")
        moved = []
        try:
            for path in (opt_in, source):
                if path == source and not path.exists():
                    continue
                backup = dest / path.name
                path.rename(backup)
                moved.append((path, backup))
            remaining = dict(self.entries)
            del remaining[key]
            active = self.owner if self.active == key else self.active
            self._save(remaining, self.owner, active, self.crowns)
        except Exception:
            for path, backup in reversed(moved):
                backup.rename(path)
            raise
        return dest

    def snapshot(self):
        return dict(active=self.active, wizards=[dict(id=w.key, **asdict(w)) for w in self.entries.values()])
