"""What both UIs draw a map of rooms from: where each room is, which parts of its supertile's picture are drawn, and
the checks and door dots on it. A dungeon's map (graph_model.GraphModel) and the Caves tab's (caves.CaveRooms) are
each a RoomMap. The UIs' drawing code, drawing.py and hover.py ask a RoomMap, so what they do is the same on both.

A dungeon's map also has links between doors, icons on doors, bosses and the player's room. The UIs ask a GraphModel
for those.

Positions are in world units: canvas pixels at zoom 1.0.
"""

from __future__ import annotations

from collections.abc import Container, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from gui.Doors.checks import DROPS_BY_NAME, Check, Drop, is_check_drawn
from gui.Doors.logic import Progress
from gui.Doors.rooms import MIRROR_ROUTE, SUPERTILE, Box, Node
from gui.Doors.seed_drops import SeedDrops

if TYPE_CHECKING:
    from gui.Doors.graph_model import BossSpot, Player, RepulsionShape

THUMB = 128  # the side of a supertile's picture on a map
WORLD_UNITS_PER_PIXEL = THUMB / SUPERTILE  # how large one of the game's pixels is on a room's picture
CHECK_SIZE = 9.0  # side of the square of a check and of a kill room's enemy, world units


def in_node(x: float, y: float) -> tuple[float, float]:
    """A place in a supertile, in the game's pixels, relative to its node's centre in world units."""
    return (x - SUPERTILE / 2) * WORLD_UNITS_PER_PIXEL, (y - SUPERTILE / 2) * WORLD_UNITS_PER_PIXEL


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


@dataclass(frozen=True)
class CheckSpot:
    """A square on a room: a check's, or an enemy's. An enemy has one square whatever it is: a check, one a kill
    room has to be cleared of, or both. What it is changes how the square is drawn, not which square it is."""

    name: str | None  # the check, as the randomizer names it. None for an enemy that is no check in the seed
    x: float  # relative to the node's centre, world units
    y: float
    kill_enemy: tuple[int, int] | None = None  # for an enemy that is no check in the seed: as Drop.sprite

    @property
    def drop(self) -> Drop | None:
        """The pot or the enemy that the check is, for a check that is one."""
        return None if self.name is None else DROPS_BY_NAME.get(self.name)

    @property
    def sprite(self) -> tuple[int, int] | None:
        """For an enemy, whether or not it is a check: as Drop.sprite."""
        drop = self.drop
        return self.kill_enemy if drop is None else drop.sprite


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
    # For the node of an entrance, with the Exit Preview setting on: where the entrance's door is outside, once that
    # is known. The UI draws its surroundings in the box
    outside: DoorOutside | None = None
    has_border: bool = True  # False: no border is drawn around the room


@dataclass(frozen=True)
class Frame:
    """A box with rounded corners drawn under some of a map's rooms, with a title at its top."""

    box: Box  # in world coordinates
    title: str
    title_height: float  # of the title's letters, in world units


@dataclass(frozen=True)
class DoorOutside:
    """Where a door leads outside: shown while the mouse is on the door's dot, and in the node of a dungeon's
    entrance. overworld.outside_of gives it."""

    entrance: str  # the entrance on the overworld
    surroundings: tuple[float, float, float]  # overworld.surroundings_preview's square of the overworld's picture
    door: tuple[float, float]  # where the entrance is in that square, as 0..1 fractions of its side


class RoomMap:
    """A map of rooms. A map gives its own pieces, room_look, node_text, door_state and check_state. The rest is as
    in a map whose rooms have no doors, checks, bosses or enemies, and are placed once."""

    def __init__(self, settings: Mapping[str, Any], progress: Progress, drops: SeedDrops):
        self.settings = settings
        self.progress = progress
        self.drops = drops  # the tracker's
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

    def marker_node(self, door: str) -> Node:
        """The node that the icon on a door is drawn on."""
        return self.node_of_door(door)

    def door_outside(self, door: str) -> DoorOutside | None:
        """What is shown of the overworld while the mouse is on a door's dot. None for nothing."""
        return None

    # ---------------------------------------------------------------- checks

    def check_spots(self, node: Node) -> list[CheckSpot]:
        return []

    def check_spot(self, check: Check | Drop) -> CheckSpot:
        """The square of a check, where it is in its supertile."""
        return CheckSpot(check.name, *in_node(check.x, check.y))

    def enemy_spot(self, x: int, y: int, sprite: tuple[int, int]) -> CheckSpot:
        """The square of an enemy that is no check in the seed. x, y: where it stands in its supertile, in the
        game's pixels. sprite: as Drop.sprite."""
        return CheckSpot(None, *in_node(x, y), sprite)

    def check_of(self, spot: CheckSpot) -> str | None:
        """The check that a square is the square of. None for an enemy that is no check in the seed, and for every
        square while the Checks setting is off: an enemy's is then its kill room's alone."""
        return spot.name if self.settings["show_checks"] else None

    def check_to_collect(self, spot: CheckSpot) -> str | None:
        """The check that a click on a square collects. None where check_of is, and for an enemy of a kind that
        drops nothing."""
        drop = spot.drop
        return None if drop is not None and self.drops.drops_nothing(drop) else self.check_of(spot)

    def is_cleared(self, spot: CheckSpot) -> bool:
        """Whether a square's check is done with: see SeedDrops.is_cleared."""
        return spot.name is not None and self.drops.is_cleared(spot.name)

    def enemy_kind(self, spot: CheckSpot) -> str | None:
        """The kind of the enemy a square is of, as kill_rooms.kind_at has it. None for any other square too."""
        return None if spot.sprite is None else self.drops.kind_at(*spot.sprite)

    def key_shown(self, spot: CheckSpot) -> str | None:
        """The key that is drawn in an enemy's square in place of the enemy: Drop.key, while the square is a
        check's, until the player has picked the enemy's kind in a seed with enemies shuffled."""
        drop = spot.drop
        if drop is None or drop.sprite is None or not self.is_drawn_as_check(spot):
            return None
        is_picked = self.enemy_kind(spot) is not None and self.drops.is_kind_picked(*drop.sprite)
        return None if is_picked else drop.key

    def kill_room_of(self, spot: CheckSpot) -> str | None:
        """The kill room that a square's enemy is one of. On a map with no kill rooms, none."""
        return None

    def is_enemy_to_kill(self, spot: CheckSpot) -> bool:
        """Whether a square is drawn for a kill room's enemy, whether or not it is a check too."""
        return False

    def is_unkilled(self, spot: CheckSpot) -> bool:
        """Whether a square is of a kill room's enemy that the player's items do not kill."""
        return False

    def need_not_be_killed(self, spot: CheckSpot) -> bool:
        """Whether a square is of an enemy whose kind is known and that a kill room does not take killing."""
        return spot.sprite is not None and self.drops.need_not_be_killed(*spot.sprite)

    def is_drawn_as_check(self, spot: CheckSpot) -> bool:
        """Whether a square is drawn as a check's. An enemy's is until its check is done with, and after that if no
        kill room has it drawn as its own."""
        return self.check_of(spot) is not None and not (self.is_cleared(spot) and self.is_enemy_to_kill(spot))

    def checks_drawn(self, node: Node) -> list[CheckSpot]:
        """Those of a node's checks and enemies that have a square: a check by is_check_drawn, and an enemy as well
        while is_enemy_to_kill."""
        return [
            spot
            for spot in self.check_spots(node)
            if (spot.name is not None and is_check_drawn(self.settings, self.is_cleared(spot))) or self.is_enemy_to_kill(spot)
        ]

    def check_state(self, name: str) -> CheckState:
        raise NotImplementedError

    def boss_spots(self, node: Node) -> list[BossSpot]:
        return []

