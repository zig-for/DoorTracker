"""Helpers for building maps in tests, and a Tracker with a fake UI. Maps are built from the door tables, not from
tracker files."""

import argparse
import asyncio
import copy

from PySide6.QtCore import QPointF

from data.doors_data import dark_tiles, default_door_connections, ladders, open_edges, regions_to_doors, spiral_staircases, straight_staircases
from data.worlds_data import dungeon_worlds
from gui.Doors import seed_map, seed_settings
from gui.Doors.checks import checks
from gui.Doors.graph_model import GraphModel
from gui.Doors.logic import Progress
from gui.Doors.mouse import Hit
from gui.Doors.overworld import ENTRANCES
from gui.Doors.randomizer import doors_and_portals
from gui.Doors.rooms import DOORS, INTERIOR_DOORS, SPLIT, SUPERTILES, supertile
from gui.Doors.rules import check_regions
from gui.Doors.seed_drops import SeedDrops
from gui.Doors.tracker import Tracker

# After gui.Doors, which makes the randomizer importable
from ALttPDoorRandomizer.source.enemizer import Bossmizer  # noqa: E402
from ALttPDoorRandomizer.source.rom.DataTables import get_uw_enemy_table  # noqa: E402
from ALttPDoorRandomizer.Utils import snes_to_pc  # noqa: E402

OPPOSITE = {"No": "So", "So": "No", "Ea": "We", "We": "Ea"}
# The pairs of doors joined both ways in the original game
VANILLA = [*default_door_connections, *spiral_staircases, *straight_staircases, *open_edges, *ladders]


class FakeUI:
    """A UI that shows nothing. Each ask call returns the next of the answers passed to the constructor. Each picker
    or menu call returns the next of picks."""

    tracker: Tracker

    def __init__(self, *answers, picks=()):
        self.answers = list(answers)
        self.asked = []  # titles passed to ask
        self.warnings = []  # titles passed to warn
        self.save_delay = None  # the delay of the pending save_after call, or None
        self.picks = list(picks)
        self.offered = []  # for each pick: the picker's name, or the menu's entries

    async def ask(self, title, text, *answers, warning=False):
        self.asked.append(title)
        answer = self.answers.pop(0)
        assert answer in answers
        return answer

    def warn(self, title, text):
        self.warnings.append(title)

    def _pick(self, offered):
        self.offered.append(offered)
        return self.picks.pop(0)

    async def pick_icon(self, dungeon, door):
        return self._pick("icon")

    async def pick_boss(self):
        return self._pick("boss")

    async def pick_enemy(self):
        return self._pick("enemy")

    async def pick_tile(self, dungeon):
        return self._pick("tile")

    async def pick_interior(self, entrance):
        return self._pick("interior")

    async def pick_entrance_icon(self):
        return self._pick("entrance icon")

    async def menu(self, *entries, pictures=None):
        self.menu_pictures = pictures
        picked = self._pick(entries)
        assert picked is None or picked in entries
        return picked

    def select_tab(self, name):
        self.tracker.show(name)

    def save_after(self, seconds):
        self.save_delay = seconds

    def cancel_save(self):
        self.save_delay = None

    def start_task(self, work):
        return asyncio.ensure_future(work)

    def option_changed(self, name): ...
    def autosave_changed(self): ...
    def tracking_changed(self): ...
    def devices_changed(self): ...
    def map_changed(self, name): ...
    def map_replaced(self, name): ...
    def rooms_moved(self, dungeon): ...
    def player_moved(self, dungeon): ...
    def overworld_changed(self): ...
    def held_changed(self): ...
    def repaint_maps(self): ...
    def highlight_dungeon(self, dungeon): ...


class MemoryStorage(dict):
    """An in-memory Storage: name -> text."""

    def exists(self, name):
        return name in self

    def read(self, name):
        if name not in self:
            raise FileNotFoundError(name)
        return self[name]

    def write(self, name, text):
        self[name] = text

    def names(self):
        return list(self)

    def remove(self, name):
        self.pop(name, None)

    def location(self, name):
        return name


def new_tracker(storage=None, answers=(), picks=()):
    """A tracker with a FakeUI. It does not autosave until start_autosave is called."""
    ui = FakeUI(*answers, picks=picks)
    ui.tracker = Tracker(ui, MemoryStorage() if storage is None else storage, argparse.Namespace(port=0, debug=False))
    return ui.tracker


class Image:
    """Stands in for the randomizer's ROM, for its own code to write to."""

    def __init__(self):
        self.data = bytearray(0x200000)

    def write_byte(self, at, value):
        self.data[at] = value

    def write_bytes(self, at, values):
        self.data[at : at + len(values)] = bytes(values)


def a_rom(pairs, one_way=(), moved=None, bosses=None, falls=None, drops=None, sanctuary_start=None, outside=None, medallions=("Ether", "Quake")):
    """What the tracker reads of a ROM whose doors are joined in these pairs: written as the randomizer's Rom.py
    writes it. Every dungeon entrance is at its own door, but for those in moved: entrance -> the door it is at.
    sanctuary_start: the entrance a start in the sanctuary comes in by. With none, the ROM names no entrance for it.
    Every boss room has its own boss, but for those in bosses: room -> the boss the seed put there.
    Every fall has its landing written, as in a seed that shuffles them. It is the fall's own, but for those in
    falls and drops: hole that is a door, or drop from outside -> the door it lands at.
    Every door and hole outside leads to its own interior, but for those in outside: entrance -> the entrance whose
    interior it leads to.
    medallions: the one that opens Misery Mire, and the one that opens Turtle Rock."""
    doors, portals = doors_and_portals()
    named = {door.name: door for door in doors}
    rom = Image()
    image = rom.data

    # Every room's sprites, written by the randomizer's own code, with a boss changed as its Bossmizer.py does it
    sprites = get_uw_enemy_table()
    for room, boss in (bosses or {}).items():
        del sprites.room_map[room][: Bossmizer.boss_room_remove_data[room]]
        Bossmizer.boss_addition_table[boss][0](sprites.room_map[room], room)
    # The table of rooms is at 09:D62E in the game. Here the overworld's sprites are given as ending past that,
    # which has the randomizer's writer move the table and say where: as in DataTables.py's pointer_addresses
    table, ow_end = 0x09D62E, 0x09D72E
    sprites.write_sprite_data_to_rom(rom, {"ow_sprites": [ow_end, 0], "uw_sprites": [0x09D92E, None, table, seed_map.SPRITE_TABLE_AT]})

    for a, b in [*pairs, *((b, a) for a, b in pairs), *one_way]:
        data = named[b].getTarget(named[a])
        image[named[a].getAddress() : named[a].getAddress() + len(data)] = bytes(data)
    for portal in portals:
        if moved and portal.name in moved:
            portal = copy.copy(portal)
            portal.door = named[moved[portal.name]]
        image[seed_map.ENTRANCE_ROOMS + portal.ent_offset * 2] = portal.current_room()
        at = seed_map.ENTRANCE_SCROLLS + portal.ent_offset * 2
        image[at : at + 2] = bytes(portal.scroll_x())
        if portal.name == sanctuary_start:
            image[seed_map.SANCTUARY_START_ENTRANCE] = portal.ent_offset

    landing_at = {door: landing for landing, door in seed_map.LANDING_DOORS.items()}
    for hole, (row, own_landing) in seed_map.HOLE_LANDINGS.items():
        landing = landing_at[falls[hole]] if falls and hole in falls else own_landing
        rom.write_bytes(snes_to_pc(seed_map.LANDING_ROWS_AT) + row * seed_map.LANDING_ROW_SIZE, b"".join(word.to_bytes(2, "little") for word in landing))
    for drop, (number, own_landing) in seed_map.DROP_LANDINGS.items():
        landing = landing_at[drops[drop]] if drops and drop in drops else own_landing
        for table, word in zip(seed_map.DROP_READS.values(), landing):
            rom.write_bytes(table + number * 2, word.to_bytes(2, "little"))
    for entrance in ENTRANCES:
        interior = ENTRANCES[(outside or {}).get(entrance, entrance)].own_interior
        if entrance in seed_map.OUTSIDE_DOOR_NUMBERS:
            rom.write_byte(seed_map.OUTSIDE_DOOR_INTERIORS + seed_map.OUTSIDE_DOOR_NUMBERS[entrance], interior)
        else:
            rom.write_byte(seed_map.OUTSIDE_HOLE_ADDRESSES[entrance], interior)
    for address, medallion in zip(seed_map.MEDALLION_ADDRESSES.values(), medallions, strict=True):
        rom.write_byte(address, seed_settings.MEDALLIONS.index(medallion))
    return read_of(image, seed_map.READS)


def read_of(image, reads):
    """What the tracker reads of a ROM's image, by name, starting from seed_map.READS or DROP_CHECK_READS: what is
    read first says where some of the rest is."""
    memory = {}
    while reads:
        memory |= {name: bytes(image[address : address + size]) for name, (address, size) in reads.items()}
        reads = seed_map.next_reads(memory)
    return memory


def rom_reads(memory):
    """Where each part of a_rom's result was read from: name -> (address, length)."""
    found, reads = {}, seed_map.READS
    while reads:
        found |= reads
        reads = seed_map.next_reads({name: memory[name] for name in found})
    return found


def new_model(tab="Turtle_Rock", **flags):
    settings = {
        **seed_settings.DEFAULTS,
        "hide_single_route_tiles": False,
        "prefer_fill_map": False,
        "trim_rooms": True,
        "split_rooms": True,
        "show_checks": True,
        "hide_cleared": False,
        # A boss room's boss is not known until it is picked
        "boss_shuffle": True,
    }
    settings.update(flags)
    progress = Progress()
    return GraphModel(dungeon_worlds[tab], settings, progress, SeedDrops(settings, progress))


def square_of(model, name):
    """The square drawn for a check on a map, with its node: (node, CheckSpot)."""
    return next((node, spot) for node in model.nodes() for spot in model.checks_drawn(node) if spot.name == name)


def square_hit(model, name):
    """What the mouse is on when it is on a check's square."""
    node, spot = square_of(model, name)
    return Hit(node=node, square=spot)


def hold(model, items):
    """Make these the items the player holds."""
    model.progress.items = items
    model.held_changed()


def model_leading_to(name, tab):
    """A map of a check's supertile, with an entrance on a door of the region the check is in."""
    model = new_model(tab)
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.add_lobby_door(next(door for door in regions_to_doors[check_regions[name]] if door in DOORS), tab)
    model.update()
    return model


class At:
    """Stands in for a mouse event at a point of the viewport."""

    def __init__(self, point):
        self.point = point

    def position(self):
        return QPointF(self.point)


def parts_shown(model, tile):
    return sorted(node.part for node in model.nodes() if node.tile == tile)


def point_in(model, tile, part):
    """A player position, 0..512, that the model places in this part of a split supertile."""
    for left, top, right, bottom in supertile(tile).areas[part]:
        x, y = (left + right) / 2, (top + bottom) / 2
        if model.player_node(tile, x, y).part == part:
            return x, y
    raise AssertionError(f"no point found in part {part} of {tile}")


def open_doors(model, tile):
    """Doors of a supertile that can take a link: not interior, not linked, not an entrance."""
    return [
        name
        for name in supertile(tile).doors
        if name not in INTERIOR_DOORS and not model.has_target(name) and name not in model.lobby_door_names()
    ]


def next_link(model: GraphModel) -> tuple[str, str]:
    """(door on the map, facing door of a supertile not on the map).

    The new supertile is lit and unsplit, and the one with the most doorways, so the map can keep growing.
    """

    def doorways(tile):
        return [d for d in open_doors(model, tile) if DOORS[d].facing in OPPOSITE]

    most, link = 0, None
    for tile in list(model.tiles):
        for door in doorways(tile):
            wanted = OPPOSITE[DOORS[door].facing or ""]
            for other in sorted(SUPERTILES):
                if other in model.tiles or other in dark_tiles or SPLIT.part_count(other) > 1:
                    continue
                for candidate in doorways(other):
                    if DOORS[candidate].facing == wanted:
                        if len(doorways(other)) > most:
                            most, link = len(doorways(other)), (door, candidate)
                        break
    if link is None:
        raise AssertionError("nothing left to link onto the map")
    return link


def grow(model, rooms):
    """Link new supertiles onto the map through facing doorways until it has this many more."""
    for _ in range(rooms):
        model.add_link(*next_link(model))
    return model


def positions(model):
    return {node: tuple(xy) for node, xy in model.pos.items()}


def joined_doors(model):
    return sorted((link.door, link.linked_door) for link in model.blocks.joined)
