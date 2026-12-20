"""The hover text for what is under the mouse on a map. Both UIs show it above the map."""

from collections import Counter
from collections.abc import Sequence

from gui.Doors.checks import Drop
from gui.Doors.drawing import Count, is_beaten_agahnim, one_way
from gui.Doors.graph_model import BossSpot, Edge, EnemySpot, GraphModel
from gui.Doors.logic import Progress
from gui.Doors.rooms import ENTRANCES_BY_NODE, MIRROR_ROUTE, EdgeKind, Node


def door_text(model: GraphModel, door: str) -> str:
    target = model.link_map().get(door)
    text = door + (f"  →  {target}" if target else "")
    if door in model.special_doors:
        text += f"   [{model.special_doors[door]}]"
    return text


def edge_text(model: GraphModel, edge: Edge) -> str:
    if model.rooms.node(edge.a) in ENTRANCES_BY_NODE:
        return icon_text(model, edge.b)  # the line from an entrance's node to its door
    way = one_way(model, edge)
    text = f"{way[0]}  →  {way[1]}" if way else f"{edge.a}  ↔  {edge.b}"
    if edge.link is None and model.rooms.node(edge.a) != model.rooms.node(edge.b):
        if edge.kind in (EdgeKind.WARP, EdgeKind.HOLE):
            # For a warp or hole, edge.b is not a door name, so show the destination room's title instead
            text = f"{edge.a}  →  {model.rooms.title(model.rooms.node(edge.b))}"
        if edge.kind is EdgeKind.WARP:
            text += "   (warp)"
    return text


def node_text(model: GraphModel, node: Node) -> str:
    if node in ENTRANCES_BY_NODE:
        return icon_text(model, ENTRANCES_BY_NODE[node])
    if model.is_hidden_dark(node.tile):
        return "Dark room"
    return f"{', '.join(model.rooms.regions(node)[:4]) or model.rooms.title(node)}   (EG {node.x},{node.y})"


def check_text(progress: Progress, check: str) -> str:
    return check + ("   (collected)" if check in progress.collected else "")


def boss_text(progress: Progress, boss: BossSpot) -> str:
    return f"Boss: {boss.boss or '?'}" + ("   (beaten)" if is_beaten_agahnim(progress, boss) else "")


def enemy_text(enemy: EnemySpot) -> str:
    return f"{enemy.room}: {enemy.kind or '?'}"


def count_text(count: Count) -> str:
    """The hover text of a count on a room: see drops_text."""
    return drops_text(count.drops)


def drops_text(drops: Sequence[Drop]) -> str:
    """The names of pots or enemies, comma separated. A name that occurs more than once is listed once, prefixed with
    the number of times it occurs."""
    named = Counter(drop.what for drop in drops)
    return ", ".join(name if number == 1 else f"{number} {name}" for name, number in named.items())


def icon_text(model: GraphModel, door: str) -> str:
    """The hover text of a door icon: the door's name and the icon's name. door: the door the icon is on. The
    mirror route's is its name alone."""
    return door if door == MIRROR_ROUTE else f"{door}: {model.special_doors.get(door, '')}"


def linking_text(door: str) -> str:
    """The text the UIs put before the hover text while a link is in progress. door: the link's first door."""
    return f"Linking {door}"
