"""Computes what the UIs draw for a map from its GraphModel: the lines between doors, the door icons, the pot and enemy
counts, and the colours and pictures of rooms, doors, checks, bosses and enemies. The desktop and the web page both
draw from these functions.
"""

import dataclasses
import math
from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass

from data.doors_sprite_data import POT
from gui.Doors import style
from gui.Doors.bosses import AGAHNIM
from gui.Doors.graph_model import CHECK_SIZE, THUMB, BossSpot, DoorState, Edge, GraphModel
from gui.Doors.items import AGAHNIM_PICTURE, BIG_KEY_PICTURE, SMALL_KEY_PICTURE
from gui.Doors.kill_rooms import has_to_be_killed, is_kind_picked, shown_as
from gui.Doors.logic import BEAT_AGAHNIM, Progress
from gui.Doors.room_map import CheckSpot, DoorOutside, RoomMap
from gui.Doors.rooms import DOORS, DROPS_IN, MANUAL_DROPS, MIRROR_ROUTE, SUPERTILE, EdgeKind, Node, door_direction, door_vector

BOSS_SIZE = 12.0  # side length of the square plate a boss is drawn on, in world units
COLLECTED_OPACITY = 0.35  # opacity of a collected check's picture

Vector = tuple[float, float]
Corners = tuple[Vector, ...]
# The corners of the dot of a hole and of where a hole lands, relative to the dot's centre, for a dot of radius 1: a
# triangle pointing down, and one pointing up. Each covers about what the circle of that radius does
HOLE_CORNERS: Corners = ((-1.3, -0.75), (1.3, -0.75), (0.0, 1.5))
LANDING_CORNERS: Corners = tuple((x, -y) for x, y in HOLE_CORNERS)
# The marker of a drop into a dungeon from outside is a hole's triangle of this radius, in world units. It is as
# wide as the square of any other entrance's marker: 20
DROP_MARKER_RADIUS = 20 / (HOLE_CORNERS[1][0] - HOLE_CORNERS[0][0])
# An annotation on a hole, or on where one lands, is the door's triangle of this radius. It is as wide as the square
# of an annotation on any other door: 18
ANNOTATION_RADIUS = 18 / (LANDING_CORNERS[1][0] - LANDING_CORNERS[0][0])


@dataclass(frozen=True)
class Picture:
    """Identifies a picture. The desktop loads it with Assets.pixmap_of (gui/qt/graph_page.py). The web page gets its
    file's path from picture_path (web/page.py)."""

    kind: str  # "icon", "item" (an items panel picture), "boss", "enemy" or "entrance_icon" (pictures.entrance_icon)
    name: str  # the name of the icon, items panel picture, boss or enemy picture


SKULL_ICON, POT_ICON = Picture("icon", "Skull"), Picture("icon", POT)
COUNT_PICTURES = {"enemy": SKULL_ICON, "pot": POT_ICON}  # Drop.kind -> picture, for the overworld's counts
# CheckSpot.kind -> the picture in the check's square. An "enemy drop" has the enemy's: see enemy_kind_picture
CHECK_PICTURES = {
    "pot": POT_ICON,
    "enemy": Picture("item", SMALL_KEY_PICTURE),
    "big key": Picture("item", BIG_KEY_PICTURE),
    "pot drop": POT_ICON,
}


@dataclass(frozen=True)
class Square:
    """What the UIs draw for a check and for a kill room's enemy: a square CHECK_SIZE a side, and a picture in it
    that the square's fill shows around."""

    fill: str
    outline: str
    picture: Picture | None
    # In world units. None for an enemy's picture, which is at the game's size and is drawn as large as the enemy
    # is in the room's picture: WORLD_UNITS_PER_PIXEL a pixel
    picture_height: float | None
    picture_opacity: float


@dataclass(frozen=True)
class Line:
    """A line drawn for an edge, from edge.a to edge.b: a link, an interior connection, a drop or a warp."""

    edge: Edge
    node_a: Node  # the node that edge.a is in
    node_b: Node
    offset_a: Vector  # edge.a's position relative to node_a's centre, in world units
    offset_b: Vector
    # Unit vector of the direction edge.a faces. None if it has no direction (see door_vector), or if its room is a
    # hidden dark room
    facing_a: Vector | None
    facing_b: Vector | None
    colour: str
    # True: curve() bends the line to one side. Set if both nodes are in the same block (model.blocks) and the edge is
    # neither a joined link nor an interior connection
    bowed: bool
    one_way: tuple[str, str] | None  # the result of one_way(model, edge)


@dataclass(frozen=True)
class DoorIcon:
    """An icon on a door, from model.special_doors: an annotation the user put on the door, or the marker of a dungeon
    entrance."""

    door: str
    node: Node  # the node the icon is drawn on: model.marker_node(door)
    # (x, y): the icon's centre, relative to the node's centre, in world units. An annotation is at its door, and so
    # is the mirror route's marker. Any other entrance's marker is at model.entrance_marker_at() in the entrance's node
    x: float
    y: float
    picture: str  # icon name, as pictures.icon takes it
    lobby: str | None  # the entrance's name, which is drawn under the icon. None for an annotation and for the mirror route
    # The corners of an icon that is a triangle, relative to (x, y). Empty for any other icon, which is a square.
    # The marker of a drop into the dungeon from outside is one, with a smaller black triangle in it in place of its
    # picture. So is an annotation on a hole or on where one lands, which shows the part of its picture that is in
    # the triangle
    corners: Corners = ()


def one_way(model: GraphModel, edge: Edge) -> tuple[str, str] | None:
    """(from door, to door) for an edge that can only be traversed in one direction. None for a two-way edge."""
    a, b = edge.a, edge.b
    if edge.kind in (EdgeKind.WARP, EdgeKind.HOLE, EdgeKind.DROP):
        if edge.both_ways:
            return None
    elif edge.kind in (EdgeKind.INTERIOR, EdgeKind.ENTRANCE):
        return None
    elif not model.decoupled() and (door_vector(a) is not None or "Stairs" in a or "Ladder" in a):
        return None
    # The auto-tracker can store a drop's two doors in either order. The player travels from the Dn door to the Up
    # door, so swap them if a is the Up door
    backwards = not model.decoupled() and door_direction(a) == "Up" and door_direction(b) == "Dn"
    return (b, a) if backwards else (a, b)


def drawn_nodes(model: RoomMap) -> list[Node]:
    """The map's nodes that have a position. Use this instead of the keys of model.pos, which can also include parts of
    a split supertile that are no longer on the map."""
    return [node for node in model.nodes() if node in model.pos]


def lines(model: GraphModel) -> list[Line]:
    link_colours = dict(zip(model.door_links, style.link_colours(len(model.door_links))))
    found = []
    for edge in model.edges(known=set(drawn_nodes(model))):
        node_a, node_b = model.rooms.node(edge.a), model.rooms.node(edge.b)
        joined = edge.link in model.blocks.joined
        if edge.kind is EdgeKind.WARP:
            colour = style.WARP_COLOUR
        elif edge.kind in (EdgeKind.DROP, EdgeKind.HOLE):
            colour = style.DROP_COLOUR
        elif edge.kind is EdgeKind.ENTRANCE:
            colour = style.ENTRANCE_COLOUR
        elif joined:
            colour = style.JOINED_COLOUR
        elif edge.link is not None:
            colour = link_colours[edge.link]
        else:
            colour = style.INTERIOR_COLOUR
        found.append(
            Line(
                edge,
                node_a,
                node_b,
                model.port_offset(edge.a),
                model.port_offset(edge.b),
                None if model.is_hidden_dark(node_a.tile) else door_vector(edge.a),
                None if model.is_hidden_dark(node_b.tile) else door_vector(edge.b),
                colour,
                # A joined link is not bowed: its two rooms are adjacent, so its doors are at most JOIN_GAP apart
                bowed=model.blocks.root.get(node_a) == model.blocks.root.get(node_b) and not joined and edge.kind is not EdgeKind.INTERIOR,
                one_way=one_way(model, edge),
            )
        )
    return found


LINK_REACH = 60.0  # maximum distance from a door to its control point, in world units
LOOP_REACH = 30.0  # minimum distance from a door to its control point, for a line between two doors of the same node
BOW = 0.3  # how far a bowed line's control points are moved sideways, as a fraction of the distance between its doors


@dataclass(frozen=True)
class Curve:
    """The path of a Line in world coordinates: a straight line with no control points, a quadratic Bézier curve with
    one, a cubic Bézier curve with two."""

    start: Vector
    controls: tuple[Vector, ...]
    end: Vector
    # (tip, tail) for a one-way line: the arrowhead is at tip, which is the door the line goes to, and points away
    # from tail. The path ends at the back of the arrowhead, not at tip. None for a two-way line
    arrow: tuple[Vector, Vector] | None


def curve(line: Line, pos: Mapping[Node, Sequence[float]]) -> Curve:
    """The path of a line. pos: node -> (x, y) of its centre. Each door that has a facing gets a control point, placed
    in the direction the door faces."""
    ax, ay = pos[line.node_a][0] + line.offset_a[0], pos[line.node_a][1] + line.offset_a[1]
    bx, by = pos[line.node_b][0] + line.offset_b[0], pos[line.node_b][1] + line.offset_b[1]
    length = math.hypot(bx - ax, by - ay)
    reach = min(LINK_REACH, length / 2.2)
    if line.node_a == line.node_b:
        reach = max(reach, LOOP_REACH)
    first = None if line.facing_a is None else (ax + line.facing_a[0] * reach, ay + line.facing_a[1] * reach)
    second = None if line.facing_b is None else (bx + line.facing_b[0] * reach, by + line.facing_b[1] * reach)
    if first is not None and second is not None and line.bowed and length > 1:
        # Move both control points along the perpendicular of the line from a to b. The perpendicular's sign is
        # normalised, so that the curve bends to the same side whichever door is a
        side_x, side_y = -(by - ay) / length, (bx - ax) / length
        if side_y < 0 or (side_y == 0 and side_x < 0):
            side_x, side_y = -side_x, -side_y
        bow = length * BOW
        first = (first[0] + side_x * bow, first[1] + side_y * bow)
        second = (second[0] + side_x * bow, second[1] + side_y * bow)
    controls = tuple(point for point in (first, second) if point is not None)
    start, end = (ax, ay), (bx, by)
    arrow = None
    if line.one_way is not None:
        # A Bézier curve's tangent at an end point passes through the control point next to it, so that control
        # point is the arrow's tail. A straight line's tail is its other end
        points_at_a = line.one_way == (line.edge.b, line.edge.a)
        if points_at_a:
            arrow = (start, controls[0] if controls else end)
        else:
            arrow = (end, controls[-1] if controls else start)
        # The line ends at the back of the arrowhead. Drawn to the door, its width would show past the head's point
        (tip_x, tip_y), (tail_x, tail_y) = arrow
        to_tail = math.hypot(tail_x - tip_x, tail_y - tip_y)
        head_length = LINK_ARROWHEAD_SIDE * math.cos(ARROWHEAD_HALF_ANGLE)
        if to_tail > head_length:
            back = (tip_x + (tail_x - tip_x) * head_length / to_tail, tip_y + (tail_y - tip_y) * head_length / to_tail)
            start, end = (back, end) if points_at_a else (start, back)
    return Curve(start, controls, end, arrow)


# Between the direction an arrowhead points in and each of its two sides, in radians
ARROWHEAD_HALF_ANGLE = 0.4
LINK_ARROWHEAD_SIDE = 16  # the length of each of those sides, for the arrowhead of a one-way line on a dungeon's map


def arrowhead(tip: Vector, tail: Vector, side: float) -> tuple[Vector, ...]:
    """The three corners of an arrowhead that has its point at tip and points away from tail, the point first. side:
    the length of each of the two sides that meet at the point."""
    (tip_x, tip_y), (tail_x, tail_y) = tip, tail
    direction = math.atan2(tip_y - tail_y, tip_x - tail_x)
    back_corners = ((tip_x - side * math.cos(angle), tip_y - side * math.sin(angle)) for angle in (direction - ARROWHEAD_HALF_ANGLE, direction + ARROWHEAD_HALF_ANGLE))
    return (tip, *back_corners)


def dot_corners(model: RoomMap, door: str) -> Corners:
    """The corners of a door's dot, for a radius of 1: those of a hole or of where a hole lands. Empty for any other
    door, whose dot is a circle."""
    return HOLE_CORNERS if door in MANUAL_DROPS else LANDING_CORNERS if door in model.landings() else ()


def scaled(corners: Corners, radius: float) -> Corners:
    return tuple((x * radius, y * radius) for x, y in corners)


def door_icons(model: GraphModel) -> list[DoorIcon]:
    lobbies = {lobby.door: lobby for lobby in model.lobby_doors}
    drawn = set(drawn_nodes(model))
    found = []
    for door, icon in model.special_doors.items():
        # Skip a door that is not in DOORS: a tracker file from another version can contain one
        if door not in DOORS:
            continue
        node = model.marker_node(door)
        if node not in drawn:
            continue
        lobby = lobbies.get(door)
        if lobby is None:
            found.append(DoorIcon(door, node, *model.port_offset(door), icon, None, scaled(dot_corners(model, door), ANNOTATION_RADIUS)))
        elif door == MIRROR_ROUTE:
            # Its marker has no node of its own: drawn at its door, as an annotation is, with the game's picture of
            # the mirror
            found.append(DoorIcon(door, node, *model.port_offset(door), "Magic Mirror", None))
        else:
            corners = scaled(HOLE_CORNERS, DROP_MARKER_RADIUS) if lobby.lobby in DROPS_IN else ()
            found.append(DoorIcon(door, node, *model.entrance_marker_at(), "Drop" if lobby.fallen_down else lobby.lobby, lobby.lobby, corners))
    return found


@dataclass(frozen=True)
class IconLook:
    """What of a DoorIcon's look changes without the map being rebuilt, so is asked each time the icon is drawn."""

    picture_is_greyed: bool  # see picture_is_greyed
    marker_is_hidden: bool  # only the entrance's name is drawn: overworld.marker_is_hidden
    is_assumed: bool  # an entrance the player cannot get to from outside (GraphModel.assumed): a white question mark on black


def picture_is_greyed(model: GraphModel, icon: DoorIcon) -> bool:
    """Whether an icon's picture is drawn in grey. The mirror route's marker is, while the player cannot use the
    route. That changes with what the player has done, with the map as it is, so it is asked each time the icon is
    drawn."""
    return icon.door == MIRROR_ROUTE and model.assumed(icon.door)


@dataclass(frozen=True)
class DoorLook:
    fill: str  # colour of the dot
    edge: str  # colour of the dot's outline
    radius: float
    outline: float  # width of the dot's outline
    corners: Corners = ()  # of a dot that is not a circle, for a radius of 1: multiply by the radius drawn


def dot_look(state: DoorState, selected: bool, corners: Corners = ()) -> DoorLook:
    """How to draw the dot of a door in this state. selected: it is the first of two that the user is connecting,
    which is drawn the same whatever its state."""
    if selected:
        return DoorLook(style.DOOR_SELECTED, style.OUTLINE, style.DOOR_RADIUS + 1, 2, corners)
    look = style.DOOR_STYLES[state]
    return DoorLook(look.fill, look.edge, style.DOOR_RADIUS * look.scale, look.outline, corners)


def door_look(model: RoomMap, door: str, selected: bool) -> DoorLook:
    """How to draw a door's dot. selected: the door is the first door of a link in progress."""
    return dot_look(model.door_state(door), selected, dot_corners(model, door))


# The box of where the door under the mouse leads outside (RoomMap.door_outside), in view pixels whatever the zoom:
# the side of the picture in it, the space around the picture and the name, how far the box is above the dot, and
# the height of the name's letters
DOOR_OUTSIDE_SIDE, DOOR_OUTSIDE_PADDING, DOOR_OUTSIDE_FROM_DOT, DOOR_OUTSIDE_NAME_HEIGHT = 112, 4, 12, 11


@dataclass(frozen=True)
class DoorOutsideBox:
    """Where the box of a DoorOutside is drawn, above the door's dot: each place is relative to the dot's centre, in
    view pixels."""

    left: float  # the box
    top: float
    width: float
    height: float
    picture_left: float  # the square the surroundings are drawn over
    picture_top: float
    picture_side: float
    name_y: float  # the middle of the entrance's name, which is centred on the dot
    name_height: float


def door_outside_box(outside: DoorOutside) -> DoorOutsideBox:
    name_width = style.text_width(outside.entrance, DOOR_OUTSIDE_NAME_HEIGHT)
    width = max(DOOR_OUTSIDE_SIDE, name_width) + 2 * DOOR_OUTSIDE_PADDING
    height = DOOR_OUTSIDE_SIDE + DOOR_OUTSIDE_NAME_HEIGHT + 3 * DOOR_OUTSIDE_PADDING
    top = -DOOR_OUTSIDE_FROM_DOT - height
    picture_top = top + DOOR_OUTSIDE_PADDING
    name_y = picture_top + DOOR_OUTSIDE_SIDE + DOOR_OUTSIDE_PADDING + DOOR_OUTSIDE_NAME_HEIGHT / 2
    return DoorOutsideBox(-width / 2, top, width, height, -DOOR_OUTSIDE_SIDE / 2, picture_top, DOOR_OUTSIDE_SIDE, name_y, DOOR_OUTSIDE_NAME_HEIGHT)


def under_mouse(look: DoorLook) -> DoorLook:
    """How to draw a dot while the mouse is over it: the same colours, larger and with a thicker outline."""
    return dataclasses.replace(look, radius=style.HOT_DOT_RADIUS, outline=style.HOT_DOT_OUTLINE)


def player_at(model: RoomMap, drawn: Container[Node]) -> Vector | None:
    """The player marker's position on the map. None if there is no player, or the player's node is not drawn or is
    compact."""
    player = model.player
    if player is None or player.node not in drawn or player.node not in model.pos or player.node in model.compact:
        return None
    x, y = model.pos[player.node]
    return x + (player.x / SUPERTILE - 0.5) * THUMB, y + (player.y / SUPERTILE - 0.5) * THUMB


def check_picture_height(kind: str) -> float:
    """The height of the picture drawn in a check's square, in world units. kind: CheckSpot.kind. The picture is
    smaller than the square, so that the square's fill colour shows around it. A pot's picture is opaque, so it gets
    a wider margin."""
    return CHECK_SIZE - 2 * (2.0 if CHECK_PICTURES.get(kind) == POT_ICON else 1.5)


def check_picture(model: RoomMap, check: CheckSpot) -> Picture | None:
    """The picture in a square: by the check's kind, or of the enemy it is. None for a kind that has none. An
    enemy that drops a key has the key while its square is a check's, until the player has picked its kind in a
    seed with enemies shuffled."""
    of_kind = CHECK_PICTURES.get(check.kind)
    if check.sprite is None:
        return of_kind
    is_picked = check.enemy is not None and is_kind_picked(*check.sprite, model.settings)
    if of_kind is not None and model.is_drawn_as_check(check) and not is_picked:
        return of_kind
    return enemy_kind_picture(check.sprite[0], check.enemy)


def enemy_kind_picture(room: int, kind: str | None) -> Picture | None:
    """The picture of an enemy in a room. A skull while its kind is not known. None for N/A.

    room: the game's number for the room. kind: as kill_rooms.kind_at has it."""
    if kind is None:
        return SKULL_ICON
    shown = shown_as(room, kind)
    return Picture("enemy", shown) if shown else None


def check_square(model: RoomMap, check: CheckSpot) -> Square:
    """A square's look. A check's is by whether it is done with and whether the player can collect it. That of an
    enemy drawn for its kill room (RoomMap.is_drawn_as_check says which it is) is red while the player's items do
    not kill it, and has the PLATE_NA fill if it need not be killed."""
    picture = check_picture(model, check)
    height = None if picture is not None and picture.kind == "enemy" else check_picture_height(check.kind)
    if model.is_drawn_as_check(check):
        assert check.name is not None
        is_cleared = model.is_cleared(check)
        look = style.CHECK_COLLECTED if is_cleared else style.CHECK_STYLES[model.check_state(check.name)]
        return Square(look.fill, look.outline, picture, height, COLLECTED_OPACITY if is_cleared else 1.0)
    is_killed = not model.is_unkilled(check)
    needs_no_killing = check.enemy is not None and not has_to_be_killed(check.enemy)
    fill = style.PLATE_NA if needs_no_killing else style.PLATE if is_killed else style.PLATE_BLOCKED
    return Square(fill, style.OUTLINE if is_killed else style.BLOCKED, picture, height, 1.0)


def boss_picture(boss: BossSpot) -> Picture:
    """The boss's picture, or a skull while no boss is set. The UIs draw a "?" on the skull's corner."""
    if boss.boss == AGAHNIM:
        return Picture("item", AGAHNIM_PICTURE)
    return Picture("boss", boss.boss) if boss.boss else SKULL_ICON


def boss_picture_opacity(progress: Progress, boss: BossSpot) -> float:
    """How opaque a boss's picture is drawn. Agahnim's is a collected check's once he is beaten."""
    return COLLECTED_OPACITY if is_beaten_agahnim(progress, boss) else 1.0


def is_beaten_agahnim(progress: Progress, boss: BossSpot) -> bool:
    return boss.boss == AGAHNIM and BEAT_AGAHNIM in progress.items


def boss_plate(model: GraphModel, boss: BossSpot) -> tuple[str, str]:
    """(fill, edge) colours of a boss's plate. Red while the player's items cannot beat the boss."""
    return (style.PLATE, style.OUTLINE) if model.can_beat_boss(boss.tile) else (style.PLATE_BLOCKED, style.BLOCKED)
