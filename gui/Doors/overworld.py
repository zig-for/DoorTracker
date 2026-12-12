"""The overworld map: the entrances on the overworld, and which interior each one leads to in the seed being played.

An entrance is a door or a hole on the overworld, named as in the randomizer. An interior is what an entrance leads
to: a cave, a house or a dungeon entrance. The game identifies each interior by a number, its entrance id. In the
original game each entrance leads to its own interior. In a seed with entrance shuffle an entrance can lead to any
interior, and the tracker records which one when the player enters it or when the user sets it by hand.

Positions are in game pixels within one world. A world is WORLD_SIDE pixels wide and tall. The overworld picture has
the light world on the left and the dark world on the right, each PICTURE_WORLD_SIDE picture pixels wide and tall.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import gui.Doors.randomizer  # noqa: F401  makes the randomizer importable
from data.new_location_data import darkworld_coordinates, lightworld_coordinates
from gui.Doors import drawing
from gui.Doors.drawing import DoorLook
from gui.Doors.graph_model import DoorState

from ALttPDoorRandomizer.source.overworld import EntranceShuffle2  # noqa: E402
from ALttPDoorRandomizer.source.overworld.EntranceData import door_addresses  # noqa: E402

TAB = "Overworld"  # the name of the overworld's tab, and the overworld map's key in a tracker file
PICTURE_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "maps" / "overworld.png"
WORLD_SIDE = 4096
PICTURE_WORLD_SIDE = 512
PICTURE_WIDTH, PICTURE_HEIGHT = PICTURE_WORLD_SIDE * 2, PICTURE_WORLD_SIDE
GAME_PIXELS_PER_PICTURE_PIXEL = WORLD_SIDE // PICTURE_WORLD_SIDE
FIRST_DARK_WORLD_AREA = 0x40  # overworld area numbers from this one up are in the dark world
# The player entered an entrance if they were within this many game pixels of its position when they went inside.
# A door's position is at most 40 pixels from its door tile, and the two closest doors are 48 pixels apart
ENTRANCE_REACH = 64
# A click within this many view pixels of an entrance's marker is a click on that marker
CLICK_REACH = 8

# Interiors that several entrances lead to in the original game. Key: one of those entrances. Value: the interior's
# display name
SHARED_INTERIOR_NAMES = {
    "Lake Hylia Fairy": "Fairy Fountain",
    "Bonk Fairy (Light)": "Bonk Fairy",
    "Lake Hylia Shop": "Cave Shop",
    "Fortune Teller (Light)": "Fortune Teller",
    "Dark World Shop": "Dark World Shop",
}


@dataclass(frozen=True)
class Entrance:
    name: str  # the randomizer's name
    in_dark_world: bool
    x: float
    y: float
    is_hole: bool  # True: the player falls in. False: a door
    own_interior: int  # the interior it leads to in the original game


def _entrances() -> dict[str, Entrance]:
    # Entrance name -> the exit or region the randomizer connects it to in an unshuffled seed
    unshuffled_targets = {**EntranceShuffle2.entrance_map, **EntranceShuffle2.single_entrance_map, **EntranceShuffle2.drop_map}
    entrances = {}
    for name, (_address, exit_data, *_unused) in door_addresses.items():
        if name not in unshuffled_targets:
            # "Inverted Pyramid Entrance" and "Inverted Pyramid Hole": the randomizer's entries for the pyramid's
            # entrances in an inverted seed. They have no unshuffled connection, and the tracker does not show them
            continue
        entrance_ids = EntranceShuffle2.exit_ids[unshuffled_targets[name]]
        # exit_ids has (entrance id, exit id) for an interior with a door back out, and a bare entrance id otherwise
        own_interior = entrance_ids[0] if isinstance(entrance_ids, tuple) else entrance_ids
        assert own_interior is not None, name
        if exit_data is None:
            # A hole. Its position comes from the tracker's own coordinates, which are in picture pixels
            in_dark_world = name in darkworld_coordinates
            on_picture = (darkworld_coordinates if in_dark_world else lightworld_coordinates)[name]
            x, y = on_picture["x"] * GAME_PIXELS_PER_PICTURE_PIXEL, on_picture["y"] * GAME_PIXELS_PER_PICTURE_PIXEL
        else:
            # A door. Its position is where the player stands after leaving through it
            _room, area, _tilemap_position, _scroll_y, _scroll_x, y, x, *_camera = exit_data
            in_dark_world = area >= FIRST_DARK_WORLD_AREA
        entrances[name] = Entrance(name, in_dark_world, x, y, exit_data is None, own_interior)
    return entrances


def _interior_names() -> dict[int, str]:
    entrances_by_interior: dict[int, list[str]] = {}
    for entrance in ENTRANCES.values():
        entrances_by_interior.setdefault(entrance.own_interior, []).append(entrance.name)
    names = {}
    for interior, entrances in entrances_by_interior.items():
        if len(entrances) == 1:
            names[interior] = entrances[0]
        else:
            # Raises if SHARED_INTERIOR_NAMES has no name for this interior
            (names[interior],) = [name for entrance, name in SHARED_INTERIOR_NAMES.items() if entrance in entrances]
    return names


ENTRANCES = _entrances()
# Interior -> its display name: the entrance that leads to it in the original game, or its SHARED_INTERIOR_NAMES name
INTERIOR_NAMES = _interior_names()
# Interiors that only one entrance leads to, in any seed
SINGLE_INTERIORS = {interior for interior, name in INTERIOR_NAMES.items() if name in ENTRANCES}
# Interiors the player falls into. The randomizer connects every hole to one of these and no door to any of them, so
# the interior the player entered tells whether they used a hole or a door
HOLE_INTERIORS = {entrance.own_interior for entrance in ENTRANCES.values() if entrance.is_hole}


def nearest_entrance(in_dark_world: bool, x: float, y: float, reach: float, is_hole: bool | None = None) -> str | None:
    """The entrance closest to a position, or None if none is within reach.

    is_hole: True to consider only holes, False to consider only doors, None to consider both."""
    nearest, nearest_distance = None, reach
    for entrance in ENTRANCES.values():
        if entrance.in_dark_world != in_dark_world or (is_hole is not None and entrance.is_hole != is_hole):
            continue
        distance = math.hypot(x - entrance.x, y - entrance.y)
        if distance <= nearest_distance:
            nearest, nearest_distance = entrance.name, distance
    return nearest


@dataclass(frozen=True)
class PlayerOutside:
    """The player's position on the overworld."""

    in_dark_world: bool
    x: float
    y: float


class Overworld:
    """Which interior each entrance leads to in the seed being played, where that is known."""

    def __init__(self, settings: Mapping[str, Any]):
        self.settings = settings  # the tracker's settings. Only "entrance_shuffle" is read
        # Entrance -> the interior it leads to. Only used in a seed with entrance shuffle
        self.found: dict[str, int] = {}
        self.selected: str | None = None  # the entrance the user is setting the interior of: see click
        self.player: PlayerOutside | None = None  # None while the player is inside, or is not tracked

    def interior_behind(self, entrance: str) -> int | None:
        """The interior an entrance leads to. None if entrance shuffle is on and the entrance has not been found."""
        if not self.settings["entrance_shuffle"]:
            return ENTRANCES[entrance].own_interior
        return self.found.get(entrance)

    def set_interior(self, entrance: str, interior: int) -> bool:
        """Record the interior an entrance leads to. Does nothing with entrance shuffle off. If only one entrance
        can lead to the interior, any other entrance recorded as leading to it is cleared. Returns True if anything
        changed."""
        if not self.settings["entrance_shuffle"] or self.found.get(entrance) == interior:
            return False
        if interior in SINGLE_INTERIORS:
            self.found = {other: behind for other, behind in self.found.items() if behind != interior}
        self.found[entrance] = interior
        return True

    def can_forget(self, entrance: str) -> bool:
        return self.settings["entrance_shuffle"] and entrance in self.found

    def forget(self, entrance: str) -> bool:
        """Clear the interior recorded for an entrance. Returns True if anything changed."""
        if not self.can_forget(entrance):
            return False
        del self.found[entrance]
        return True

    def click(self, entrance: str | None) -> bool:
        """Handle a left click on an entrance's marker, or on no marker (None). Does nothing with entrance shuffle
        off. The first click selects an entrance. The second click sets the selected entrance to lead to the
        clicked entrance's own interior. A click on no marker clears the selection. Returns True if anything changed."""
        if not self.settings["entrance_shuffle"]:
            return False
        if self.selected is None or entrance is None:
            changed = self.selected != entrance
            self.selected = entrance
            return changed
        self.set_interior(self.selected, ENTRANCES[entrance].own_interior)
        self.selected = None
        return True

    def entered(self, came_from: PlayerOutside, interior: int) -> bool:
        """Record that the player went inside at came_from and is now in this interior. The entrance they used is
        the closest hole if the interior is one the player falls into, and the closest door otherwise. Returns True
        if anything changed."""
        if interior not in INTERIOR_NAMES:
            return False
        entrance = nearest_entrance(came_from.in_dark_world, came_from.x, came_from.y, ENTRANCE_REACH, interior in HOLE_INTERIORS)
        return entrance is not None and self.set_interior(entrance, interior)

    def reset(self) -> None:
        self.found = {}
        self.selected = self.player = None

    def save(self) -> dict[str, Any]:
        """The overworld map's entry in a tracker file: each found entrance, with the name of its interior."""
        return {"found": {entrance: INTERIOR_NAMES[interior] for entrance, interior in sorted(self.found.items())}}

    def load(self, data: Any) -> None:
        """Load what save() returned. Raises ValueError for anything else, and then changes nothing."""
        found_names = data.get("found", {}) if isinstance(data, dict) else None
        if not isinstance(found_names, dict):
            raise ValueError(f"{TAB}: {data!r}")
        interiors = {name: interior for interior, name in INTERIOR_NAMES.items()}
        for entrance, interior_name in found_names.items():
            if entrance not in ENTRANCES or interior_name not in interiors:
                raise ValueError(f"{TAB}: {entrance!r} leads to {interior_name!r}")
        self.reset()
        self.found = {entrance: interiors[interior_name] for entrance, interior_name in found_names.items()}


# ------------------------------------------------------------------ drawing


@dataclass(frozen=True)
class Marker:
    """An entrance's dot on the overworld picture."""

    entrance: str
    x: float  # in picture pixels
    y: float
    look: DoorLook  # its radius and outline are in view pixels, at any picture scale


def picture_point(in_dark_world: bool, x: float, y: float) -> tuple[float, float]:
    """Convert a position in a world to picture pixels."""
    left = PICTURE_WORLD_SIDE if in_dark_world else 0
    return left + x / GAME_PIXELS_PER_PICTURE_PIXEL, y / GAME_PIXELS_PER_PICTURE_PIXEL


def markers(overworld: Overworld, entrance_under_mouse: str | None) -> list[Marker]:
    """One marker per entrance. An entrance whose interior is unknown is drawn like an unlinked door, and one whose
    interior is known like a linked door."""
    drawn = []
    for entrance in ENTRANCES.values():
        state = DoorState.OPEN if overworld.interior_behind(entrance.name) is None else DoorState.LINKED
        look = drawing.dot_look(state, entrance.name == overworld.selected)
        if entrance.name == entrance_under_mouse:
            look = drawing.under_mouse(look)
        drawn.append(Marker(entrance.name, *picture_point(entrance.in_dark_world, entrance.x, entrance.y), look))
    return drawn


def status_text(overworld: Overworld, entrance_under_mouse: str | None) -> str:
    """The status line's text while the overworld's tab is shown."""
    text = ""
    if entrance_under_mouse is not None:
        text = entrance_under_mouse
        interior = overworld.interior_behind(entrance_under_mouse)
        # With entrance shuffle off the interior is the entrance's own, which the entrance's name already says
        if overworld.settings["entrance_shuffle"] and interior is not None:
            text += f": leads to {INTERIOR_NAMES[interior]}"
    if overworld.selected is not None:
        text = f"Linking {overworld.selected} — click the original entrance of its interior (Esc to cancel)   {text}"
    return text


def player_on_picture(overworld: Overworld) -> tuple[float, float] | None:
    """The player's position in picture pixels. None if the player is not on the overworld."""
    player = overworld.player
    return None if player is None else picture_point(player.in_dark_world, player.x, player.y)


@dataclass(frozen=True)
class Fit:
    """Where the picture is drawn in a view: scaled to fit, and centred."""

    scale: float  # view pixels per picture pixel
    left: float  # the picture's top left corner, in view pixels
    top: float

    def view_point(self, x: float, y: float) -> tuple[float, float]:
        """Convert picture pixels to view pixels."""
        return self.left + x * self.scale, self.top + y * self.scale


def fit(view_width: float, view_height: float) -> Fit:
    scale = min(view_width / PICTURE_WIDTH, view_height / PICTURE_HEIGHT)
    return Fit(scale, (view_width - PICTURE_WIDTH * scale) / 2, (view_height - PICTURE_HEIGHT * scale) / 2)


def entrance_at(view_x: float, view_y: float, view_width: float, view_height: float) -> str | None:
    """The entrance whose marker is at a point of a view of this size, or None."""
    fitted = fit(view_width, view_height)
    if fitted.scale <= 0:
        return None
    x, y = (view_x - fitted.left) / fitted.scale, (view_y - fitted.top) / fitted.scale
    in_dark_world = x >= PICTURE_WORLD_SIDE
    world_x = (x - PICTURE_WORLD_SIDE if in_dark_world else x) * GAME_PIXELS_PER_PICTURE_PIXEL
    reach = CLICK_REACH / fitted.scale * GAME_PIXELS_PER_PICTURE_PIXEL
    return nearest_entrance(in_dark_world, world_x, y * GAME_PIXELS_PER_PICTURE_PIXEL, reach)
