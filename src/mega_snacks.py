"""Mega snack values and advisory XP projections from the last verified tray."""

SNACK_XP = {"Fancy Yogurt": 50, "Captain Canteloupe": 45, "Golden Wheat Bread": 40}
ROTATION = tuple(sorted(SNACK_XP.values()))


def projected_feeds(first, samples=(), counts=None):
    """Yield (snack, XP), falling back to the pet average or configured rotation."""
    if counts:
        stock = counts.copy()
        # The three normal reward ranges (base through base + 2) never overlap.
        # Learn each snack's most recent like/love bonus for this pet only.
        xp = {name: next((n for n in reversed(samples) if base <= n <= base + 2), base)
              for name, base in SNACK_XP.items()}
        while min(stock.values()) > 0:
            # Recorded in screen order, so the first (leftmost) stack wins ties.
            name = max(stock, key=stock.get)
            yield name, xp[name]
            stock[name] -= 1
    if samples:
        earned, remainder = sum(samples), 0
        while True:
            gain, remainder = divmod(earned + remainder, len(samples))
            yield None, gain
    start = ROTATION.index(first)
    while True:
        yield None, ROTATION[start]
        start = (start + 1) % len(ROTATION)
