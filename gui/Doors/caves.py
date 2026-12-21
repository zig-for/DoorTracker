"""The Caves tab: the rooms of the caves and houses that hold a pot or an enemy that a seed can make a check of, side
by side, with each of those pots and enemies drawn where it is in its room.

A room is shown while a setting, or the game read, makes a check of something in it. The rooms of one cave are drawn
together, and the caves as large as all of them fit the tab, in rows, clear of the panels over the tab's corners.
Everything drawn is in view pixels.
"""

from __future__ import annotations

import dataclasses
import functools
import itertools
import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from data.interior_rooms import room_pieces
from data.new_location_data import underworld_items
from gui.Doors import drawing, hover, style
from gui.Doors.checks import Drop
from gui.Doors.graph_model import CHECK_SIZE, THUMB, CheckState, DoorState
from gui.Doors.overworld import (
    CHARACTER_WIDTH,
    DIGIT_HEIGHT,
    DROPS_BY_ENTRANCE,
    CHECKS,
    ENTRANCES,
    INTERIOR_DOORS,
    Entrance,
    MapText,
    Overworld,
    View,
    regions_of_cave,
    surroundings_preview,
)
from gui.Doors.rooms import SUPERTILE, Tile, room_of, tile_of

TAB = "Caves"  # the name of the tab
MARGIN, CAVE_GAP = 10, 22  # around all the caves, and between two of them, in view pixels
# Each cave is in a box: how far the box is from the cave's name and rooms, its corners' radius, and its colours
CAVE_BOX_PADDING, CAVE_BOX_RADIUS, CAVE_BOX_OUTLINE = 6, 5, 1
CAVE_BOX_FILL, CAVE_BOX_EDGE = "#282020", "#6b5a5a"  # the fill is the colour around most rooms in their pictures
CAVE_ROOM_GAP = 8  # between two rooms of one cave, in the game's pixels
# The caves whose rooms are drawn side by side, the lowest supertile first, where the other caves' rooms on supertiles
# next to each other are drawn edge to edge: this one's are three supertiles one above the other, of small rooms
CAVES_SIDE_BY_SIDE = frozenset({"Paradox Cave"})
LARGEST_SCALE = 3.0  # view pixels per pixel of the game, at most
NAME_HEIGHT = 10  # of a cave's name, at most
NAME_STRIP = NAME_HEIGHT + 6  # the height of the strip above a cave's rooms that its name is in, in view pixels
BACKGROUND = "#191414"  # of the tab, between the caves' boxes
# A pot or an enemy is drawn as a check's square, as large in its room as a check is in a dungeon's room: the square's
# side in the game's pixels, the least it is in view pixels, and how much larger it is under the mouse
CHECK_SIDE, LEAST_CHECK_SIDE, HOT_CHECK_GROWTH = CHECK_SIZE * SUPERTILE / THUMB, 9, 4
CHECK_OUTLINE = 1.5
CLICK_REACH = 3  # how far past the square a click still counts as on it
# The box of where the door under the mouse is on the overworld: the side of its picture, the space around the
# picture and the name, and how far the box is from the door
OUTSIDE_PREVIEW_SIDE, OUTSIDE_PREVIEW_PADDING, OUTSIDE_PREVIEW_FROM_DOOR = 112, 4, 12


class Door(NamedTuple):
    """Where the player is put on coming into a cave by one of its entrances: just inside the door, or where a hole
    lands."""

    entrance: str  # the entrance in the original game, which is the name of the interior behind it
    x: int  # in the supertile, 0..512
    y: int


class CaveCheck(NamedTuple):
    """A check in a cave or a house that is one in every seed: a chest, or an item a person gives."""

    name: str  # the randomizer's name for the location
    x: int  # in the supertile, 0..512
    y: int


@dataclass(frozen=True)
class Room:
    """One cave's part of one of the game's rooms. The game draws several rooms in one supertile: those of other
    small caves, and rooms it does not use. The cave's are those with a check, a pot, an enemy or a door of the
    cave, and those a door inside the supertile joins to them."""

    number: int  # the game's number for the room
    left: int  # the box around the cave's rooms drawn, in the supertile's pixels
    top: int
    width: int
    height: int
    name: str  # the cave's
    checks: tuple[CaveCheck, ...]
    drops: tuple[Drop, ...]
    doors: tuple[Door, ...]
    pieces: tuple[tuple[int, int, int, int], ...]  # each of the cave's rooms drawn, as (left, top, width, height)

    @property
    def tile(self) -> Tile:
        return tile_of(self.number)


def _pieces(number: int, spots: Iterable[CaveCheck | Drop | Door]) -> set[int]:
    """The rooms drawn in a supertile that checks, pots, enemies or doors are in, and those a door inside the
    supertile joins to them, each by its place in room_pieces. A spot outside every room drawn is in the nearest: a
    door is at the edge of its room. One room's box can be inside another's, and then the inner one is meant."""
    boxes, joins = room_pieces[number]

    def distance_and_area(box: tuple[int, int, int, int], spot: CaveCheck | Drop | Door) -> tuple[float, int]:
        left, top, right, bottom = box
        return math.hypot(max(left - spot.x, 0, spot.x - right), max(top - spot.y, 0, spot.y - bottom)), (right - left) * (bottom - top)

    pieces = {min(range(len(boxes)), key=lambda piece: distance_and_area(boxes[piece], spot)) for spot in spots}
    while joined := {piece for join in joins if set(join) & pieces for piece in join} - pieces:
        pieces |= joined
    return pieces


def _name(entrances: list[str]) -> str:
    """The name of the cave that entrances lead into: the words their names begin with alike. Fairy Ascension Cave
    for its (Bottom) and (Top)."""
    words_alike = itertools.takewhile(lambda words: len(set(words)) == 1, zip(*(entrance.split(" ") for entrance in entrances), strict=False))
    return " ".join(words[0] for words in words_alike) or ", ".join(entrances)


def _rooms() -> tuple[Room, ...]:
    """Each cave's part of each room with a check, a pot, an enemy or a door of the cave.

    A cave's checks and drops are listed under one or more of its entrances. In a room, those of two entrances are
    one part if the entrances are of one cave: one can be walked to from the other, or they are in the same room
    drawn."""
    # Entrance -> what is listed under it, each with its room
    listed: dict[str, list[tuple[int, CaveCheck | Drop]]] = {}
    places = {name: (tile, spot) for tile, spots in underworld_items.items() for name, spot in spots.items()}
    for check in CHECKS.values():
        if check.entrance is not None:
            tile, spot = places[check.name]
            listed.setdefault(check.entrance, []).append((room_of(tile), CaveCheck(check.name, int(spot["x"]), int(spot["y"]))))
    for entrance, drops_of_entrance in DROPS_BY_ENTRANCE.items():
        listed.setdefault(entrance, []).extend((drop.room, drop) for drop in drops_of_entrance)
    # Room -> its parts so far, each as (the entrances, the regions of their caves, the checks and drops)
    parts_by_room: dict[int, list[tuple[list[str], set[str], list[CaveCheck | Drop]]]] = {}
    for entrance, listed_under_entrance in listed.items():
        regions = set(regions_of_cave(entrance))
        for number in dict.fromkeys(number for number, _spot in listed_under_entrance):
            entrances, spots = [entrance], [spot for number_of_spot, spot in listed_under_entrance if number_of_spot == number]
            parts = parts_by_room.setdefault(number, [])
            for part in [part for part in parts if part[1] & regions or _pieces(number, part[2]) & _pieces(number, spots)]:
                parts.remove(part)
                entrances, regions, spots = part[0] + entrances, part[1] | regions, part[2] + spots
            parts.append((entrances, set(regions), spots))
    regions_by_entrance = {entrance: regions_of_cave(entrance) for entrance in ENTRANCES}
    # Cave -> its parts, each as (the room, the checks and drops, the doors), and cave -> its entrances
    parts_by_cave: dict[str, list[tuple[int, list[CaveCheck | Drop], list[Door]]]] = {}
    entrances_by_cave: dict[str, list[str]] = {}
    for number, parts in parts_by_room.items():
        for entrances, regions, spots in parts:
            # Named after every entrance of the cave, not only those its checks and drops are listed under
            of_cave = [entrance for entrance in ENTRANCES if entrance in entrances or regions_by_entrance[entrance] & regions]
            cave = _name(of_cave)
            parts_by_cave.setdefault(cave, []).append((number, spots, []))
            entrances_by_cave.setdefault(cave, []).extend(entrance for entrance in of_cave if entrance not in entrances_by_cave[cave])
    # The door of each of a cave's entrances is drawn too: in the part of its room, or in a part of its own
    for cave, parts in parts_by_cave.items():
        for entrance in entrances_by_cave[cave]:
            # An interior that many entrances lead to is not listed under an entrance's name
            if entrance not in INTERIOR_DOORS:
                continue
            number, x, y = INTERIOR_DOORS[entrance]
            part = next((part for part in parts if part[0] == number), None)
            if part is None:
                part = (number, [], [])
                parts.append(part)
            part[2].append(Door(entrance, x, y))
    rooms = []
    for cave, parts in parts_by_cave.items():
        for number, spots, doors in parts:
            boxes = [room_pieces[number][0][piece] for piece in sorted(_pieces(number, [*spots, *doors]))]
            lefts, tops, rights, bottoms = zip(*boxes, strict=True)
            left, top = min(lefts), min(tops)
            pieces = tuple((box[0], box[1], box[2] - box[0], box[3] - box[1]) for box in boxes)
            checks = tuple(spot for spot in spots if isinstance(spot, CaveCheck))
            drops = tuple(spot for spot in spots if isinstance(spot, Drop))
            rooms.append(Room(number, left, top, max(rights) - left, max(bottoms) - top, cave, checks, drops, tuple(doors), pieces))
    return tuple(rooms)


ROOMS = _rooms()


def checks_drawn(overworld: Overworld, room: Room) -> list[CaveCheck | Drop]:
    """What has a check's square in a room: its checks, and its pots and enemies that are checks in the seed. With
    the Hide Cleared Icons setting on, those collected have none."""
    checks = [*room.checks, *(drop for drop in room.drops if overworld.is_drop_check(drop))]
    if overworld.settings["hide_cleared"]:
        checks = [check for check in checks if check.name not in overworld.progress.collected]
    return checks


def rooms_shown(overworld: Overworld) -> tuple[Room, ...]:
    """Every room of each cave that has a check's square in one of its rooms."""
    caves_with_checks = {room.name for room in ROOMS if checks_drawn(overworld, room)}
    return tuple(room for room in ROOMS if room.name in caves_with_checks)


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

    def view_point(self, spot: CaveCheck | Drop | Door) -> tuple[float, float]:
        return self.x + (spot.x - self.room.left) * self.scale, self.y + (spot.y - self.room.top) * self.scale


@dataclass(frozen=True)
class Cave:
    """The rooms of one cave that are shown, laid out together as one block. Sizes are in the game's pixels."""

    name: str
    width: int
    height: int
    rooms: tuple[tuple[Room, int, int], ...]  # each room, and where its top left corner is in the block


@dataclass(frozen=True)
class _Group:
    """Rooms of a cave on supertiles next to each other, placed as those are in the game: a wall or a doorway that
    goes on from one into the next is drawn in one piece."""

    width: int
    height: int
    rooms: tuple[tuple[Room, int, int], ...]  # each room, and where its top left corner is in the group


def _groups(rooms: list[Room]) -> list[_Group]:
    """A cave's rooms as groups: two rooms are in one group if their supertiles are the same or share a side."""
    groups: list[list[Room]] = []
    for room in rooms:
        column, row = room.tile
        touching = [group for group in groups if any(abs(column - other.tile[0]) + abs(row - other.tile[1]) <= 1 for other in group)]
        for group in touching:
            groups.remove(group)
        groups.append([room, *(other for group in touching for other in group)])
    placed_groups = []
    for group in groups:
        # Where each room's top left corner is among all the supertiles
        corners = [(room, room.tile[0] * SUPERTILE + room.left, room.tile[1] * SUPERTILE + room.top) for room in group]
        left, top = min(x for _room, x, _y in corners), min(y for _room, _x, y in corners)
        width, height = max(x + room.width for room, x, _y in corners) - left, max(y + room.height for room, _x, y in corners) - top
        placed_groups.append(_Group(width, height, tuple((room, x - left, y - top) for room, x, y in corners)))
    return placed_groups


def _cave(name: str, rooms: list[Room]) -> Cave:
    """A cave's groups of rooms side by side, the tallest first. A group shorter than the tallest is under the short
    group before it, where the two are no taller than the block."""
    if name in CAVES_SIDE_BY_SIDE:
        placed, x = [], 0
        for room in sorted(rooms, key=lambda room: -room.tile[1]):
            placed.append((room, x, 0))
            x += room.width + CAVE_ROOM_GAP
        return Cave(name, x - CAVE_ROOM_GAP, max(room.height for room in rooms), tuple(placed))
    tallest_first = sorted(_groups(rooms), key=lambda group: -group.height)
    block_height = tallest_first[0].height + CAVE_ROOM_GAP
    placed: list[tuple[Room, int, int]] = []
    x = 0
    place_under: tuple[int, int] | None = None  # under the group placed last, while there is space for one there
    for group in tallest_first:
        if place_under is not None and place_under[1] + group.height <= block_height:
            group_x, group_y = place_under
            x, place_under = max(x, group_x + group.width + CAVE_ROOM_GAP), None
        else:
            group_x, group_y = x, 0
            place_under = (x, group.height + CAVE_ROOM_GAP) if group.height < tallest_first[0].height else None
            x += group.width + CAVE_ROOM_GAP
        placed += [(room, group_x + left, group_y + top) for room, left, top in group.rooms]
    return Cave(name, x - CAVE_ROOM_GAP, max(top + room.height for room, _left, top in placed), tuple(placed))


def caves_of(rooms: tuple[Room, ...]) -> tuple[Cave, ...]:
    """The caves that rooms are of, those with a tall room first: the rows they are drawn in are then mostly of
    caves of one height."""
    rooms_by_cave: dict[str, list[Room]] = {}
    for room in rooms:
        rooms_by_cave.setdefault(room.name, []).append(room)
    return tuple(sorted((_cave(name, of_cave) for name, of_cave in rooms_by_cave.items()), key=lambda cave: -cave.height))


@dataclass(frozen=True)
class PlacedCave:
    """Where a cave's block is drawn: its name's strip, and its rooms under that."""

    cave: Cave
    x: float
    y: float
    scale: float  # view pixels per pixel of the game

    @property
    def width(self) -> float:
        return self.cave.width * self.scale

    @property
    def rooms(self) -> tuple[PlacedRoom, ...]:
        rooms_y = self.y + NAME_STRIP
        return tuple(PlacedRoom(room, self.x + left * self.scale, rooms_y + top * self.scale, self.scale) for room, left, top in self.cave.rooms)


def _rows(caves: tuple[Cave, ...], view: View, scale: float) -> tuple[PlacedCave, ...] | None:
    """The caves in rows from the top, each row filled from the left, at a scale. A cave that would be under a panel
    starts the next row. None if they do not all fit the view."""
    panels = (
        (view.width - view.top_panel_width, 0.0, view.top_panel_height),
        (view.width - view.bottom_panel_width, view.height - view.bottom_panel_height, view.height),
    )

    def panels_over(x: float, y: float, width: float, height: float) -> list[float]:
        """The bottoms of the panels that a cave at a place would be under."""
        return [bottom for left, top, bottom in panels if x + width > left and y < bottom and y + height > top and bottom > top]

    placed: list[PlacedCave] = []
    x, y, row_height = float(MARGIN), float(MARGIN), 0.0
    for cave in caves:
        width, height = cave.width * scale, NAME_STRIP + cave.height * scale
        if width > view.width - 2 * MARGIN:
            return None
        while True:
            under_panels = panels_over(x, y, width, height)
            if x > MARGIN and (under_panels or x + width > view.width - MARGIN):
                x, y, row_height = float(MARGIN), y + row_height + CAVE_GAP, 0.0
            elif under_panels:
                y = max(under_panels) + CAVE_GAP
            else:
                break
        if y + height > view.height - MARGIN:
            return None
        placed.append(PlacedCave(cave, x, y, scale))
        x, row_height = x + width + CAVE_GAP, max(row_height, height)
    return tuple(placed)


@functools.lru_cache(maxsize=4)
def placed_caves(rooms: tuple[Room, ...], view: View) -> tuple[PlacedCave, ...]:
    """Where the cave of each of rooms is drawn in a view: at the largest scale that all of them fit at. Empty if
    the view is too small for them."""
    caves = caves_of(rooms)
    fits: tuple[PlacedCave, ...] = ()
    too_small, too_large = 0.0, LARGEST_SCALE
    # The scale is halved in on: 20 steps find it to a millionth
    for _step in range(20):
        scale = (too_small + too_large) / 2
        rows = _rows(caves, view, scale)
        if rows is None:
            too_large = scale
        else:
            fits, too_small = rows, scale
    return fits


def placed_rooms(rooms: tuple[Room, ...], view: View) -> tuple[PlacedRoom, ...]:
    """Where each of rooms is drawn in a view."""
    return tuple(room for cave in placed_caves(rooms, view) for room in cave.rooms)


def _check_side(scale: float) -> float:
    return max(CHECK_SIDE * scale, LEAST_CHECK_SIDE)


def _door_radius(scale: float) -> float:
    """Of a door's dot: it is as wide as a check's square."""
    return _check_side(scale) / 2


Spot = CaveCheck | Drop | Door  # what the mouse can be over


def spot_at(overworld: Overworld, x: float, y: float, view: View) -> Spot | None:
    """The pot, enemy or door at a point of the view: the closest whose square or dot the point is on or just
    past."""
    closest: tuple[float, Spot] | None = None
    for placed in placed_rooms(rooms_shown(overworld), view):
        spots: list[tuple[Spot, float]] = [(check, _check_side(placed.scale) / 2) for check in checks_drawn(overworld, placed.room)]
        spots += [(door, _door_radius(placed.scale)) for door in placed.room.doors]
        for spot, half_side in spots:
            spot_x, spot_y = placed.view_point(spot)
            distance = max(abs(x - spot_x), abs(y - spot_y))
            if distance <= half_side + CLICK_REACH and (closest is None or distance < closest[0]):
                closest = (distance, spot)
    return None if closest is None else closest[1]


def entrance_leading_to(overworld: Overworld, door: Door) -> Entrance | None:
    """The entrance on the overworld that leads in by a door. None until it has been found, if the seed shuffles
    the entrances."""
    return next((entrance for name, entrance in overworld.entrances.items() if overworld.leads_to(name) == door.entrance), None)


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
    """The square of a check, a pot or an enemy, centred on (x, y), drawn as a check's is on a dungeon's map: green
    to collect, red while the player cannot get to it, grey once collected. A pot's or an enemy's has a pot or a
    skull in it, and picture is None for any other."""

    x: float
    y: float
    side: float
    fill: str
    edge: str
    picture: drawing.Picture | None
    picture_height: float
    picture_opacity: float
    outline: float = CHECK_OUTLINE


@dataclass(frozen=True)
class DoorDot:
    """The dot of a door of a cave, centred on (x, y): blue once the entrance that leads in by it is found, red
    while the player cannot get to that entrance, and hollow until it is found. Where a hole lands is a triangle."""

    x: float
    y: float
    look: drawing.DoorLook


@dataclass(frozen=True)
class OutsidePreview:
    """Where the door under the mouse is on the overworld: a box with the surroundings of the entrance found to lead
    in by it, and the entrance's name under them."""

    left: float  # the box
    top: float
    width: float
    height: float
    surroundings: tuple[float, float, float]  # overworld.surroundings_preview's square of the overworld's picture
    picture_left: float  # the square the surroundings are drawn over
    picture_top: float
    picture_side: float
    name: MapText
    fill: str = style.INTERIOR_PREVIEW_FILL
    edge: str = style.INTERIOR_PREVIEW_EDGE
    outline: float = 1


def _outside_preview(overworld: Overworld, view: View, door: Door, x: float, y: float) -> OutsidePreview | None:
    """The preview for a door drawn at (x, y). It is above the door, or below it where it would go past the top of
    the view, and is moved sideways to stay in the view."""
    entrance = entrance_leading_to(overworld, door)
    if entrance is None:
        return None
    name_width = NAME_HEIGHT * CHARACTER_WIDTH * len(entrance.name)
    width = max(OUTSIDE_PREVIEW_SIDE, name_width) + 2 * OUTSIDE_PREVIEW_PADDING
    height = OUTSIDE_PREVIEW_SIDE + NAME_HEIGHT + 3 * OUTSIDE_PREVIEW_PADDING
    left = min(max(x - width / 2, 0), view.width - width)
    top = y - OUTSIDE_PREVIEW_FROM_DOOR - height
    if top < 0:
        top = y + OUTSIDE_PREVIEW_FROM_DOOR
    picture_top = top + OUTSIDE_PREVIEW_PADDING
    name_baseline = picture_top + OUTSIDE_PREVIEW_SIDE + OUTSIDE_PREVIEW_PADDING + NAME_HEIGHT * (1 + DIGIT_HEIGHT) / 2
    name = MapText(left + width / 2, name_baseline, entrance.name, NAME_HEIGHT)
    picture_left = left + (width - OUTSIDE_PREVIEW_SIDE) / 2
    return OutsidePreview(left, top, width, height, surroundings_preview(entrance), picture_left, picture_top, OUTSIDE_PREVIEW_SIDE, name)


@dataclass(frozen=True)
class CaveBox:
    """The box around a cave's name and rooms, with rounded corners."""

    x: float
    y: float
    width: float
    height: float
    radius: float = CAVE_BOX_RADIUS
    fill: str = CAVE_BOX_FILL
    edge: str = CAVE_BOX_EDGE
    outline: float = CAVE_BOX_OUTLINE


@dataclass(frozen=True)
class Scene:
    """Everything drawn in the tab, in the order it is drawn."""

    boxes: tuple[CaveBox, ...]
    rooms: tuple[RoomPicture, ...]
    names: tuple[MapText, ...]  # each cave's, at the top of its rooms
    checks: tuple[CheckSquare, ...]
    doors: tuple[DoorDot, ...]
    outside_preview: OutsidePreview | None


def scene(overworld: Overworld, view: View, under_mouse: Spot | None) -> Scene:
    rooms, names, checks, doors = [], [], [], []
    outside_preview = None
    reached = overworld.reached()
    regions_reached = reached.regions
    boxes = []
    for cave in placed_caves(rooms_shown(overworld), view):
        box_height = NAME_STRIP + cave.cave.height * cave.scale + CAVE_BOX_PADDING
        boxes.append(CaveBox(cave.x - CAVE_BOX_PADDING, cave.y - CAVE_BOX_PADDING / 2, cave.width + 2 * CAVE_BOX_PADDING, box_height + CAVE_BOX_PADDING / 2))
        # A name too wide for the cave's box is drawn smaller
        name_height = min(NAME_HEIGHT, (cave.width + CAVE_BOX_PADDING) / (CHARACTER_WIDTH * (len(cave.cave.name) + 1)))
        # It is over the middle of the cave, moved right where it would go past the left of the view
        name_x = max(cave.x + cave.width / 2, MARGIN + name_height * CHARACTER_WIDTH * len(cave.cave.name) / 2)
        names.append(MapText(name_x, cave.y + 2 + NAME_HEIGHT * (1 + DIGIT_HEIGHT) / 2, cave.cave.name, name_height))
    for placed in placed_rooms(rooms_shown(overworld), view):
        room = placed.room
        for left, top, width, height in room.pieces:
            x, y = placed.x + (left - room.left) * placed.scale, placed.y + (top - room.top) * placed.scale
            rooms.append(RoomPicture(room.tile, (left, top, width, height), x, y, width * placed.scale, height * placed.scale))
        for check in checks_drawn(overworld, room):
            is_collected = check.name in overworld.progress.collected
            if isinstance(check, Drop):
                state = CheckState.OPEN if check.region in regions_reached else CheckState.BLOCKED
            elif check.name not in reached.connected_locations:
                state = CheckState.UNROUTED
            else:
                state = CheckState.OPEN if check.name in reached.locations else CheckState.BLOCKED
            colours = style.CHECK_COLLECTED if is_collected else style.CHECK_STYLES[state]
            side = _check_side(placed.scale) + (HOT_CHECK_GROWTH if check == under_mouse else 0)
            # A pot or an enemy has its picture in the square
            picture = drawing.COUNT_PICTURES[check.kind] if isinstance(check, Drop) else None
            picture_height = side * drawing.check_picture_height(check.kind) / CHECK_SIZE if isinstance(check, Drop) else 0.0
            picture_opacity = drawing.COLLECTED_OPACITY if is_collected else 1.0
            checks.append(CheckSquare(*placed.view_point(check), side, colours.fill, colours.outline, picture, picture_height, picture_opacity))
        for door in room.doors:
            entrance = entrance_leading_to(overworld, door)
            corners = drawing.LANDING_CORNERS if ENTRANCES[door.entrance].is_hole else ()
            if entrance is None:
                look = drawing.dot_look(DoorState.UNROUTED, False, corners)
            elif entrance.name in reached.exits:
                look = dataclasses.replace(drawing.dot_look(DoorState.OPEN, False, corners), fill=style.ENTRANCE_WITH_SOMETHING_INSIDE)
            else:
                look = drawing.dot_look(DoorState.BLOCKED, False, corners)
            door_x, door_y = placed.view_point(door)
            look = dataclasses.replace(look, radius=_door_radius(placed.scale))
            if door == under_mouse:
                look = dataclasses.replace(look, radius=look.radius + HOT_CHECK_GROWTH / 2, outline=style.HOT_DOT_OUTLINE)
                outside_preview = _outside_preview(overworld, view, door, door_x, door_y)
            doors.append(DoorDot(door_x, door_y, look))
    return Scene(tuple(boxes), tuple(rooms), tuple(names), tuple(checks), tuple(doors), outside_preview)


def status_text(overworld: Overworld, spot: Spot | None) -> str:
    """The status line's text for the check, pot, enemy or door under the mouse."""
    if isinstance(spot, Door):
        entrance = entrance_leading_to(overworld, spot)
        return f"{spot.entrance}: {'entrance not found' if entrance is None else f'entered from {entrance.name}'}"
    if isinstance(spot, Drop):
        return f"{spot.what}: {hover.check_text(overworld.progress, spot.name)}"
    return "" if spot is None else hover.check_text(overworld.progress, spot.name)
