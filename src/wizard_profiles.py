"""Wizard-scoped storage. Child bot processes inherit a fixed folder key."""
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re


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

    def bind(self):
        # Existing files stay in place for the original wizard. Never copy
        # an inventory, garden schedule or energy estimate into a new wizard.
        os.environ[PROFILE_ENV] = "" if self.active == self.owner else self.active
        if len(self.entries) > 1:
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
        payload = dict(owner=owner, active=active, crowns=crowns,
                       wizards=[asdict(item) for item in entries.values()])
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        tmp.replace(self.path)
        self.entries, self.owner, self.active, self.crowns = entries, owner, active, crowns

    def snapshot(self):
        return dict(active=self.active, wizards=[dict(id=w.key, **asdict(w)) for w in self.entries.values()])
