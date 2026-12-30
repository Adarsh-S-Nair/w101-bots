"""Refresh public Wizard101 Wiki facts or inspect a creature without starting the game."""
import argparse
from datetime import datetime, timezone
import json
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from src.enemy_catalog import lookup, install


API = "https://wizard101.fandom.com/api.php"


def query(**params):
    url = API + "?" + urlencode(dict(action="query", format="json", formatversion=2, **params))
    request = Request(url, headers={"User-Agent": "W101QuestPlanner/1.0 (local PvE data import)"})
    for attempt in range(3):
        time.sleep(.5)
        try:
            with urlopen(request, timeout=25) as response:
                result = json.load(response)
            if "error" in result:
                raise ValueError(result["error"].get("code", "Wiki error"))
            return result
        except (URLError, TimeoutError) as exc:
            if attempt == 2 or (isinstance(exc, HTTPError) and exc.code not in (429, 502, 503, 504)):
                raise
            delay = int(exc.headers.get("Retry-After", 3)) if isinstance(exc, HTTPError) else 3
            time.sleep(max(delay, 3 * (attempt+1)))


def pages():
    # Union the category and transclusions so an uncategorized infobox is
    # still discovered. Request only public article revisions, in batches.
    ids = set()
    for prefix, kind, title in (("cm", "categorymembers", "Category:Creatures"),
                                ("ei", "embeddedin", "Template:CreatureInfobox"),
                                ("ei", "embeddedin", "Template:SpellInfobox")):
        args = {prefix+"title": title, prefix+"namespace": 0, prefix+"limit": 500}
        more = {}
        while True:
            response = query(list=kind, **args, **more)
            ids.update(row["pageid"] for row in response["query"][kind])
            if not response.get("continue"):
                break
            more = response["continue"]
    ordered = sorted(ids)
    for offset in range(0, len(ordered), 50):
        batch = ordered[offset:offset+50]
        response = query(pageids="|".join(map(str, batch)), prop="revisions",
                         rvslots="main", rvprop="content|ids|timestamp")
        rows = response["query"]["pages"]
        if {row["pageid"] for row in rows} != set(batch):
            raise ValueError("Incomplete wiki response")
        yield from rows


def clean(value):
    value = re.sub(r"\[\[([^]|]+)(?:\|[^]]*)?\]\]", r"\1", value).strip(" '")
    if (len(value) > 90 or re.search(r"[<>{}\[\]|]", value)
            or value.lower() in ("unknown", "none", "n/a", "no", "-", "") or not value.strip("?")):
        return None
    return value


def number(value):
    value = (value or "").strip().replace(",", "").rstrip("%")
    return int(value) if re.fullmatch(r"[0-9]{1,8}", value) else None


def parse(page):
    rev = page["revisions"][0]
    text = re.sub(r"<!--.*?-->", "", rev["slots"]["main"]["content"], flags=re.S)
    match = re.search(r"{{\s*(Creature|Spell)Infobox\s*(?=\|)", text, re.I)
    if not match:
        return None
    body = re.split(r"(?m)^\s*}}", text[match.end():], maxsplit=1)[0]
    fields = {key.lower().replace(" ", ""): clean(value)
              for key, value in re.findall(r"(?m)^[ \t]*\|[ \t]*([\w ]+?)\s*=[ \t]*(.*)$", body)}
    def values(key):
        return list(dict.fromkeys(v for k, v in fields.items() if v and re.fullmatch(key + r"\d*", k)))

    row = dict(name=page["title"], revision=rev["revid"], updated=rev["timestamp"],
               school=fields.get("school"), page=page["pageid"])
    if match[1].lower() == "creature":
        row.update(kind=fields.get("cretype"), family=fields.get("crecla"),
                   rank=number(fields.get("rank")), health=number(fields.get("heal")),
                   world=fields.get("world"), locations=values("location")+values("subloc"),
                   spells=values("spell"), minions=values("minion"),
                   natural_school=fields.get("damsch"), damage_per_pip=number(fields.get("damperpip")))
        return "creatures", row
    row.update(types=values("type"), pips=fields.get("pipcost"), accuracy=number(fields.get("accuracy")))
    # Only numeric ranges of direct hits. Do not copy wiki prose or run templates.
    hit = re.fullmatch(r"Deals?\s+(\d+)\s*(?:[-–]|to)\s*(\d+)", fields.get("descrip1") or "", re.I)
    if hit and row["types"] == ["Damage"]:
        row["range"] = list(map(int, hit.groups()))
    return "spells", row


def refresh(*, baseline=False):
    data = {"creatures": {}, "spells": {}, "updated": datetime.now(timezone.utc).isoformat(),
            "source": API, "license": "Wizard101 Wiki contributors, CC BY-SA, https://www.fandom.com/licensing"}
    skipped = 0
    for page in pages():
        result = parse(page)
        if result:
            kind, row = result
            data[kind][row["name"]] = row
        else:
            skipped += 1
    path = install(data, baseline=baseline)
    print(f"{len(data['creatures'])} creatures, {len(data['spells'])} spells, {skipped} pages without an infobox")
    print(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--refresh", action="store_true", help="update this installation's local catalog")
    choice.add_argument("--refresh-baseline", action="store_true",
                        help="refresh the repository snapshot for review and commit")
    choice.add_argument("--show", metavar="CREATURE")
    args = parser.parse_args()
    if args.refresh or args.refresh_baseline:
        refresh(baseline=args.refresh_baseline)
    else:
        entry = lookup(args.show)
        if not entry:
            parser.error("No exact match in the local wiki. Use --refresh to update.")
        print(json.dumps(entry, indent=2))
