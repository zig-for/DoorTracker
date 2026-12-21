"""Mouse handling for a map, shared by both UIs. A UI does the hit test, builds a Hit, and calls the methods of the
tab's MapMouse (MapTab.mouse). Pickers and menus are opened through Tracker.ui."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from data.doors_sprite_data import REACHABLE
from gui.Doors import overworld
from gui.Doors.bosses import AGAHNIM_ROOM
from gui.Doors.checks import DROPS_BY_NAME
from gui.Doors.choices import CLEAR
from gui.Doors.graph_model import Edge
from gui.Doors.kill_rooms import KILL_ROOMS, is_picked_not_to_drop
from gui.Doors.rooms import DROPS_IN, ENTRANCES_BY_NODE, MIRROR_ROUTE, Node, Tile

if TYPE_CHECKING:
    from gui.Doors.tracker import DungeonMap, MapTab

# Context menu entries
PIN, UNPIN, REMOVE = "Pin in place", "Unpin", "Remove supertile…"
FIT, RELAYOUT, UNPIN_ALL, ADD = "Fit to window", "Re-layout", "Unpin all", "Add supertile here…"


@dataclass(frozen=True)
class Hit:
    """The topmost thing under the mouse. At most one of node, door, icon and edge is set. All four are None over the
    background. check, boss and enemy identify something drawn on a room, so node is set whenever one of them is."""

    node: Node | None = None
    door: str | None = None  # the door whose dot is under the mouse
    icon: str | None = None  # the door whose icon is under the mouse
    edge: Edge | None = None
    check: str | None = None  # the check's name
    boss: Tile | None = None  # the tile of the boss room whose boss plate is under the mouse
    enemy: tuple[str, int] | None = None  # (kill room, enemy number) of the enemy plate under the mouse


class MapMouse:
    """What the mouse does on a map of rooms: a click on a check collects it and a right click takes that back, and a
    right click anywhere else opens a menu. Nothing on this map is moved, pinned, linked or added: DungeonMouse does
    that on a dungeon's."""

    def __init__(self, tab: MapTab):
        self.tab = tab

    def press(self, hit: Hit, room_under: Node | None) -> Press:
        """The left button went down. room_under: the room under the mouse, which differs from hit.node when a link
        is drawn over the room."""
        return Press(self, hit, self.node_to_move(hit, room_under))

    def node_to_move(self, hit: Hit, room_under: Node | None) -> Node | None:
        """The node that a left drag moves and a Ctrl click pins. None if a drag should pan the view instead."""
        return None

    def drag(self, node: Node, dx: float, dy: float) -> None:
        """Move a node that node_to_move gave by (dx, dy) world units."""
        raise NotImplementedError

    async def left_click(self, hit: Hit) -> None:
        tracker = self.tab.tracker
        if hit.check is None:
            await self._left_click_off_a_check(hit)
        elif not self._is_picked_not_to_drop(hit.check):
            tracker.set_collected(hit.check, True)

    def _is_picked_not_to_drop(self, check: str) -> bool:
        tracker = self.tab.tracker
        drop = DROPS_BY_NAME.get(check)
        return drop is not None and is_picked_not_to_drop(drop, tracker.settings, tracker.progress)

    async def pick_enemy_kind(self, room: int, slot: int) -> None:
        """Open the enemy picker for an enemy, and set its kind to what is picked. room, slot: as Drop has them."""
        tracker = self.tab.tracker
        kind = await tracker.ui.pick_enemy()
        if kind:
            tracker.set_enemy_kind(room, slot, None if kind == CLEAR else kind)

    async def _left_click_off_a_check(self, hit: Hit) -> None:
        return None

    def ctrl_click(self, hit: Hit, room_under: Node | None) -> None:
        return None

    def middle_click(self, hit: Hit) -> None:
        return None

    async def right_click(self, hit: Hit, x: float, y: float) -> str | None:
        """x, y: the click's position in world coordinates.

        Returns FIT or RELAYOUT if the user picked that entry from a menu. The UI performs those two, because it owns
        the view and shows a wait cursor during a relayout."""
        if hit.check is not None:
            tracker = self.tab.tracker
            drop = DROPS_BY_NAME.get(hit.check)
            # In a seed with enemies shuffled, an enemy's kind is picked on its square until it is collected
            if drop is not None and drop.kind == "enemy" and tracker.settings["enemy_shuffle"] and hit.check not in tracker.progress.collected:
                await self.pick_enemy_kind(drop.room, drop.slot)
            else:
                tracker.set_collected(hit.check, False)
            return None
        return await self._right_click_off_a_check(hit, x, y)

    async def _right_click_off_a_check(self, hit: Hit, x: float, y: float) -> str | None:
        return await self.tab.tracker.ui.menu(FIT)

    async def double_click(self, hit: Hit, x: float, y: float) -> None:
        return None


class Press:
    """A press of the left button on a map, from button down to button up."""

    def __init__(self, mouse: MapMouse, hit: Hit, node: Node | None):
        self.mouse = mouse  # of the map the press started on. The release acts on it even if another map is shown by then
        self.hit = hit
        self.node = node  # the node a drag moves: MapMouse.node_to_move
        self.moved = False

    def drag(self, dx: float, dy: float) -> bool:
        """Called when the mouse moves by (dx, dy) world units with the left button down. Moves self.node. Returns
        False if there is no node to move, in which case the UI pans the view."""
        self.moved = True
        if self.node is None or self.node not in self.mouse.tab.model.pos:
            return False
        self.mouse.drag(self.node, dx, dy)
        return True

    async def release(self, clicked: bool) -> None:
        """Called when the button is released. Ends the drag, if there was one. clicked: True if the left button was
        released. That is handled as a left click unless the mouse moved during the press."""
        self.mouse.tab.drop()
        if clicked and not self.moved:
            await self.mouse.left_click(self.hit)


class DungeonMouse(MapMouse):
    """What the mouse does on a dungeon's map."""

    def __init__(self, dungeon: DungeonMap):
        super().__init__(dungeon)
        self.dungeon = dungeon

    def door_of(self, hit: Hit) -> str | None:
        """The door that a click on this hit acts on: hit.door, or the door of an annotation icon. None for an
        entrance icon and for anything that is not a door. The mirror route's icon is on its dot, and counts as the
        door where the player links it: in a seed that shuffles the lobbies. While its link is in progress an
        entrance icon counts as the entrance's door, which the link ends at."""
        model = self.dungeon.model
        if hit.icon is None:
            return hit.door
        if hit.icon == MIRROR_ROUTE:
            is_a_door_to_click = bool(model.settings.get("lobby_shuffle"))
        else:
            is_a_door_to_click = hit.icon not in model.lobby_door_names() or self.dungeon.selected_door == MIRROR_ROUTE
        return hit.icon if is_a_door_to_click else hit.door

    def node_to_move(self, hit: Hit, room_under: Node | None) -> Node | None:
        """None on the background, and on a link between two blocks at a point where no room is under the link."""
        model = self.dungeon.model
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

    def drag(self, node: Node, dx: float, dy: float) -> None:
        self.dungeon.drag(node, dx, dy)

    def marker_under(self, hit: Hit) -> Hit:
        """The hit that a click acts on. A click on an entrance's node, where the entrance's marker is not drawn
        (overworld.marker_is_hidden), is a click on the marker."""
        dungeon = self.dungeon
        door = ENTRANCES_BY_NODE.get(hit.node) if hit.node is not None else None
        if door is not None and hit == Hit(node=hit.node) and overworld.marker_is_hidden(dungeon.tracker.overworld.model, dungeon.model, door):
            return Hit(icon=door)
        return hit

    async def _left_click_off_a_check(self, hit: Hit) -> None:
        dungeon = self.dungeon
        hit = self.marker_under(hit)
        door = self.door_of(hit)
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
                room, number = hit.enemy
                await self.pick_enemy_kind(KILL_ROOMS[room].room, number)
        elif hit == Hit():
            dungeon.cancel_link()

    def ctrl_click(self, hit: Hit, room_under: Node | None) -> None:
        node = self.node_to_move(hit, room_under)
        if node is not None:
            self.dungeon.toggle_pinned(node)

    def middle_click(self, hit: Hit) -> None:
        if hit.node is not None:
            self.dungeon.toggle_expanded(hit.node)

    async def _right_click_off_a_check(self, hit: Hit, x: float, y: float) -> str | None:
        """On a boss, enemy, icon or link, clears what a left click set. On a door, opens the icon picker. On a room
        or on the background, opens a context menu. (x, y) is where ADD puts the new supertile."""
        dungeon = self.dungeon
        model, ui = dungeon.model, dungeon.tracker.ui
        hit = self.marker_under(hit)
        if hit.boss == AGAHNIM_ROOM:
            dungeon.tracker.set_beaten_agahnim(False)
        elif hit.boss is not None:
            dungeon.set_boss(hit.boss, None)
        elif hit.enemy is not None:
            if model.enemy_shuffle:
                room, number = hit.enemy
                dungeon.tracker.set_enemy_kind(KILL_ROOMS[room].room, number, None)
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
                await self.add_tile(x, y)
            elif picked in (FIT, RELAYOUT):
                return picked
        return None

    async def double_click(self, hit: Hit, x: float, y: float) -> None:
        """On a door, opens the supertile picker and places the chosen supertile on the far side of that door. On the
        background, places it at (x, y), the click's position in world coordinates."""
        door = self.door_of(hit)
        if door is not None:
            place = self.dungeon.place_beyond(door)
            if place is not None:
                self.dungeon.cancel_link()
                await self.add_tile(*place)
        elif hit == Hit():
            await self.add_tile(x, y)

    async def add_tile(self, x: float, y: float) -> None:
        """Open the supertile picker and add the chosen tile at (x, y)."""
        tile = await self.dungeon.tracker.ui.pick_tile(self.dungeon)
        if tile is not None:
            self.dungeon.add_tile(tile, x, y)
