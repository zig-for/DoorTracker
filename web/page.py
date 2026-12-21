"""The Python side of the web page: implements the tracker's UI and Storage, and serialises the maps to JSON for page.js.

page.js calls the Tracker and its DungeonMaps directly where it can. The methods here are for calls whose arguments or
results need converting.
"""

import argparse
import asyncio
import base64
import dataclasses
import json
from collections.abc import Container, Coroutine, Iterable, Mapping

import js
from js import page as js_page  # the functions page.js exposes to Python
from pyodide.ffi import JsException

# page.js imports preload.py before this module. preload.py installs grpc_web, which gui.Doors.tracker needs
from data.doors_sprite_data import REACHABLE
from gui.Doors import caves, drawing, hover, items, mouse, overworld, style, view
from gui.Doors.bosses import BOSSES
from gui.Doors.choices import CLEAR, ICON_ROWS, INTERIOR_PICTURE_SIDE, WAY_IN_TEXTS, InteriorChoice, interior_choices, tile_pages
from gui.Doors.graph_model import CHECK_SIZE, ENEMY_SIZE, THUMB, CheckSpot, Edge, GraphModel
from gui.Doors.kill_rooms import NA, PICKS
from gui.Doors.mouse import Hit
from gui.Doors.logic import BIG_KEYS, hearts_held
from gui.Doors.options import AI_DISCLOSURE, CREDITS, PANELS, TRACKING_BUTTONS
from gui.Doors.rooms import DUNGEON_BACKGROUNDS, SUPERTILE, WHOLE, EdgeKind, Node, Tile
from gui.Doors.tracker import BLOCK_OPTIONS, DungeonMap, Tracker
from pictures import boss_path, enemy_path, entrance_icon_path, icon_path, interior_path, item_path, number_path, room_path, world_paths

SNI_PORT = 8190  # SNI's gRPC-web port
LEFT_BUTTON, MIDDLE_BUTTON, RIGHT_BUTTON = 0, 1, 2  # MouseEvent.button values
# Picture.kind -> the function that returns a picture's path
PICTURE_PATHS = {"icon": icon_path, "item": item_path, "boss": boss_path, "enemy": enemy_path, "entrance_icon": entrance_icon_path}


def picture_path(picture: drawing.Picture | None) -> str | None:
    """The path page.js loads a picture from. "" for no picture. None for REACHABLE, which has no picture file:
    page.js draws "?" instead."""
    if picture is None:
        return ""
    return None if picture.name == REACHABLE else PICTURE_PATHS[picture.kind](picture.name)


class BrowserStorage:
    """Storage in the browser's localStorage, or in memory if the browser blocks localStorage."""

    def __init__(self):
        try:
            self._storage = js.localStorage
            self._storage.getItem("")
            self.blocked = False
        except JsException:
            self._storage = None
            self.blocked = True
        self._kept: dict[str, str] = {}  # name -> text. Used instead of localStorage when it is blocked

    def exists(self, name: str) -> bool:
        return bool(self._get(name))

    def read(self, name: str) -> str:
        text = self._get(name)
        if not text:
            raise FileNotFoundError(name)
        return text

    def write(self, name: str, text: str) -> None:
        if self._storage is None:
            self._kept[name] = text
            return
        try:
            self._storage.setItem(name, text)
        except JsException as error:
            raise OSError(str(error)) from error

    def names(self) -> list[str]:
        if self._storage is None:
            return list(self._kept)
        return [self._storage.key(number) for number in range(self._storage.length)]

    def remove(self, name: str) -> None:
        if self._storage is None:
            self._kept.pop(name, None)
        else:
            self._storage.removeItem(name)

    def _get(self, name: str) -> str | None:
        if self._storage is None:
            return self._kept.get(name)
        # getItem returns JavaScript null for a missing key, which is falsy in Python but is not None
        return self._storage.getItem(name) or None

    def location(self, name: str) -> str:
        return f"{name}, in the browser's storage"


def icon_choice(name: str, row: int, column: int, taken: bool = False) -> dict:
    """A door icon choice, in the format menus.js's pickPicture takes."""
    look = {"text": WAY_IN_TEXTS[name]} if name in WAY_IN_TEXTS else {"picture": icon_path(name)}
    return {"value": name, "title": name.replace("_", " "), "row": row, "column": column, "taken": taken, **look}


def interior_group(interiors: list[InteriorChoice], already_found: Container[str], pictured: bool = False) -> list[dict]:
    """One grid of the picker for what an overworld entrance leads to, in the format menus.js's pickPicture takes.
    already_found: the interiors that an entrance has been found to lead to. Each is drawn faint. pictured: each
    choice shows the picture of its interior's room, with its text over the picture."""
    return [
        {
            "value": choice.leads_to,
            "title": choice.leads_to,
            "row": choice.row,
            "column": choice.column,
            "text": choice.text,
            "faint": choice.leads_to in already_found,
            **({"picture": interior_path(choice.leads_to)} if pictured else {}),
        }
        for choice in interiors
    ]


def tile_choices(places: Iterable[tuple[Tile, tuple[int, int]]]) -> list[dict]:
    return [
        {"value": tile, "title": WHOLE.title(Node(*tile)), "row": row, "column": column, "picture": room_path(tile)}
        for tile, (row, column) in places
    ]


class Page:
    """The web page. Implements gui/Doors/tracker.py's UI."""

    def __init__(self):
        self.nodes: list[Node] = []  # the shown map's nodes, in the order of scene()'s rooms
        self.lines: list[drawing.Line] = []  # the shown map's lines, in the order of scene()'s links
        self.edges: list[Edge] = []
        self._save: asyncio.TimerHandle | None = None
        self._press: mouse.Press | None = None
        self._spot_under_mouse: overworld.Spot | None = None  # on the overworld's map
        self._cave_spot_under_mouse: caves.Spot | None = None  # in the Caves tab
        storage = BrowserStorage()
        if storage.blocked:
            self.warn("Storage blocked", "This browser does not let the page keep anything, so maps and settings are lost when it is closed.")
        # Tracking is off by default: connecting to SNI can make the browser show a permission prompt
        self.tracker = Tracker(self, storage, argparse.Namespace(port=SNI_PORT, debug=False), track_by_default=False)

    @property
    def map(self) -> DungeonMap:
        assert self.tracker.shown is not None
        return self.tracker.maps[self.tracker.shown]

    @property
    def model(self) -> GraphModel:
        return self.map.model

    # ------------------------------------------------------------ the tracker's UI

    async def ask(self, title: str, text: str, *answers: str, warning: bool = False) -> str:
        return await js_page.ask(title, text, json.dumps(answers), warning)

    def warn(self, title: str, text: str) -> None:
        js_page.warn(title, text)

    # The JavaScript pickers return null for no pick, which is falsy in Python but is not None. Hence "or None"

    async def pick_icon(self, dungeon: DungeonMap, door: str) -> str | None:
        return await js_page.pickIcon(self._ways_in(dungeon, door)) or None

    async def pick_boss(self) -> str | None:
        return await js_page.pickBoss() or None

    async def pick_enemy(self) -> str | None:
        return await js_page.pickEnemy() or None

    async def pick_tile(self, dungeon: DungeonMap) -> Tile | None:
        picked = await js_page.pickTile(dungeon.name, json.dumps(list(dungeon.unavailable_tiles())))
        if not picked:
            return None
        column, row = json.loads(picked)
        return column, row

    async def pick_interior(self, entrance: str) -> str | None:
        model = self.tracker.overworld.model
        offered = interior_choices(overworld.ENTRANCES[entrance].is_hole, model.interiors_offered(entrance))
        already_found = model.interiors_found()
        groups = [
            interior_group(offered.dungeons, already_found),
            interior_group(offered.kinds, already_found),
            *(
                {"heading": grid.heading, "choices": interior_group(grid.choices, already_found, pictured=True)}
                for grid in offered.pictured
            ),
        ]
        return await js_page.pickInterior(entrance, json.dumps(groups), INTERIOR_PICTURE_SIDE, CLEAR) or None

    async def pick_entrance_icon(self) -> str | None:
        return await js_page.pickEntranceIcon(CLEAR) or None

    async def menu(self, *entries: str, pictures: Mapping[str, str] | None = None) -> str | None:
        picture_paths = {entry: item_path(name) for entry, name in (pictures or {}).items()}
        return await js_page.showMenu(json.dumps(entries), json.dumps(picture_paths)) or None

    def option_changed(self, name: str) -> None:
        js_page.showOption(name, json.dumps(self.tracker.settings[name]), self.tracker.can_set(name))

    def autosave_changed(self) -> None:
        js_page.showAutosave(self.tracker.autosave_on)

    def tracking_changed(self) -> None:
        js_page.showTracking(self.tracker.tracking, self.tracker.light, self.tracker.status or "Auto-tracking disabled")

    def devices_changed(self) -> None:
        js_page.showDevices(json.dumps(self.tracker.devices), self.tracker.device or "")

    def map_changed(self, dungeon: str) -> None:
        if dungeon == self.tracker.shown:
            js_page.mapChanged()

    def map_replaced(self, dungeon: str) -> None:
        js_page.mapReplaced(dungeon, json.dumps(self.tracker.maps[dungeon].camera))

    def rooms_moved(self, dungeon: str) -> None:
        if dungeon == self.tracker.shown:
            js_page.roomsMoved()

    def player_moved(self, dungeon: str) -> None:
        self.rooms_moved(dungeon)  # page.js then calls positions() again, which includes the player's position
        canvas = js.document.getElementById("map")
        camera = self.tracker.maps[dungeon].follow_player(canvas.clientWidth, canvas.clientHeight)
        if camera is not None:
            js_page.cameraMoved(dungeon, *camera)

    def overworld_changed(self) -> None:
        js_page.overworldChanged()

    def held_changed(self) -> None:
        js_page.heldChanged()

    def repaint_maps(self) -> None:
        js_page.mapChanged()

    def highlight_dungeon(self, dungeon: str | None) -> None:
        js_page.highlightDungeon(dungeon or "")

    def select_dungeon(self, dungeon: str) -> None:
        js_page.selectDungeon(dungeon)

    def save_after(self, seconds: float) -> None:
        self.cancel_save()
        self._save = asyncio.get_event_loop().call_later(seconds, self.tracker.autosave_due)

    def cancel_save(self) -> None:
        if self._save is not None:
            self._save.cancel()
            self._save = None

    def start_task(self, work: Coroutine) -> asyncio.Task:
        return asyncio.ensure_future(work)

    # ------------------------------------------------------------ starting

    def contents(self) -> str:
        """The static data that page.js builds its tabs, panels, pickers and Help menu from, as JSON."""
        panels = {
            name: [[[heading, [{"kind": type(row).__name__, **dataclasses.asdict(row)} for row in rows]] for heading, rows in column] for column in columns]
            for name, columns in PANELS.items()
        }
        return json.dumps(
            {
                "dungeons": list(self.tracker.maps),
                "overworld": {"tab": overworld.TAB},
                "caves": {"tab": caves.TAB},
                "panels": panels,
                "settings": self.tracker.settings,
                "slowOptions": list(BLOCK_OPTIONS),
                "trackingButtons": TRACKING_BUTTONS,
                "zoom": [view.MIN_ZOOM, view.MAX_ZOOM],
                "items": {"places": [place for _slot, place in items.PLACES], "heartsPlace": items.HEARTS_PLACE, "dungeons": items.SHORT_NAMES},
                # Boss and enemy choices, in the format menus.js's pickPicture takes
                "bosses": [{"value": name, "title": name, "picture": boss_path(name)} for name in BOSSES],
                "enemies": [
                    *({"value": kind, "title": kind, "picture": enemy_path(kind)} for kind in PICKS),
                    {"value": NA, "title": NA, "text": NA},
                ],
                "icons": [icon_choice(name, row, column) for row, names in enumerate(ICON_ROWS) for column, name in enumerate(names)],
                "tilePages": [
                    {"dungeon": page.dungeon, "title": page.title, "groups": [tile_choices(page.layout.items()), tile_choices(page.others.items())]}
                    for page in tile_pages()
                ],
                "about": {"AI Disclosure": AI_DISCLOSURE, "Credits": CREDITS},
            }
        )

    def start(self) -> None:
        """Called by page.js after it has built the page and shown the first map."""
        self.autosave_changed()
        self.devices_changed()
        self.tracking_changed()
        self.tracker.start_autosave()
        if self.tracker.settings["tracking"]:
            self.tracker.start_tracking()

    # ------------------------------------------------------------ the items panel

    def held(self) -> str:
        """The items panel's state, as JSON. slots is in the order of contents()'s places."""
        progress, mode = self.tracker.progress, self.tracker.settings["mode"]
        slots = []
        for slot, _place in items.PLACES:
            contents = items.slot_contents(slot, progress.items)
            slots.append(
                {
                    "pictures": [item_path(name) for name in contents.pictures],
                    # True for a picture whose file is larger than the cell: the browser smooths it as it scales it
                    # down. The other pictures are pixel art, which the page scales with hard edges
                    "smooth": any(name in items.OWN_PICTURES for name in contents.pictures),
                    "lit": contents.lit,
                    "countPicture": number_path(contents.count) if contents.count else None,
                    "tip": contents.tip,
                    "hidden": not items.is_shown(slot, mode),
                }
            )
        return json.dumps(
            {
                "slots": slots,
                "hearts": hearts_held(progress.items),
                "smallKeys": {dungeon: progress.small_keys.get(dungeon, 0) for dungeon in items.SHORT_NAMES},
                "bigKeys": {dungeon: BIG_KEYS[dungeon] in progress.items for dungeon in items.SHORT_NAMES},
            }
        )

    def click_slot(self, number: int, step: int) -> None:
        self.tracker.click_slot(items.PLACES[number][0], step)

    # ------------------------------------------------------------ the shown map

    def scene(self) -> str:
        """As JSON: everything page.js needs to draw the shown map, except the positions, which positions() returns.
        Also sets self.nodes, self.lines and self.edges, which positions() and _hit() index into."""
        model, first_door, head = self.model, self.map.selected_door, self.tracker.player_head
        self.nodes = drawing.drawn_nodes(model)
        numbers = {node: number for number, node in enumerate(self.nodes)}
        icons = [
            {
                "door": icon.door,
                "room": numbers[icon.node],
                "x": icon.x,
                "y": icon.y,
                # None: page.js draws "?"
                "picture": None if icon.picture == REACHABLE else icon_path(icon.picture),
                "lobby": icon.lobby,
                "greyed": drawing.picture_is_greyed(model, icon),
                "markerHidden": overworld.marker_is_hidden(self.tracker.overworld.model, model, icon.door),
                "corners": icon.corners,
                "assumed": bool(icon.lobby) and model.assumed(icon.door),
                "text": hover.icon_text(model, icon.door),
            }
            for icon in drawing.door_icons(model)
        ]
        self.lines = drawing.lines(model)
        self.edges = [line.edge for line in self.lines]
        # The links' paths are in positions()
        links = [
            {
                "a": numbers[line.node_a],
                "b": numbers[line.node_b],
                "colour": line.colour,
                "interior": line.edge.kind is EdgeKind.INTERIOR,
                "dashed": line.edge.kind in (EdgeKind.WARP, EdgeKind.INTERIOR, EdgeKind.ENTRANCE),
                "text": hover.edge_text(model, line.edge),
            }
            for line in self.lines
        ]
        linking = None
        if first_door is not None and model.rooms.node(first_door) in numbers:
            linking = {"room": numbers[model.rooms.node(first_door)], "from": model.port_offset(first_door), "text": hover.linking_text(first_door)}
        return json.dumps(
            {
                "rooms": [self._room(node) for node in self.nodes],
                "icons": icons,
                "links": links,
                "linking": linking,  # where the first door of a link in progress is. None if no link is in progress
                "playerHead": None if head is None else base64.b64encode(head).decode(),
                "background": DUNGEON_BACKGROUNDS.get(self.map.name, style.BACKGROUND),
                "fadedLink": style.EDGE_FADED,
                "linkingColour": style.DOOR_SELECTED,
                "thumb": THUMB,
                "supertile": SUPERTILE,
                "worldPictures": world_paths(self.tracker.overworld.model.is_inverted),
                "doorRadius": style.DOOR_RADIUS,
                "checkSize": CHECK_SIZE,
                "countSize": drawing.COUNT_SIZE,
            }
        )

    def _room(self, node: Node) -> dict:
        model, settings = self.model, self.tracker.settings
        doors = [
            {
                "name": dot.door,
                "x": dot.x,
                "y": dot.y,
                **dataclasses.asdict(drawing.door_look(model, dot.door, dot.door == self.map.selected_door)),
                "text": hover.door_text(model, dot.door),
            }
            for dot in model.door_dots(node)
        ]
        look = drawing.room_look(model, node)
        door_outside = look.way_in and overworld.door_outside_preview(self.tracker.overworld.model, look.way_in)
        return {
            "picture": None if look.plain else room_path(node.tile, look.trimmed),
            "plain": look.plain,
            # For an entrance's node: the square to draw in it, as overworld.preview_in_world_file gives it, or None
            "doorOutside": door_outside and overworld.preview_in_world_file(door_outside),
            "pieces": sorted(model.pieces(node), key=lambda piece: (piece[1], piece[0])),
            "colour": look.colour,
            "pale": look.pale,
            "hidden": look.hidden,
            "compact": node in model.compact,
            "title": look.title,
            "text": hover.node_text(model, node),
            "pinned": node in model.fixed,
            "keptExpanded": node in model.kept_expanded,
            "checks": [self._check(check) for check in model.check_spots(node)] if settings["show_checks"] else [],
            "doors": doors,
            "plates": self._plates(node),
            "counts": [
                {
                    "count": len(count.drops),
                    "picture": picture_path(drawing.COUNT_PICTURES[count.kind]),
                    "x": count.x,
                    "y": count.y,
                    "text": hover.count_text(count),
                }
                for count in self.map.counts(node)
            ],
        }

    def _check(self, check: CheckSpot) -> dict:
        look = drawing.check_style(self.model, check.name)
        return {
            "name": check.name,
            "x": check.x,
            "y": check.y,
            "fill": look.fill,
            "edge": look.outline,
            "picture": picture_path(drawing.check_picture(check.kind)),
            "pictureHeight": drawing.check_picture_height(check.kind),
            "pictureOpacity": drawing.COLLECTED_OPACITY if check.name in self.tracker.progress.collected else 1,
            "text": hover.check_text(self.model.progress, check.name),
        }

    def _plates(self, node: Node) -> list[dict]:
        """The plates on a node: its bosses and its kill room enemies."""
        model, plates = self.model, []
        for boss in model.boss_spots(node):
            fill, edge = drawing.boss_plate(model, boss)
            plates.append(
                {
                    "boss": boss.tile,
                    "text": hover.boss_text(model.progress, boss),
                    "x": boss.x,
                    "y": boss.y,
                    "size": drawing.BOSS_SIZE,
                    "fill": fill,
                    "edge": edge,
                    "picture": picture_path(drawing.boss_picture(boss)),
                    "pictureOpacity": drawing.boss_picture_opacity(model.progress, boss),
                    "unpicked": not boss.boss,
                }
            )
        for enemy in model.enemy_spots(node):
            fill, edge = drawing.enemy_plate(model, enemy)
            plates.append(
                {
                    "enemy": [enemy.room, enemy.number],
                    "text": hover.enemy_text(enemy),
                    "x": enemy.x,
                    "y": enemy.y,
                    "size": ENEMY_SIZE,
                    "fill": fill,
                    "edge": edge,
                    "picture": picture_path(drawing.enemy_picture(enemy)),
                }
            )
        return plates

    def positions(self) -> str:
        """As JSON: the position of each of scene()'s rooms, the link paths, the player as [x, y, room number], and the
        repulsion shapes if show_repulsion is on."""
        model, player = self.model, None
        marker = drawing.player_at(model, self.nodes)
        if marker is not None:
            assert model.player is not None
            player = [*marker, self.nodes.index(model.player.node)]
        pushes = [dataclasses.asdict(shape) for shape in model.repulsion_shapes()] if self.tracker.settings["show_repulsion"] else []
        links = [dataclasses.asdict(drawing.curve(line, model.pos)) for line in self.lines]
        return json.dumps({"rooms": [model.pos[node] for node in self.nodes], "player": player, "pushes": pushes, "links": links})

    def fit(self, width: float, height: float) -> str:
        """As JSON: the camera that fits the shown map in a view of width x height pixels."""
        return json.dumps(view.fit(self.model.bounds(), width, height))

    def _ways_in(self, dungeon: DungeonMap, door: str) -> str:
        """As JSON: the icon picker's last row for a door of a dungeon, which is the choices from DungeonMap.ways_in.
        An entrance that is already on the map is marked taken."""
        taken = dungeon.entrances_taken()
        return json.dumps([icon_choice(name, 0, column, name in taken) for name, column in dungeon.ways_in(door).items()])

    # ------------------------------------------------------------ the mouse, on the shown map
    # gui/Doors/mouse.py decides what each click does. page.js passes the result of its hitAt as JSON: at most one of
    # icon, door, link, boss, enemy and check, plus room if the mouse is over a room. room and link are indexes into
    # scene()'s rooms and links, so they are only valid until the next scene() call

    def _hit(self, found_json: str) -> tuple[Hit, Node | None]:
        """Convert a hit from page.js, given as JSON, to a Hit and the node of the room under the mouse, or None."""
        found = json.loads(found_json)
        node = self.nodes[found["room"]] if "room" in found else None
        if "icon" in found:
            return Hit(icon=found["icon"]), node
        if "door" in found:
            return Hit(door=found["door"]), node
        if "link" in found:
            return Hit(edge=self.edges[found["link"]]), node
        if "boss" in found:
            return Hit(node=node, boss=(found["boss"][0], found["boss"][1])), node
        if "enemy" in found:
            return Hit(node=node, enemy=(found["enemy"][0], found["enemy"][1])), node
        if "check" in found:
            return Hit(node=node, check=found["check"]), node
        return Hit(node=node), node

    def press(self, found: str) -> None:
        """Called by page.js on pointerdown. found: page.js's hit, as JSON. release() acts on the map that was shown
        when the button went down."""
        hit, room_under = self._hit(found)
        self._press = mouse.Press(self.map, hit, room_under)

    def drag(self, dx: float, dy: float) -> bool:
        """Called by page.js when the mouse moves by (dx, dy) world units with the left button down. Returns False if
        page.js should pan the view."""
        return self._press is not None and self._press.drag(dx, dy)

    async def release(self, clicked: int | None, x: float, y: float) -> str | None:
        """Called by page.js on pointerup.

        clicked: the MouseEvent.button of the click. None if the press was a drag, or if a different button ended it.
        x, y: the mouse position in world coordinates.

        Returns mouse.FIT or mouse.RELAYOUT if the user picked that menu entry, for page.js to perform."""
        press, self._press = self._press, None
        if press is None:
            return None
        await press.release(clicked == LEFT_BUTTON)
        if clicked == MIDDLE_BUTTON:
            mouse.middle_click(press.dungeon, press.hit)
        elif clicked == RIGHT_BUTTON:
            return await mouse.right_click(press.dungeon, press.hit, x, y)
        return None

    def ctrl_click(self, found: str) -> None:
        mouse.ctrl_click(self.map, *self._hit(found))

    async def double_click(self, found: str, x: float, y: float) -> None:
        await mouse.double_click(self.map, self._hit(found)[0], x, y)

    # ------------------------------------------------------------ the overworld's map
    # page.js draws it in the canvas while the overworld's tab is shown. Each method takes view: the fields of
    # overworld.View in order, in CSS pixels. A mouse position is in CSS pixels from the canvas's top left corner

    def overworld_scene(self, *view: float) -> str:
        """As JSON: everything page.js needs to draw the overworld's map. fit is where the picture is drawn: its
        scale, and its top left corner in CSS pixels from the canvas's. Every other position and size is in picture
        pixels."""
        model, head = self.tracker.overworld.model, self.tracker.player_head
        checks = [
            {
                **{"x": square.x, "y": square.y, "side": square.side, "outline": square.outline, "is_under_mouse": square.is_under_mouse},
                **{"fill": square.colours.fill, "edge": square.colours.outline},
            }
            for square in overworld.check_squares(model, self._spot_under_mouse)
        ]
        def icon_drawn(icon: overworld.MapIcon) -> dict:
            return {**dataclasses.asdict(icon), "picture": picture_path(icon.picture)}

        dots = [
            {
                "x": marker.x,
                "y": marker.y,
                "is_under_mouse": marker.is_under_mouse,
                **dataclasses.asdict(marker.look),
                "texts": [dataclasses.asdict(text) for text in marker.texts],
                "icon": None if marker.icon is None else icon_drawn(marker.icon),
            }
            for marker in overworld.markers(model, self._spot_under_mouse)
        ]
        preview = overworld.interior_preview(model, self._spot_under_mouse)
        interior_preview = None
        if preview is not None:
            room = None
            if preview.pictured_interior is not None:
                room = interior_path(preview.pictured_interior)
            elif preview.pictured_tile is not None:
                room = room_path(preview.pictured_tile)
            count_pictures = [icon_drawn(icon) for icon in preview.count_pictures]
            interior_preview = {**dataclasses.asdict(preview), "picture": room, "count_pictures": count_pictures}
        return json.dumps(
            {
                "background": style.BACKGROUND,
                "interiorPreview": interior_preview,
                "fit": dataclasses.asdict(overworld.fit(overworld.View(*view))),
                "pictureSize": [overworld.PICTURE_WIDTH, overworld.PICTURE_HEIGHT],
                "pictureWithBorder": overworld.PICTURE_WITH_BORDER,
                "fillsPastPicture": [dataclasses.asdict(fill) for fill in overworld.fills_past_picture(overworld.View(*view))],
                "worldPictures": world_paths(model.is_inverted),
                "caveLineGroups": [
                    [dataclasses.asdict(line) for line in group]
                    for group in overworld.cave_line_groups(overworld.cave_lines(model, self._spot_under_mouse))
                ],
                "checks": checks,
                "dots": dots,
                "icons": [icon_drawn(icon) for icon in overworld.map_icons(model, self._spot_under_mouse) + overworld.map_count_pictures(model, self._spot_under_mouse)],
                "counts": [dataclasses.asdict(count) for count in overworld.map_counts(model, self._spot_under_mouse)],
                "player": overworld.player_on_picture(model),
                "playerHead": None if head is None else base64.b64encode(head).decode(),
                "status": overworld.status_text(model, self._spot_under_mouse),
            }
        )

    def overworld_mouse_moved(self, x: float, y: float, *view: float) -> bool:
        """Returns True if the mouse is over another marker or square than before, or over none now: page.js then
        draws the map again."""
        return self._set_spot_under_mouse(overworld.spot_at(self.tracker.overworld.model, x, y, overworld.View(*view)))

    def overworld_mouse_left(self) -> bool:
        """The mouse left the canvas. Returns as overworld_mouse_moved does."""
        return self._set_spot_under_mouse(None)

    def _set_spot_under_mouse(self, spot: overworld.Spot | None) -> bool:
        changed = spot != self._spot_under_mouse
        self._spot_under_mouse = spot
        return changed

    async def overworld_click(self, button: int, x: float, y: float, *view: float) -> None:
        """button: the MouseEvent.button of the click."""
        spot = overworld.spot_at(self.tracker.overworld.model, x, y, overworld.View(*view))
        if button == LEFT_BUTTON:
            await self.tracker.overworld.click(spot)
        elif button == RIGHT_BUTTON:
            await self.tracker.overworld.right_click(spot)

    # ------------------------------------------------------------ the Caves tab
    # page.js draws it in the canvas while the tab is shown. Each method takes view as the overworld's do

    def caves_scene(self, *view: float) -> str:
        """As JSON: everything page.js needs to draw the Caves tab, in view pixels."""
        model = self.tracker.overworld.model
        scene = caves.scene(model, overworld.View(*view), self._cave_spot_under_mouse)
        preview = scene.outside_preview
        return json.dumps(
            {
                "background": caves.BACKGROUND,
                "boxes": [dataclasses.asdict(box) for box in scene.boxes],
                "rooms": [{**dataclasses.asdict(room), "picture": room_path(room.tile)} for room in scene.rooms],
                "names": [dataclasses.asdict(name) for name in scene.names],
                "checks": [{**dataclasses.asdict(check), "picture": check.picture and picture_path(check.picture)} for check in scene.checks],
                "doors": [dataclasses.asdict(door) for door in scene.doors],
                # surroundings: the square to draw, as overworld.preview_in_world_file gives it
                "outsidePreview": preview and {**dataclasses.asdict(preview), "surroundings": overworld.preview_in_world_file(preview.surroundings)},
                "worldPictures": world_paths(model.is_inverted),
                "status": caves.status_text(model, self._cave_spot_under_mouse),
            }
        )

    def caves_mouse_moved(self, x: float, y: float, *view: float) -> bool:
        """Returns True if the mouse is over another pot, enemy or door than before, or over none now: page.js then
        draws the tab again."""
        return self._set_cave_spot_under_mouse(caves.spot_at(self.tracker.overworld.model, x, y, overworld.View(*view)))

    def caves_mouse_left(self) -> bool:
        """The mouse left the canvas. Returns as caves_mouse_moved does."""
        return self._set_cave_spot_under_mouse(None)

    def _set_cave_spot_under_mouse(self, spot: caves.Spot | None) -> bool:
        changed = spot != self._cave_spot_under_mouse
        self._cave_spot_under_mouse = spot
        return changed

    async def caves_click(self, button: int, x: float, y: float, *view: float) -> None:
        """button: the MouseEvent.button of the click. A click marks the pot or enemy collected, and a right click
        takes that back."""
        spot = caves.spot_at(self.tracker.overworld.model, x, y, overworld.View(*view))
        if isinstance(spot, (caves.CaveCheck, caves.Drop)) and button in (LEFT_BUTTON, RIGHT_BUTTON):
            self.tracker.set_collected(spot.name, button == LEFT_BUTTON)
