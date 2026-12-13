"""Only structured observations of a single hovered plant may reach the launcher."""
from dataclasses import asdict, dataclass
import json
import math
import os
from pathlib import Path
import time
from typing import Dict, Optional, Tuple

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


@dataclass(frozen=True)
class GrowthEstimate:
    modifiers: Dict[str, float]
    next_stage: Optional[str] = None
    hours: Optional[float] = None

    @property
    def time_factor(self):
        return math.prod(1 - percent / 100 for percent in self.modifiers.values())


def growth_estimate(reading):
    """Use the same stage times and multiplicative modifiers in the bot and launcher."""
    import yaml
    path = Path(__file__).resolve().parents[1] / "config" / "plant_database.yaml"
    try:
        plant = yaml.safe_load(path.read_text(encoding="utf-8"))["plants"]["couch_potatoes"]
    except yaml.YAMLError as exc:
        raise ValueError("Invalid plant database") from exc
    # All configured liked houses have the same bonus. Keep the observed label.
    aliases = {"This house": "Red Barn Farm", "Garden Gnomes": "Tropical Garden Gnome"}
    modifiers = {}
    for item in (*reading.likes, *reading.dislikes):
        for percent, names in plant["growth_modifiers"].items():
            if aliases.get(item, item) in names:
                value = float(percent.rstrip("%"))
                if math.isfinite(value) and value < 100 and (value < 0) == (item in reading.dislikes):
                    modifiers[item] = value
    estimate = GrowthEstimate(modifiers)
    if reading.stage not in STAGES[:-1] or reading.condition in ("Wilting", "Dead"):
        return estimate
    target = STAGES[STAGES.index(reading.stage) + 1]
    base = float(plant["stages"][f"{reading.stage.lower()}_to_{target.lower()}"])
    if not math.isfinite(base) or base <= 0:
        return estimate
    # The scheduler can use a full-stage interval for a missing progress bar.
    # Only show a countdown when the bar was actually read.
    hours = base * estimate.time_factor * (1 - (reading.progress or 0) / 100)
    return GrowthEstimate(modifiers, target, hours) if math.isfinite(hours * 3600) else estimate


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
