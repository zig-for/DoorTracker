"""The door randomizer, the ALttPDoorRandomizer submodule, which the tracker takes its checks and rules from.

Import this before importing anything from ALttPDoorRandomizer.
"""

import ast
import inspect
import sys
import textwrap
import types
from functools import cache
from pathlib import Path

import yaml

FOLDER = Path(__file__).resolve().parent.parent.parent / "ALttPDoorRandomizer"
if not (FOLDER / "Rules.py").exists():
    raise FileNotFoundError(f"The door randomizer is not in {FOLDER}: run  git submodule update --init")

# This copy of the randomizer imports Archipelago's Utils by bare name, for the function it reads its YAML with
_utils = types.ModuleType("Utils")
setattr(_utils, "parse_yaml", yaml.safe_load)
sys.modules.setdefault("Utils", _utils)
# Its client, MultiClient.py, imports three packages to talk to a server. The tracker only takes tables from it,
# so an empty module stands in for each that is not installed
for _name in ("aioconsole", "colorama", "websockets"):
    sys.modules.setdefault(_name, types.ModuleType(_name))


def syntax(thing: types.FunctionType | type) -> ast.FunctionDef | ast.ClassDef:
    """One of its functions or classes as written: its syntax tree, for what running it would not give."""
    (definition,) = ast.parse(textwrap.dedent(inspect.getsource(thing))).body
    assert isinstance(definition, ast.FunctionDef | ast.ClassDef)
    return definition


class _BitsJoined(ast.NodeTransformer):
    """Replaces each "a | b" of two whole numbers by the number it comes to. ast.literal_eval reads no operators."""

    def visit_BinOp(self, node: ast.BinOp) -> ast.expr:
        self.generic_visit(node)
        left, right = node.left, node.right
        if isinstance(node.op, ast.BitOr) and isinstance(left, ast.Constant) and isinstance(right, ast.Constant):
            if isinstance(left.value, int) and isinstance(right.value, int):
                return ast.copy_location(ast.Constant(left.value | right.value), node)
        return node


def tables_in(function: types.FunctionType, *wanted: str) -> list:
    """The lists and dicts one of its functions assigns to these names. They are the function's own, made and
    dropped each time it runs, so they are read from how it is written."""
    found = []
    for target in wanted:
        places = [
            node
            for node in ast.walk(syntax(function))
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id == target
        ]
        if len(places) != 1:
            raise LookupError(f"{function.__qualname__} assigns {target} in {len(places)} places")
        found.append(ast.literal_eval(_BitsJoined().visit(places[0].value)))
    return found


class _World:
    """As much of the randomizer's world as building its regions and its doors asks of one."""

    def __init__(self, inverted: bool = False) -> None:
        self.inverted = inverted
        self.mode = {1: "inverted" if inverted else "open"}  # the regions come out the same in standard mode
        self.regions: list = []
        self.doors: list = []
        self.dungeon_portals: dict[int, list] = {1: []}
        self.paired_doors: dict[int, list] = {}
        self.precollected_items: list = []
        self.intensity = {1: 3}
        self.shuffle = {1: "vanilla"}
        self._portal_cache: dict = {}
        self._doors: dict[str, object] = {}
        self.owedges: list = []
        self.customitemarray: dict = {}  # no item pool of the seed's own, so the flute is in it

    def initialize_regions(self) -> None:
        pass

    def initialize_owedges(self, edges: list) -> None:
        pass

    def get_owedge(self, name: str, player: int):
        return next(edge for edge in self.owedges if edge.name == name)

    def get_region(self, name: str, player: int):
        return next(region for region in self.regions if region.name == name)

    def initialize_doors(self, doors: list) -> None:
        self._doors.update({door.name: door for door in doors})

    def get_door(self, name: str, player: int):
        return self._doors[name]

    def check_for_entrance(self, name: str, player: int) -> None:
        return None  # the doors are not tied to the regions' ways out: the tracker goes by their names

    def get_entrance(self, name: str, player: int):
        return next(way_out for region in self.regions for way_out in region.exits if way_out.name == name)

    # An inverted seed has every area of its overworld swapped, and no other seed the tracker knows has any

    def is_dark_chapel_start(self, player: int) -> bool:
        return self.inverted

    def is_tile_swapped(self, area: int, player: int) -> bool:
        return self.inverted


@cache
def _regions(inverted: bool) -> tuple:
    """Every region of the randomizer, built by its own code, for a seed that is inverted or is not. Each has a name
    and a type, and its exits and locations have names.

    The exits for using the mirror and for playing the flute are not made with the regions: the randomizer adds them
    as it lays out the overworld. They are added here by the same functions, and the pyramid's two entrances are put
    in the region the seed has them in. Each of the added exits is connected to the region it leads to, and a
    mirror's has its rule. No other exit is connected."""
    from ALttPDoorRandomizer import OverworldShuffle, Regions
    from ALttPDoorRandomizer.source.overworld import EntranceShuffle2, FluteShuffle

    world = _World(inverted)
    Regions.create_regions(world, 1)
    Regions.create_dungeon_regions(world, 1)
    EntranceShuffle2.relocate_pyramid_entrances(world, 1)
    OverworldShuffle.create_dynamic_mirror_exits(world, 1)
    FluteShuffle.create_dynamic_flute_exits(world, 1)
    return tuple(world.regions)


@cache
def _regions_by_name(inverted: bool) -> dict:
    return {region.name: region for region in _regions(inverted)}


def regions_by_name(inverted: bool = False) -> dict:
    """Every region of the randomizer, by its name, for a seed that is inverted or is not. Not to be changed."""
    return _regions_by_name(inverted)


@cache
def overworld_edges() -> tuple:
    """The randomizer's edges of the overworld's screens, built by its own code. Each is an exit of a region, by
    the same name, and has a terrain: land or water."""
    from ALttPDoorRandomizer import OWEdges

    world = _World()
    OWEdges.create_owedges(world, 1)
    return tuple(world.owedges)


@cache
def dungeon_regions() -> tuple:
    """The randomizer's dungeon regions. One of them is not made with the others: where the drop into the sewers
    lands."""
    from ALttPDoorRandomizer.BaseClasses import RegionType

    return tuple(region for region in _regions(False) if region.type == RegionType.Dungeon)


@cache
def cave_regions() -> tuple:
    """The randomizer's regions inside caves and houses."""
    from ALttPDoorRandomizer.BaseClasses import RegionType

    return tuple(region for region in _regions(False) if region.type == RegionType.Cave)


@cache
def doors_and_portals() -> tuple[tuple, tuple]:
    """The randomizer's doors and its dungeon entrances, built by its own code, as they are before a seed moves
    anything. A door knows where its link is kept in a ROM; an entrance has a name, its door, and its number."""
    from ALttPDoorRandomizer import Doors

    world = _World()
    Doors.create_doors(world, 1)
    return tuple(world.doors), tuple(world.dungeon_portals[1])


def dungeon_name(tab: str) -> str:
    """The randomizer's name for a dungeon, from the tracker's name for its tab."""
    return "Agahnims Tower" if tab == "Castle_Tower" else tab.replace("_", " ")
