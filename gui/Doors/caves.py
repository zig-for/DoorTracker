"""The Caves tab: the rooms of the caves and houses that hold a pot or an enemy that a seed can make a check of, side
by side, with each of those pots and enemies drawn where it is in its room.

A room is shown while a setting, or the game read, makes a check of something in it. The rooms are drawn as large as
all of them fit the tab, in rows, clear of the panels over the tab's corners. Everything drawn is in view pixels.
"""

from __future__ import annotations

import functools
import itertools
from dataclasses import dataclass

from gui.Doors import drawing, hover, style
from gui.Doors.checks import Drop
from gui.Doors.graph_model import CHECK_SIZE, THUMB, CheckState
from gui.Doors.overworld import CHARACTER_WIDTH, DIGIT_HEIGHT, DROPS_BY_ENTRANCE, ENTRANCES, MapText, Overworld, View, regions_of_cave
from gui.Doors.rooms import SUPERTILE, Tile, tile_of

TAB = "Caves"  # the name of the tab
QUARTER = SUPERTILE // 2  # the side of a quarter of a supertile: the smallest room the game has
MARGIN, ROOM_GAP = 6, 6  # around all the rooms, and between two of them
LARGEST_SCALE = 3.0  # view pixels per pixel of the game, at most
NAME_HEIGHT = 10  # of a line of a room's names, at most
BACKGROUND = "#282020"  # of the tab: the colour around most of the caves' rooms in their pictures
# A pot or an enemy is drawn as a check's square, as large in its room as a check is in a dungeon's room: the square's
# side in the game's pixels, the least it is in view pixels, and how much larger it is under the mouse
CHECK_SIDE, LEAST_CHECK_SIDE, HOT_CHECK_GROWTH = CHECK_SIZE * SUPERTILE / THUMB, 9, 4
CHECK_OUTLINE = 1.5
CLICK_REACH = 3  # how far past the square a click still counts as on it


@dataclass(frozen=True)
class Room:
    """One cave's part of one of the game's rooms, and the part of the supertile that is drawn for it: the quarters
    with a pot or an enemy of the cave. The game puts several small caves in the quarters of one room."""

    number: int  # the game's number for the room
    left: int  # the part drawn, in the supertile's pixels
    top: int
    width: int
    height: int
    name: str  # the cave's
    drops: tuple[Drop, ...]

    @property
    def tile(self) -> Tile:
        return tile_of(self.number)


def _quarters(drops: list[Drop]) -> set[tuple[int, int]]:
    """The quarters of their supertile that drops are in, as (column, row)."""
    return {(drop.x // QUARTER, drop.y // QUARTER) for drop in drops}


def _name(entrances: list[str]) -> str:
    """The name of the cave that entrances lead into: the words their names begin with alike. Fairy Ascension Cave
    for its (Bottom) and (Top)."""
    words_alike = itertools.takewhile(lambda words: len(set(words)) == 1, zip(*(entrance.split(" ") for entrance in entrances), strict=False))
    return " ".join(words[0] for words in words_alike) or ", ".join(entrances)


def _rooms() -> tuple[Room, ...]:
    """Each cave's part of each room with a pot or an enemy, the tallest first: the rows they are drawn in are then
    of rooms of one height.

    DROPS_BY_ENTRANCE has a cave's drops under one or more of its entrances. In a room, the drops of two entrances
    are one part if the entrances are of one cave: one can be walked to from the other, or their drops are in the
    same quarter."""
    # Room -> its parts so far, each as (the entrances, the regions of their caves, the drops)
    parts_by_room: dict[int, list[tuple[list[str], set[str], list[Drop]]]] = {}
    for entrance, drops_of_entrance in DROPS_BY_ENTRANCE.items():
        regions = set(regions_of_cave(entrance))
        for number in dict.fromkeys(drop.room for drop in drops_of_entrance):
            entrances, drops = [entrance], [drop for drop in drops_of_entrance if drop.room == number]
            parts = parts_by_room.setdefault(number, [])
            for part in [part for part in parts if part[1] & regions or _quarters(part[2]) & _quarters(drops)]:
                parts.remove(part)
                entrances, regions, drops = part[0] + entrances, part[1] | regions, part[2] + drops
            parts.append((entrances, set(regions), drops))
    regions_by_entrance = {entrance: regions_of_cave(entrance) for entrance in ENTRANCES}
    rooms = []
    for number, parts in parts_by_room.items():
        for entrances, regions, drops in parts:
            columns, rows = zip(*_quarters(drops), strict=True)
            left, top = min(columns) * QUARTER, min(rows) * QUARTER
            width, height = (max(columns) + 1) * QUARTER - left, (max(rows) + 1) * QUARTER - top
            # Named after every entrance of the cave, not only those its drops are listed under
            of_cave = [entrance for entrance in ENTRANCES if entrance in entrances or regions_by_entrance[entrance] & regions]
            rooms.append(Room(number, left, top, width, height, _name(of_cave), tuple(drops)))
    return tuple(sorted(rooms, key=lambda room: -room.height))


ROOMS = _rooms()


def drop_checks(overworld: Overworld, room: Room) -> list[Drop]:
    return [drop for drop in room.drops if overworld.is_drop_check(drop)]


def rooms_shown(overworld: Overworld) -> tuple[Room, ...]:
    return tuple(room for room in ROOMS if drop_checks(overworld, room))


@dataclass(frozen=True)
class PlacedRoom:
    """Where a room is drawn."""

    room: Room
    x: float  # the top left corner of the part drawn
    y: float
    scale: float  # view pixels per pixel of the game

    @property
    def width(self) -> float:
        return self.room.width * self.scale

    @property
    def height(self) -> float:
        return self.room.height * self.scale

    def view_point(self, drop: Drop) -> tuple[float, float]:
        return self.x + (drop.x - self.room.left) * self.scale, self.y + (drop.y - self.room.top) * self.scale


def _rows(rooms: tuple[Room, ...], view: View, scale: float) -> tuple[PlacedRoom, ...] | None:
    """The rooms in rows from the top, each row filled from the left, at a scale. A room that would be under a panel
    starts the next row. None if they do not all fit the view."""
    panels = (
        (view.width - view.top_panel_width, 0.0, view.top_panel_height),
        (view.width - view.bottom_panel_width, view.height - view.bottom_panel_height, view.height),
    )
    placed = []
    x, y, row_height = float(MARGIN), float(MARGIN), 0.0
    for room in rooms:
        width, height = room.width * scale, room.height * scale
        if width > view.width - 2 * MARGIN:
            return None
        while True:
            # The bottoms of the panels the room would be under
            under = [bottom for left, top, bottom in panels if x + width > left and y < bottom and y + height > top and bottom > top]
            if x > MARGIN and (under or x + width > view.width - MARGIN):
                x, y, row_height = float(MARGIN), y + row_height + ROOM_GAP, 0.0
            elif under:
                y = max(under) + ROOM_GAP
            else:
                break
        if y + height > view.height - MARGIN:
            return None
        placed.append(PlacedRoom(room, x, y, scale))
        x, row_height = x + width + ROOM_GAP, max(row_height, height)
    return tuple(placed)


@functools.lru_cache(maxsize=4)
def placed_rooms(rooms: tuple[Room, ...], view: View) -> tuple[PlacedRoom, ...]:
    """Where each room is drawn in a view: at the largest scale that all of them fit at. Empty if the view is too
    small for them."""
    fits: tuple[PlacedRoom, ...] = ()
    too_small, too_large = 0.0, LARGEST_SCALE
    # The scale is halved in on: 20 steps find it to a millionth
    for _step in range(20):
        scale = (too_small + too_large) / 2
        rows = _rows(rooms, view, scale)
        if rows is None:
            too_large = scale
        else:
            fits, too_small = rows, scale
    return fits


def _check_side(scale: float) -> float:
    return max(CHECK_SIDE * scale, LEAST_CHECK_SIDE)


def drop_at(overworld: Overworld, x: float, y: float, view: View) -> Drop | None:
    """The pot or enemy at a point of the view: the closest whose square the point is on or just past."""
    closest: tuple[float, Drop] | None = None
    for placed in placed_rooms(rooms_shown(overworld), view):
        reach = _check_side(placed.scale) / 2 + CLICK_REACH
        for drop in drop_checks(overworld, placed.room):
            drop_x, drop_y = placed.view_point(drop)
            distance = max(abs(x - drop_x), abs(y - drop_y))
            if distance <= reach and (closest is None or distance < closest[0]):
                closest = (distance, drop)
    return None if closest is None else closest[1]


@dataclass(frozen=True)
class RoomPicture:
    """A part of a supertile's picture, and the rectangle it is drawn over."""

    tile: Tile
    part: tuple[int, int, int, int]  # left, top, width and height in the supertile's picture, of SUPERTILE pixels a side
    x: float
    y: float
    width: float
    height: float


@dataclass(frozen=True)
class CheckSquare:
    """The square of a pot or an enemy, centred on (x, y), drawn as a check's is on a dungeon's map: green to
    collect, red while the player cannot get to its part of the cave, grey once collected, with a pot or a skull
    in it."""

    x: float
    y: float
    side: float
    fill: str
    edge: str
    picture: drawing.Picture
    picture_height: float
    picture_opacity: float
    outline: float = CHECK_OUTLINE


@dataclass(frozen=True)
class Scene:
    """Everything drawn in the tab, in the order it is drawn."""

    rooms: tuple[RoomPicture, ...]
    names: tuple[MapText, ...]  # each room's cave, at the top of the room
    checks: tuple[CheckSquare, ...]


def scene(overworld: Overworld, view: View, under_mouse: Drop | None) -> Scene:
    rooms, names, checks = [], [], []
    regions_reached = overworld.reached().regions
    for placed in placed_rooms(rooms_shown(overworld), view):
        room = placed.room
        rooms.append(RoomPicture(room.tile, (room.left, room.top, room.width, room.height), placed.x, placed.y, placed.width, placed.height))
        # A name wider than the room is drawn smaller
        name_height = min(NAME_HEIGHT, placed.width / (CHARACTER_WIDTH * (len(room.name) + 1)))
        names.append(MapText(placed.x + placed.width / 2, placed.y + 2 + NAME_HEIGHT * (1 + DIGIT_HEIGHT) / 2, room.name, name_height))
        for drop in drop_checks(overworld, room):
            is_collected = drop.name in overworld.progress.collected
            state = CheckState.OPEN if drop.region in regions_reached else CheckState.BLOCKED
            colours = style.CHECK_COLLECTED if is_collected else style.CHECK_STYLES[state]
            side = _check_side(placed.scale) + (HOT_CHECK_GROWTH if drop == under_mouse else 0)
            picture_height = side * drawing.check_picture_height(drop.kind) / CHECK_SIZE
            picture_opacity = drawing.COLLECTED_OPACITY if is_collected else 1.0
            picture = drawing.COUNT_PICTURES[drop.kind]
            checks.append(CheckSquare(*placed.view_point(drop), side, colours.fill, colours.outline, picture, picture_height, picture_opacity))
    return Scene(tuple(rooms), tuple(names), tuple(checks))


def status_text(overworld: Overworld, drop: Drop | None) -> str:
    """The status line's text for the pot or enemy under the mouse."""
    return "" if drop is None else f"{drop.what}: {hover.check_text(overworld.progress, drop.name)}"
