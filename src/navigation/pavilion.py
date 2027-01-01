"""English Pet Pavilion map and verified destinations, in reference-map units."""
from pathlib import Path

from .engine import Destination
from .vision import MapReference, matches_prompt


PAVILION = MapReference(
    name="Pet Pavilion",
    templates=Path(__file__).resolve().parents[2] / "assets/templates/game/pavilion.npz",
    anchors=(("dance", 390, 651), ("cannon", 1056, 351), ("header", 735, 19)),
    region=(300, 180, 1210, 800),
)


def dance_prompt(frame):
    masks = PAVILION.masks
    return matches_prompt(frame, masks["title"], masks["play"], (254, 84))


def gobblers_prompt(frame):
    masks = PAVILION.masks
    return matches_prompt(frame, masks["gobblers"], masks["play"], (214, 84))


def kiosk_prompt(frame):
    masks = PAVILION.masks
    return matches_prompt(frame, masks["kiosk"], masks["interact"], (198, 84))


# Trail junctions in registered map units, measured from the Pavilion artwork.
# The final point is the player's position at the tent, not its map label.
DANCE = (491, 618)
WEST = (553, 582)  # last bend on the successful approach
PLAZA = (649, 430)
EAST = (781, 391)
TRAILS = {
    WEST: DANCE, (564, 534): WEST, (589, 487): (564, 534), PLAZA: (589, 487),
    (679, 487): PLAZA, (605, 377): PLAZA, EAST: PLAZA,
    (901, 392): EAST, (1040, 410): (901, 392), (1059, 549): (1040, 410),
    (791, 502): EAST, (775, 309): EAST, (915, 350): (901, 392),
}


DANCE_GAME = Destination("Dance Game", PAVILION, DANCE, dance_prompt, TRAILS)

# Recorded arrow center while the Grumpy Gobblers play prompt was visible.
GOBBLERS = (935, 525)
GOBBLERS_TRAILS = {
    DANCE: WEST, WEST: (564, 534), (564, 534): (589, 487), (589, 487): PLAZA,
    (605, 377): PLAZA, PLAZA: EAST, (679, 487): (791, 502),
    (775, 309): EAST, EAST: (901, 392), (901, 392): GOBBLERS,
    (791, 502): GOBBLERS, (1040, 410): GOBBLERS, (1059, 549): GOBBLERS,
    (915, 350): (901, 392),
}


def _leave_hatchery_patio(point):
    # The door opens at (855, 588) facing 237 degrees down the stairs.
    # The east rail blocks a direct turn to Gobblers until we're on the lawn.
    x, y = point
    if 795 <= x <= 910 and 543 <= y <= 612:
        # At the end of the rail a westward leg retraces the observed escape
        # from (895, 574). Don't turn back into the rail after that leg.
        stairs = ((833, 579),) if x > 865 else ()
        return (*stairs, (803, 506))
    return ()


GRUMPY_GOBBLERS = Destination("Grumpy Gobblers", PAVILION, GOBBLERS, gobblers_prompt, GOBBLERS_TRAILS,
                              departure=_leave_hatchery_patio)

# Measured at the interaction banner, southwest of the map's building icon.
KIOSK = (736, 627)
KIOSK_TRAILS = {
    **TRAILS, DANCE: (598, 566), WEST: (598, 566), (598, 566): (682, 603),
    (682, 603): KIOSK, PLAZA: (679, 487), (679, 487): (708, 558),
    (708, 558): KIOSK, (791, 502): (708, 558), GOBBLERS: (791, 502),
}
HATCHMAKING_KIOSK = Destination("Hatchmaking Kiosk", PAVILION, KIOSK, kiosk_prompt, KIOSK_TRAILS)
