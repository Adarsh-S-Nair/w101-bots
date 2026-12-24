"""Only structured observations of a single hovered plant may reach the launcher."""
from dataclasses import asdict, dataclass, field, replace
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
CHECK_BUFFER_MINUTES = 30
MATURE_CHECK_DELAY = 24 * 3600


def mature_check_at(observed_at, hours, stage, mature_since=None):
    """One follow-up per cycle. Only a new scan can satisfy it, never elapsed wall time."""
    if stage in ("Mature", "mature") and hours is not None and hours > 0:
        follow_up = (mature_since or observed_at) + MATURE_CHECK_DELAY
        if observed_at < follow_up < observed_at + hours * 3600 + CHECK_BUFFER_MINUTES * 60:
            return follow_up
    return None


def stage_check_at(observed_at, hours, stage=None, mature_since=None):
    """Anchor visits to the scan. Only stage transitions need a rounding buffer."""
    if hours <= 0:
        return observed_at
    return (mature_check_at(observed_at, hours, stage, mature_since)
            or observed_at + hours * 3600 + CHECK_BUFFER_MINUTES * 60)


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
    mature_since: Optional[float] = None

    def __post_init__(self):
        if not 0 < self.observed_at <= time.time() + 60:
            raise ValueError("Invalid timestamp")
        if self.mature_since is not None and (type(self.mature_since) not in (float, int)
                                              or not 0 < self.mature_since <= self.observed_at):
            raise ValueError("Invalid first Mature scan")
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
    stage_hours: Optional[float] = None
    elder_hours: Optional[float] = None
    cycle_hours: Optional[float] = None
    suggestions: Dict[str, float] = field(default_factory=dict)

    @property
    def time_factor(self):
        return math.prod(1 - percent / 100 for percent in self.modifiers.values())

    def elder_remaining(self, elapsed):
        """The next stage only begins after a visit, even if its estimate has passed."""
        if self.hours is None or self.elder_hours is None:
            return None
        return max(0, self.elder_hours * 3600 - min(max(elapsed, 0), self.hours * 3600))

    def elder_percent(self, remaining_seconds=None):
        """Fraction of the full Seedling-to-Elder cycle, weighted by stage duration."""
        if not self.cycle_hours or self.elder_hours is None:
            return None
        remaining = self.elder_hours * 3600 if remaining_seconds is None else remaining_seconds
        if remaining <= 0:
            return 100
        percent = 100 * (1 - remaining / (self.cycle_hours * 3600))
        return max(0, min(99.99, round(percent, 2)))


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
    rates = {name: float(percent.rstrip("%")) for percent, names in plant["growth_modifiers"].items()
             for name in names}
    modifiers, suggestions = {}, {}
    for item in ITEMS:
        value = rates.get(aliases.get(item, item), 0)
        if not math.isfinite(value) or not value or value >= 100:
            continue
        # Both parsley variants give the same single like.
        if item == "Ultra King Parsley" and "King Parsley" in reading.likes:
            continue
        if item in (reading.likes if value > 0 else reading.dislikes):
            modifiers[item] = value
        elif value > 0 and item != "Ultra King Parsley" and item not in reading.dislikes:
            if item != "King Parsley" or "Ultra King Parsley" not in reading.likes:
                suggestions[item] = value
    estimate = GrowthEstimate(modifiers)
    if reading.stage not in STAGES[:-1] or reading.condition in ("Wilting", "Dead"):
        return estimate
    # Removing a 25% time penalty saves 20% of the currently penalized duration.
    for name, percent in modifiers.items():
        if percent < 0:
            suggestions[name] = round(100 * (1 - 1 / (1 - percent / 100)), 1)
    factor = estimate.time_factor
    durations = [float(plant["stages"][f"{a.lower()}_to_{b.lower()}"]) * factor
                 for a, b in zip(STAGES, STAGES[1:])]
    cycle = sum(durations)
    if min(durations) <= 0 or not math.isfinite(cycle * 3600):
        return estimate
    # The scheduler can use a full-stage interval for a missing progress bar.
    # Only show a countdown when the bar was actually read.
    index = STAGES.index(reading.stage)
    hours = durations[index] * (1 - (reading.progress or 0) / 100)
    return GrowthEstimate(modifiers, next_stage=STAGES[index+1], hours=hours, stage_hours=durations[index],
                          elder_hours=hours + sum(durations[index+1:]), cycle_hours=cycle,
                          suggestions=suggestions)


def history_path():
    return Path(os.environ["LOCALAPPDATA"]) / "W101 Bot Launcher" / "garden.json"


def _with_cycle_start(reading, older):
    """Recover legacy history and retain the first scan even after it ages out."""
    if reading.stage != "Mature" or reading.mature_since is not None:
        return reading
    previous = next((r for r in older if r.stage), None)
    if previous and previous.stage == "Mature" and previous.observed_at <= reading.observed_at:
        return replace(reading, mature_since=previous.mature_since or previous.observed_at)
    return reading


def readings(path=None):
    try:
        rows = json.loads((path or history_path()).read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            return []
    except (OSError, KeyError, ValueError):
        return []
    result = []
    for row in reversed(rows[:LIMIT]):
        try:
            if row.get("source") != "game":
                continue
            reading = PlantReading(**{k: tuple(v) if isinstance(v, list) else v
                                      for k, v in row.items()})
            result.insert(0, _with_cycle_start(reading, result))
        except (AttributeError, ValueError, TypeError):
            continue
    return result


def save_reading(reading, path=None):
    if reading.source != "game":
        raise ValueError("Only game observations belong in garden history")
    path = path or history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = readings(path)
    reading = _with_cycle_start(reading, previous)
    records = [reading, *previous[:LIMIT - 1]]
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps([asdict(r) for r in records]), encoding="utf-8")
    temp.replace(path)
    return reading
