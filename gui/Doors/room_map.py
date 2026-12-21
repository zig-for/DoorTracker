"""What both UIs draw a map of rooms from: where each room is, which parts of its supertile's picture are drawn, and
the checks and door dots on it. A dungeon's map (graph_model.GraphModel) and the Caves tab's (caves.CaveRooms) are
each a RoomMap. The UIs' drawing code, drawing.py and hover.py ask a RoomMap, so what they do is the same on both.

A dungeon's map also has links between doors, icons on doors, bosses and the player's room. The UIs ask a GraphModel
for those.

Positions are in world units: canvas pixels at zoom 1.0.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Container, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from gui.Doors.checks import Drop, is_check_drawn
from gui.Doors.kill_rooms import drops_nothing, kind_at, kind_of, killing
from gui.Doors.logic import Progress, holds
from gui.Doors.rooms import MIRROR_ROUTE, Box, Node

if TYPE_CHECKING:
    from gui.Doors.graph_model import BossSpot, Player, RepulsionShape


class DoorState(Enum):
    OPEN = "open"  # not linked yet, and the player can go out by it
    BLOCKED = "blocked"  # not linked yet, and the player's items do not let them go out by it
    UNROUTED = "unrouted"  # not linked yet, and the map does not lead to it
    LINKED = "linked"  # linked, or an entrance
    INTERIOR = "interior"


@dataclass(frozen=True)
class DoorDot:
    door: str
    x: float  # relative to the node's centre, world units
    y: float


ENEMY_DROP = "enemy drop"  # the CheckSpot.kind of an enemy that drops no key


@dataclass(frozen=True)
class CheckSpot:
    """A square on a room: a check's, or an enemy's. An enemy has one square whatever it is: a check, one a kill
    room has to be cleared of, or both. What it is changes how the square is drawn, not which square it is."""

    name: str | None  # the check, in gui/Doors/checks.py. None for an enemy that is no check in the seed
    x: float  # relative to the node's centre, world units
    y: float
    # What its square has a picture of (drawing.check_picture): "pot" for a key in a pot, "enemy" for a key an enemy
    # drops, "big key" for a big key one drops, "pot drop" for a pot that the seed makes a check of, and ENEMY_DROP.
    # Any other kind has no picture
    kind: str
    # For an enemy whose kind the tracker follows, one that can be a check or is a kill room's: its room and its
    # place in the room's list of sprites, and its kind as kill_rooms.kind_at has it
    sprite: tuple[int, int] | None = None
    enemy: str | None = None


class CheckState(Enum):
    OPEN = "open"  # can be walked to and collected
    BLOCKED = "blocked"  # takes items the player does not hold, to collect or on every route to it
    UNROUTED = "unrouted"  # nothing on the map leads to it yet
    UNROUTED_BLOCKED = "unrouted, blocked"  # nor does the player hold the items it takes to collect

@dataclass(frozen=True)
class RoomLook:
    title: str
    hidden: bool  # True for a dark room that has not been lit. It is drawn without its picture, and its title is "Dark room"
    colour: str  # the dungeon's colour, used for the room's border
    pale: str  # colour lightened, used for the background around the picture
    trimmed: bool  # True: draw the picture that has the supertile's dead rooms painted over (the Trim Rooms setting)
    # True for the node of an entrance. It is drawn as a box in the pale colour, with no room's picture and no title:
    # the entrance's marker and name are drawn on it as a DoorIcon
    plain: bool = False
    # For the node of an entrance, with the Exit Preview setting on: the entrance's LobbyDoor.way_in. The UI draws
    # overworld.door_outside_preview of it in the box, where there is one
    way_in: str | None = None
    has_border: bool = True  # False: no border is drawn around the room


@dataclass(frozen=True)
class Frame:
    """A box with rounded corners drawn under some of a map's rooms, with a title at its top."""

    box: Box  # in world coordinates
    title: str
    title_height: float  # of the title's letters, in world units


@dataclass(frozen=True)
class DoorOutside:
    """Where a door leads outside, shown while the mouse is on the door's dot."""

    entrance: str  # the entrance on the overworld
    surroundings: tuple[float, float, float]  # overworld.surroundings_preview's square of the overworld's picture


class RoomMap:
    """A map of rooms. A map gives its own pieces, room_look, node_text, door_state and check_state. The rest is as
    in a map whose rooms have no doors, checks, bosses or enemies, and are placed once."""

    def __init__(self, settings: Mapping[str, Any], progress: Progress):
        self.settings = settings
        self.progress = progress
        self.pos: dict[Node, list[float]] = {}  # [x, y] of each node's centre
        self.fixed: set[Node] = set()  # pinned
        self.compact: set[Node] = set()  # drawn as a pill
        self.kept_expanded: set[Node] = set()
        self.player: Player | None = None
        self.special_doors: dict[str, str] = {}  # door -> the icon on it

    # ---------------------------------------------------------------- rooms

    def nodes(self) -> list[Node]:
        return list(self.pos)

    def pieces(self, node: Node) -> list[Box]:
        """Drawn rectangles of a node as (left, top, right, bottom), relative to the node's centre. The centre is
        that of the node's supertile, which each rectangle shows its own part of."""
        raise NotImplementedError

    def box(self, node: Node) -> Box:
        """Bounding box of a node's pieces."""
        pieces = self.pieces(node)
        return (
            min(p[0] for p in pieces),
            min(p[1] for p in pieces),
            max(p[2] for p in pieces),
            max(p[3] for p in pieces),
        )

    def size(self, node: Node) -> tuple[float, float]:
        left, top, right, bottom = self.box(node)
        return right - left, bottom - top

    def bounds(self) -> Box:
        if not self.pos:
            return 0, 0, 1, 1
        x0 = min(self.pos[n][0] + self.box(n)[0] for n in self.pos)
        y0 = min(self.pos[n][1] + self.box(n)[1] for n in self.pos)
        x1 = max(self.pos[n][0] + self.box(n)[2] for n in self.pos)
        y1 = max(self.pos[n][1] + self.box(n)[3] for n in self.pos)
        return x0, y0, x1, y1

    def room_look(self, node: Node) -> RoomLook:
        raise NotImplementedError

    def node_text(self, node: Node) -> str:
        """The hover text of a node."""
        raise NotImplementedError

    def frames(self) -> list[Frame]:
        return []

    def repulsion_shapes(self) -> list[RepulsionShape]:
        return []

    def settle(self, iterations: int) -> None:
        """Move the rooms by the layout's forces. A map whose rooms are placed once has none."""

    # ---------------------------------------------------------------- doors

    def door_dots(self, node: Node) -> list[DoorDot]:
        return []

    def door_state(self, door: str) -> DoorState:
        raise NotImplementedError

    def node_of_door(self, door: str) -> Node:
        raise NotImplementedError

    def landings(self) -> Container[str]:
        """The doors that are where a hole lands: their dots are triangles."""
        return ()

    def link_map(self) -> dict[str, str]:
        """Door -> what it is linked to, for the door's hover text."""
        return {}

    def icon_text(self, door: str) -> str:
        """The hover text of the icon on a door: the door's name and the icon's name. The mirror route's is its name
        alone."""
        return door if door == MIRROR_ROUTE else f"{door}: {self.special_doors.get(door, '')}"

    def door_outside(self, door: str) -> DoorOutside | None:
        """What is shown of the overworld while the mouse is on a door's dot. None for nothing."""
        return None

    # ---------------------------------------------------------------- checks

    def check_spots(self, node: Node) -> list[CheckSpot]:
        return []

    def drop_spot(self, drop: Drop, x: float, y: float) -> CheckSpot:
        """The square of a pot or an enemy that is a check. x, y: relative to its node's centre, world units."""
        if drop.kind == "enemy":
            return self.enemy_spot(drop.name, x, y, ENEMY_DROP, (drop.room, drop.slot))
        return CheckSpot(drop.name, x, y, "pot drop")

    def enemy_spot(self, name: str | None, x: float, y: float, kind: str, sprite: tuple[int, int]) -> CheckSpot:
        """The square of an enemy. The arguments are CheckSpot's."""
        return CheckSpot(name, x, y, kind, sprite, kind_at(*sprite, self.settings, self.progress))

    def is_cleared(self, spot: CheckSpot) -> bool:
        """Whether a check is done with: collected, or an enemy of a kind that drops nothing."""
        drops_none = spot.kind == ENEMY_DROP and spot.enemy is not None and drops_nothing(spot.enemy)
        return spot.name in self.progress.collected or drops_none

    def kills_for_drop(self, drop: Drop, held: frozenset[str], reached: Mapping[str, int] | None) -> bool:
        """Whether the player's items kill an enemy for what it drops, as the randomizer's drop_rules has it. True
        of a pot, of an enemy whose kind is not known, and of one that drops nothing.

        held, reached: as logic.holds takes them."""
        kind = kind_of(drop, self.settings, self.progress)
        return kind is None or drops_nothing(kind) or holds(killing(drop.room, drop.slot, kind, self.settings["swordless"]), held, reached)

    def is_enemy_to_kill(self, spot: CheckSpot) -> bool:
        """Whether a square is drawn for a kill room's enemy, whether or not it is a check too. On a map with no
        kill rooms, none is."""
        return False

    def is_unkilled(self, spot: CheckSpot) -> bool:
        """Whether a square is of a kill room's enemy that the player's items do not kill."""
        return False

    def is_drawn_as_check(self, spot: CheckSpot) -> bool:
        """Whether a square is drawn as a check's. An enemy's is until its check is done with, and after that if no
        kill room has it drawn as its own."""
        return spot.name is not None and not (self.is_cleared(spot) and self.is_enemy_to_kill(spot))

    def checks_drawn(self, node: Node) -> list[CheckSpot]:
        """Those of a node's checks and enemies that have a square: a check by is_check_drawn, and an enemy as well
        while is_enemy_to_kill. With the Checks setting off no square is a check's: an enemy's is its kill room's
        alone, with no name."""
        spots = self.check_spots(node)
        if not self.settings["show_checks"]:
            spots = [dataclasses.replace(spot, name=None) for spot in spots]
        return [
            spot
            for spot in spots
            if (spot.name is not None and is_check_drawn(self.settings, self.is_cleared(spot))) or self.is_enemy_to_kill(spot)
        ]

    def check_state(self, name: str) -> CheckState:
        raise NotImplementedError

    def boss_spots(self, node: Node) -> list[BossSpot]:
        return []

