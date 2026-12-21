"""Mouse handling for a map, shared by both UIs. A UI does the hit test, builds a Hit, and calls these functions.
Pickers and menus are opened through Tracker.ui."""

from dataclasses import dataclass

from data.doors_sprite_data import REACHABLE
from gui.Doors import overworld
from gui.Doors.bosses import AGAHNIM_ROOM
from gui.Doors.graph_model import Edge
from gui.Doors.rooms import DROPS_IN, ENTRANCES_BY_NODE, MIRROR_ROUTE, Node, Tile
from gui.Doors.tracker import DungeonMap, MapTab

# Context menu entries
PIN, UNPIN, REMOVE = "Pin in place", "Unpin", "Remove supertile…"
FIT, RELAYOUT, UNPIN_ALL, ADD = "Fit to window", "Re-layout", "Unpin all", "Add supertile here…"


@dataclass(frozen=True)
class Hit:
    """The topmost thing under the mouse. At most one of node, door, icon and edge is set. All four are None over the
    background. check, boss, enemy and count identify something drawn on a room, so node is set whenever one of them
    is."""

    node: Node | None = None
    door: str | None = None  # the door whose dot is under the mouse
    icon: str | None = None  # the door whose icon is under the mouse
    edge: Edge | None = None
    check: str | None = None  # the check's name
    boss: Tile | None = None  # the tile of the boss room whose boss plate is under the mouse
    enemy: tuple[str, int] | None = None  # (kill room, enemy number) of the enemy plate under the mouse
    count: str | None = None  # Count.kind of the count under the mouse


def door_of(dungeon: DungeonMap, hit: Hit) -> str | None:
    """The door that a click on this hit acts on: hit.door, or the door of an annotation icon. None for an entrance
    icon and for anything that is not a door. The mirror route's icon is on its dot, and counts as the door where
    the player links it: in a seed that shuffles the lobbies. While its link is in progress an entrance icon
    counts as the entrance's door, which the link ends at."""
    model = dungeon.model
    if hit.icon is None:
        return hit.door
    if hit.icon == MIRROR_ROUTE:
        is_a_door_to_click = bool(model.settings.get("lobby_shuffle"))
    else:
        is_a_door_to_click = hit.icon not in model.lobby_door_names() or dungeon.selected_door == MIRROR_ROUTE
    return hit.icon if is_a_door_to_click else hit.door


def node_to_move(dungeon: DungeonMap, hit: Hit, room_under: Node | None) -> Node | None:
    """The node that a left drag moves and a Ctrl click pins. None if a drag should pan the view instead. That is the
    case on the background, and on a link between two blocks at a point where no room is under the link.

    room_under: the room under the mouse. It differs from hit.node when a link is drawn over the room."""
    model = dungeon.model
    if hit.node is not None:
        return hit.node
    if hit.icon is not None:
        return model.marker_node(hit.icon)
    if hit.door is not None:
        return model.rooms.node(hit.door)
    if hit.edge is not None:
        if room_under is not None:
            return room_under  # the link is drawn over a room, so the drag moves that room
        # A joined link, and a link between two doors of one node, has both ends in the same block (model.blocks).
        # Dragging it moves the node of edge.a
        if hit.edge.link in model.blocks.joined or model.rooms.node(hit.edge.a) == model.rooms.node(hit.edge.b):
            return model.rooms.node(hit.edge.a)
    return None


class Press:
    """A mouse button press on a map, from button down to button up."""

    def __init__(self, dungeon: MapTab, hit: Hit, room_under: Node | None):
        self.dungeon = dungeon  # the map the press started on. The release acts on it even if another map is shown by then
        self.hit = hit
        # Only a dungeon's rooms can be moved
        self.node = node_to_move(dungeon, hit, room_under) if isinstance(dungeon, DungeonMap) else None
        self.moved = False

    def drag(self, dx: float, dy: float) -> bool:
        """Called when the mouse moves by (dx, dy) world units with the left button down. Moves self.node. Returns
        False if there is no node to move, in which case the UI pans the view."""
        self.moved = True
        if self.node is None or self.node not in self.dungeon.model.pos or not isinstance(self.dungeon, DungeonMap):
            return False
        self.dungeon.drag(self.node, dx, dy)
        return True

    async def release(self, clicked: bool) -> None:
        """Called when the button is released. Ends the drag, if there was one. clicked: True if the left button was
        released. That is handled as a left click unless the mouse moved during the press."""
        self.dungeon.drop()
        if clicked and not self.moved:
            await left_click(self.dungeon, self.hit)


def marker_under(dungeon: DungeonMap, hit: Hit) -> Hit:
    """The hit that a click acts on. A click on an entrance's node, where the entrance's marker is not drawn
    (overworld.marker_is_hidden), is a click on the marker."""
    door = ENTRANCES_BY_NODE.get(hit.node) if hit.node is not None else None
    if door is not None and hit == Hit(node=hit.node) and overworld.marker_is_hidden(dungeon.tracker.overworld.model, dungeon.model, door):
        return Hit(icon=door)
    return hit


async def left_click(dungeon: MapTab, hit: Hit) -> None:
    """A click on a check marks it collected, on any map. The rest is a dungeon's."""
    if hit.check is not None:
        dungeon.tracker.set_collected(hit.check, True)
    elif isinstance(dungeon, DungeonMap):
        await _left_click_in_dungeon(dungeon, hit)


async def _left_click_in_dungeon(dungeon: DungeonMap, hit: Hit) -> None:
    hit = marker_under(dungeon, hit)
    door = door_of(dungeon, hit)
    if door is not None:
        dungeon.click_door(door)
    elif hit.icon in DROPS_IN and dungeon.model.entrance_only(hit.icon):
        # A drop has no dot to open the icon picker from, and the only thing to say of it is that the player can
        # get to it. A right click takes the mark off, as it does any icon
        dungeon.annotate(hit.icon, REACHABLE)
    elif hit.boss == AGAHNIM_ROOM:
        dungeon.tracker.set_beaten_agahnim(True)
    elif hit.boss is not None:
        boss = await dungeon.tracker.ui.pick_boss()
        if boss:
            dungeon.set_boss(hit.boss, boss)
    elif hit.enemy is not None:
        # Without enemy shuffle the enemies are vanilla, so there is nothing to pick
        if dungeon.model.enemy_shuffle:
            kind = await dungeon.tracker.ui.pick_enemy()
            if kind:
                dungeon.set_enemy(*hit.enemy, kind)
    elif hit == Hit():
        dungeon.cancel_link()


def ctrl_click(dungeon: MapTab, hit: Hit, room_under: Node | None) -> None:
    if isinstance(dungeon, DungeonMap):
        node = node_to_move(dungeon, hit, room_under)
        if node is not None:
            dungeon.toggle_pinned(node)


def middle_click(dungeon: MapTab, hit: Hit) -> None:
    if hit.node is not None and isinstance(dungeon, DungeonMap):
        dungeon.toggle_expanded(hit.node)


async def right_click(dungeon: MapTab, hit: Hit, x: float, y: float) -> str | None:
    """Handles a right click. On a check it takes back that it is collected, on any map. On a map that is not a
    dungeon's, anywhere else it opens a menu with FIT.

    On a dungeon's map: on a boss, enemy, icon or link it clears what a left click set. On a door it opens the icon
    picker. On a room or on the background it opens a context menu.

    x, y: the click's position in world coordinates, where ADD puts the new supertile.

    Returns FIT or RELAYOUT if the user picked that entry from the menu. The UI performs those two, because it owns
    the view and shows a wait cursor during a relayout."""
    if hit.check is not None:
        dungeon.tracker.set_collected(hit.check, False)
        return None
    if not isinstance(dungeon, DungeonMap):
        return await dungeon.tracker.ui.menu(FIT)
    model, ui = dungeon.model, dungeon.tracker.ui
    hit = marker_under(dungeon, hit)
    if hit.boss == AGAHNIM_ROOM:
        dungeon.tracker.set_beaten_agahnim(False)
    elif hit.boss is not None:
        dungeon.set_boss(hit.boss, None)
    elif hit.enemy is not None:
        if model.enemy_shuffle:
            dungeon.set_enemy(*hit.enemy, None)
    elif hit.icon is not None:
        dungeon.remove_annotation(hit.icon)
    elif hit.door is not None:
        # The mirror route's dot is for linking it. What the door is cannot be changed
        if not model.entrance_only(hit.door):
            icon = await ui.pick_icon(dungeon, hit.door)
            if icon:
                dungeon.annotate(hit.door, icon)
    elif hit.edge is not None:
        # An edge with no link is a fixed connection inside a supertile, which cannot be removed
        if hit.edge.link is not None:
            dungeon.remove_link(hit.edge.link)
    elif hit.node is not None:
        node = hit.node
        entries = [UNPIN if node in model.fixed else PIN, *([REMOVE] if dungeon.can_remove(node.tile) else [])]
        picked = await ui.menu(*entries)
        if picked in (PIN, UNPIN):
            dungeon.toggle_pinned(node)
        elif picked == REMOVE:
            await dungeon.ask_to_remove(node.tile)
    else:
        picked = await ui.menu(FIT, RELAYOUT, UNPIN_ALL, ADD)
        if picked == UNPIN_ALL:
            dungeon.unpin_all()
        elif picked == ADD:
            await add_tile(dungeon, x, y)
        elif picked in (FIT, RELAYOUT):
            return picked
    return None


async def double_click(dungeon: MapTab, hit: Hit, x: float, y: float) -> None:
    """On a dungeon's map. On a door, opens the supertile picker and places the chosen supertile on the far side of
    that door. On the background, places it at (x, y), the click's position in world coordinates."""
    if not isinstance(dungeon, DungeonMap):
        return
    door = door_of(dungeon, hit)
    if door is not None:
        place = dungeon.place_beyond(door)
        if place is not None:
            dungeon.cancel_link()
            await add_tile(dungeon, *place)
    elif hit == Hit():
        await add_tile(dungeon, x, y)


async def add_tile(dungeon: DungeonMap, x: float, y: float) -> None:
    """Open the supertile picker and add the chosen tile at (x, y)."""
    tile = await dungeon.tracker.ui.pick_tile(dungeon)
    if tile is not None:
        dungeon.add_tile(tile, x, y)
