"""The tracker's state and logic, with no UI code: the dungeon maps, settings, progress, autosave and auto-tracking.

DoorsTracker.py (desktop) and web/page.py (web) each implement UI and Storage for it.
"""

import argparse
import asyncio
import traceback
from collections.abc import Coroutine, Generator, Iterable, Mapping
from contextlib import contextmanager
from typing import Any, Protocol

import yaml

import sni_tracker
from data.doors_data import dungeon_lobbies, eg_tile_multiuse
from data.doors_sprite_data import all_dungeon_lobbies
from data.worlds_data import dungeon_worlds
from gui.Doors import caves, drawing, hover, overworld, seed_settings, spoiler, style, view
from gui.Doors.checks import DROPS_BY_NAME, KEY_TAKEN, QUADRANTS_SEEN, SHUFFLED_ENEMIES, checks
from gui.Doors.choices import CLEAR, ways_in
from gui.Doors.graph_model import BossSpot, Edge, GraphModel, Link, TileState
from gui.Doors.mouse import DungeonMouse, MapMouse
from gui.Doors.items import Slot, clicked
from gui.Doors.layout import LINK_GAP
from gui.Doors.kill_rooms import KILL_ROOMS, pick_for
from gui.Doors.seed_drops import SeedDrops
from gui.Doors.logic import (
    BEAT_AGAHNIM,
    BIG_KEYS,
    COMPASSES,
    FIRST_HEARTS,
    HEARTS,
    MAPS,
    SWORDLESS,
    Progress,
    events_held,
    hearts_held,
    items_held,
    small_keys,
    with_hearts,
)
from gui.Doors.options import (
    COUNTED,
    DEFAULT_SETTINGS,
    LIGHT_LOST,
    LIGHT_OFF,
    LIGHT_READING,
    LIGHT_WAITING,
    MODEL_OPTIONS,
    OPTIONS,
    from_old_value,
    in_range,
    parse_settings,
    right_kind,
)
from gui.Doors.room_map import THUMB, RoomMap
from gui.Doors.rooms import DOORS, DROPS_IN, DUNGEON_BACKGROUNDS, INTERIOR_DOORS, LOBBY_DOORS, MIRROR_ROUTE, WHOLE, Node, Tile, door_vector
from gui.Doors.seed_map import DropChecks, SeedMap
from gui.Doors.seed_settings import MEDALLION_CHOICES, UNKNOWN_MEDALLION
from gui.Doors.view import Camera, View

# Delay in seconds between a change to the map and the autosave that writes it
SAVE_DELAY = 1.0
# With Simulate on, the layout keeps moving rooms after an autosave. One more autosave is made this many seconds later
# to record where they ended up
DRIFT_SAVE_DELAY = 10.0
SETTINGS = "settings.yaml"
LATEST = "latest.txt"  # contains the name of the newest autosave
AUTOSAVES = "autosaves.txt"  # lists the autosaves, newest first: see _keep_autosaves
# Dialog answers
NEW_MAP, KEEP_MAP, USE_SAVED, DISCONNECT, CANCEL = "Start a new map", "Keep this map", "Use the saved map", "Disconnect", "Cancel"
FORCE, OK, YES, NO = "Force Auto-Tracking", "OK", "Yes", "No"
# Seed settings that older versions saved in the items list
OLD_ITEMS = {SWORDLESS, "swamp in place"}
# Dungeon names used by older versions
OLD_DUNGEONS = {"Agahnims_Tower": "Castle_Tower"}
# Settings that change which blocks exist or their shapes. Changing one runs a relayout of every map
BLOCK_OPTIONS = {"auto_join", "trim_rooms", "split_rooms", "exit_preview"}
# Settings of the layout's forces. Changing one runs model.settle on the shown map at once, and on each other map when
# it is next shown
FORCE_OPTIONS = {"spacing", "dead_end_pull", "repulsion"}
# The other settings that a GraphModel reads. Changing one recomputes every map without moving its rooms
MAP_OPTIONS = {"show_all_doors", "hide_single_route_tiles", *seed_settings.DEFAULTS}



class UI(Protocol):
    """The interface through which the Tracker and its DungeonMaps call the UI."""

    # Shows a dialog with one button per answer and returns the answer chosen. Closing the dialog returns the last
    # answer. warning: the text is HTML, and the last answer is the default button
    async def ask(self, title: str, text: str, *answers: str, warning: bool = False) -> str: ...

    def warn(self, title: str, text: str) -> None: ...

    # The pick_* methods open a picker dialog and return the user's choice, or None if the dialog was closed

    # The icon to put on a door of this map. dungeon.ways_in(door) is the picker's last row
    async def pick_icon(self, dungeon: "DungeonMap", door: str) -> str | None: ...

    async def pick_boss(self) -> str | None: ...

    async def pick_enemy(self) -> str | None: ...  # the kind of a kill room enemy

    async def pick_tile(self, dungeon: "DungeonMap") -> Tile | None: ...  # the supertile to add to this map

    # What this entrance of the overworld leads to: an InteriorChoice.leads_to of choices.interior_choices, or
    # choices.CLEAR for the picker's Clear button
    async def pick_interior(self, entrance: str) -> str | None: ...

    # The icon to mark an entrance of the overworld with: one of overworld.ENTRANCE_ICONS, or choices.CLEAR
    async def pick_entrance_icon(self) -> str | None: ...

    # Shows a context menu at the mouse position and returns the entry picked, or None if the menu was closed.
    # pictures: entry -> the name of the item picture (gui/Doors/items.py) shown beside it
    async def menu(self, *entries: str, pictures: Mapping[str, str] | None = None) -> str | None: ...

    # The methods from option_changed to repaint_maps each tell the UI that some state changed. The UI reads that state
    # again and shows it

    def option_changed(self, name: str) -> None: ...  # settings[name] changed, or Tracker.can_set(name) did

    def autosave_changed(self) -> None: ...  # Tracker.autosave_on changed

    def tracking_changed(self) -> None: ...  # Tracker.tracking, light, status or can_load_seed_settings changed

    def devices_changed(self) -> None: ...  # Tracker.devices or device changed

    # Anything on a map of rooms may have changed: draw all of it again. name: a key of Tracker.map_tabs
    def map_changed(self, name: str) -> None: ...

    # A map of rooms was loaded or cleared, or has other rooms: draw all of it again and move the view to its
    # MapTab.camera. If camera is None, fit the map to the view. name: a key of Tracker.map_tabs
    def map_replaced(self, name: str) -> None: ...

    def rooms_moved(self, dungeon: str) -> None: ...  # only the positions of the dungeon's rooms changed

    def player_moved(self, dungeon: str) -> None: ...  # the dungeon's model.player changed

    def overworld_changed(self) -> None: ...  # anything on the overworld's map may have changed: draw all of it again

    def held_changed(self) -> None: ...  # progress.items or progress.small_keys changed

    # Something drawn on every dungeon's map changed: the collected checks, which drops are checks, or the player's
    # sprite. The overworld's map gets overworld_changed, and the Caves tab's map_changed or map_replaced
    def repaint_maps(self) -> None: ...

    def highlight_dungeon(self, dungeon: str | None) -> None: ...  # mark the tab of the dungeon the player is in. None: mark no tab

    # Switch to the dungeon's tab. Whenever a tab is switched to, the dungeon's or the overworld's, call Tracker.show
    # with its name
    def select_tab(self, name: str) -> None: ...

    # Call Tracker.autosave_due after this many seconds, replacing any pending call
    def save_after(self, seconds: float) -> None: ...

    def cancel_save(self) -> None: ...  # cancel the pending save_after call, if there is one

    def start_task(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]: ...


class Storage(Protocol):
    """Named text files. read and write raise OSError on failure. read raises ValueError if the file is not text."""

    def exists(self, name: str) -> bool: ...

    def read(self, name: str) -> str: ...

    def write(self, name: str, text: str) -> None: ...

    def names(self) -> list[str]: ...  # the name of every file. Newest first, if the storage records modification times

    def remove(self, name: str) -> None: ...  # raises OSError on failure

    def location(self, name: str) -> str: ...  # what to call the file in a message to the user. On the desktop, its path


def autosave_name(seed_hash: str | None) -> str:
    """The autosave file for a seed, or for a map that has no seed yet."""
    return f"autosave-{seed_hash}.yaml" if seed_hash else "autosave.yaml"


def is_autosave(name: str) -> bool:
    return name == autosave_name(None) or (name.startswith("autosave-") and name.endswith(".yaml"))


class MapTab[Model: RoomMap, Mouse: MapMouse]:
    """A tab that shows a map of rooms: a dungeon's (DungeonMap), or the caves'. What the UIs ask of either is here,
    as it is for a map with no lines between doors, no icons on them and no plates, on which nothing is linked or
    moved. What is asked only about a line, an icon or a plate is given by a tab that has them.

    The map's model (RoomMap) answers what is so on the map. The tab gives what drawing and hover make of a dungeon's
    model, which the model cannot make itself: the lines, the icons, and how each and a boss's plate look."""

    model: Model
    mouse: Mouse  # what the mouse does on the map
    selected_door: str | None = None  # the first door of a link in progress

    def __init__(self, tracker: "Tracker", name: str):
        self.tracker = tracker
        self.name = name  # the tab's
        self.camera = None

    @property
    def camera(self) -> Camera | None:
        """The view's camera. None: the UI fits the map to its view."""
        return self._camera

    @camera.setter
    def camera(self, camera: Camera | None) -> None:
        self._camera = camera
        self._camera_set()

    def _camera_set(self) -> None:
        """Called when the camera has been set."""

    @property
    def background(self) -> str:
        """The colour behind the map."""
        raise NotImplementedError

    def move_camera(self, x: float, y: float, zoom: float) -> None:
        """Set the camera. The UI calls this when the user pans or zooms."""
        self.camera = (x, y, zoom)

    def fit_camera(self, area: View) -> Camera:
        """The camera that shows all of the map in a view. A UI fits the map with it, then asks for the rooms'
        positions again: the Caves tab's map places its rooms to suit the view."""
        return view.fit(self.model.bounds(), area.width, area.height)

    def follow_player(self, width: float, height: float) -> Camera | None:
        return None

    def drop(self) -> None:
        """End a drag, if there is one."""

    def cancel_link(self) -> None: ...

    def relayout(self) -> None:
        """Lay the rooms out anew."""

    def link_start(self) -> tuple[Node, tuple[float, float]] | None:
        """Where the first door of a link in progress is: its node, and the door's place relative to the node's
        centre in world units. None while no link is in progress."""
        return None

    def lines(self) -> list[drawing.Line]:
        """The lines drawn between doors."""
        return []

    def line_text(self, edge: Edge) -> str:
        """The hover text of a line."""
        raise NotImplementedError

    def door_icons(self) -> list[drawing.DoorIcon]:
        """The icons drawn on doors."""
        return []

    def icon_look(self, icon: drawing.DoorIcon) -> drawing.IconLook:
        raise NotImplementedError

    def boss_plate(self, boss: BossSpot) -> tuple[str, str]:
        """(fill, edge) colours of a boss's plate."""
        raise NotImplementedError


class CavesTab(MapTab[caves.CaveRooms, MapMouse]):
    """The Caves tab. Its camera is not kept: the caves are fitted to the view when the tracker starts, and again
    whenever other caves are shown (Tracker.outside_changed)."""

    def __init__(self, tracker: "Tracker", outside: overworld.Overworld):
        super().__init__(tracker, caves.TAB)
        self.model = caves.CaveRooms(outside)
        self.mouse = MapMouse(self)

    @property
    def background(self) -> str:
        return caves.BACKGROUND

    def fit_camera(self, area: View) -> Camera:
        return self.model.lay_out_for(area)


class DungeonMap(MapTab[GraphModel, DungeonMouse]):
    """One dungeon's map, and the operations on it that the user and sni_tracker.py perform."""

    def __init__(self, tracker: "Tracker", name: str):
        self.model = GraphModel(dungeon_worlds[name], tracker.settings, tracker.progress, tracker.drops)
        super().__init__(tracker, name)
        for option, attribute in MODEL_OPTIONS.items():
            setattr(self.model, attribute, tracker.settings[option])
        self.mouse = DungeonMouse(self)
        self._followed: Node | None = None  # the player's node at the last follow_player call
        self.selected_door = None
        self._forces_stale = False  # True: a setting in FORCE_OPTIONS changed, and the layout has not been settled since

    @property
    def background(self) -> str:
        return DUNGEON_BACKGROUNDS.get(self.name, style.BACKGROUND)

    def link_start(self) -> tuple[Node, tuple[float, float]] | None:
        door = self.selected_door
        return None if door is None else (self.model.node_of_door(door), self.model.port_offset(door))

    def lines(self) -> list[drawing.Line]:
        return drawing.lines(self.model)

    def line_text(self, edge: Edge) -> str:
        return hover.edge_text(self.model, edge)

    def door_icons(self) -> list[drawing.DoorIcon]:
        return drawing.door_icons(self.model)

    def icon_look(self, icon: drawing.DoorIcon) -> drawing.IconLook:
        return drawing.icon_look(self.model, icon)

    def boss_plate(self, boss: BossSpot) -> tuple[str, str]:
        return drawing.boss_plate(self.model, boss)

    def changed(self) -> None:
        self.tracker.ui.map_changed(self.name)
        self.tracker.save_later()

    def _replaced(self) -> None:
        self._select_door(None)
        self.tracker.ui.map_replaced(self.name)
        self.tracker.save_later()

    # -------------------------------------------------------------------- settings

    def option_changed(self, name: str) -> None:
        if name in MODEL_OPTIONS:
            setattr(self.model, MODEL_OPTIONS[name], self.tracker.settings[name])
        if name in FORCE_OPTIONS:
            # Only the shown map is settled now. Tracker.show settles any other map when its tab is next opened
            self._forces_stale = True
            if self.tracker.shown == self.name:
                self.settle_if_stale()
        elif name in BLOCK_OPTIONS:
            self.relayout()
        elif name in MAP_OPTIONS:
            if name in ("drop_shuffle", "lobby_shuffle"):
                self.model.drops_in_shuffle_changed()
                if name == "drop_shuffle":
                    self.model.drop_shuffle_changed()
                else:
                    self.model.lobby_shuffle_changed()
                selected = DOORS.get(self.selected_door) if self.selected_door else None
                if selected is not None and selected.tile not in self.model.tiles:
                    self._select_door(None)
            self.model.update()
            self.changed()

    def settle_if_stale(self) -> None:
        if self._forces_stale:
            self._forces_stale = False
            if not self.tracker.settings["simulate"]:
                self.model.settle(150)
            # Notify the UI even if no room moved: the force settings also change the shapes that Show Repulsion draws
            self._rooms_moved()

    def _camera_set(self) -> None:
        # The model puts a room that nothing links to the map near the middle of the view
        self.model.view_centre = None if self.camera is None else (self.camera[0], self.camera[1])

    # ----------------------------------------------------------------- saved state

    def save(self) -> dict[str, Any]:
        data = self.model.save()
        if self.camera is not None:
            x, y, zoom = self.camera
            data["camera"] = [round(x, 1), round(y, 1), round(zoom, 4)]
        return data

    def load(self, data: dict[str, Any]) -> None:
        had_positions = self.model.load(data)
        camera = data.get("camera")
        self.camera = (float(camera[0]), float(camera[1]), float(camera[2])) if camera and had_positions else None
        self._replaced()

    def clear(self) -> None:
        self.model.reset()
        self.camera = None
        self._replaced()

    def show_seed(
        self,
        links: list[tuple[str, str]],
        entrances: dict[str, str],
        marks: Mapping[str, str] | None = None,
        falls: Mapping[str, str] | None = None,
        drops: Mapping[str, str] | None = None,
        sanctuary_start_entrance: str | None = None,
    ) -> None:
        """Load the dungeon's real layout from the seed; see GraphModel.show_seed."""
        self.model.show_seed(links, entrances, marks, falls, drops, sanctuary_start_entrance)
        self.camera = None
        self._replaced()

    def reveal_bosses(self, bosses: dict[Tile, str]) -> None:
        self.model.reveal_bosses(bosses)
        self.changed()

    # ---------------------------------------------------------- called by the UIs

    def move_camera(self, x: float, y: float, zoom: float) -> None:
        """Set the camera and schedule an autosave. The UI calls this when the user pans or zooms."""
        self.camera = (x, y, zoom)
        self.tracker.save_later()

    def follow_player(self, width: float, height: float) -> Camera | None:
        """Called from UI.player_moved with the view's size. If Follow player is on and the player entered a node that
        is not fully in view, centres the camera on that node and returns the new camera. Otherwise returns None."""
        model = self.model
        node = model.player.node if model.player is not None else None
        if node == self._followed:
            return None
        self._followed = node
        if node is None or node not in model.pos or self.camera is None or not self.tracker.settings["follow_player"]:
            return None
        camera = view.follow(model, node, self.camera, width, height)
        if camera is not None:
            self.move_camera(*camera)
        return camera

    def relayout(self) -> None:
        if self.model.relayout():
            # model.relayout() returned True: the map had no positions before. Clearing the camera makes the UI fit the map
            self.camera = None
            self._replaced()
        else:
            self.changed()

    def _rooms_moved(self) -> None:
        self.tracker.ui.rooms_moved(self.name)
        self.tracker.save_later()

    def drag(self, node: Node, dx: float, dy: float) -> None:
        self.model.drag(node, dx, dy)
        self._rooms_moved()

    def drop(self) -> None:
        """End a drag, if there is one."""
        if self.model.held:
            self.model.drop()
            self._rooms_moved()

    def _select_door(self, door: str | None) -> None:
        """Set or clear the first door of a link in progress. While one is set, the map shows every door."""
        self.selected_door = door
        self.model.linking = door is not None

    def cancel_link(self) -> None:
        if self.selected_door is not None:
            self._select_door(None)
            self.changed()

    def click_door(self, door: str) -> None:
        """Start a link at this door, or finish the link in progress at it. A door that is an entrance is not linked,
        but for the mirror route, which is linked to one: see GraphModel.can_link."""
        model, first = self.model, self.selected_door
        if door in INTERIOR_DOORS or (door in model.lobby_door_names() and MIRROR_ROUTE not in (first, door)):
            return
        if first is None:
            if model.has_target(door) or model.unlinkable(door):
                return
            self._select_door(door)
        elif door == first:
            self._select_door(None)
        elif (model.has_target(door) and not model.decoupled()) or not model.can_link(first, door):
            return
        else:
            self._select_door(None)
            model.add_link(first, door)
        self.changed()

    def remove_link(self, link: Link) -> None:
        self.model.remove_link(link)
        self.changed()

    def toggle_expanded(self, node: Node) -> None:
        self.model.toggle_expanded(node)
        self.changed()

    def toggle_pinned(self, node: Node) -> None:
        self.model.set_pinned(node, node not in self.model.fixed)
        self.changed()

    def unpin_all(self) -> None:
        self.model.unpin_all()
        self.changed()

    def entrances_taken(self) -> set[str]:
        """The dungeon entrances already assigned to a door."""
        return {lobby.lobby for lobby in self.model.lobby_doors if lobby.lobby in all_dungeon_lobbies or lobby.lobby in DROPS_IN}

    def ways_in(self, door: str) -> dict[str, int]:
        """The last row of the icon picker for a door of this map, as choices.ways_in gives it. It offers what the
        door can be: this dungeon's entrances on a door a seed can make one, and its drops from outside on a door
        one can land at."""
        return ways_in(self.model.tab_world, door in LOBBY_DOORS, self.model.drops_in() if self.model.takes_drop(door) else ())

    def annotate(self, door: str, icon: str) -> None:
        self.model.annotate(door, icon, all_dungeon_lobbies)
        self.changed()

    def remove_annotation(self, door: str) -> None:
        self.model.remove_annotation(door)
        self.changed()

    def set_boss(self, tile: Tile, boss: str | None) -> None:
        self.model.set_boss(tile, boss)
        self.changed()

    def unavailable_tiles(self) -> set[Tile]:
        """The supertiles that cannot be added: already on this map, or on as many maps as eg_tile_multiuse allows."""
        used: dict[Tile, int] = {}
        for dungeon in self.tracker.maps.values():
            for tile in dungeon.tiles:
                used[tile] = used.get(tile, 0) + 1
        return {tile for tile, count in used.items() if count >= eg_tile_multiuse.get(tile, 1)} | set(self.tiles)

    def place_beyond(self, door: str) -> tuple[float, float] | None:
        """The world position for a new supertile on the far side of a door. None if the door is already linked, is
        an interior door, or is only a way in, which leads to no room."""
        if self.model.has_target(door) or door in INTERIOR_DOORS or self.model.entrance_only(door):
            return None
        x, y = self.model.port(door)
        dx, dy = door_vector(door) or (1, 0)
        reach = THUMB / 2 + LINK_GAP
        return x + dx * reach, y + dy * reach

    def add_tile(self, tile: Tile, x: float, y: float) -> None:
        # A supertile that the user adds is shown lit, even if it is a dark room
        if self.model.add_tile(tile, has_been_lit=True, at=(x, y)):
            self.changed()

    def can_remove(self, tile: Tile) -> bool:
        """Whether a supertile can be removed. The dungeon's fixed tiles cannot, nor can the node of a drop from
        outside, which is not a supertile of the map."""
        return tile in self.model.tiles and tile not in self.model.fixed_tiles()

    async def ask_to_remove(self, tile: Tile) -> None:
        question = f"Remove {WHOLE.title(Node(*tile))} and every link, lobby and annotation on it?"
        if await self.tracker.ui.ask("Remove supertile", question, YES, NO, warning=True) == YES:
            self.remove_tile(tile)

    def remove_tile(self, tile: Tile) -> None:
        if self.model.remove_tile(tile):
            selected = DOORS.get(self.selected_door) if self.selected_door else None
            if selected is not None and selected.tile == tile:
                self._select_door(None)
            self.changed()

    # ------------------------------------------------- called by sni_tracker.py

    @property
    def tiles(self) -> dict[Tile, TileState]:
        return self.model.tiles

    def auto_add_tile(self, tile: Tile, was_lit: bool = False, player: tuple[float, float] | None = None) -> None:
        """Add a supertile that the player entered. player: the player's (x, y) in game pixels from the supertile's
        top left corner."""
        if self.model.add_tile(tile, has_been_lit=was_lit, player=player):
            self.changed()

    def auto_light_tile(self, tile: Tile) -> None:
        """Mark a dark supertile as lit."""
        if self.model.light(tile):
            self.changed()

    def auto_draw_player(self, x: float, y: float, tile: Tile) -> None:
        if tile not in self.tiles:
            return
        node = self.model.move_player(tile, x, y)
        if node is None:
            return  # it is not known yet which part of the split supertile the player is in: see GraphModel.locate
        self._player_moved(node)

    def _player_moved(self, node: Node | None) -> None:
        """node: the player's node, if known. If it is not on the map yet, the map is updated to show it."""
        if node is not None and node not in self.model.pos:
            self.model.update()
            self.changed()
        self.tracker.ui.player_moved(self.name)

    def clear_player(self) -> None:
        if self.model.player is not None:
            self.model.clear_player()
            self.tracker.ui.player_moved(self.name)

    def auto_add_door_link(self, door: str | None, linked_door: str | None) -> None:
        added = self.model.auto_add_door_link(door, linked_door)
        self.arrived(linked_door, added)

    def auto_add_lobby(self, door: str | None, entrance: str | None) -> None:
        """The player walked into or out of the dungeon by a door. entrance: the name of the entrance the seed has
        there, or None if it has none there."""
        added = self.model.auto_add_lobby(door, entrance)
        self.arrived(door, added)

    def auto_link_mirror_exit(self, door: str | None) -> None:
        """The player used the mirror in the sanctuary's room and came out at this door, the entrance the seed sends
        them to from there."""
        if self.model.auto_link_mirror_exit(door):
            self.changed()

    def arrived(self, door: str | None, map_changed: bool = False) -> None:
        """Called when the player enters a room through this door. map_changed: True if the caller has changed the
        map and not yet notified the UI."""
        if door is not None:
            self.model.arrive(door)
        if map_changed:
            self.changed()
        self._player_moved(self.model.located)

    def auto_dropped_in(self, tile: Tile, x: float, y: float, drop: str | None = None) -> None:
        """The player fell into the dungeon from outside and landed at (x, y) of a supertile. drop: the drop they
        fell down, by its name in rooms.DROPS_IN, if the game says which."""
        if self.model.dropped_in(tile, x, y, drop):
            self.changed()

    def auto_fell(self, from_tile: Tile, from_x: float, from_y: float, tile: Tile, x: float, y: float) -> None:
        """The player fell down a hole at (from_x, from_y) of one supertile of the dungeon and landed at (x, y) of
        another."""
        landing = self.model.fell(from_tile, from_x, from_y, tile, x, y)
        if landing is not None:
            self.arrived(landing, map_changed=True)


class OverworldMap:
    """The overworld's map, and the operations on it that the user and sni_tracker.py perform."""

    def __init__(self, tracker: "Tracker"):
        self.tracker = tracker
        self.model = overworld.Overworld(tracker.settings, tracker.progress, tracker.drops)

    def _changed(self) -> None:
        self.tracker.find_reach()
        self.tracker.outside_changed()
        self.tracker.save_later()

    def option_changed(self, name: str) -> None:
        # What the overworld's map and the Caves tab's go by. The seed's settings: what the player can get to.
        # COUNTED's: which pots and enemies are checks
        if name in ("show_checks", "hide_cleared", "hide_useless_caves", "cave_lines", *seed_settings.DEFAULTS, *COUNTED.values()):
            self.tracker.outside_changed()

    def save(self) -> dict[str, Any]:
        return self.model.save()

    def load(self, data: Any) -> None:
        self.model.load(data)
        self._changed()

    def clear(self) -> None:
        self.model.reset()
        self._changed()

    # ---------------------------------------------------------- called by the UIs

    async def click(self, spot: overworld.Spot | None) -> None:
        """Handle a left click on a check's square, on a medallion's icon, on an entrance's marker, or on none of
        them (None). A check is marked as collected, as on a dungeon's map. A medallion's icon gets a menu of the
        medallions. An entrance that the seed shuffles gets a picker for what it leads to. The picker's Clear
        button clears what is recorded."""
        if isinstance(spot, overworld.Check):
            self.tracker.set_collected(spot.name, True)
        elif isinstance(spot, overworld.MedallionSpot):
            medallions = {label: medallion for medallion, label in MEDALLION_CHOICES}
            pictures = {label: overworld.medallion_picture(medallion) for label, medallion in medallions.items()}
            picked = await self.tracker.ui.menu(*medallions, pictures=pictures)
            if picked is not None:
                self.set_medallions({spot.name: medallions[picked]})
        elif spot is not None and self.model.is_shuffled(spot.name):
            leads_to = await self.tracker.ui.pick_interior(spot.name)
            if leads_to is None:
                return
            if self.model.forget(spot.name) if leads_to == CLEAR else self.model.record(spot.name, leads_to):
                self._changed()

    async def right_click(self, spot: overworld.Spot | None) -> None:
        """Handle a right click on a check's square, on a medallion's icon, on an entrance's marker, or on none
        of them (None). A check is marked as not collected. A medallion is set back to unknown. An entrance that the
        seed shuffles gets a picker for an icon to mark it with, as a door of a dungeon's map does. The picker's
        Clear button takes the icon off."""
        if isinstance(spot, overworld.Check):
            self.tracker.set_collected(spot.name, False)
        elif isinstance(spot, overworld.MedallionSpot):
            self.set_medallions({spot.name: UNKNOWN_MEDALLION})
        elif spot is not None and self.model.is_shuffled(spot.name):
            icon = await self.tracker.ui.pick_entrance_icon()
            if icon is None:
                return
            if self.model.unmark(spot.name) if icon == CLEAR else self.model.mark(spot.name, icon):
                self._changed()

    # ------------------------------------------------- called by sni_tracker.py

    def auto_move_player(self, in_dark_world: bool, x: int, y: int) -> None:
        """The player is on the overworld at (x, y) of a world, in game pixels."""
        player = overworld.PlayerOutside(in_dark_world, x, y)
        if player != self.model.player:
            self.model.player = player
            self.tracker.ui.overworld_changed()

    def clear_player(self) -> None:
        if self.model.player is not None:
            self.model.player = None
            self.tracker.ui.overworld_changed()

    def set_medallions(self, medallions: Mapping[str, str]) -> None:
        """Record the medallion that opens each dungeon: overworld.MedallionSpot.name -> the medallion, or
        UNKNOWN_MEDALLION."""
        # Every one is set: any() over a list, not a generator that stops at the first change
        if any([self.model.set_medallion(dungeon, medallion) for dungeon, medallion in medallions.items()]):
            self._changed()

    def click_crystals_needed(self, goal: str, step: int) -> None:
        """A click (step 1) or a right click (step -1) on the items panel's cell for one of overworld.CRYSTAL_GOALS."""
        self.model.step_crystals_needed(goal, step)
        self._changed()
        self.tracker.ui.held_changed()

    def show_seed(self, outside_interiors: Mapping[str, int]) -> None:
        """Record what every entrance leads to, from the seed: entrance -> the number of its interior. Nothing is
        recorded for a seed without entrance shuffle."""
        changed = False
        for entrance in overworld.ENTRANCES:
            interior = overworld.INTERIOR_NAMES.get(outside_interiors.get(entrance, -1))
            if interior is not None and self.model.record(entrance, interior):
                changed = True
        if changed:
            self._changed()

    def auto_entered(self, in_dark_world: bool, x: int, y: int, interior: int) -> None:
        """The player went inside at (x, y) of a world, and the game gives this number for the interior."""
        if self.model.entered(overworld.PlayerOutside(in_dark_world, x, y), interior):
            self._changed()

    def auto_came_out_of_dungeon(self, in_dark_world: bool, x: int, y: int, way_in: str) -> None:
        """The player walked out of a dungeon to (x, y) of a world, by the entrance the randomizer gives this name."""
        if self.model.came_out_of_dungeon(overworld.PlayerOutside(in_dark_world, x, y), way_in):
            self._changed()

    def auto_came_out_of_room(self, in_dark_world: bool, x: int, y: int, room: int) -> None:
        """The player walked out of a cave or a house to (x, y) of a world, from the room with this number."""
        if self.model.came_out_of_room(overworld.PlayerOutside(in_dark_world, x, y), room):
            self._changed()


class Tracker:
    """All of the tracker's state. sni_tracker.py calls it through its TrackerUI protocol.

    In this class's comments, "the map" means all the dungeon maps and the overworld's together with progress. That
    is what one tracker file or autosave holds, and what seed_hash applies to."""

    def __init__(self, ui: UI, storage: Storage, sni_args: argparse.Namespace, track_by_default: bool = True):
        """sni_args: the port and debug arguments, which are passed on to sni_tracker.sni_probe.
        track_by_default: the tracking setting's value until the user sets it.
        """
        self.ui = ui
        self.storage = storage
        self.sni_args = sni_args
        # Every map's GraphModel is given this same dict. The seed's settings in it (seed_settings.DEFAULTS) are part
        # of the map: see set_setting
        self.settings: dict[str, Any] = DEFAULT_SETTINGS | {"tracking": track_by_default}
        self._keep_settings = True  # False once writing the settings file has failed. Later changes are then not written
        self._load_settings()
        # Items, small keys and collected checks. Saved in the tracker file
        self.progress = Progress()
        # Hash of the seed the map belongs to. None until a game or a tracker file provides it. Names the autosave file
        self.seed_hash: str | None = None

        # The state of File -> Autosave. _stop_autosave sets it to False for this session without changing the setting
        self.autosave_on: bool = self.settings["autosave"]
        self._autosave_started = False  # False until start_autosave has run. Nothing is saved while it is False
        self._unsaved = False  # True from a call to save_later until the save it scheduled is written or cancelled
        self._latest: str | None = None  # the autosave named in LATEST, which the next launch loads
        self._autosaves: list[str] | None = None  # the contents of AUTOSAVES, once read
        # True: seed_seen assigns the next seed hash read from the game to this map without asking. Set by new_map
        self._adopt_seed = False
        # Held while choosing which map to show, so that a game reading or a menu action cannot start a second
        # choice while a dialog is open
        self._deciding = asyncio.Lock()

        self._task: asyncio.Task[None] | None = None  # the auto-tracking task, while it runs
        self._race_question: asyncio.Task[None] | None = None
        self.status = ""  # auto-tracking's status text
        self.devices: list[str] = []  # device URIs, from SNI's last listing
        self.device: str | None = None  # the device in use
        self.devices_wanted = False  # set to make the auto-tracker list the devices again
        self._connected = False
        self._lost = False
        self.game_seed: str | None = None  # seed hash of the connected game, once read
        # The items the connected game's save data last showed as held. Empty until that is read. Maps and compasses
        # reveal by this and not by progress.items, which also holds items clicked by hand
        self.game_items: frozenset[str] = frozenset()
        # Which pots and enemies are checks in the seed, which every map asks. What the player has seen of that in a
        # game is part of the map: saved in its tracker file, replaced when another map is loaded, and gone when the
        # map is cleared or when Pottery or Enemy Drops is set by hand. The game's tables are not: the auto-tracker
        # gives the connected game's on every reading, so a map loaded or cleared during play has them again by the
        # next one. Every change to either goes through _drops_changed
        self.drops = SeedDrops(self.settings, self.progress)
        self._player_heads: list[bytes] = []  # empty, or the player's head sprite for green, blue and red mail
        self._player_dungeon: str | None = None
        self.cheat_wanted = False  # Reveal All was confirmed and has not been applied yet
        # The seed's settings are to be set from the connected game's ROM: sni_tracker.py reads them and calls
        # seed_settings_read. Set by the Seed panel's button, and with auto_load_seed_settings for each game that
        # is connected to
        self.seed_settings_wanted = False

        self.shown: str | None = None  # the tab on screen, a dungeon's name or overworld.TAB; see show
        self.maps = {name: DungeonMap(self, name) for name in dungeon_worlds if name not in ("Overworld", "Underworld")}
        self.overworld = OverworldMap(self)
        self.overworld.model.dungeon_check_counts = lambda: {name: dungeon.model.check_counts() for name, dungeon in self.maps.items()}
        self.caves = CavesTab(self, self.overworld.model)
        # Every tab that shows a map of rooms, by its name: the UIs draw and handle them alike
        self.map_tabs: dict[str, MapTab] = {caves.TAB: self.caves, **self.maps}
        self.overworld.model.dungeon_way_in_tiles = lambda: {
            entrance.lobby: DOORS[entrance.door].tile for dungeon in self.maps.values() for entrance in dungeon.model.lobby_doors if entrance.door in DOORS
        }
        self.overworld.model.dungeon_ways_in_joined = lambda: [dungeon.model.ways_in_joined for dungeon in self.maps.values()]
        self._finding_reach = False  # True while find_reach runs, and while several_maps_changing holds it off
        self._find_reach()
        for dungeon in self.maps.values():
            dungeon.model.reach_found = self.find_reach
            dungeon.model.way_in_outside = self.overworld.model.way_in_outside

    # ---------------------------------------------------------------------- reach

    def _find_reach(self) -> bool:
        """Work out what the player can get to from outside the dungeons and through them. Returns True if that
        changed anything on a map.

        The overworld's map says which dungeon entrances the player can get to. Each dungeon's map, walked from
        those, says which of its entrances the player can walk to inside it, and those are more places to go
        out from. That is repeated, from nothing reached through a dungeon, until it reaches no more."""
        models = [dungeon.model for dungeon in self.maps.values()]
        outside = self.overworld.model

        def found() -> tuple:
            inside = [(model.ways_in_reached, model.bunny_ways_in, model.done_outside) for model in models]
            return outside.ways_out_of_dungeons, outside.bunny_ways_out_of_dungeons, outside.done_in_dungeons, inside

        before = found()
        self._finding_reach = True
        try:
            outside.set_reached_in_dungeons(frozenset(), frozenset())
            # Each round reaches at least what the last did, but for an entrance that changes from one the player
            # walks to as a bunny to one they walk to as Link, which happens once for each
            while True:
                ways_in, done_outside = outside.dungeon_ways_in_reached(), outside.done_outside()
                as_bunny = outside.dungeon_ways_in_as_bunny()
                for model in models:
                    # Only the dungeon's own, so that it is walked again only when they change
                    own = {entrance.lobby: ways_in[entrance.lobby] for entrance in model.lobby_doors if entrance.lobby in ways_in}
                    model.set_reached_outside(own, done_outside, as_bunny & own.keys())
                ways_out = frozenset(way_out for model in models for way_out in model.ways_out_reached)
                # An entrance one dungeon's map leads to as a bunny and another's as Link is walked to as Link
                bunny_ways_out = frozenset(way_out for model in models for way_out in model.bunny_ways_out_reached) - ways_out
                done = frozenset(event for model in models for event in model.done_inside())
                if not outside.set_reached_in_dungeons(ways_out, done, bunny_ways_out):
                    break
        finally:
            self._finding_reach = False
        return found() != before

    def find_reach(self) -> None:
        """Call after anything changed that the player's reach goes by: a map, the items held, a setting of the
        seed. Does nothing while it is already running, or held off by several_maps_changing."""
        if not self._finding_reach and self._find_reach():
            self.repaint_maps()

    def repaint_maps(self) -> None:
        """Have the UI draw again what is on every map: the collected checks, which pots and enemies are checks,
        what the player can get to, and the player's sprite."""
        self.ui.repaint_maps()
        self.outside_changed()

    def outside_changed(self) -> None:
        """Have the UI draw the overworld's map and the Caves tab's again. The caves' map goes by the overworld's:
        which entrances are found, and what the player can get to."""
        placed_anew = self.caves.model.refresh()
        self.ui.overworld_changed()
        if placed_anew:
            # Other caves are shown: the UI fits them to its view, as it does a map that was loaded
            self.caves.camera = None
            self.ui.map_replaced(caves.TAB)
        else:
            self.ui.map_changed(caves.TAB)

    @contextmanager
    def several_maps_changing(self) -> Generator[None]:
        """While several maps are changed in a row: find_reach is run once, at the end, and not after each change."""
        if self._finding_reach:
            yield
            return
        self._finding_reach = True
        try:
            yield
        finally:
            self._finding_reach = False
        self.find_reach()

    # -------------------------------------------------------------------- settings

    def _load_settings(self) -> None:
        try:
            if self.storage.exists(SETTINGS):
                self.settings.update(parse_settings(self.storage.read(SETTINGS)))
        except Exception as error:
            traceback.print_exc()
            self.ui.warn(
                "Settings not loaded",
                f"{self.storage.location(SETTINGS)}\n\n{error!r}\n\nThe default settings are used. The file is replaced the next "
                "time a setting changes, or when the tracker closes.",
            )
        for name, option in OPTIONS.items():
            if option.slider:
                self.settings[name] = in_range(option, self.settings[name])

    def set_setting(self, name: str, value: Any) -> None:
        """Set a setting and save it: one of the seed's with the map, any other in the settings file. Does not
        notify the UI or the maps: set_option does."""
        self.settings[name] = value
        if name in seed_settings.DEFAULTS:
            self.save_later()
        elif self._keep_settings:
            try:
                self.storage.write(SETTINGS, yaml.dump({name: value for name, value in self.settings.items() if name not in seed_settings.DEFAULTS}))
            except OSError as error:
                traceback.print_exc()
                # Warn once, then stop trying to write
                self._keep_settings = False
                self.ui.warn("Settings not saved", f"{self.storage.location(SETTINGS)}\n\n{error!r}\n\nSettings changed from now on are not kept.")

    def set_option(self, name: str, value: bool | float | str) -> None:
        """Set a setting as the user does in a panel. Pottery and Enemy Drops set by hand take over from what was
        seen in a game."""
        if name in COUNTED.values():
            self._drops_changed(self.drops.load({}), repaint=False)  # the maps are drawn again by _apply_option
        self._apply_option(name, value)

    def _apply_option(self, name: str, value: bool | float | str) -> None:
        """Set a setting, and have the maps and the UI go by it."""
        self.set_setting(name, value)
        self.ui.option_changed(name)
        with self.several_maps_changing():
            for dungeon in self.maps.values():
                dungeon.option_changed(name)
        self.overworld.option_changed(name)
        if name in ("show_checks", "hide_cleared", *COUNTED.values()):
            self.ui.repaint_maps()  # which checks have a square, in the dungeons: the overworld saw to the rest

    def show(self, tab: str) -> None:
        """Called by the UI when it switches to a tab: a dungeon's, or the overworld's."""
        if tab == self.shown:
            return
        if self.shown is not None:
            self.set_setting("tab", tab)
        self.shown = tab
        if tab in self.maps:
            self.maps[tab].settle_if_stale()

    # ---------------------------------------------------------------- tracker data

    def tracker_data(self) -> dict[str, Any]:
        """The contents of a tracker file."""
        data: dict[str, Any] = {name: dungeon.save() for name, dungeon in self.maps.items()}
        data[overworld.TAB] = self.overworld.save()
        if self.seed_hash is not None:
            data["seed_hash"] = self.seed_hash
        data["collected"] = sorted(self.progress.collected)
        data["enemy_kinds"] = {f"{room}__{slot}": kind for (room, slot), kind in sorted(self.progress.enemy_kinds.items())}
        data["items"], data["small_keys"] = sorted(self.progress.items), dict(self.progress.small_keys)
        data["seed"] = {name: self.settings[name] for name in seed_settings.DEFAULTS}
        if self.drops.seen:
            data["drops_seen"] = dict(sorted(self.drops.seen.items()))
        return data

    def tracker_file(self) -> str:
        return yaml.dump(self.tracker_data())

    def load_data(self, data: dict[str, Any]) -> None:
        """Load a tracker file's contents. If that fails, restores the previous state and re-raises."""
        before, adopt, cheat = self.tracker_data(), self._adopt_seed, self.cheat_wanted
        try:
            self._show_data(data)
        except Exception:
            self._show_data(before)
            self._adopt_seed, self.cheat_wanted = adopt, cheat
            raise

    def _show_data(self, data: dict[str, Any]) -> None:
        data = {OLD_DUNGEONS.get(name, name): value for name, value in data.items()}
        # Files from older versions have neither key. They load with the default items and small keys
        items, keys = data.get("items"), data.get("small_keys")
        if items is not None and not isinstance(items, list):
            raise ValueError(f"items: {items!r}")
        # A seed setting that the file does not have gets its default. Keys under "seed" that are not seed settings
        # are ignored
        raw_seed = seed = data.get("seed", {})
        if not isinstance(seed, dict):
            raise ValueError(f"seed: {seed!r}")
        seed = seed_settings.DEFAULTS | {name: from_old_value(name, value) for name, value in seed.items() if name in seed_settings.DEFAULTS}
        for name, value in seed.items():
            if not right_kind(name, value):
                raise ValueError(f"seed {name}: {value!r}")
        if items is not None and SWORDLESS in items and "swordless" not in raw_seed:
            # Old files saved swordless in the items list
            seed["swordless"] = True
        # Files from older versions have the game's whole tables instead, as "drop_checks": those are not loaded
        drops_seen = data.get("drops_seen") or {}
        if not (isinstance(drops_seen, dict) and all(isinstance(is_check, bool) for is_check in drops_seen.values())):
            raise ValueError(f"drops_seen: {drops_seen!r}")
        blank = Progress()

        self.seed_hash, self.progress.collected = data.get("seed_hash"), set(data.get("collected") or [])
        self.progress.enemy_kinds = {}
        for place, kind in (data.get("enemy_kinds") or {}).items():
            room, slot = place.split("__")
            self.progress.enemy_kinds[(int(room), int(slot))] = kind
        # Older files have the kinds in each dungeon's entry, by kill room
        for name in self.maps:
            for kill_room, kinds in (data.get(name, {}).get("enemies") or {}).items():
                for number, kind in kinds.items():
                    self.progress.enemy_kinds[(KILL_ROOMS[kill_room].room, int(number))] = kind
        self.progress.items = blank.items if items is None else frozenset(items) - OLD_ITEMS
        self.progress.small_keys = blank.small_keys if items is None else dict(keys or {})
        self._adopt_seed = self.cheat_wanted = False
        self._drops_changed(self.drops.load(drops_seen), repaint=False)  # every map is drawn again below
        self._replace_seed_settings(seed)
        with self.several_maps_changing():
            for name, dungeon in self.maps.items():
                if name in data:
                    dungeon.load(data[name])
                else:
                    # The file has no entry for this dungeon: keep its map, and recompute it for the new items and settings
                    dungeon.model.update()
                    dungeon.changed()
            # A file saved before the overworld map existed has no entry for it. That loads as no entrances found
            outside = data.get(overworld.TAB, {})
            if isinstance(outside, dict) and "medallions" not in outside:
                # Older versions had the medallions among the seed's settings
                old = {dungeon: raw_seed.get(setting) for setting, dungeon in overworld.OLD_MEDALLION_SETTINGS.items()}
                outside = outside | {"medallions": {dungeon: medallion for dungeon, medallion in old.items() if medallion in seed_settings.MEDALLIONS}}
            old_crystals = raw_seed.get("crystals_gt")
            if isinstance(outside, dict) and "crystals_needed" not in outside and old_crystals in overworld.OLD_CRYSTALS_SET:
                # Older versions had Ganon's Tower's number among the seed's settings
                outside = outside | {"crystals_needed": {overworld.GANONS_TOWER: int(old_crystals)}}
            self.overworld.load(outside)
        self.ui.held_changed()
        self.outside_changed()

    def _replace_seed_settings(self, seed: Mapping[str, Any]) -> None:
        """Set the seed's settings to those of a map that is being loaded, or to their defaults for a new one. The
        caller has every map worked out and drawn again."""
        for name, value in seed.items():
            if self.settings[name] != value:
                self.set_setting(name, value)
                self.ui.option_changed(name)

    def _auto_load_seed_settings(self) -> None:
        """Ask for the seed's settings to be read from the game, if the user has that done and a game is being
        read: for a game that is new to the tracker, and for a new map of the same one."""
        if self.settings["auto_load_seed_settings"] and self.can_load_seed_settings:
            self.seed_settings_wanted = True

    def _clear_map(self) -> None:
        self.progress.collected, self.progress.enemy_kinds = set(), {}
        self._forget_game()
        self._replace_seed_settings(seed_settings.DEFAULTS)
        self._auto_load_seed_settings()
        with self.several_maps_changing():
            for dungeon in self.maps.values():
                dungeon.clear()
            self.overworld.clear()
        # The items panel shows the numbers of crystals, which went with the overworld's map
        self.ui.held_changed()

    def _forget_game(self) -> None:
        """Reset what came from the previous game: cheat_wanted, which pots and enemies are checks, and the items
        and small keys."""
        self.cheat_wanted = False
        self._drops_changed(self.drops.load({}))
        blank = Progress()
        if (self.progress.items, self.progress.small_keys) != (blank.items, blank.small_keys):
            self.set_held(blank.items, blank.small_keys)

    # -------------------------------------------------------------------- autosave

    def start_autosave(self, restore: bool = True) -> None:
        """Enable autosaving. restore: first load the autosave named in LATEST.

        Nothing is saved before this is called, so the initial empty map cannot overwrite an autosave.
        """
        if restore and self.autosave_on and self.storage.exists(LATEST):
            try:
                self._latest = self.storage.read(LATEST).strip()
            except (OSError, ValueError) as error:
                self._stop_autosave(
                    "Autosave not loaded",
                    f"{self.storage.location(LATEST)}\n\n{error!r}\n\nThe saved maps have been left as they are, and File -> Autosave has "
                    "been turned off.",
                )
            else:
                self._load_autosave(self._latest)
        self._autosave_started = True
        if not restore:
            self.save_later()

    @property
    def _autosaving(self) -> bool:
        return self._autosave_started and self.autosave_on

    def set_autosave(self, on: bool) -> None:
        self.autosave_on = on
        self.set_setting("autosave", on)
        self.ui.autosave_changed()
        if on:
            self.save_later()
        else:
            self._cancel_save()

    def _stop_autosave(self, title: str, text: str) -> None:
        """Turn autosave off for this session after an exception, and warn the user. The autosave setting is not changed."""
        traceback.print_exc()
        self.autosave_on = False
        self._cancel_save()
        self.ui.autosave_changed()
        self.ui.warn(title, text)

    def save_later(self) -> None:
        """Schedule an autosave for SAVE_DELAY from now. Called on every change to the map."""
        if self._autosaving:
            self._unsaved = True
            self.ui.save_after(SAVE_DELAY)

    def autosave_due(self) -> None:
        """Called by the UI when the delay given to UI.save_after expires."""
        changed = self._unsaved
        if self.save_now() and changed and self.settings["simulate"]:
            self.ui.save_after(DRIFT_SAVE_DELAY)

    def _cancel_save(self) -> None:
        self._unsaved = False
        self.ui.cancel_save()

    def save_now(self) -> bool:
        """Write the autosave now. Returns False if autosave is off or the write failed."""
        if not self._autosaving:
            return False
        self._cancel_save()
        name = autosave_name(self.seed_hash)
        try:
            # explicit_end makes "..." the file's last line. _load_autosave rejects a file without it as truncated
            self.storage.write(name, yaml.dump(self.tracker_data(), explicit_end=True))
            if name != self._latest:
                self.storage.write(LATEST, name)
                self._latest = name
            self._keep_autosaves(name)
        except OSError as error:
            self._stop_autosave(
                "Autosave failed",
                f"{self.storage.location(name)}\n\n{error!r}\n\nFile -> Autosave has been turned off. Turn it on again to retry.",
            )
            return False
        return True

    def _keep_autosaves(self, saved: str) -> None:
        """Called after writing the autosave `saved`. Deletes the oldest autosaves beyond the autosaves_kept setting."""
        listed = self._autosaves
        if listed is None:
            listed = []
            if self.storage.exists(AUTOSAVES):
                try:
                    listed = self.storage.read(AUTOSAVES).split()
                except ValueError:
                    traceback.print_exc()  # AUTOSAVES is not text: treat it as empty. It is rewritten below
            # Autosave files that AUTOSAVES does not list were written before the list existed. They are the oldest, so
            # they go after the listed ones
            autosaves = listed + [name for name in self.storage.names() if is_autosave(name) and name not in listed]
        else:
            autosaves = listed
        autosaves = [saved, *(name for name in autosaves if name != saved)]
        kept = autosaves[: int(self.settings["autosaves_kept"])]
        for name in autosaves[len(kept) :]:
            try:
                self.storage.remove(name)
            except OSError:
                traceback.print_exc()
                kept.append(name)  # the file stays in the list, so the next save tries to delete it again
        if kept != listed:
            self.storage.write(AUTOSAVES, "\n".join(kept))
        self._autosaves = kept

    def _load_autosave(self, name: str) -> bool:
        """Load an autosave. If that fails, turns autosave off so the file is not overwritten, and returns False."""
        try:
            text = self.storage.read(name)
            if not text.endswith("...\n"):
                raise ValueError("the file is cut short")
            data = yaml.safe_load(text)
            if not isinstance(data, dict):
                raise ValueError("not a tracker file")
            self.load_data(data)
        except Exception as error:
            self._stop_autosave(
                "Autosave not loaded",
                f"{self.storage.location(name)}\n\n{error!r}\n\nThe file has been left as it is, and File -> Autosave has been turned off. "
                "Turning it on again will save over the file.",
            )
            return False
        return True

    # ----------------------------------------------------------- which map to show

    async def seed_seen(self, seed_hash: str) -> bool:
        """Called by the auto-tracker with the game's seed hash. If the map belongs to another seed, saves it and loads
        the autosave for this seed.

        Returns False if the user chose to disconnect: the caller must stop tracking.

        self.seed_hash is only set once the maps were swapped or the user chose what to do. Setting it earlier would
        save one seed's map to another seed's autosave.
        """
        async with self._deciding:
            if seed_hash != self.game_seed:
                self.game_seed = seed_hash
                self.game_items = frozenset()
                self._drop_options_changed()
                self.ui.tracking_changed()
                self._auto_load_seed_settings()
            if seed_hash == self.seed_hash:
                return True
            saved = autosave_name(seed_hash)
            if self.seed_hash is None:
                adopt, self._adopt_seed = self._adopt_seed, False
                # The map on screen has no seed, so it is assigned this seed. But if this seed already has an autosave,
                # ask the user which of the two maps to use
                if self._autosaving and not adopt and self.storage.exists(saved):
                    answer = await self.ui.ask(
                        "Saved map found",
                        "This seed already has a saved map.\n\nKeeping the map on screen will save it over that one.\n"
                        "Disconnecting leaves both maps as they are.",
                        USE_SAVED,
                        KEEP_MAP,
                        DISCONNECT,
                    )
                    if answer == DISCONNECT:
                        return self._disconnect()
                    if answer == USE_SAVED and not self._swap_to(saved):
                        # The swap failed. Disconnect: continuing would assign this seed to the map on screen, and the
                        # next autosave would overwrite the seed's saved map with it
                        self.ui.warn(
                            "Saved map not opened",
                            "The map on screen could not be put away in its autosave, so it has been left on screen and "
                            "auto-tracking has been turned off. Both maps are as they were.",
                        )
                        return self._disconnect()
            elif not self._swap_to(saved):
                answer = await self.ui.ask(
                    "Different seed",
                    "The game is a different seed from this map, and the map could not be put away in its autosave.\n\n"
                    "Keeping it will add the new seed's rooms to it.\nDisconnecting leaves it as it is.",
                    NEW_MAP,
                    KEEP_MAP,
                    DISCONNECT,
                )
                if answer == DISCONNECT:
                    return self._disconnect()
                if answer == NEW_MAP:
                    self._clear_map()
                else:
                    self._forget_game()  # KEEP_MAP
            self.seed_hash = seed_hash
            self.save_later()
            return True

    def _disconnect(self) -> bool:
        """Turn the tracking setting off. Returns False, for seed_seen to return."""
        self.set_setting("tracking", False)
        return False

    def _swap_to(self, saved: str) -> bool:
        """Save the map to its autosave, then load the autosave `saved`, or clear the map if `saved` does not exist.

        Returns False, with the map unchanged, if the save failed or autosave is off.
        """
        if not self.save_now():
            return False
        if not (self.storage.exists(saved) and self._load_autosave(saved)):
            self._clear_map()
        return True

    async def new_map(self) -> None:
        """File -> New: clear the map and its seed hash."""
        async with self._deciding:
            adopt = False
            if self.connected:
                answer = await self.ui.ask(
                    "Connected to a game",
                    "<h1>YOU ARE CONNECTED TO A GAME</h1>"
                    "<p style='font-size: 13pt'>The new map will be attached to that game's seed as soon as the tracker "
                    "next reads it, and will <b>REPLACE THE MAP SAVED FOR THAT SEED</b>.</p>"
                    "<p style='font-size: 13pt'>That map cannot be brought back.</p>",
                    NEW_MAP,
                    CANCEL,
                    warning=True,
                )
                if answer != NEW_MAP:
                    return
                # The user has confirmed replacing the seed's saved map, so seed_seen must not ask about it again
                adopt = True
            elif (
                any(dungeon.model.edited for dungeon in self.maps.values())
                or self.overworld.model.found
                or self.overworld.model.icons
                or self.overworld.model.medallions
                or self.overworld.model.crystals_needed
                or self.progress != Progress()
            ):
                # Ask only if the map would be lost: it has no seed, or autosave is off
                if self.seed_hash is None or not self._autosaving:
                    answer = await self.ui.ask(
                        "Start a new map?",
                        "<p>The map on screen will be discarded.</p><p>"
                        + (
                            "It belongs to no seed, so the new map takes its place in the autosave."
                            if self.seed_hash is None
                            else "Autosave is off, so it is not saved anywhere."
                        )
                        + "</p>",
                        NEW_MAP,
                        CANCEL,
                        warning=True,
                    )
                    if answer != NEW_MAP:
                        return
            self._save_changes()
            self._clear_map()
            self.seed_hash, self._adopt_seed = None, adopt
            self.save_later()

    def _save_changes(self) -> None:
        """Write unsaved changes to the autosave. Called before the map is replaced."""
        if self._unsaved:
            self.save_now()

    async def open_text(self, text: str, name: str) -> bool:
        """Open a tracker file or a spoiler log. Returns False, with the map unchanged, if nothing was loaded.

        name: the file's name, for messages.
        """
        async with self._deciding:
            try:
                data = yaml.safe_load(text)
            except yaml.YAMLError:
                data = None
            spoiled = None
            # A tracker file is a mapping with dungeon names among its keys. Anything else is tried as a spoiler log
            if not (isinstance(data, dict) and any(OLD_DUNGEONS.get(key, key) in self.maps for key in data)):
                # For a spoiler log, load empty dungeons here and reveal them from the log below
                spoiled = spoiler.read(text.splitlines())
                if spoiled is None:
                    self.ui.warn(
                        "File not opened",
                        f"{name}\n\nNeither a tracker file nor a spoiler log the tracker can read: it needs a Doors section and one player.",
                    )
                    return False
                # The log is read by the seed's settings as they are set, which stay: _show_rooms goes by them
                data = {**{dungeon: {} for dungeon in self.maps}, "seed": {name: self.settings[name] for name in seed_settings.DEFAULTS}}
            seed = data.get("seed_hash")
            if seed is not None and self.game_seed is not None and seed != self.game_seed:
                # With tracking left on, seed_seen would swap this map out again at the next reading
                answer = await self.ui.ask(
                    "Different seed",
                    "This map is for a different seed from the game being tracked.\n\n"
                    "Disconnecting opens it and stops auto-tracking. Tracking -> Reconnect to SNI starts tracking again, "
                    "and brings back the game's own map.",
                    DISCONNECT,
                    CANCEL,
                )
                if answer != DISCONNECT:
                    return False
                self.set_tracking(False)
            self._save_changes()
            try:
                self.load_data(data)
            except Exception as error:
                traceback.print_exc()
                self.ui.warn("File not opened", f"{name}\n\n{error!r}\n\nThe map has been left as it was.")
                return False
            if spoiled is not None:
                self._show_rooms(self.maps.values(), *spoiled)
            return True

    # -------------------------------------------------------------------- progress

    def set_collected(self, check: str, collected: bool) -> None:
        if (check in self.progress.collected) != collected:
            self._set_collected(self.progress.collected ^ {check})

    def _set_collected(self, collected: set[str]) -> None:
        self.progress.collected = collected
        self.repaint_maps()
        self.save_later()

    def set_held(self, items: frozenset[str], small_keys: dict[str, int]) -> None:
        """Set the items and small keys held. Called with the game's reading, and for clicks in the items panel."""
        self.progress.items, self.progress.small_keys = items, dict(small_keys)
        with self.several_maps_changing():
            for dungeon in self.maps.values():
                dungeon.model.held_changed()
        self.ui.held_changed()
        self.outside_changed()
        self.save_later()

    def set_enemy_kind(self, room: int, slot: int, kind: str | None) -> None:
        """Say which kind an enemy is in a seed with enemies shuffled: one of kill_rooms.PICKS, or NA. None for not
        known. room, slot: the game's number for its room, and its place in the room's list of sprites."""
        self.set_enemy_kinds({(room, slot): kind})

    def set_enemy_kinds(self, kinds: Mapping[tuple[int, int], str | None]) -> None:
        """set_enemy_kind for several enemies at once: (room, slot) -> kind."""
        for place, kind in kinds.items():
            if kind is None:
                self.progress.enemy_kinds.pop(place, None)
            else:
                self.progress.enemy_kinds[place] = kind
        # What a kill room's doors and checks take goes by the kinds, as it does by the items held
        self.set_held(self.progress.items, self.progress.small_keys)

    def set_beaten_agahnim(self, beaten: bool) -> None:
        """Say whether Agahnim is beaten in Castle Tower: a click on him in his room."""
        items = self.progress.items | {BEAT_AGAHNIM} if beaten else self.progress.items - {BEAT_AGAHNIM}
        self.set_held(items, self.progress.small_keys)

    # Clicks in the items panel. step: 1 for a click, -1 for a right click

    def click_slot(self, slot: Slot, step: int) -> None:
        self.set_held(clicked(slot, self.progress.items, step), self.progress.small_keys)

    def click_hearts(self, step: int) -> None:
        hearts = min(len(HEARTS), max(FIRST_HEARTS, hearts_held(self.progress.items) + step))
        self.set_held(with_hearts(self.progress.items, hearts), self.progress.small_keys)

    def click_small_keys(self, dungeon: str, step: int) -> None:
        keys = max(0, self.progress.small_keys.get(dungeon, 0) + step)
        self.set_held(self.progress.items, self.progress.small_keys | {dungeon: keys})

    def click_big_key(self, dungeon: str, step: int) -> None:
        """Toggles the dungeon's big key. step is ignored: a click and a right click do the same."""
        self.set_held(self.progress.items ^ {BIG_KEYS[dungeon]}, self.progress.small_keys)

    @property
    def can_load_seed_settings(self) -> bool:
        """Whether the Seed panel's Load From ROM button is enabled: a game is being read. The UI shows it again
        with tracking_changed."""
        return self.game_seed is not None

    def can_set(self, option: str) -> bool:
        """Whether a setting's control is enabled. Pottery and Enemy Drops are disabled while a game is read: its
        tables say which drops are checks, and are given again on every reading. Otherwise setting one drops what
        was seen of a game's."""
        return not (option in COUNTED.values() and self.game_seed is not None and self.drops.game_checks is not None)

    def _drops_changed(self, changed: bool, repaint: bool = True) -> None:
        """Call with what a method of drops that takes or drops a game's tables, or what was seen of them, returned:
        whether that changed anything. repaint: False where the caller has every map drawn again itself."""
        if changed:
            self._drop_options_changed()
            if repaint:
                self.repaint_maps()
            self.save_later()

    def _drop_options_changed(self) -> None:
        """Show the Pottery and Enemy Drops controls again: what can_set gives for them may have changed."""
        for name in COUNTED.values():
            self.ui.option_changed(name)

    @property
    def player_head(self) -> bytes | None:
        """The player's head sprite for the mail held, in link_sprite.decode's format. None if no sprite was read, or if
        the sprite's head is fully transparent."""
        if not self._player_heads:
            return None
        items = self.progress.items
        return self._player_heads[2 if "Red Mail" in items else 1 if "Blue Mail" in items else 0]

    # --------------------------------------------------------------- auto-tracking

    @property
    def tracking(self) -> bool:
        return self._task is not None

    @property
    def light(self) -> str:
        """The colour of the Tracking tab's indicator."""
        if not self.tracking:
            return LIGHT_OFF
        if self.connected:
            return LIGHT_READING
        return LIGHT_LOST if self.lost else LIGHT_WAITING

    def set_tracking(self, on: bool) -> None:
        """Turn auto-tracking on or off and save the setting. Turning it on while it is on reconnects."""
        self.set_setting("tracking", on)
        if on:
            self.start_tracking()
        else:
            self.stop_tracking()

    def pick_device(self, device: str) -> None:
        self.set_setting("device", device)
        self.start_tracking()

    def start_tracking(self, forced: bool = False, device: str | None = None) -> None:
        """Start auto-tracking, or restart it if it is running.

        device: the device to use, if SNI lists it. Defaults to the device setting.
        """
        self.stop_tracking()
        self.status = "Connecting to SNI..."
        device = device or self.settings["device"]
        self._task = self.ui.start_task(sni_tracker.sni_probe(self, self.sni_args, forced_autotrack=forced, device=device))
        self._task.add_done_callback(self._tracking_ended)
        self.lost = False

    def stop_tracking(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None
            self.status = "Auto-tracking disabled"
            self.connected = False

    def _tracking_ended(self, task: asyncio.Task[None]) -> None:
        if task is not self._task:
            return  # stop_tracking or start_tracking already replaced the task
        self._task = None
        if not task.cancelled() and (error := task.exception()) is not None:
            print(f"Auto-tracking stopped: {error!r}")
            self.status = "Auto-tracking stopped (is SNI running?)"
        self.ui.tracking_changed()

    async def press(self, button: str) -> None:
        """Handle one of TRACKER_BUTTONS. The UI handles the View panel's buttons itself."""
        if button == "reconnect":
            self.set_tracking(True)
        elif button == "refresh_devices":
            self.devices_wanted = True
        elif button == "reveal_all":
            await self.reveal_all()
        elif button == "load_seed_settings":
            self.seed_settings_wanted = self.can_load_seed_settings
        else:
            raise ValueError(f"no button {button!r}")

    async def reveal_all(self) -> None:
        """Ask for confirmation, then set cheat_wanted. The reveal happens in seed_map_read."""
        if not self.connected:
            self.ui.warn("Reveal All", "SNI connection required to cheat.")
        elif await self.ui.ask("Reveal All", "This will spoil the dungeon layouts, the entrances and the medallions. Are you sure?", YES, NO, warning=True) == YES:
            self.cheat_wanted = True

    # ------------------------------------------------- called by sni_tracker.py

    @property
    def connected(self) -> bool:
        return self._connected

    @connected.setter
    def connected(self, connected: bool) -> None:
        self._connected = connected
        if not connected:
            self.game_seed = None  # the next connection may be to a different game
            self.game_items = frozenset()
            self.seed_settings_wanted = False
            self._drop_options_changed()
        self.ui.tracking_changed()

    @property
    def lost(self) -> bool:
        return self._lost

    @lost.setter
    def lost(self, lost: bool) -> None:
        self._lost = lost
        self.ui.tracking_changed()

    def set_status(self, text: str) -> None:
        self.status = text
        self.ui.tracking_changed()

    def set_devices(self, uris: list[str]) -> None:
        self.devices = uris
        self.ui.devices_changed()

    def race_rom_warning(self) -> None:
        # A separate task, because this is called from the tracking task, and FORCE cancels and restarts that task
        if self._race_question is None or self._race_question.done():
            self._race_question = self.ui.start_task(self._offer_to_force())

    async def _offer_to_force(self) -> None:
        answer = await self.ui.ask(
            "Warning - Race Rom Detected",
            "<p>A Race Rom has been detected, auto-tracking has been automatically disabled.</p>"
            "<p>When auto-tracking is enabled, this tracker does not abide by the current auto-tracking rules set by "
            "the racing council.<br>You can continue to use this tracker, but you will need to manually track layouts.</p>"
            "<p>If you would like to continue using auto-tracking, you can force it to be enabled by clicking the "
            "button below.</p>",
            FORCE,
            OK,
            warning=True,
        )
        if answer == FORCE:
            self.start_tracking(forced=True, device=self.device)

    def highlight_dungeon(self, name: str | None) -> None:
        # sni_tracker.py calls this on every reading. The UI is notified only when the dungeon changes
        if name != self._player_dungeon:
            self._player_dungeon = name
            self.ui.highlight_dungeon(name)

    def select_tab(self, name: str) -> None:
        self.ui.select_tab(name)

    def player_sprite_read(self, heads: list[bytes]) -> None:
        """heads: the player's head sprite in the palettes of green, blue and red mail, read from the ROM; see
        link_sprite.decode. They are stored until the next call: clearing the map or disconnecting does not reset them."""
        # Some sprites have a fully transparent head. The player is drawn as a cross for those
        self._player_heads = heads if any(heads[0][3::4]) else []
        self.repaint_maps()

    def drop_checks_read(self, game_checks: DropChecks) -> None:
        """game_checks: what seed_map.drop_checks gives of the ROM: which pots and enemies are checks. Called on
        every reading of a game: see drops."""
        self._drops_changed(self.drops.game_read(game_checks))

    def room_entered(self, room: int, quarter: int) -> None:
        """room: the game's number of the room the player is in. quarter: the bit, of checks.QUADRANTS_SEEN, for
        the quarter of it they are in. Called on every reading taken indoors."""
        self._see_drops({room: quarter})

    def _see_drops(self, quarters: Mapping[int, int]) -> None:
        """Have drops record what the game says of the pots and enemies where the player has been: see
        SeedDrops.see. Where that shows the seed shuffled its enemies, Enemy Shuffle is set, as a seed setting read
        from the game is."""
        self._drops_changed(self.drops.see(quarters))
        if not self.settings["enemy_shuffle"] and self.drops.shows_enemies_shuffled():
            self.set_option("enemy_shuffle", True)

    def checks_read(self, memory: Mapping[str, bytes]) -> None:
        """memory: the latest reading of the game's save data, as table name -> bytes, keyed as in
        sni_tracker.check_addresses. It holds the flags of collected checks and the items held."""

        def word(table: str, room: int) -> int:
            return int.from_bytes(memory[table][room * 2 : room * 2 + 2], "little")

        collected = {name for name, check in checks.items() if any(word(table, room) & mask for table, room, mask in check.flags)}
        for drop in DROPS_BY_NAME.values():
            # A key is taken as well once its room's bit for that is set, in case a version of the rom sets that
            # instead
            key_taken = drop.key is not None and word("room", drop.room) & KEY_TAKEN
            if word(drop.kind, drop.room) & self.drops.mask(drop) or key_taken:
                collected.add(drop.name)
        collected |= {check.name for check in overworld.CHECKS.values() if word(check.table, check.word) & check.mask}
        if collected != self.progress.collected:
            # The game's state replaces checks that were clicked by hand
            self._set_collected(collected)
        # The game marks the quarters of a room once the player has left it. Where they are is given by room_entered
        self._see_drops({room: word("room", room) & QUADRANTS_SEEN for room in range(len(memory["room"]) // 2)})
        # Seed settings read from the game override the Seed panel
        for name, value in seed_settings.read(memory["items"]).items():
            if self.settings[name] != value:
                self.set_option(name, value)
        items = self.game_items = items_held(memory["items"]) | events_held(memory["room"])
        held = items, small_keys(memory["items"], memory["dungeon"][0])
        if held != (self.progress.items, self.progress.small_keys):
            # The game's state replaces items that were clicked by hand
            self.set_held(*held)

    def _holding(self, option: str, items: Mapping[str, str]) -> set[str]:
        """The dungeons whose map or compass the connected game holds. Empty if the setting is off.

        option: "map_reveals" with items=MAPS, or "compass_reveals" with items=COMPASSES.
        """
        return {dungeon for dungeon, item in items.items() if item in self.game_items} if self.settings[option] else set()

    def _rooms_for(self) -> list[DungeonMap]:
        """The maps to reveal the rooms of: all of them for the cheat, otherwise those whose dungeon map is held and
        that are not revealed yet."""
        with_map = self._holding("map_reveals", MAPS)
        return [dungeon for name, dungeon in self.maps.items() if self.cheat_wanted or (name in with_map and not dungeon.model.revealed)]

    def _bosses_for(self) -> list[DungeonMap]:
        """The maps to reveal the bosses of: all of them for the cheat, otherwise those whose compass is held and
        that have a boss room with no boss set."""
        with_compass = self._holding("compass_reveals", COMPASSES)
        return [dungeon for name, dungeon in self.maps.items() if self.cheat_wanted or (name in with_compass and dungeon.model.bosses_to_reveal())]

    def seed_settings_read(self, found: Mapping[str, Any]) -> None:
        """Set the seed's settings to what the game's ROM shows of them: setting -> its value, for those the ROM
        tells. See seed_settings_wanted."""
        self.seed_settings_wanted = False
        for name, value in found.items():
            if self.settings[name] != value:
                # Not set_option: what was seen of the game's pots and enemies is the same game's, and stays
                self._apply_option(name, value)

    @property
    def seed_map_wanted(self) -> bool:
        """Whether any rooms or bosses are waiting to be revealed. sni_tracker.py checks this on each reading. When it
        is True, sni_tracker.py reads the seed's layout from the ROM and calls seed_map_read."""
        return bool(self._rooms_for() or self._bosses_for())

    def seed_map_read(self, seed: SeedMap) -> None:
        """Reveal the rooms and bosses that are waiting, from the seed's layout, and for the cheat what every entrance
        outside leads to, which medallions open dungeons and the kind of every enemy. See seed_map_wanted."""
        self._show_rooms(self._rooms_for(), seed)
        if self.cheat_wanted:
            self.overworld.show_seed(seed.outside_interiors)
            self.overworld.set_medallions(seed.medallions)
            # The kind of every enemy that enemy shuffle changes, as the player would pick it
            self.set_enemy_kinds({place: pick_for(kind) for place, kind in seed.enemy_kinds.items() if place in SHUFFLED_ENEMIES})
        # After the rooms, because revealing rooms can add a boss room
        for dungeon in self._bosses_for():
            dungeon.reveal_bosses(seed.bosses)
        self.cheat_wanted = False

    def _show_rooms(self, maps: Iterable[DungeonMap], seed: SeedMap, marks: Mapping[str, str] | None = None) -> None:
        """Load each map's real layout from the seed. marks: door -> door type, from a spoiler log."""
        links = seed.links(self.settings["decoupled_doors"])
        for dungeon in maps:
            entrances = {name: door for name, door in seed.entrances.items() if name in dungeon_lobbies[dungeon.model.tab_world]}
            dungeon.show_seed(links, entrances, marks, seed.falls, seed.drops, seed.sanctuary_start_entrance)
