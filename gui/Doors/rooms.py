"""Static room data derived from the door tables: supertiles, their parts, doors, warps and holes."""

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import Enum
from types import MappingProxyType
from typing import NamedTuple

from data.doors_data import (
    DROP_ENTRANCES,
    door_coordinates,
    doors_data,
    doors_to_regions,
    dungeon_abv_to_name,
    dungeon_warps,
    falldown_pits,
    interior_doors,
    logical_connections,
    regions_to_doors,
)
from data.doors_sprite_data import REACHABLE
from data.room_bounds import room_bounds
from gui.Doors.randomizer import doors_and_portals


Tile = tuple[int, int]  # a supertile, as (column, row) on the EG map
Box = tuple[float, float, float, float]  # left, top, right, bottom
SUPERTILE = 512  # side of a supertile, in game pixels. data/maps/egmap.png has one pixel per game pixel


def has_dead_rooms(tile: Tile) -> bool:
    """Whether a supertile has rooms that Trim Rooms paints over in its picture."""
    return bool(room_bounds.get(tile, {}).get("dead"))


def tile_of(room: int) -> Tile:
    """The supertile of a room, by the game's number for the room."""
    return room % 16, room // 16


def room_of(tile: Tile) -> int:
    """The game's number for a supertile's room."""
    column, row = tile
    return row * 16 + column


class Node(NamedTuple):
    """A room card on the map: a supertile, or one part of a split one."""

    x: int
    y: int
    part: int = 0

    @property
    def tile(self) -> Tile:
        return (self.x, self.y)


@dataclass(frozen=True)
class Door:
    """A door, or one end of a warp or hole (see ROOM_PORTS)."""

    tile: Tile
    x: float  # position in the supertile picture, 0..1
    y: float
    facing: str | None = None  # No, So, We, Ea, Up or Dn; None for a warp or hole end
    regions: tuple[str, ...] = ()
    part: int = 0  # index into its supertile's parts


@dataclass(frozen=True)
class DoorlessRoom:
    tile: Tile
    dungeon: str
    x: float  # position in the supertile picture, 0..1
    y: float


class EdgeKind(Enum):
    """How two doors are connected."""

    LINK = "link"  # tracked: found by the player or the tracker
    INTERIOR = "interior"  # two doors inside one supertile; never shuffled
    DROP = "drop"  # a fall from one door to another, as in vanilla, or into the dungeon from outside
    ENTRANCE = "entrance"  # from an entrance's node to the door it comes in by
    WARP = "warp"  # a warp tile; never shuffled
    HOLE = "hole"  # a fall with no door at either end, as in vanilla


@dataclass(frozen=True)
class RoomLink:
    """A warp or unmarked hole between two supertiles."""

    a: str  # its ends, as names in ROOM_PORTS
    b: str
    kind: EdgeKind  # WARP or HOLE
    both_ways: bool
    drop: str | None = None  # a hole that is a door and falls between the same rooms: drawn in place of this one


def _read_doors() -> dict[str, Door]:
    doors = {}
    for tile, entries in door_coordinates.items():
        for entry in entries:
            name = entry["name"]
            regions = (doors_to_regions[name],) if name in doors_to_regions else ()
            doors[name] = Door(tile, entry["x"] / 512, entry["y"] / 512, doors_data[name][1], regions)
    return doors


DOORS = _read_doors()  # parts are filled in once the supertiles are built

DIRECTIONS ={"No": (0, -1), "So": (0, 1), "We": (-1, 0), "Ea": (1, 0)}
VALID_AUTO_LINKS = [{"So", "No"}, {"Ea", "We"}, {"Up", "Dn"}, {"Up"}, {"Dn"}]

INTERIOR_DOORS = set()
for _pair in interior_doors:
    INTERIOR_DOORS.update(_pair)

# Where a drop into a dungeon from outside lands in the original game. Each is also the name of that drop as an
# entrance, in dungeon_lobbies. A seed that shuffles these drops can land one anywhere a hole lands in its dungeon,
# and a hole of the dungeon here: see GraphModel.shuffles_drops_in
DROPS_IN = frozenset(DROP_ENTRANCES.values())
# The doors a seed can make a dungeon entrance that is walked in by: the randomizer puts those on no other door
LOBBY_DOORS = frozenset(door.name for door in doors_and_portals()[0] if door.portalAble)
# Those the randomizer has as dead ends: little of the dungeon can be got to from an entrance on one
DEAD_END_LOBBY_DOORS = frozenset(door.name for door in doors_and_portals()[0] if door.portalAble and door.deadEnd)
# Dungeon entrance that is walked in by, as the randomizer names it -> the door it comes in by in the original game.
# A seed that does not shuffle the lobbies leaves each there
ORIGINAL_LOBBIES = {portal.name: portal.door.name for portal in doors_and_portals()[1]}
# The text for each way into a dungeon, on its button in a picker and on the overworld's map. An entrance has what its
# picture on the icon sheet says, which is how players name it: its dungeon's initials and, on a second line in a
# dungeon that has several, a compass letter. A drop from outside has a hole's triangle on its second line and, for
# Skull Woods, the first letter of where the drop is
WAY_IN_TEXTS = {
    "Hyrule Castle East": "HC\nE",
    "Hyrule Castle South": "HC\nS",
    "Hyrule Castle West": "HC\nW",
    "Sanctuary": "HC\nSNC",
    "Eastern": "EP",
    "Desert Back": "DP\nN",
    "Desert East": "DP\nE",
    "Desert South": "DP\nS",
    "Desert West": "DP\nW",
    "Hera": "TOH",
    "Agahnims Tower": "AT",
    "Palace of Darkness": "POD",
    "Swamp": "SP",
    "Skull 3": "SW\nN",
    "Skull 2 East": "SW\nE",
    "Skull 1": "SW\nS",
    "Skull 2 West": "SW\nW",
    "Thieves Town": "TT",
    "Ice": "IP",
    "Mire": "MM",
    "Turtle Rock Main": "TR\nN",
    "Turtle Rock Chest": "TR\nE",
    "Turtle Rock Eye Bridge": "TR\nS",
    "Turtle Rock Lazy Eyes": "TR\nW",
    "Ganons Tower": "GT",
    REACHABLE: "?",
    "Sewer Drop": "HC\n▼",
    "Skull Drop Entrance Top": "SW\n▼T",
    "Skull Drop Entrance Right": "SW\n▼R",
    "Skull Drop Entrance Left": "SW\n▼L",
    "Skull Drop Entrance Back": "SW\n▼B",
}
SANCTUARY_ENTRANCE = "Sanctuary"  # the randomizer's name for the sanctuary's entrance, which is one of the castle's
# A way out of the sanctuary's room that is no door. A map has it as an entrance with no dot: the player can start
# the game in the room. In a seed that shuffles the lobbies, the mirror takes them from there to an entrance of the
# dungeon the room is in: see GraphModel.mirror_route_lobby
MIRROR_ROUTE = "Sanctuary Mirror Route"
MIRROR_ROUTE_ENTRANCE = "Sanctuary_Mirror"  # the name of the entrance a dungeon's map has on MIRROR_ROUTE

MANUAL_REGIONS_ADDED = {
    "Eastern Hint Tile WN": "Eastern Hint Tile Blocked Path",
    "Ice Dead End WS": "Ice Big Key",
}

# Hole that is a door -> the door where it lands in the original game
MANUAL_DROPS = {
    "Ice Bomb Drop Hole": "Ice Stalfos Hint Drop Entrance",
    "Ice Crystal Block Hole": "Ice Switch Room Drop Entrance",
    "Ice Falling Square Hole": "Ice Tall Hint Drop Entrance",
    "Ice Freezors Hole": "Ice Big Chest View Drop Entrance",
    "Ice Antechamber Hole": "Ice Boss Drop Entrance",
    "PoD Pit Room Bomb Hole": "PoD Basement Ledge Drop Entrance",
    "PoD Pit Room Freefall": "PoD Stalfos Basement Drop Entrance",
    "Swamp Attic Left Pit": "Swamp West Ledge Drop Entrance",
    "Swamp Attic Right Pit": "Swamp Barrier Ledge Drop Entrance",
    "Skull Final Drop Hole": "Skull Boss Drop Entrance",
    "Mire Torches Bottom Holes": "Mire Warping Pool Drop Entrance",
    "Mire Torches Top Holes": "Mire Conveyor Barrier Drop Entrance",
    "Mire Attic Hint Hole": "Mire BK Chest Ledge Drop Entrance",
    "GT Bob's Room Hole": "GT Ice Armos Drop Entrance",
    "GT Falling Torches Hole": "GT Staredown Drop Entrance",
    "GT Moldorm Hole": "GT Moldorm Pit Drop Entrance",
}
# More holes and where each lands in the original game. These are doors only for a seed that shuffles where holes
# land. For any other seed their doors are left off the map, and each fall is drawn as a line between its two rooms
SHUFFLED_DROPS = {
    "Eastern Courtyard Potholes": "Eastern Fairies Drop Entrance",
    "Hera Beetles Holes Landing": "Hera Up Stairs Landing Drop Entrance",
    "Hera Startile Corner Holes Landing": "Hera Down Stairs Landing Drop Entrance",
    "Hera Startile Wide Holes": "Hera Back Drop Entrance",
    "Hera Big Chest Landing Holes": "Hera Startile Wide Drop Entrance",
    "Hera 5F Star Hole": "Hera Big Chest Landing Drop Entrance",
    "Hera 5F Pothole Chain": "Hera Fairies Drop Entrance",
    "Hera 5F Normal Holes": "Hera 4F Drop Entrance",
    "Hera Boss Outer Hole": "Hera 5F Drop Entrance",
    "PoD Big Key Landing Hole": "PoD Stalfos Basement Left Drop Entrance",
    "Ice Backwards Room Hole": "Ice Fairy Drop Entrance",
}
SHUFFLED_DROP_DOORS = frozenset(SHUFFLED_DROPS) | frozenset(SHUFFLED_DROPS.values())
MANUAL_DROPS |= SHUFFLED_DROPS
# Hole that is not a door -> the hole that is one and has the same landing in a seed that shuffles where holes land.
# Such a seed gives each landing to a group of holes: the sources of a Terminal in data/terminals.yaml, on the
# randomizer's NewGeneration branch. In the original game the holes of a group can land in different regions
HOLE_GROUPS = {
    "Hera Beetles Holes Front": "Hera Beetles Holes Landing",
    "Hera Startile Corner Holes Front": "Hera Startile Corner Holes Landing",
    "Hera 4F Holes": "Hera Big Chest Landing Holes",
    "Hera Boss Inner Hole": "Hera Boss Outer Hole",
    "Ice Freezors Bomb Hole": "Ice Freezors Hole",
    "Ice Freezors Ledge Hole": "Ice Freezors Hole",
    "Ice Crystal Right Blue Hole": "Ice Crystal Block Hole",
}

DEFAULT_DOORS = {}
for _door_set in [logical_connections, interior_doors, falldown_pits, dungeon_warps]:
    DEFAULT_DOORS.update(_door_set)
DEFAULT_DOORS.update(MANUAL_DROPS)
# What cannot be gone back through: the keys of DEFAULT_DOORS that are holes, warps and drops, and the mirror route
ONE_WAY = {name for name, _target in list(falldown_pits) + list(dungeon_warps)} | set(MANUAL_DROPS) | {MIRROR_ROUTE}
# The holes among them. A seed can send a hole somewhere else; a warp always goes where it goes
HOLES = {name for name, _target in falldown_pits} | set(MANUAL_DROPS)
# Where the holes that are doors land: only ever fallen onto
DROP_ENDS = frozenset(MANUAL_DROPS.values())
# Everywhere a fall can land in a seed that shuffles the drops from outside with the holes inside the dungeons
LANDINGS = DROP_ENDS | DROPS_IN


class ShuffledLanding(NamedTuple):
    """Where a landing is in a seed that shuffles where holes land, for one that such a seed moves."""

    region: str  # the region a fall onto it arrives in
    x: float  # position in the supertile picture, 0..1
    y: float


# By landing door. The original game lands the Freezors' hole on the ledge that looks onto the big chest. A seed that
# shuffles holes lands every fall into that room beside the chest instead: the Ice Big Chest Landing Terminal in
# data/terminals.yaml, on the randomizer's NewGeneration branch, which puts the player's top left corner at (64, 360).
# That is right under the chest, so the landing is placed a little lower, clear of the chest's square
SHUFFLED_LANDINGS = {"Ice Big Chest View Drop Entrance": ShuffledLanding("Ice Big Chest Landing", 72 / 512, 384 / 512)}

# Rooms that are only fallen into and warped out of, by region. Each one's only door is where the fall lands
DOORLESS_ROOMS = {
    "Ice Fairy": DoorlessRoom((15, 4), "Ice_Palace", 0.75, 0.25),
    "Eastern Fairies": DoorlessRoom((9, 8), "Eastern_Palace", 0.5, 0.31),
    "Hera Fairies": DoorlessRoom((7, 10), "Tower_of_Hera", 0.27, 0.25),
}

# Where each warp's tile is in its supertile's picture, 0..512: the middle of the tile, read from the map. A warp
# lands at the same place in the room it leads to, as a fall does
WARP_TILES = {
    # The left of the room's two, which both lead to the courtyard
    "Eastern Fairies' Warp": (184, 136),
    "Hera Fairies' Warp": (168, 200),
    "PoD Stalfos Basement Warp": (408, 136),
    "PoD Callback Warp": (376, 392),
    "Ice Fairy Warp": (376, 168),
    "Mire Lone Warp Warp": (136, 136),
    "Mire Warping Pool Warp": (136, 376),
    "GT Compass Room Warp": (72, 136),
    # Under the moving spikes
    "GT Spike Crystals Warp": (456, 136),
    "GT Warp Maze - Rail Choice Right Warp": (152, 344),
    "GT Hidden Star Warp": (392, 392),
}
# The middle of the pit of each hole that is not a door, likewise
PITS = {
    "Ice Freezors Ledge Hole": (184, 392),
    "Ice Crystal Right Blue Hole": (384, 384),
}
# Known warp tile and hole positions. warp or hole: (start, landing), each 0..1 in its supertile picture. A hole
# with none is drawn from the bottom of its room to the top of the one below
WARP_SPOTS = {
    **{name: ((x / 512, y / 512), (x / 512, y / 512)) for name, (x, y) in (WARP_TILES | PITS).items()},
    # This warp and the Warp Hint's lead to each other: each end is the room's own tile
    "PoD Warp Room Warp": ((360 / 512, 136 / 512), (392 / 512, 136 / 512)),
}


class HoleBox(NamedTuple):
    """A hole door, and where the player's top left corner is as they fall down one of its pits: game pixels within the
    supertile, each edge included."""

    left: int
    right: int
    top: int
    bottom: int
    hole: str


# How the base ROM of a seed that shuffles where holes land tells apart the holes of a room that has more than one
# landing to give: by the quarter of the room the player is in, or by the first of a list of boxes that holds them.
# Read from data/base2current.bps on the randomizer's NewGeneration branch: the table of rooms at $A7:C740
# (PitWarpLookupTable), its quarters at $A7:C840 and its boxes from $A7:C860, which the code at $A5:8000 reads.
# Supertile -> the hole door of its top left, top right, bottom left and bottom right quarter. None for a quarter
# that has no hole
HOLE_QUARTERS: dict[Tile, tuple[str | None, str | None, str | None, str | None]] = {
    (1, 3): ("Hera Startile Wide Holes", "Hera Startile Wide Holes", "Hera Startile Corner Holes Landing", "Hera Beetles Holes Landing"),
    (4, 5): ("Swamp Attic Left Pit", "Swamp Attic Right Pit", None, None),
    (7, 9): ("Mire Torches Top Holes", None, "Mire Torches Bottom Holes", "Mire Attic Hint Hole"),
    (14, 9): (None, "Ice Backwards Room Hole", None, "Ice Crystal Block Hole"),
}
# Supertile -> its boxes, in the order the ROM tries them
HOLE_BOXES: dict[Tile, tuple[HoleBox, ...]] = {
    (7, 1): (
        HoleBox(162, 192, 48, 90, "Hera 5F Pothole Chain"),
        HoleBox(224, 272, 120, 163, "Hera 5F Star Hole"),
        # Anywhere else in the room
        HoleBox(0, 511, 0, 511, "Hera 5F Normal Holes"),
    ),
    (10, 3): (
        HoleBox(311, 438, 175, 296, "PoD Pit Room Freefall"),
        HoleBox(112, 128, 150, 202, "PoD Pit Room Bomb Hole"),
        HoleBox(272, 352, 96, 148, "PoD Big Key Landing Hole"),
    ),
}


def _build_room_links() -> tuple[Mapping[str, Door], tuple[RoomLink, ...]]:
    """Warps and unmarked holes as (ports, links).

    Their ends are regions, not doors, so each end gets a port: a Door record with no facing.
    """
    home = {}
    for region, doors in regions_to_doors.items():
        for name in doors:
            home.setdefault(name, []).append(region)

    def spot(regions):
        """A port at the mean position of the regions' doors, in the part of the first one; None unless they share one supertile."""
        points, part = {}, {}
        for region in regions:
            if region in DOORLESS_ROOMS:
                room = DOORLESS_ROOMS[region]
                return Door(room.tile, room.x, room.y)
            for name in regions_to_doors.get(region, []):
                if name in DOORS:
                    door = DOORS[name]
                    points.setdefault(door.tile, []).append((door.x, door.y))
                    part.setdefault(door.tile, door.part)
        if len(points) != 1:
            return None
        tile, found = next(iter(points.items()))
        return Door(tile, sum(p[0] for p in found) / len(found), sum(p[1] for p in found) / len(found), part=part[tile])

    def part_of(place):
        """(supertile, part) of a port."""
        return place.tile, place.part

    # beside: regions joined in-room. onward: region -> warp targets
    beside, onward = {}, {}
    for name, target in logical_connections:
        for region in home.get(name, []):
            beside.setdefault(region, set()).add(target)
            beside.setdefault(target, set()).add(region)
    for name, target in dungeon_warps:
        for region in home.get(name, []):
            onward.setdefault(region, []).append(target)

    def place_of(region):
        """Spot for a region; a doorless region takes the spot of one it connects to in-room."""
        seen, queue = {region}, [region]
        while queue:
            current = queue.pop(0)
            place = spot([current])
            if place is not None:
                return place
            for other in sorted(beside.get(current, ())):
                if other not in seen:
                    seen.add(other)
                    queue.append(other)
        return None

    def landings(target):
        """Spots a warp or hole leads to, following warps through regions that have no spot."""
        seen, queue, out = {target}, [target], []
        while queue:
            region = queue.pop()
            place = place_of(region)
            if place is not None:
                out.append(place)
                continue
            for further in onward.get(region, []):
                if further not in seen:
                    seen.add(further)
                    queue.append(further)
        return out

    def side(place, bottom):
        """The port moved to the middle of the bottom or top side of its room."""
        record = SUPERTILES[place.tile]
        boxes = record.areas[place.part] if record.areas else record.live
        y = max(box[3] for box in boxes) if bottom else min(box[1] for box in boxes)
        return replace(place, x=(min(box[0] for box in boxes) + max(box[2] for box in boxes)) / 1024, y=y / 512)

    ports, found = {}, {}
    for kind, pairs in ((EdgeKind.WARP, dungeon_warps), (EdgeKind.HOLE, falldown_pits)):
        for name, target in pairs:
            if name in MANUAL_DROPS or name in DOORS:
                continue  # door-to-door drop, handled elsewhere
            if name in HOLE_GROUPS and name not in WARP_SPOTS:
                continue  # its pits have no place of their own: the door of its group stands for it
            start = next((p for p in map(place_of, home.get(name, [])) if p is not None), None)
            if start is None:
                continue
            for end in landings(target):
                if start.tile == end.tile:
                    continue  # same supertile: see _build_parts
                # Keyed by part: two warps can join the same pair of supertiles
                found.setdefault((part_of(start), part_of(end), kind), (name, start, end))
    # The holes that are doors, by the (from, to) rooms each falls between
    drops = {(part_of(DOORS[a]), part_of(DOORS[b])): a for a, b in MANUAL_DROPS.items()}
    # The (from, to) rooms of the holes here
    holes = {(ta, tb) for ta, tb, kind in found if kind is EdgeKind.HOLE}

    def led(start, end, falls):
        """Whether the falls lead from one room to the other."""
        seen, queue = {start}, [start]
        while queue:
            room = queue.pop()
            for a, b in falls:
                if a == room and b not in seen:
                    seen.add(b)
                    queue.append(b)
        return end in seen

    links = []
    for (ta, tb, kind), (name, start, end) in found.items():
        if kind is EdgeKind.HOLE and led(ta, tb, holes - {(ta, tb)}):
            holes.remove((ta, tb))
            continue  # the other holes lead there already
        both_ways = (tb, ta, kind) in found
        if both_ways and (tb, ta) < (ta, tb):
            continue  # the reverse warp covers this pair
        a, b = name, f"{name} landing"
        if name in WARP_SPOTS:
            (sx, sy), (ex, ey) = WARP_SPOTS[name]
            start, end = replace(start, x=sx, y=sy), replace(end, x=ex, y=ey)
        elif kind is EdgeKind.HOLE:
            start, end = side(start, bottom=True), side(end, bottom=False)
        ports[a], ports[b] = start, end
        links.append(RoomLink(a, b, kind, both_ways, drops.get((ta, tb)) if kind is EdgeKind.HOLE else None))
    return MappingProxyType(ports), tuple(links)


# Never split: Ice Cross (push blocks), Sewers Rat Path (drop landing), Ice Freezors (bomb jump)
ONE_PLACE = {(14, 1), (1, 1), (14, 7)}


def _build_parts() -> dict[Tile, list[list[str]]]:
    """Split each supertile into parts you cannot walk between.

    Doors share a part when their regions are joined by a logical connection, an interior door or
    an in-supertile warp. Drops do not join. Returns {supertile: [door names per part]}.
    """
    home = {}
    for region, names in regions_to_doors.items():
        for name in names:
            home.setdefault(name, []).append(region)

    def region_tile(region):
        tiles = {DOORS[d].tile for d in regions_to_doors.get(region, []) if d in DOORS}
        if not tiles:
            return None  # doorless region: belongs to whatever it connects
        return next(iter(tiles)) if len(tiles) == 1 else "several"

    neighbours = {}

    def connect(a, b):
        neighbours.setdefault(a, set()).add(b)
        neighbours.setdefault(b, set()).add(a)

    for exit_name, region in logical_connections:
        if region in regions_to_doors:
            for start in home.get(exit_name, []):
                connect(start, region)
    for a, b in interior_doors:
        for ra in home.get(a, []):
            for rb in home.get(b, []):
                connect(ra, rb)
    # Warps count too; flood() stops at other supertiles, so only in-supertile warps join anything
    for exit_name, region in dungeon_warps:
        for start in home.get(exit_name, []):
            connect(start, region)

    by_tile = {}
    for name, door in DOORS.items():
        by_tile.setdefault(door.tile, []).append(name)

    parts = {}
    for tile, names in by_tile.items():
        group_of = {}

        def flood(start):
            stack = [start]
            while stack:
                region = stack.pop()
                if region in group_of:
                    continue
                group_of[region] = start
                for other in neighbours.get(region, ()):
                    if other not in group_of and region_tile(other) in (tile, None):
                        stack.append(other)

        groups = {}
        for name in names:
            regions = home.get(name, [])
            if not regions:
                groups.setdefault(("alone", name), []).append(name)
                continue
            for region in regions:
                if region not in group_of:
                    flood(region)
            groups.setdefault(group_of[regions[0]], []).append(name)
        parts[tile] = list(groups.values())
        if tile in ONE_PLACE:
            parts[tile] = [[name for names in parts[tile] for name in names]]
    return parts


@dataclass(frozen=True)
class Supertile:
    """Static data for one supertile. Unknown supertiles get the empty record."""

    doors: tuple[str, ...] = ()  # door names, in door table order
    parts: tuple[tuple[str, ...], ...] = ((),)  # door names per part; one part when not split
    areas: tuple[tuple[Box, ...], ...] = ()  # picture boxes per part; empty when not split
    live: tuple[Box, ...] = ()  # picture boxes of rooms in use; empty when unknown
    background: tuple[int, int, int] | None = None
    dungeon: str | None = None
    title: str | None = None  # doorless rooms only; others are titled by region


def _build_supertiles() -> Mapping[Tile, Supertile]:
    parts_by_tile = _build_parts()
    doorless = {room.tile: (region, room.dungeon) for region, room in DOORLESS_ROOMS.items()}
    records = {}
    for tile in set(parts_by_tile) | set(doorless):
        parts = parts_by_tile.get(tile, [[]])
        doors = [name for name, door in DOORS.items() if door.tile == tile]
        bounds = room_bounds.get(tile)
        live: Sequence[Box] = bounds["live"] if bounds else []
        areas: Sequence[Sequence[Box]] = []
        if len(parts) > 1:
            areas = bounds.get("areas", []) if bounds else []
            if not areas or len(areas) != len(parts):
                # No generated areas: each part gets the live rooms nearest its doors
                rooms = live or [(0, 0, 512, 512)]
                areas = []
                for names in parts:
                    mine = set()
                    for x, y in ((DOORS[name].x * 512, DOORS[name].y * 512) for name in names):
                        mine.add(
                            min(
                                range(len(rooms)),
                                key=lambda i: max(rooms[i][0] - x, 0, x - rooms[i][2]) + max(rooms[i][1] - y, 0, y - rooms[i][3]),
                            )
                        )
                    areas.append([rooms[i] for i in sorted(mine)])
        title, dungeon = doorless.get(tile, (None, None))
        for name in doors:
            prefix = name.split(" ")[0]
            if prefix in dungeon_abv_to_name or prefix == "Sanctuary":
                dungeon = dungeon_abv_to_name.get(prefix, "Hyrule_Castle")
                break
        records[tile] = Supertile(
            doors=tuple(doors),
            parts=tuple(tuple(names) for names in parts),
            areas=tuple(tuple(boxes) for boxes in areas),
            live=tuple(live),
            background=bounds["background"] if bounds else None,
            dungeon=dungeon,
            title=title,
        )
    return MappingProxyType(records)


SUPERTILES = _build_supertiles()
_UNKNOWN = Supertile()
DOORS = MappingProxyType(
    {
        name: replace(DOORS[name], part=k)
        for st in SUPERTILES.values()
        for k, names in enumerate(st.parts)
        for name in names
    }
)
# Ends of warps and holes by name; kept apart from DOORS, which holds only real doors
ROOM_PORTS, ROOM_LINKS = _build_room_links()
# An entrance into a dungeon is a node of its own on the map, apart from the room of the door it comes in by. Each
# door has the node it would have as an entrance: door -> node. The node is on a supertile of its own, one in column
# 16 where the game has no rooms, and has one door, the way in from outside
ENTRANCE_NODES = {door: Node(16, row) for row, door in enumerate(DOORS)}
ENTRANCES_BY_NODE = {node: door for door, node in ENTRANCE_NODES.items()}
OUTSIDE = {door: f"{door} (outside)" for door in DOORS}  # door -> the door of its entrance node
OUTSIDE_DOORS = {OUTSIDE[door]: Door(node.tile, 0.5, 0.5) for door, node in ENTRANCE_NODES.items()}


def supertile(tile: Tile) -> Supertile:
    """Record for a supertile (x, y)."""
    return SUPERTILES.get(tile, _UNKNOWN)


def find_door(name: str) -> Door | None:
    """Record of a door or port; None if unknown."""
    return DOORS.get(name) or ROOM_PORTS.get(name) or OUTSIDE_DOORS.get(name)


def find_hole(tile: Tile, x: float, y: float) -> str | None:
    """The hole fallen down with the player's top left corner at (x, y) of a supertile, in game pixels.

    Where the room has several landings to give, the hole is told as the base ROM tells it: HOLE_QUARTERS and
    HOLE_BOXES. Otherwise, and for a place the ROM has no hole at, it is the nearest of the supertile's holes. For a
    hole that is not a door, gives the hole that is one and falls between the same rooms. None if there is no such
    door, or the supertile has no holes.
    """
    if tile in HOLE_QUARTERS:
        hole = HOLE_QUARTERS[tile][(2 if y >= 256 else 0) + (1 if x >= 256 else 0)]
        if hole is not None:
            return hole
    for box in HOLE_BOXES.get(tile, ()):
        if box.left <= x <= box.right and box.top <= y <= box.bottom:
            return box.hole
    # (place of a pit in game pixels, the hole door it is a pit of)
    pits: list[tuple[tuple[float, float], str | None]] = []
    for hole in MANUAL_DROPS:
        if DOORS[hole].tile == tile:
            pits.append(((DOORS[hole].x * 512, DOORS[hole].y * 512), hole))
    for link in ROOM_LINKS:
        port = ROOM_PORTS[link.a]
        if link.kind is EdgeKind.HOLE and port.tile == tile:
            pits.append(((port.x * 512, port.y * 512), link.drop))
    if not pits:
        return None
    return min(pits, key=lambda pit: math.dist(pit[0], (x, y)))[1]


def find_landing(tile: Tile, x: float, y: float, landings: Iterable[str]) -> str | None:
    """Where a fall that ends at (x, y) of a supertile, in game pixels, landed: the nearest of the landings that are
    in the supertile. None if none is."""
    here = [door for door in landings if DOORS[door].tile == tile]
    return min(here, key=lambda door: math.dist((DOORS[door].x * 512, DOORS[door].y * 512), (x, y)), default=None)


def door_direction(name: str) -> str | None:
    door = find_door(name)
    return door.facing if door else None


def door_vector(name: str) -> tuple[int, int] | None:
    """Unit vector the door faces on the map; None for stairs, warp and hole ends, and unknown names."""
    facing = door_direction(name)
    return DIRECTIONS.get(facing) if facing else None


def door_fraction(name: str) -> tuple[float, float]:
    """Position of a door or port inside its supertile as 0..1 fractions."""
    door = find_door(name)
    return (door.x, door.y) if door else (0.5, 0.5)


class Rooms:
    """Lookups that depend on whether supertiles are split into parts."""

    def __init__(self, split: bool, whole: Callable[[Tile], bool] = lambda tile: False):
        self.split = split
        self._whole = whole  # says which supertiles count as unsplit for now

    def _is_split(self, tile: Tile) -> bool:
        return self.split and len(supertile(tile).parts) > 1 and not self._whole(tile)

    def part_count(self, tile: Tile) -> int:
        return len(supertile(tile).parts) if self._is_split(tile) else 1

    def node(self, name: str) -> Node:
        """Node of a door or port. The name must be a known one: see find_door."""
        door = find_door(name)
        if door is None:
            raise KeyError(name)
        return Node(*door.tile, door.part if door.part and self._is_split(door.tile) else 0)

    def doors(self, node: Node) -> list[str]:
        st = supertile(node.tile)
        if self._is_split(node.tile):
            return list(st.parts[node.part]) if node.part < len(st.parts) else []
        return list(st.doors)

    def regions(self, node: Node) -> list[str]:
        regions = []
        for door in self.doors(node):
            for region in DOORS[door].regions:
                if region not in regions:
                    regions.append(region)
        return regions

    def title(self, node: Node) -> str:
        regions = self.regions(node)
        if regions:
            return regions[0]
        title = supertile(node.tile).title
        if title:
            return title
        doors = self.doors(node)
        if doors:
            return " ".join(doors[0].split(" ")[:-1]) or doors[0]
        return f"Tile {node.x},{node.y}"


SPLIT, WHOLE = Rooms(True), Rooms(False)


def _dungeon_backgrounds():
    """Background colour per dungeon: the most common one among its supertile pictures."""
    counts = {}
    for st in SUPERTILES.values():
        if st.background is None:
            continue
        colour = "#%02x%02x%02x" % st.background
        tally = counts.setdefault(st.dungeon, {})
        tally[colour] = tally.get(colour, 0) + 1
    return {dungeon: max(tally, key=tally.get) for dungeon, tally in counts.items() if dungeon}


DUNGEON_BACKGROUNDS = _dungeon_backgrounds()
