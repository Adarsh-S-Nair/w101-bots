"""Only structured observations of a single hovered plant may reach the launcher."""
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import time
from typing import Optional, Tuple

STAGES = ("Seedling", "Young", "Mature", "Elder")
CONDITIONS = ("Wilting", "Dead", "Ready to harvest")
ITEMS = ("This house", "King Parsley", "Ultra King Parsley", "Litter", "Sandwich Station",
         "Garden Gnomes", "Pixie", "Stinkweed")
NEEDS = ("Water", "Music", "Sun", "Pollination", "Magic", "None currently")
LIMIT = 12


@dataclass(frozen=True)
class PlantReading:
    observed_at: float
    stage: Optional[str] = None
    condition: Optional[str] = None
    likes: Tuple[str, ...] = ()
    dislikes: Tuple[str, ...] = ()
    needs: Tuple[str, ...] = ()
    pests: Optional[str] = None
    progress: Optional[int] = None
    source: str = "game"

    def __post_init__(self):
        if not 0 < self.observed_at <= time.time() + 60:
            raise ValueError("Invalid timestamp")
        if self.stage not in (*STAGES, None) or self.condition not in (*CONDITIONS, None):
            raise ValueError("Invalid plant state")
        if self.source not in ("game", "image") or self.pests not in (None, "None currently", "Present"):
            raise ValueError("Invalid observation")
        if self.progress is not None and (type(self.progress) is not int or not 0 <= self.progress <= 100):
            raise ValueError("Invalid growth bar")
        for values, allowed in ((self.likes, ITEMS), (self.dislikes, ITEMS), (self.needs, NEEDS)):
            if not isinstance(values, tuple) or not set(values).issubset(allowed):
                raise ValueError("Unknown plant label")
        if not any((self.stage, self.condition, self.likes, self.dislikes, self.needs, self.pests)):
            raise ValueError("Empty plant reading")


def history_path():
    return Path(os.environ["LOCALAPPDATA"]) / "W101 Bot Launcher" / "garden.json"


def readings(path=None):
    try:
        rows = json.loads((path or history_path()).read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            return []
    except (OSError, KeyError, ValueError):
        return []
    result = []
    for row in rows[:LIMIT]:
        try:
            if row.get("source") != "game":
                continue
            result.append(PlantReading(**{k: tuple(v) if isinstance(v, list) else v
                                          for k, v in row.items()}))
        except (AttributeError, ValueError, TypeError):
            continue
    return result


def save_reading(reading, path=None):
    if reading.source != "game":
        raise ValueError("Only game observations belong in garden history")
    path = path or history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    records = [reading, *readings(path)[:LIMIT - 1]]
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps([asdict(r) for r in records]), encoding="utf-8")
    temp.replace(path)
