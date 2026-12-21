"""Tests web/page.py outside a browser, with fake js and pyodide modules."""

import asyncio
import importlib
import json
import sys
import types
from pathlib import Path

import pytest

from gui.Doors import caves, mouse, overworld
from gui.Doors.choices import CLEAR
from gui.Doors.graph_model import Player
from gui.Doors.view import View
from support import open_doors

WEB = Path(__file__).resolve().parent.parent / "web"
TAB = "Hyrule_Castle"


class JsException(Exception):
    pass


class JsPage:
    """A fake of the functions page.js exposes to page.py. Records each call in calls. Each showMenu or pickInterior
    call returns the next value of picks, which the test sets."""

    def __init__(self):
        self.calls = []  # (name, arguments)
        self.picks = []

    def __getattr__(self, name):
        def called(*arguments):
            self.calls.append((name, arguments))

        return called

    def names(self):
        return [name for name, _arguments in self.calls]

    async def showMenu(self, entries, pictures):
        self.calls.append(("showMenu", json.loads(entries)))
        return self.picks.pop(0)

    async def pickInterior(self, entrance, groups, picture_side, clear):
        self.calls.append(("pickInterior", (entrance, json.loads(groups))))
        return self.picks.pop(0)

    async def pickEntranceIcon(self, clear):
        return self.picks.pop(0)


class LocalStorage(dict):
    blocked = False

    def getItem(self, name):
        if self.blocked:
            raise JsException("The operation is insecure.")
        return self.get(name)

    def setItem(self, name, text):
        self[name] = text

    def removeItem(self, name):
        self.pop(name, None)

    def key(self, number):
        return list(self)[number]

    @property
    def length(self):
        return len(self)


@pytest.fixture
def browser(monkeypatch):
    """Installs fake js and pyodide modules. Yields the fake js."""
    canvas = types.SimpleNamespace(clientWidth=800, clientHeight=600)
    document = types.SimpleNamespace(getElementById=lambda name: canvas)
    # "from js import page" works for any object in sys.modules that has the attribute
    js = types.SimpleNamespace(page=JsPage(), localStorage=LocalStorage(), document=document)
    ffi = types.SimpleNamespace(JsException=JsException)
    for name, module in {"js": js, "pyodide": types.SimpleNamespace(ffi=ffi), "pyodide.ffi": ffi}.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.syspath_prepend(str(WEB))
    # Make each test import page again, so that it binds to this test's js. pictures is web/pictures.py
    for name in ("page", "pictures"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield js
    for name in ("page", "pictures"):
        sys.modules.pop(name, None)


@pytest.fixture
def page(browser):
    page = importlib.import_module("page").Page()
    page.tracker.show(TAB)
    return page


def test_what_the_page_is_given_to_draw_is_whole(page):
    contents, scene, positions = json.loads(page.contents()), json.loads(page.scene()), json.loads(page.positions())
    assert TAB in contents["dungeons"] and json.loads(page.held())["slots"]
    assert scene["rooms"] and len(positions["rooms"]) == len(scene["rooms"])
    assert scene["links"] and len(positions["links"]) == len(scene["links"])
    # Every picture is in a folder that web/build.py writes
    folders = {"rooms", "icons", "items", "bosses", "enemies"}
    # The node of an entrance has no picture
    pictures = [room["picture"] for room in scene["rooms"] if not room["plain"]] + [choice["picture"] for choice in contents["bosses"]]
    assert {picture.split("/")[0] for picture in pictures} <= folders


def test_a_click_goes_to_what_page_js_found_under_the_mouse(page, browser):
    json.loads(page.scene())
    node = page.nodes[0]
    door = open_doors(page.model, node.tile)[0]
    page.press(json.dumps({"door": door, "room": 0}))
    asyncio.run(page.release(0, 0.0, 0.0))
    assert page.map.selected_door == door

    # A right click on a room opens its menu and performs the pick
    browser.page.picks = [mouse.PIN]
    page.press(json.dumps({"room": 0}))
    assert asyncio.run(page.release(2, 0.0, 0.0)) is None
    (menu,) = [entries for name, entries in browser.page.calls if name == "showMenu"]
    assert mouse.PIN in menu and node in page.model.fixed
    # FIT is returned for page.js to perform
    browser.page.picks = [mouse.FIT]
    page.press(json.dumps({}))
    assert asyncio.run(page.release(2, 0.0, 0.0)) == mouse.FIT


def test_a_dragged_room_moves_and_a_dragged_background_does_not(page):
    json.loads(page.scene())
    node = page.nodes[0]
    before = list(page.model.pos[node])
    page.press(json.dumps({"room": 0}))
    assert page.drag(30.0, 0.0)
    asyncio.run(page.release(None, 0.0, 0.0))
    assert page.model.pos[node][0] == pytest.approx(before[0] + 30)
    page.press(json.dumps({}))
    assert not page.drag(30.0, 0.0)


def test_the_view_is_moved_to_follow_the_player(page, browser):
    page.tracker.set_option("follow_player", True)
    json.loads(page.scene())
    node = page.nodes[0]
    x, y = page.model.pos[node]
    page.map.move_camera(x + 2000, y, 1.0)
    page.model.player = Player(node, 256, 256)
    page.player_moved(TAB)
    assert browser.page.calls[-1] == ("cameraMoved", (TAB, x, y, 1.0))


def test_the_caves_tab_is_given_its_rooms_in_frames_and_a_click_on_a_check_collects_it(page, browser):
    page.tracker.show(caves.TAB)
    json.loads(page.fit(1280.0, 800.0, 0.0, 0.0, 0.0, 0.0))
    scene, positions = json.loads(page.scene()), json.loads(page.positions())
    assert scene["rooms"] and len(positions["rooms"]) == len(scene["rooms"]) and positions["frames"]
    number, check = next((number, check) for number, room in enumerate(scene["rooms"]) for check in room["squares"])
    page.press(json.dumps({"room": number, "check": check["name"]}))
    asyncio.run(page.release(0, 0.0, 0.0))
    assert check["name"] in page.tracker.progress.collected
    # A right click off a check offers only to fit the map
    browser.page.picks = [mouse.FIT]
    page.press(json.dumps({}))
    assert asyncio.run(page.release(2, 0.0, 0.0)) == mouse.FIT
    assert [entries for name, entries in browser.page.calls if name == "showMenu"] == [[mouse.FIT]]


def test_the_overworld_is_drawn_to_fit_the_canvas_and_its_clicks_go_to_the_marker_under_the_mouse(page, browser):
    canvas = (800.0, 600.0, 0.0, 0.0, 0.0, 0.0)  # with no panel over it
    page.tracker.set_option("entrance_shuffle", "crossed")
    page.tracker.set_option("shuffle_links_house", True)
    page.tracker.show(overworld.TAB)
    view = json.loads(page.overworld_scene(*canvas))
    # The whole picture with a margin on each side, in the middle
    scale = 800 / (overworld.PICTURE_WIDTH + 2 * overworld.FIT_MARGIN)
    left, top = overworld.FIT_MARGIN * scale, (600 - overworld.PICTURE_HEIGHT * scale) / 2
    assert view["fit"] == pytest.approx({"scale": scale, "left": left, "top": top})
    assert view["pictureSize"] == [overworld.PICTURE_WIDTH, overworld.PICTURE_HEIGHT]
    assert len(view["dots"]) == len(overworld.ENTRANCES) and all(0 <= dot["y"] <= overworld.PICTURE_HEIGHT for dot in view["dots"])
    assert len(view["checks"]) == len(overworld.CHECKS)

    def view_point_of(name):
        spot = overworld.ENTRANCES.get(name) or overworld.CHECKS[name]
        return overworld.fit(View(*canvas)).view_point(*overworld.spot_picture_point(spot))

    # A click on a check's square collects it, and the page is told to draw again
    asyncio.run(page.overworld_click(0, *view_point_of("Maze Race"), *canvas))
    assert page.tracker.progress.collected == {"Maze Race"} and browser.page.calls[-1][0] == "mapChanged"

    # The marker under the mouse is drawn larger, and named in the status line
    assert page.overworld_mouse_moved(*view_point_of("Kakariko Shop"), *canvas)
    assert not page.overworld_mouse_moved(*view_point_of("Kakariko Shop"), *canvas)
    hovered = json.loads(page.overworld_scene(*canvas))
    assert hovered["status"] == "Kakariko Shop"
    assert sum(dot["radius"] for dot in hovered["dots"]) > sum(dot["radius"] for dot in view["dots"])
    assert page.overworld_mouse_left() and json.loads(page.overworld_scene(*canvas))["status"] == ""

    # A click on an entrance opens the picker for what it leads to, and records the pick
    browser.page.picks = ["Blinds Hideout"]
    asyncio.run(page.overworld_click(0, *view_point_of("Kakariko Shop"), *canvas))
    (entrance, (dungeons, kinds, *pictured_groups)) = [arguments for name, arguments in browser.page.calls if name == "pickInterior"][0]
    pictured = [choice for group in pictured_groups for choice in group["choices"]]
    assert entrance == "Kakariko Shop" and [group["heading"] for group in pictured_groups] == ["Indoors", "Caves", "Other"]
    castle_east = {"value": "Hyrule Castle Entrance (East)", "title": "Hyrule Castle Entrance (East)", "row": 0, "column": 0, "text": "HC\nE", "faint": False}
    assert castle_east in dungeons
    assert [choice["text"] for choice in kinds] == list(overworld.KINDS)
    # A cave or a house has the picture of its room, and its name
    (blinds_hideout,) = [choice for choice in pictured if choice["value"] == "Blinds Hideout"]
    assert blinds_hideout["picture"] == "interiors/Blinds Hideout.webp" and blinds_hideout["text"] == "Blinds Hideout"
    assert not any("picture" in choice for choice in (*dungeons, *kinds))
    assert page.tracker.overworld.model.found == {"Kakariko Shop": "Blinds Hideout"}
    # The picker for another entrance has what was picked as faint, and nothing else
    browser.page.picks = [""]
    asyncio.run(page.overworld_click(0, *view_point_of("Lumberjack House"), *canvas))
    (_, (dungeons, kinds, *pictured_groups)) = [arguments for name, arguments in browser.page.calls if name == "pickInterior"][-1]
    offered = [*dungeons, *kinds, *(choice for group in pictured_groups for choice in group["choices"])]
    assert [choice["value"] for choice in offered if choice["faint"]] == ["Blinds Hideout"]
    assert "overworldChanged" in browser.page.names()
    # A right click on an entrance opens the picker for its icon, and records the pick
    browser.page.picks = ["Hammer"]
    asyncio.run(page.overworld_click(2, *view_point_of("Kakariko Shop"), *canvas))
    assert page.tracker.overworld.model.icons == {"Kakariko Shop": "Hammer"}
    # The picker's Clear button gives what the page passed for it
    browser.page.picks = [CLEAR]
    asyncio.run(page.overworld_click(0, *view_point_of("Kakariko Shop"), *canvas))
    assert page.tracker.overworld.model.found == {}


def test_a_browser_that_blocks_storage_gets_a_warning_and_a_page_that_works(browser):
    browser.localStorage.blocked = True
    page = importlib.import_module("page").Page()
    assert "warn" in browser.page.names()
    page.tracker.set_option("labels", False)
    assert page.tracker.storage.names() and not browser.localStorage
