"""The hover text for what is under the mouse on a map. Both UIs show it above the map."""

from gui.Doors.drawing import is_beaten_agahnim, one_way
from gui.Doors.graph_model import BossSpot, Edge, GraphModel
from gui.Doors.kill_rooms import KILL_ROOMS_BY_SPRITE
from gui.Doors.logic import Progress
from gui.Doors.room_map import CheckSpot, RoomMap
from gui.Doors.rooms import ENTRANCES_BY_NODE, EdgeKind


def door_text(model: RoomMap, door: str) -> str:
    target = model.link_map().get(door)
    text = door + (f"  →  {target}" if target else "")
    if door in model.special_doors:
        text += f"   [{model.special_doors[door]}]"
    return text


def edge_text(model: GraphModel, edge: Edge) -> str:
    if model.rooms.node(edge.a) in ENTRANCES_BY_NODE:
        return model.icon_text(edge.b)  # the line from an entrance's node to its door
    way = one_way(model, edge)
    text = f"{way[0]}  →  {way[1]}" if way else f"{edge.a}  ↔  {edge.b}"
    if edge.link is None and model.rooms.node(edge.a) != model.rooms.node(edge.b):
        if edge.kind in (EdgeKind.WARP, EdgeKind.HOLE):
            # For a warp or hole, edge.b is not a door name, so show the destination room's title instead
            text = f"{edge.a}  →  {model.rooms.title(model.rooms.node(edge.b))}"
        if edge.kind is EdgeKind.WARP:
            text += "   (warp)"
    return text


def check_text(progress: Progress, check: str) -> str:
    return check + ("   (collected)" if check in progress.collected else "")


def square_text(model: RoomMap, spot: CheckSpot) -> str:
    """Of a square on a room: its check, or for an enemy that is not drawn for one, its kill room and its kind."""
    check = model.check_of(spot)
    if check is not None:
        return check_text(model.progress, check)
    assert spot.sprite is not None
    return f"{KILL_ROOMS_BY_SPRITE[spot.sprite]}: {spot.enemy or '?'}"


def boss_text(progress: Progress, boss: BossSpot) -> str:
    return f"Boss: {boss.boss or '?'}" + ("   (beaten)" if is_beaten_agahnim(progress, boss) else "")


def linking_text(door: str) -> str:
    """The text the UIs put before the hover text while a link is in progress. door: the link's first door."""
    return f"Linking {door}"
