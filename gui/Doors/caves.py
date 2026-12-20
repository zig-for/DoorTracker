"""The Caves tab: the rooms of the caves and houses that hold a pot or an enemy that a seed can make a check of, side
by side, with each of those pots and enemies drawn where it is in its room.

A room is shown while a setting, or the game read, makes a check of something in it. The rooms are drawn as large as
all of them fit the tab, in rows, clear of the panels over the tab's corners. Everything drawn is in view pixels.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass

from gui.Doors import drawing, hover, style
from gui.Doors.checks import Drop
from gui.Doors.overworld import CHARACTER_WIDTH, DIGIT_HEIGHT, DROPS_BY_ENTRANCE, MapIcon, MapText, Overworld, View
from gui.Doors.rooms import SUPERTILE, Tile, tile_of

TAB = "Caves"  # the name of the tab
QUARTER = SUPERTILE // 2  # the side of a quarter of a supertile: the smallest room the game has
MARGIN, ROOM_GAP = 6, 6  # around all the rooms, and between two of them
LARGEST_SCALE = 3.0  # view pixels per pixel of the game, at most
NAME_HEIGHT = 10  # of a line of a room's names, at most
# A pot or an enemy is drawn as its picture: the picture's side in the game's pixels, the least it is in view pixels,
# and how much larger it is under the mouse
DROP_SIDE, LEAST_DROP_SIDE, HOT_DROP_GROWTH = 16, 9, 4
COLLECTED_SIDE = 0.6  # of the square of one that is collected, as a share of the picture's side
COLLECTED_OUTLINE = 1.5
CLICK_REACH = 3  # how far past the picture a click still counts as on it


@dataclass(frozen=True)
class Room:
    """One of the game's rooms, and the part of its supertile that is drawn: the quarters with a pot or an enemy."""

    number: int  # the game's number for the room
    left: int  # the part drawn, in the supertile's pixels
    top: int
    width: int
    height: int
    caves: tuple[str, ...]  # the entrances, in the original game, of the caves and houses the part is of
    drops: tuple[Drop, ...]

    @property
    def tile(self) -> Tile:
        return tile_of(self.number)


def _rooms() -> tuple[Room, ...]:
    """The rooms with a pot or an enemy of a cave or house, the tallest first: the rows they are drawn in are then
    of rooms of one height."""
    drops_by_room: dict[int, list[Drop]] = {}
    caves_by_room: dict[int, list[str]] = {}
    for entrance, drops in DROPS_BY_ENTRANCE.items():
        for drop in drops:
            drops_by_room.setdefault(drop.room, []).append(drop)
            if entrance not in caves_by_room.setdefault(drop.room, []):
                caves_by_room[drop.room].append(entrance)
    rooms = []
    for number, drops in drops_by_room.items():
        columns, rows = {drop.x // QUARTER for drop in drops}, {drop.y // QUARTER for drop in drops}
        left, top = min(columns) * QUARTER, min(rows) * QUARTER
        width, height = (max(columns) + 1) * QUARTER - left, (max(rows) + 1) * QUARTER - top
        rooms.append(Room(number, left, top, width, height, tuple(caves_by_room[number]), tuple(drops)))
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


def _drop_side(scale: float) -> float:
    return max(DROP_SIDE * scale, LEAST_DROP_SIDE)


def drop_at(overworld: Overworld, x: float, y: float, view: View) -> Drop | None:
    """The pot or enemy at a point of the view: the closest whose picture the point is on or just past."""
    closest: tuple[float, Drop] | None = None
    for placed in placed_rooms(rooms_shown(overworld), view):
        reach = _drop_side(placed.scale) / 2 + CLICK_REACH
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
class Square:
    """The square of a pot or an enemy that is collected, centred on (x, y)."""

    x: float
    y: float
    side: float
    fill: str = style.CHECK_COLLECTED.fill
    edge: str = style.CHECK_COLLECTED.outline
    outline: float = COLLECTED_OUTLINE


@dataclass(frozen=True)
class Scene:
    """Everything drawn in the tab, in the order it is drawn."""

    rooms: tuple[RoomPicture, ...]
    names: tuple[MapText, ...]  # of each room's caves, a line each, at the top of the room
    collected: tuple[Square, ...]
    pictures: tuple[MapIcon, ...]  # of the pots and the enemies not collected yet


def scene(overworld: Overworld, view: View, under_mouse: Drop | None) -> Scene:
    rooms, names, collected, pictures = [], [], [], []
    for placed in placed_rooms(rooms_shown(overworld), view):
        room = placed.room
        rooms.append(RoomPicture(room.tile, (room.left, room.top, room.width, room.height), placed.x, placed.y, placed.width, placed.height))
        for line, cave in enumerate(room.caves):
            # A name wider than the room is drawn smaller
            height = min(NAME_HEIGHT, placed.width / (CHARACTER_WIDTH * (len(cave) + 1)))
            baseline = placed.y + 2 + line * NAME_HEIGHT + NAME_HEIGHT * (1 + DIGIT_HEIGHT) / 2
            names.append(MapText(placed.x + placed.width / 2, baseline, cave, height))
        for drop in drop_checks(overworld, room):
            is_under_mouse = drop == under_mouse
            side = _drop_side(placed.scale) + (HOT_DROP_GROWTH if is_under_mouse else 0)
            if drop.name in overworld.progress.collected:
                collected.append(Square(*placed.view_point(drop), side * COLLECTED_SIDE))
            else:
                pictures.append(MapIcon(*placed.view_point(drop), side, drawing.COUNT_PICTURES[drop.kind], is_under_mouse=is_under_mouse))
    return Scene(tuple(rooms), tuple(names), tuple(collected), tuple(pictures))


def status_text(overworld: Overworld, drop: Drop | None) -> str:
    """The status line's text for the pot or enemy under the mouse."""
    return "" if drop is None else f"{drop.what}: {hover.check_text(overworld.progress, drop.name)}"
