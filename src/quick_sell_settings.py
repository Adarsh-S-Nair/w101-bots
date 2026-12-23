"""Seed protections shared by the launcher, Backpack preview and Elder sale."""
import json
from pathlib import Path
from zipfile import BadZipFile, ZipFile


LABELS = Path(__file__).resolve().parents[1] / "assets/templates/game/seed_names.npz"
DEFAULT_KEEP = ("Evil Magma Peas", "Pink Dandelion", "Couch Potatoes")
FILENAME = "quick-sell.json"


def seed_catalog():
    # Read just the label names so Settings doesn't need OpenCV or NumPy.
    try:
        with ZipFile(LABELS) as archive:
            names = {key[:-4] for key in archive.namelist() if key.endswith(".npy")}
    except BadZipFile as exc:
        raise ValueError("Unavailable seed labels") from exc
    if not names:
        raise ValueError("Empty seed catalog")
    return names


def _validated(names):
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ValueError("Invalid seed keep list")
    keep = frozenset(names)
    catalog = seed_catalog()
    fixed = set(DEFAULT_KEEP) - catalog
    if not fixed <= keep <= (catalog | fixed):
        raise ValueError("Unrecognized seed keep list")
    return keep


def load_keep(folder):
    if folder is None:
        return frozenset(DEFAULT_KEEP)
    try:
        raw = (folder / FILENAME).read_text(encoding="utf-8")
    except FileNotFoundError:
        return frozenset(DEFAULT_KEEP)
    data = json.loads(raw)
    if not isinstance(data, dict) or data.keys() != {"keepSeeds"}:
        raise ValueError("Invalid Quick Sell settings")
    return _validated(data["keepSeeds"])


def save_keep(folder, names):
    keep = _validated(sorted(names))
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / FILENAME
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"keepSeeds": sorted(keep)}, indent=2), encoding="utf-8")
    temp.replace(path)
