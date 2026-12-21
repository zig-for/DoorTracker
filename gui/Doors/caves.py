"""The Caves tab's map: the rooms of the caves and houses that have a check, or a pot or an enemy that the seed makes
a check of. It is a RoomMap, which the UIs draw as they do a dungeon's map.

What is the tab's own is here: which of the game's rooms are a cave's, where the caves are put, and what the player
can get to in them, which the overworld's map says. The rooms of one cave are together in a frame with the cave's
name, and the frames are in rows.
"""

from __future__ import annotations

import functools
import itertools
import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import NamedTuple

from data.interior_rooms import room_pieces
from data.new_location_data import underworld_items
from gui.Doors import style
from gui.Doors.checks import DROPS_BY_NAME, Drop
from gui.Doors.kill_rooms import is_picked_not_to_drop
from gui.Doors.graph_model import THUMB, WORLD_UNITS_PER_PIXEL, in_node  # a room is as large on the map as a dungeon's
from gui.Doors.overworld import DROPS_BY_ENTRANCE, CHECKS, ENTRANCES, INTERIOR_DOORS, Entrance, Overworld, regions_of_cave, surroundings_preview
from gui.Doors.overworld_reach import Reached
from gui.Doors.room_map import CheckSpot, CheckState, DoorDot, DoorOutside, DoorState, Frame, RoomLook, RoomMap
from gui.Doors.rooms import SUPERTILE, Box, Node, Tile, room_of, tile_of
from gui.Doors.view import MAX_ZOOM, MIN_ZOOM, Camera, View

TAB = "Caves"  # the name of the tab
CAVE_ROOM_GAP = 8  # between two rooms of one cave, in the game's pixels
# The caves whose rooms are drawn side by side, the lowest supertile first, where the other caves' rooms on supertiles
# next to each other are drawn edge to edge: this one's are three supertiles one above the other, of small rooms
CAVES_SIDE_BY_SIDE = frozenset({"Paradox Cave"})
BACKGROUND = "#191414"  # of the tab, between the caves' frames
# A cave's frame, in world units: how far it is from the cave's rooms, the height of the name's letters and of the
# strip the name is in, and the space between two frames
FRAME_PADDING, TITLE_HEIGHT, TITLE_STRIP, FRAME_GAP = 5.0, 8.0, 13.0, 10.0
MARGIN = 5.0  # around all the frames, in world units
VIEW = View(1280, 800)  # the view the caves are placed for until the UI gives its own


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


def _nodes() -> dict[Node, Room]:
    """The map's node of each room: that of the room's supertile, and the parts of one supertile that are of
    different caves are its parts."""
    rooms_by_tile: dict[Tile, list[Room]] = {}
    for room in ROOMS:
        rooms_by_tile.setdefault(room.tile, []).append(room)
    return {Node(*tile, part): room for tile, rooms in rooms_by_tile.items() for part, room in enumerate(rooms)}


ROOMS_BY_NODE = _nodes()
NODES_BY_ROOM = {room: node for node, room in ROOMS_BY_NODE.items()}
NODES_BY_DOOR = {door.entrance: node for node, room in ROOMS_BY_NODE.items() for door in room.doors}
LANDINGS = frozenset(door.entrance for room in ROOMS for door in room.doors if ENTRANCES[door.entrance].is_hole)


def checks_of(overworld: Overworld, room: Room) -> list[CaveCheck | Drop]:
    """A room's checks, and its pots and enemies that are checks in the seed."""
    return [*room.checks, *(drop for drop in room.drops if overworld.is_drop_check(drop))]


def rooms_shown(overworld: Overworld) -> tuple[Room, ...]:
    """Every room of each cave that has a check in one of its rooms. With the Hide Cleared Icons setting on, only of
    the caves with one not done with: not collected, and not an enemy of a kind that drops nothing."""
    collected = overworld.progress.collected

    def is_cleared(check: CaveCheck | Drop) -> bool:
        drops_none = isinstance(check, Drop) and is_picked_not_to_drop(check, overworld.settings, overworld.progress)
        return check.name in collected or drops_none

    hide_cleared = overworld.settings["hide_cleared"]
    caves_with_checks = {room.name for room in ROOMS if any(not (hide_cleared and is_cleared(check)) for check in checks_of(overworld, room))}
    return tuple(room for room in ROOMS if room.name in caves_with_checks)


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
    """Where a cave is on the map, in world units: its frame, and its rooms' top left corner in the frame."""

    cave: Cave
    frame: Box
    rooms_left: float
    rooms_top: float


def _frame_size(cave: Cave) -> tuple[float, float]:
    """Of a cave's frame: around its rooms and its name, whichever is wider."""
    name_width = style.text_width(cave.name, TITLE_HEIGHT)
    return max(cave.width * WORLD_UNITS_PER_PIXEL, name_width) + 2 * FRAME_PADDING, TITLE_STRIP + cave.height * WORLD_UNITS_PER_PIXEL + FRAME_PADDING


def _rows(caves: tuple[Cave, ...], view: View, zoom: float) -> tuple[tuple[PlacedCave, ...], bool]:
    """The caves' frames in rows from the top of a view shown at a zoom, each row filled from the left, and whether
    they all fit the view. A frame that would be under a panel starts the next row. The view's top left corner is
    the map's (0, 0)."""
    view_width, view_height = view.width / zoom, view.height / zoom
    # Each panel as (its left, its top, its bottom), in world units
    panels = (
        (view_width - view.top_panel_width / zoom, 0.0, view.top_panel_height / zoom),
        (view_width - view.bottom_panel_width / zoom, view_height - view.bottom_panel_height / zoom, view_height),
    )

    def panels_over(x: float, y: float, width: float, height: float) -> list[float]:
        """The bottoms of the panels that a frame at a place would be under."""
        return [bottom for left, top, bottom in panels if x + width > left and y < bottom and y + height > top and bottom > top]

    placed = []
    fits = True
    x, y, row_height = MARGIN, MARGIN, 0.0
    for cave in caves:
        width, height = _frame_size(cave)
        fits = fits and width <= view_width - 2 * MARGIN
        while fits:
            under_panels = panels_over(x, y, width, height)
            if x > MARGIN and (under_panels or x + width > view_width - MARGIN):
                x, y, row_height = MARGIN, y + row_height + FRAME_GAP, 0.0
            elif under_panels:
                y = max(under_panels) + FRAME_GAP
            else:
                break
        fits = fits and y + height <= view_height - MARGIN
        rooms_left = x + (width - cave.width * WORLD_UNITS_PER_PIXEL) / 2
        placed.append(PlacedCave(cave, (x, y, x + width, y + height), rooms_left, y + TITLE_STRIP))
        x, row_height = x + width + FRAME_GAP, max(row_height, height)
    return tuple(placed), fits


@functools.lru_cache(maxsize=4)
def placed_caves(rooms: tuple[Room, ...], view: View) -> tuple[tuple[PlacedCave, ...], float]:
    """Where the cave of each of rooms is, and the zoom they are shown at in a view: the highest that all of them
    fit the view at, clear of its panels. In a view too small for them at any zoom, the lowest."""
    caves = caves_of(rooms)
    fitting = _rows(caves, view, MIN_ZOOM)[0], MIN_ZOOM
    too_low, too_high = MIN_ZOOM, MAX_ZOOM
    # The zoom is halved in on: 20 steps find it to a millionth
    for _step in range(20):
        zoom = (too_low + too_high) / 2
        placed, fits = _rows(caves, view, zoom)
        if fits:
            fitting, too_low = (placed, zoom), zoom
        else:
            too_high = zoom
    return fitting


class CaveRooms(RoomMap):
    """The Caves tab's map. A node is a cave's part of a supertile, and a door is named after the entrance that
    leads in by it in the original game."""

    def __init__(self, overworld: Overworld):
        super().__init__(overworld.settings, overworld.progress)
        self.overworld = overworld
        self.view = VIEW  # the view the caves are placed to fit
        self._placed: tuple[PlacedCave, ...] = ()
        self._reached: Reached | None = None  # what the player can get to, as of the last nodes()

    def lay_out_for(self, view: View) -> Camera:
        """Place the caves to fit a view. Returns the camera that shows them so."""
        self.view = view
        self.nodes()
        zoom = placed_caves(rooms_shown(self.overworld), view)[1]
        return view.width / 2 / zoom, view.height / 2 / zoom, zoom

    def nodes(self) -> list[Node]:
        """The nodes of rooms_shown, placed. The UIs ask this before they draw the map anew, so what the map goes
        by is worked out here: which rooms are shown, and what the player can get to."""
        self._reached = self.overworld.reached()
        placed = placed_caves(rooms_shown(self.overworld), self.view)[0]
        if placed is not self._placed:
            self._placed = placed
            half = THUMB / 2
            # A node's centre is its supertile's, which its pieces are relative to
            self.pos = {
                NODES_BY_ROOM[room]: [
                    cave.rooms_left + (left - room.left) * WORLD_UNITS_PER_PIXEL + half,
                    cave.rooms_top + (top - room.top) * WORLD_UNITS_PER_PIXEL + half,
                ]
                for cave in placed
                for room, left, top in cave.cave.rooms
            }
        return list(self.pos)

    def reached(self) -> Reached:
        if self._reached is None:
            self._reached = self.overworld.reached()
        return self._reached

    def pieces(self, node: Node) -> list[Box]:
        half = THUMB / 2
        return [
            (
                left * WORLD_UNITS_PER_PIXEL - half,
                top * WORLD_UNITS_PER_PIXEL - half,
                (left + width) * WORLD_UNITS_PER_PIXEL - half,
                (top + height) * WORLD_UNITS_PER_PIXEL - half,
            )
            for left, top, width, height in ROOMS_BY_NODE[node].pieces
        ]

    def room_look(self, node: Node) -> RoomLook:
        # The cave's name is on its frame, which is around all its rooms
        return RoomLook("", False, style.FRAME_EDGE, style.FRAME_FILL, False, has_border=False)

    def node_text(self, node: Node) -> str:
        return ROOMS_BY_NODE[node].name

    def frames(self) -> list[Frame]:
        return [Frame(cave.frame, cave.cave.name, TITLE_HEIGHT) for cave in self._placed]

    # ---------------------------------------------------------------- doors

    def door_dots(self, node: Node) -> list[DoorDot]:
        return [DoorDot(door.entrance, *in_node(door.x, door.y)) for door in ROOMS_BY_NODE[node].doors]

    def entrance_leading_to(self, door: str) -> Entrance | None:
        """The entrance on the overworld that leads in by a door. None until it has been found, if the seed shuffles
        the entrances."""
        return next((entrance for name, entrance in self.overworld.entrances.items() if self.overworld.leads_to(name) == door), None)

    def door_state(self, door: str) -> DoorState:
        """A door's dot is a linked door's once the entrance that leads in by it is found, red while the player
        cannot get to that entrance, and hollow until it is found."""
        entrance = self.entrance_leading_to(door)
        if entrance is None:
            return DoorState.UNROUTED
        return DoorState.LINKED if entrance.name in self.reached().exits else DoorState.BLOCKED

    def node_of_door(self, door: str) -> Node:
        return NODES_BY_DOOR[door]

    def landings(self) -> frozenset[str]:
        return LANDINGS

    def link_map(self) -> dict[str, str]:
        found = ((door, self.entrance_leading_to(door)) for door in NODES_BY_DOOR)
        return {door: entrance.name for door, entrance in found if entrance is not None}

    def door_outside(self, door: str) -> DoorOutside | None:
        entrance = self.entrance_leading_to(door)
        return None if entrance is None else DoorOutside(entrance.name, surroundings_preview(entrance))

    # ---------------------------------------------------------------- checks

    def check_spots(self, node: Node) -> list[CheckSpot]:
        return [
            self.drop_spot(check, *in_node(check.x, check.y)) if isinstance(check, Drop) else CheckSpot(check.name, *in_node(check.x, check.y), "chest")
            for check in checks_of(self.overworld, ROOMS_BY_NODE[node])
        ]

    def check_state(self, name: str) -> CheckState:
        reached = self.reached()
        drop = DROPS_BY_NAME.get(name)
        if drop is not None:
            # What the kill rule asks of a region is taken as met: the overworld's reach has no crystal barriers
            kills = self.kills_for_drop(drop, self.overworld.held(), None)
            return CheckState.OPEN if drop.region in reached.regions and kills else CheckState.BLOCKED
        if name not in reached.connected_locations:
            return CheckState.UNROUTED
        return CheckState.OPEN if name in reached.locations else CheckState.BLOCKED
