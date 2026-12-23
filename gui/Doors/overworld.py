"""The overworld map: the entrances on the overworld, which interior each one leads to in the seed being played, and
the checks that are on the overworld itself.

An entrance is a door or a hole on the overworld, named as in the randomizer. An interior is what an entrance leads
to: a cave, a house or a dungeon entrance. The game identifies each interior by a number, its entrance id. In the
original game each entrance leads to its own interior. A seed with entrance shuffle has other interiors behind some
entrances or all of them, by its type (gui/Doors/entrance_shuffle.py), and the tracker records which one when the
player enters such an entrance or when the user sets it by hand.

Positions are in game pixels within one world. A world is WORLD_SIDE pixels wide and tall. The overworld picture has
the light world on the left and the dark world on the right. What is drawn on it is placed and sized in picture
pixels, of which each world is PICTURE_WORLD_SIDE wide and tall. The picture's file can have more pixels than that:
it is drawn PICTURE_WIDTH by PICTURE_HEIGHT whatever its size (gui/Doors/pictures.py has it).
"""

import dataclasses
import itertools
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from data.interior_rooms import interior_doors, interior_rooms
from data.new_location_data import darkworld_coordinates, darkworld_items, lightworld_coordinates, lightworld_items
from gui.Doors import drawing, entrance_shuffle, hover, overworld_reach, seed_settings, style
from gui.Doors.checks import CAVE_DROPS, DROPS_BY_NAME, Drop, is_check_drawn
from gui.Doors.door_icons import ICON_ROWS
from gui.Doors.entrance_shuffle import INVERTED_STARTING_HOUSE, INVERTED_SWAP, STARTING_HOUSE, UNSHUFFLED_TARGETS
from gui.Doors.drawing import DoorLook
from gui.Doors.graph_model import CheckCounts
from gui.Doors.items import BLOCKED_CHEST_PICTURE, CHEST_PICTURE, DOOR_PICTURE, PICTURE_NAMES, UNKNOWN_MEDALLION_PICTURE
from gui.Doors.logic import BEAT_AGAHNIM, GANONS_TOWER_CRYSTALS, MIRE_MEDALLION, PRIZES, TURTLE_ROCK_MEDALLION, Progress, holds
from gui.Doors.options import CAVE_LINES_NEVER, CAVE_LINES_ON_HOVER
from gui.Doors.randomizer import cave_regions, doors_and_portals, tables_in
from gui.Doors.room_map import CHECK_SIZE, CheckState, DoorOutside, DoorState
from gui.Doors.rooms import MIRROR_ROUTE, MIRROR_ROUTE_ENTRANCE, ORIGINAL_LOBBIES, SANCTUARY_ENTRANCE, WAY_IN_TEXTS
from gui.Doors.seed_drops import SeedDrops
from gui.Doors.seed_map import DROP_LANDINGS
from gui.Doors.seed_settings import MEDALLION_CHOICES, MEDALLIONS, UNKNOWN_MEDALLION
from gui.Doors.view import View

from ALttPDoorRandomizer.MultiClient import location_table_misc, location_table_npc, location_table_ow, location_table_uw  # noqa: E402
from ALttPDoorRandomizer.source.overworld import EntranceShuffle2  # noqa: E402
from ALttPDoorRandomizer.source.overworld.EntranceData import door_addresses, ow_prize_table, pyramid_data_name  # noqa: E402

TAB = "Overworld"  # the name of the overworld's tab, and the overworld map's key in a tracker file
WORLD_SIDE = 4096
PICTURE_WORLD_SIDE = 512
PICTURE_WIDTH, PICTURE_HEIGHT = PICTURE_WORLD_SIDE * 2, PICTURE_WORLD_SIDE
GAME_PIXELS_PER_PICTURE_PIXEL = WORLD_SIDE // PICTURE_WORLD_SIDE
FIRST_DARK_WORLD_AREA = 0x40  # overworld area numbers from this one up are in the dark world
# A world is AREAS_ACROSS areas each way, numbered by row, and an area is AREA_SIDE game pixels each way. A screen is
# one area, or four: LARGE_SCREENS has the top left area of each of those, which are the same in both worlds. They
# are the randomizer's large_screen_ids (Rom.py), which is inside a function
AREAS_ACROSS, AREA_SIDE = 8, 512
LARGE_SCREENS = (0x00, 0x03, 0x05, 0x18, 0x1B, 0x1E, 0x30, 0x35)
# The player entered an entrance if they were within this many game pixels of its position when they went inside.
# A door's position is at most 40 pixels from its door tile, and the two closest doors are 48 pixels apart
ENTRANCE_REACH = 64
# The sizes below are in picture pixels. The markers and squares are drawn scaled with the picture, as a dungeon's map
# is drawn scaled by its zoom, and they have the sizes of a dungeon map's dots and squares in its world units

# A click within this distance of the centre of an entrance's marker or of a check's square is a click on it
CLICK_REACH = 8
# A check's square: its side, how much longer the side is while the mouse is over it, and the width of its outline
CHECK_SIDE, HOT_CHECK_GROWTH, CHECK_OUTLINE = CHECK_SIZE, 4, 1.5
# The checks of a cave or house are drawn as a group above its entrance: rows of squares side by side, as a kill
# room's enemies are on a dungeon's map. How far the centre line of the lowest row is above the entrance's position
CHECK_ROW_ABOVE_ENTRANCE = 14
# The groups that are moved from that place: entrance -> how far its group is moved right and down, in picture
# pixels. The Waterfall Fairy's would cover Paradox Cave's, so it is drawn under its entrance
CHECK_GROUP_OFFSETS = {
    "Waterfall of Wishing": (0, 2 * CHECK_ROW_ABOVE_ENTRANCE),
    "Paradox Cave (Bottom)": (CHECK_SIDE, 0),
    # Its back entrance's marker is at the left of its lowest row
    "Hookshot Cave": (-5, -12),
    # In the moat right of the hole, clear of the castle's east door above the stairs
    "Hyrule Castle Secret Entrance Stairs": (64, CHECK_ROW_ABOVE_ENTRANCE),
}
MEDALLION_SIDE, LAMP_SIDE = 16, 12  # of each item's picture on the map: see MapIcon
ENTRANCE_ICON_SIDE = 11  # of the icon an entrance is marked with, or of its chest
# The circle around a dark room's lamp: its fill, how far it is from the sides of the lamp's picture, and its
# outline's width
LAMP_CIRCLE_FILL, LAMP_CIRCLE_MARGIN, LAMP_CIRCLE_OUTLINE = "black", 2, 2
# The line between two entrances of a cave: its width, and the width of the edge along each side of it
CAVE_LINE_WIDTH, CAVE_LINE_EDGE = 3, 1
# The side of the square around an entrance's door that a dungeon's map shows: see surroundings_preview. A screen of
# the game is 64 picture pixels wide
DOOR_PREVIEW_SIDE = 48
# The line of a cave that can only be walked through one way has chevrons along it that point the way. How far apart
# they are along the line, and how many straight pieces a curved line is measured in
CAVE_CHEVRON_SPACING, CAVE_LINE_CURVE_PIECES = 6, 32
CAVE_CHEVRON_WIDTH = 1  # of a chevron's strokes
CAVE_CHEVRON_HALF_ANGLE = 0.6  # between the way a chevron points and each of its two sides, in radians
# The length of each side of a chevron: its strokes reach the outside of the line's edge and no further, so that in
# the edge's colour they join it
CAVE_CHEVRON_SIDE = (CAVE_LINE_WIDTH + 2 * CAVE_LINE_EDGE - CAVE_CHEVRON_WIDTH) / 2 / math.sin(CAVE_CHEVRON_HALF_ANGLE)
# The line between the two entrances of a cave is curved if it is shorter than this, to show beside their markers. The shorter it is,
# the further its middle is from the straight line: by this share of how much shorter it is
CAVE_LINE_CURVED_BELOW, CAVE_LINE_CURVE = 48, 1.0
CAVE_LINE_WIDENED = 0.5  # how far outwards a curved line's control points are, as a share of how far aside they are

# The parts of the game's save data that hold the flags of the checks on the overworld itself. Table -> (offset in
# the save data, length in bytes). sni_tracker.py reads them along with the dungeon checks' tables. One of those, the
# "room" table, also has the flags of the checks in caves and houses
CHECK_TABLES = {
    "overworld": (0x280, 0x82),  # one byte per overworld area. Bit 0x40 is set once the area's item is collected
    "npc": (0x410, 0x2),  # one word, with a bit per item given by a character or a tablet
    "misc": (0x3C6, 0x4),
}
OVERWORLD_ITEM_COLLECTED = 0x40

# Interiors that several entrances lead to in the original game. Key: one of those entrances. Value: the interior's
# display name
SHARED_INTERIOR_NAMES = {
    "Lake Hylia Fairy": "Fairy Fountain",
    "Bonk Fairy (Light)": "Bonk Fairy",
    "Lake Hylia Shop": "Cave Shop",
    "Fortune Teller (Light)": "Fortune Teller",
    "Dark World Shop": "Dark World Shop",
}


@dataclass(frozen=True)
class Entrance:
    name: str  # the randomizer's name
    in_dark_world: bool
    x: float
    y: float
    is_hole: bool  # True: the player falls in. False: a door
    own_interior: int  # the interior it leads to in the original game


def _entrances() -> dict[str, Entrance]:
    entrances = {}
    for name, (_address, exit_data, *_unused) in door_addresses.items():
        if name not in UNSHUFFLED_TARGETS:
            continue  # the pyramid's entrances as an inverted seed has them: see _inverted_entrances
        entrance_ids = EntranceShuffle2.exit_ids[UNSHUFFLED_TARGETS[name]]
        # exit_ids has (entrance id, exit id) for an interior with a door back out, and a bare entrance id otherwise
        own_interior = entrance_ids[0] if isinstance(entrance_ids, tuple) else entrance_ids
        assert own_interior is not None, name
        if exit_data is None:
            # A hole. Its position comes from the tracker's own coordinates, which are in picture pixels
            in_dark_world = name in darkworld_coordinates
            on_picture = (darkworld_coordinates if in_dark_world else lightworld_coordinates)[name]
            x, y = on_picture["x"] * GAME_PIXELS_PER_PICTURE_PIXEL, on_picture["y"] * GAME_PIXELS_PER_PICTURE_PIXEL
        else:
            # A door. Its position is where the player stands after leaving through it
            _room, area, _tilemap_position, _scroll_y, _scroll_x, y, x, *_camera = exit_data
            in_dark_world = area >= FIRST_DARK_WORLD_AREA
        entrances[name] = Entrance(name, in_dark_world, x, y, exit_data is None, own_interior)
    return entrances


def _interior_names() -> dict[int, str]:
    entrances_by_interior: dict[int, list[str]] = {}
    for entrance in ENTRANCES.values():
        entrances_by_interior.setdefault(entrance.own_interior, []).append(entrance.name)
    names = {}
    for interior, entrances in entrances_by_interior.items():
        if len(entrances) == 1:
            names[interior] = entrances[0]
        else:
            # Raises if SHARED_INTERIOR_NAMES has no name for this interior
            (names[interior],) = [name for entrance, name in SHARED_INTERIOR_NAMES.items() if entrance in entrances]
    return names


def _inverted_entrances() -> dict[str, Entrance]:
    """ENTRANCES as an inverted seed has them: the pyramid's hole and door are on the castle, in the light world."""
    entrances = dict(ENTRANCES)
    (inverted_names,) = tables_in(pyramid_data_name, "inverted_pyramid_names")
    for name, inverted_name in inverted_names.items():
        _address, exit_data, *_unused = door_addresses[inverted_name]
        if exit_data is None:
            x, y = ow_prize_table[inverted_name]  # the hole: the randomizer's position for a picture drawn over it
        else:
            _room, _area, _tilemap_position, _scroll_y, _scroll_x, y, x, *_camera = exit_data
        entrances[name] = dataclasses.replace(ENTRANCES[name], in_dark_world=False, x=x, y=y)
    return entrances


ENTRANCES = _entrances()
assert ENTRANCES.keys() == UNSHUFFLED_TARGETS.keys()
INVERTED_ENTRANCES = _inverted_entrances()
# Whether the seed is inverted -> the entrances that are in the dark world in it
DARK_ENTRANCES = {
    is_inverted: frozenset(name for name, entrance in entrances.items() if entrance.in_dark_world)
    for is_inverted, entrances in ((False, ENTRANCES), (True, INVERTED_ENTRANCES))
}
# Interior -> its display name: the entrance that leads to it in the original game, or its SHARED_INTERIOR_NAMES name
INTERIOR_NAMES = _interior_names()
# Interior, by its name -> (its supertile's room number, the box of its room in that supertile's picture), for each one
# that the entrance picker shows by a picture
INTERIOR_ROOMS = {INTERIOR_NAMES[interior]: place for interior, place in interior_rooms.items()}
# Interior, by its name -> (its supertile's room number, where in that supertile's picture the player is put on
# coming in: x and y). An interior that many entrances lead to, as a fairy's, is listed once, by its shared name
INTERIOR_DOORS = {INTERIOR_NAMES[interior]: place for interior, place in interior_doors.items()}
# The names of the interiors that only one entrance leads to, in any seed
SINGLE_INTERIORS = set(INTERIOR_NAMES.values()) - set(SHARED_INTERIOR_NAMES.values())
# Interior, by its name -> what the randomizer connects an entrance that leads to it to: UNSHUFFLED_TARGETS, and for
# an interior that several entrances lead to, what it has for one of them. Such an interior's pots and enemies are in
# one region, which each of those has a way to
INTERIOR_TARGETS = UNSHUFFLED_TARGETS | {name: UNSHUFFLED_TARGETS[entrance] for entrance, name in SHARED_INTERIOR_NAMES.items()}
# What the user can record an entrance as leading to without saying which interior it is
DARK_ROOM = "Dark room"  # an interior the player could not see without the lamp
KINDS = ("Fairy", "Shop", "Nothing", DARK_ROOM)
OLD_KINDS = {"Dark cave": DARK_ROOM}  # the name a kind has in files from older versions -> the kind
# Every value an entrance can be recorded as leading to
LEADS_TO_NAMES = frozenset(INTERIOR_NAMES.values()) | frozenset(KINDS)
assert len(LEADS_TO_NAMES) == len(INTERIOR_NAMES) + len(KINDS), "an interior and a kind have the same name"
# The icons an entrance can be marked with, as a note beside what it leads to
ENTRANCE_ICONS = frozenset(icon for icons in ICON_ROWS for icon in icons)
assert not ENTRANCE_ICONS & LEADS_TO_NAMES, "an icon has the name of an interior or of a kind"


def _dungeon_ways_in() -> dict[str, str]:
    """Way into a dungeon, by its name on the dungeons' maps (data.doors_sprite_data.dungeon_lobbies) -> the name of
    the interior it is: an entrance that is walked in by, or a drop from outside."""
    _doors, portals = doors_and_portals()
    interiors = {portal.name: portal.ent_offset for portal in portals}
    interiors |= {drop: entrance_number for drop, (entrance_number, _landing) in DROP_LANDINGS.items()}
    return {way_in: INTERIOR_NAMES[interior] for way_in, interior in interiors.items()}


DUNGEON_WAYS_IN = _dungeon_ways_in()
# Way into a dungeon -> the randomizer's region the player is in once they have come in by it. An entrance that is
# walked in by has a region of its own, with the exit that leads back out
DUNGEON_WAY_IN_REGIONS = {
    way_in: overworld_reach.entrance_connections(interior, UNSHUFFLED_TARGETS[interior])[0][1] for way_in, interior in DUNGEON_WAYS_IN.items()
}
# The room the player is in when they start in the sanctuary: the one the mirror route's entrance is in
SANCTUARY_ROOM = overworld_reach.region_with_exit(MIRROR_ROUTE)
# In a seed that does not shuffle the lobbies, the sanctuary's entrance is on a door of that room: (the door, the
# region the player is in once they have come in by the entrance), a connection as overworld_reach.reached takes one
SANCTUARY_DOOR = (ORIGINAL_LOBBIES[SANCTUARY_ENTRANCE], DUNGEON_WAY_IN_REGIONS[SANCTUARY_ENTRANCE])
assert overworld_reach.region_with_exit(SANCTUARY_DOOR[0]) == SANCTUARY_ROOM
# The entrance of the house the player starts in, which is also the house's name as an interior. In an inverted seed
# they start in the bomb shop
assert {STARTING_HOUSE, INVERTED_STARTING_HOUSE} <= SINGLE_INTERIORS
# Whether the seed is inverted -> the interiors the game lets the player start in: the house, the sanctuary and the
# old man's house on the mountain
SANCTUARY_INTERIOR = DUNGEON_WAYS_IN[SANCTUARY_ENTRANCE]
OLD_MAN_START_INTERIOR = "Old Man House (Bottom)"
OLD_MAN_CHECK = "Old Man"  # the check the old man gives when the player brings him to his house
START_INTERIORS = {
    False: frozenset({STARTING_HOUSE, SANCTUARY_INTERIOR, OLD_MAN_START_INTERIOR}),
    True: frozenset({INVERTED_STARTING_HOUSE, "Dark Sanctuary Hint", OLD_MAN_START_INTERIOR}),
}
assert all(interiors <= SINGLE_INTERIORS for interiors in START_INTERIORS.values())
INVERTED_TARGETS = UNSHUFFLED_TARGETS | dict(zip(INVERTED_SWAP, (UNSHUFFLED_TARGETS[entrance] for entrance in reversed(INVERTED_SWAP)), strict=True))
# The two places the player starts at inside in an inverted seed have a door out only in one: region -> that exit.
# UNSHUFFLED_TARGETS has the region for each, as an interior with no way out
INVERTED_WAYS_OUT = {"Big Bomb Shop": "Big Bomb Shop Exit", "Dark Sanctuary Hint": "Dark Sanctuary Hint Exit"}
assert all(UNSHUFFLED_TARGETS[region] == region and overworld_reach.region_with_exit(way_out) == region for region, way_out in INVERTED_WAYS_OUT.items())
# Interiors the player falls into. The randomizer connects every hole to one of these and no door to any of them, so
# the interior the player entered tells whether they used a hole or a door
HOLE_INTERIORS = {entrance.own_interior for entrance in ENTRANCES.values() if entrance.is_hole}


def _interiors_by_exit_room() -> dict[int, str]:
    """Room number -> the name of the interior whose door leads outside from that room, for each cave and house that
    has an exit of its own. The game finds where the player comes out by the number of the room they leave, and no
    seed changes which room an exit is in. A cave or house without an exit of its own puts the player back at the
    entrance they came in by. The dungeons are left out: door shuffle puts their entrances in other rooms."""
    dungeon_interiors = set(DUNGEON_WAYS_IN.values())
    interiors: dict[int, str] = {}
    for name, entrance in ENTRANCES.items():
        _address, exit_data, *_unused = door_addresses[name]
        interior = INTERIOR_NAMES[entrance.own_interior]
        # exit_ids has (entrance id, exit id) for an interior with an exit of its own
        has_own_exit = isinstance(EntranceShuffle2.exit_ids[UNSHUFFLED_TARGETS[name]], tuple)
        if exit_data is None or not has_own_exit or interior in dungeon_interiors:
            continue
        exit_room = exit_data[0]
        assert exit_room not in interiors, f"{interior} and {interiors[exit_room]} both leave by room {exit_room:#x}"
        interiors[exit_room] = interior
    return interiors


INTERIORS_BY_EXIT_ROOM = _interiors_by_exit_room()


@dataclass(frozen=True)
class Check:
    """An item location that is not in a dungeon: on the overworld itself, or in a cave or a house."""

    name: str  # the randomizer's name for the location
    in_dark_world: bool
    # The check's own position if it is on the overworld itself. If it is in a cave or a house, the position of the
    # entrance that leads to it in the original game
    x: float
    y: float
    # The check is collected when mask is set in a 16-bit word of the table: the same form as a dungeon check's flag
    # (gui/Doors/checks.py)
    table: str  # one of CHECK_TABLES, or "room"
    word: int  # the word's number, counted from the table's start
    mask: int
    # A check in a cave or a house is drawn in a group of squares above its entrance (spot_picture_point), which has
    # a row for each part of the cave: see _rows_of_checks. row_length is the number of squares in the check's row,
    # and place_in_row is its place in it, counted from 0 at the left. rows_under is the number of rows of the group
    # under that row, and rows_in_group the number of all of them. row_length is 0 for a check on the overworld
    # itself, which is drawn at its own position
    place_in_row: int = 0
    row_length: int = 0
    rows_under: int = 0
    rows_in_group: int = 0
    entrance: str | None = None  # that entrance, for a check in a cave or a house


def _byte_flag(table: str, byte: int, mask: int) -> tuple[str, int, int]:
    """(table, word, mask) of a Check, for a mask in one byte of a table. The tables are read as little-endian
    words, so the mask of an odd byte is moved to the word's high byte."""
    return table, byte // 2, mask << (8 * (byte % 2))


def _check_flags() -> dict[str, tuple[str, int, int]]:
    """Location name -> (table, word, mask) of its Check, from the tables of the randomizer's client. The names
    include the dungeons' chests, which gui/Doors/checks.py shows."""
    # location_table_misc gives each flag's byte as an offset in the save data
    misc_start, _length = CHECK_TABLES["misc"]
    flags = {name: ("room", room, mask) for name, (room, mask) in location_table_uw.items()}
    flags |= {name: ("npc", 0, mask) for name, mask in location_table_npc.items()}
    flags |= {name: _byte_flag("overworld", area, OVERWORLD_ITEM_COLLECTED) for name, area in location_table_ow.items()}
    flags |= {name: _byte_flag("misc", offset - misc_start, mask) for name, (offset, mask) in location_table_misc.items()}
    return flags


# The randomizer's regions inside caves and houses, by name. A cave is made of several
CAVE_REGIONS = {region.name: region for region in cave_regions()}
_CAVE_REGION_OF_EXIT = {way_out.name: region.name for region in CAVE_REGIONS.values() for way_out in region.exits}
# The exits that lead from one region of a cave to another: exit -> the region it leads to
CONNECTIONS_INSIDE_CAVES = {
    way_out: region for way_out, region in EntranceShuffle2.mandatory_connections if way_out in _CAVE_REGION_OF_EXIT and region in CAVE_REGIONS
}


def _cave_region_entered(entrance: str) -> str | None:
    """The region of a cave or house that an entrance leads into in the original game. None for an entrance of a
    dungeon."""
    target = UNSHUFFLED_TARGETS[entrance]
    return target if target in CAVE_REGIONS else _CAVE_REGION_OF_EXIT.get(target)


def _cave_regions_walked_to(first_region: str) -> dict[str, int]:
    """The regions of a cave that the player can walk to from one of them, that one included -> how many regions
    they cross on the shortest way there. Some exits between regions go one way only. Whether the player has the
    items an exit asks for is not looked at."""
    regions_crossed = {first_region: 0}
    # In the order they are reached. The loop goes on through the regions it adds
    regions_to_leave = [first_region]
    for region in regions_to_leave:
        for way_out in CAVE_REGIONS[region].exits:
            region_led_to = CONNECTIONS_INSIDE_CAVES.get(way_out.name)
            if region_led_to is not None and region_led_to not in regions_crossed:
                regions_crossed[region_led_to] = regions_crossed[region] + 1
                regions_to_leave.append(region_led_to)
    return regions_crossed


def _entrances_of_cave_regions() -> dict[str, str]:
    """Region of a cave or house -> the entrance that what is in the region is shown at.

    A region that more than one entrance leads to has the entrance that needs the fewest regions crossed to get to
    it, and the first of those in ENTRANCES if several need the same number. The regions are in the order the
    entrances lead to them."""
    closest: dict[str, tuple[int, str]] = {}  # region -> (regions crossed, entrance)
    for entrance in ENTRANCES:
        first_region = _cave_region_entered(entrance)
        if first_region is None:
            continue
        for region, crossed in _cave_regions_walked_to(first_region).items():
            if region not in closest or crossed < closest[region][0]:
                closest[region] = (crossed, entrance)
    return {region: entrance for region, (_crossed, entrance) in closest.items()}


ENTRANCES_OF_CAVE_REGIONS = _entrances_of_cave_regions()


def regions_of_cave(entrance: str) -> frozenset[str]:
    """The regions of the cave or house that an entrance leads into in the original game: all that the player can
    walk to from it. Empty for an entrance of a dungeon."""
    first_region = _cave_region_entered(entrance)
    return frozenset() if first_region is None else frozenset(_cave_regions_walked_to(first_region))


def _locations_by_entrance() -> dict[str, list[str]]:
    """Entrance -> the locations in the cave or house it leads to in the original game, by the randomizer's names:
    those of the regions that ENTRANCES_OF_CAVE_REGIONS has at the entrance. The dungeons' entrances are not
    listed."""
    by_entrance: dict[str, list[str]] = {}
    for region, entrance in ENTRANCES_OF_CAVE_REGIONS.items():
        for location in CAVE_REGIONS[region].locations:
            by_entrance.setdefault(entrance, []).append(location.name)
    return by_entrance


# The bits of a room's word in the "room" table that are set as its chests are opened. Its other bits are for items
# that are not in a chest, such as one a character gives
CHEST_FLAGS = 0x3F0
_CAVE_REGION_OF_LOCATION = {location.name: region.name for region in CAVE_REGIONS.values() for location in region.locations}


def _rows_of_checks(locations: list[str], flags: Mapping[str, tuple[str, int, int]]) -> list[list[str]]:
    """The locations of one cave, as _locations_by_entrance lists them, in the rows they are drawn in, from the
    lowest row up.

    Each of the randomizer's regions of the cave has its own rows, as a region is a part of the cave that takes
    something to get to: the chests behind a wall to bomb, or across a gap. The region the player comes into is the
    lowest. In a region, the chests are one row, and the items that are not in a chest are a row above it."""
    rows: dict[tuple[str, bool], list[str]] = {}
    regions_in_order = list(dict.fromkeys(_CAVE_REGION_OF_LOCATION[name] for name in locations))
    for name in locations:
        table, _word, mask = flags[name]
        is_in_chest = table == "room" and bool(mask & CHEST_FLAGS)
        rows.setdefault((_CAVE_REGION_OF_LOCATION[name], is_in_chest), []).append(name)
    return [rows[part] for part in sorted(rows, key=lambda part: (regions_in_order.index(part[0]), not part[1]))]


def _checks() -> dict[str, Check]:
    flags = _check_flags()
    checks = {}
    for in_dark_world, spots in ((False, lightworld_items), (True, darkworld_items)):
        for name, spot in spots.items():
            x, y = spot["x"] * GAME_PIXELS_PER_PICTURE_PIXEL, spot["y"] * GAME_PIXELS_PER_PICTURE_PIXEL
            checks[name] = Check(name, in_dark_world, x, y, *flags[name])
    for entrance, locations in _locations_by_entrance().items():
        # Only the locations the game flags as collected: not a shop's items, and not a pot or an event. A location
        # the tracker's own data places on the overworld is already in checks
        in_group = [name for name in locations if name in flags and name not in checks]
        place = ENTRANCES[entrance]
        rows = _rows_of_checks(in_group, flags)
        for rows_under, row in enumerate(rows):
            for place_in_row, name in enumerate(row):
                in_row = (place_in_row, len(row), rows_under, len(rows))
                checks[name] = Check(name, place.in_dark_world, place.x, place.y, *flags[name], *in_row, entrance)
    return checks


CHECKS = _checks()
assert OLD_MAN_CHECK in CHECKS


def _caves_with_several_interiors() -> list[dict[str, frozenset[str]]]:
    """The caves and houses that have more than one interior: the two ends of a cave through a mountain, or where
    a hole lands and the door out of there. A dungeon is not one: its own map has its entrances.

    Each cave is its interiors' display names -> the cave's other interiors that the player can walk to from that
    one and go out by. Some caves can only be crossed one way, and a hole's interior is never walked to, as the
    player cannot go back up the hole."""
    # Two regions are in the same cave if an exit of one leads to the other
    cave_of_region = {name: {name} for name in CAVE_REGIONS}
    for way_out, region_led_to in CONNECTIONS_INSIDE_CAVES.items():
        joined = cave_of_region[_CAVE_REGION_OF_EXIT[way_out]] | cave_of_region[region_led_to]
        for name in joined:
            cave_of_region[name] = joined
    # For each cave, by its regions: interior -> (the region the player comes into, whether they fell in by a hole)
    interiors_by_cave: dict[frozenset[str], dict[str, tuple[str, bool]]] = {}
    for entrance in ENTRANCES.values():
        region = _cave_region_entered(entrance.name)
        if region is not None:
            interiors_by_cave.setdefault(frozenset(cave_of_region[region]), {})[INTERIOR_NAMES[entrance.own_interior]] = (region, entrance.is_hole)
    caves = []
    for interiors in interiors_by_cave.values():
        if len(interiors) > 1:
            # The door out of an interior is in the region the player comes into by that door
            regions_with_door_out = {region: interior for interior, (region, is_hole) in interiors.items() if not is_hole}
            caves.append(
                {
                    interior: frozenset(regions_with_door_out[other] for other in _cave_regions_walked_to(region) if other in regions_with_door_out)
                    - {interior}
                    for interior, (region, _is_hole) in interiors.items()
                }
            )
    return caves


CAVES_WITH_SEVERAL_INTERIORS = _caves_with_several_interiors()
# Only one entrance leads to each of their interiors, so a cave's interiors are found at different entrances
assert all(interiors.keys() <= SINGLE_INTERIORS for interiors in CAVES_WITH_SEVERAL_INTERIORS)
assert all(cave <= SINGLE_INTERIORS for cave in entrance_shuffle.SAME_WORLD_CAVES)


def _checks_by_interior() -> dict[str, frozenset[str]]:
    """Interior, by display name -> the checks in the cave or house it is. A cave with several interiors has each
    of its checks under one of them."""
    checks: dict[str, set[str]] = {}
    for check in CHECKS.values():
        if check.entrance is not None:
            checks.setdefault(INTERIOR_NAMES[ENTRANCES[check.entrance].own_interior], set()).add(check.name)
    return {interior: frozenset(names) for interior, names in checks.items()}


CHECKS_BY_INTERIOR = _checks_by_interior()
# The interiors of the caves and houses with a location that gives an event: the big bomb in its shop, the floodgate
# in the dam
INTERIORS_WITH_AN_EVENT = frozenset(
    INTERIOR_NAMES[ENTRANCES[entrance].own_interior]
    for region, entrance in ENTRANCES_OF_CAVE_REGIONS.items()
    if any(location.name in overworld_reach.location_events for location in CAVE_REGIONS[region].locations)
)
# The interiors that are always worth finding the entrance to: a way into a dungeon, an interior of a cave that
# has another, and one with an event
INTERIORS_ALWAYS_OF_USE = frozenset(DUNGEON_WAYS_IN.values()).union(*CAVES_WITH_SEVERAL_INTERIORS, INTERIORS_WITH_AN_EVENT)

@dataclass(frozen=True)
class MedallionSpot:
    """Where the map shows which medallion opens a dungeon, and where a click sets it: near the dungeon's entrance
    in the original game."""

    name: str  # the entrance's
    in_dark_world: bool
    x: float  # the entrance's position
    y: float
    opens: str  # what a rule asks for that the dungeon's medallion gives: see Overworld.held
    below_entrance: float  # how far the icon's centre is below the centre of the entrance's marker, in picture pixels


# Misery Mire's icon is on the platform in front of the dungeon. Above the entrance it would be in the row of Mire
# Shed's checks. Turtle Rock's is above the entrance
MEDALLION_SPOTS = tuple(
    MedallionSpot(entrance, ENTRANCES[entrance].in_dark_world, ENTRANCES[entrance].x, ENTRANCES[entrance].y, opens, below_entrance)
    for entrance, opens, below_entrance in (("Misery Mire", MIRE_MEDALLION, 18), ("Turtle Rock", TURTLE_ROCK_MEDALLION, -16))
)
# A seed setting of older versions -> the MedallionSpot.name whose medallion it held
OLD_MEDALLION_SETTINGS = {"mire_medallion": "Misery Mire", "turtle_rock_medallion": "Turtle Rock"}

CRYSTALS = frozenset(prize for prize in PRIZES if prize.startswith("Crystal"))
# What takes a number of crystals that is picked for each seed, and that the game only says on a sign. Only the
# tower's is asked for by a rule
GANONS_TOWER, GANON = "Ganons Tower", "Ganon"
CRYSTAL_GOALS = (GANONS_TOWER, GANON)
# What a click on a goal's number steps through. None: not known
CRYSTAL_COUNTS = (None, *range(len(CRYSTALS) + 1))
# The values of the seed setting that older versions had for Ganon's Tower's number, apart from its default: that
# one was there whether or not the player had set it, and it opens the tower as a number that is not known does
OLD_CRYSTALS_SET = tuple(str(count) for count in range(len(CRYSTALS)))

# What the mouse can be over on the map
def _drops_by_entrance() -> dict[str, tuple[Drop, ...]]:
    """Entrance -> the pots and the enemies that a seed can make checks of, in the cave or house it leads to in the
    original game: those of the regions that ENTRANCES_OF_CAVE_REGIONS has at the entrance."""
    by_entrance: dict[str, list[Drop]] = {}
    for region, entrance in ENTRANCES_OF_CAVE_REGIONS.items():
        by_entrance.setdefault(entrance, []).extend(CAVE_DROPS.get(region, ()))
    return {entrance: tuple(drops) for entrance, drops in by_entrance.items() if drops}


DROPS_BY_ENTRANCE = _drops_by_entrance()
assert sum(map(len, DROPS_BY_ENTRANCE.values())) == sum(map(len, CAVE_DROPS.values()))
# Interior, by display name -> those of its cave or house. One that several entrances lead to has the same pots
# and enemies whichever of them the player comes in by
DROPS_BY_INTERIOR = {INTERIOR_NAMES[ENTRANCES[entrance].own_interior]: drops for entrance, drops in DROPS_BY_ENTRANCE.items()}
assert len(DROPS_BY_INTERIOR) == len(DROPS_BY_ENTRANCE)

Spot = Entrance | Check | MedallionSpot


def shuffle_settings_of(outside_interiors: Mapping[str, int], settings: Mapping[str, Any]) -> dict[str, Any]:
    """A seed's type of entrance shuffle and whether it shuffles the player's house, told from the interior behind
    every entrance: of the types whose rules can place every entrance where the seed has it, the one that leaves the
    least open. Insanity is not among them, as where the doors out of its interiors lead is not read: such a seed is
    told as the type nearest to it.

    outside_interiors: entrance -> the number of its interior, as seed_map.SeedMap has it. settings: the seed's other
    settings that entrance_shuffle.rules goes by. Returns nothing if no type fits, or no interiors were read."""
    is_inverted = settings["mode"] == "inverted"
    entrances = INVERTED_ENTRANCES if is_inverted else ENTRANCES
    behind = {entrance: outside_interiors[entrance] for entrance in ENTRANCES if entrance in outside_interiors}

    def number_of(interior: str) -> int:
        """An interior's number, from its name in the rules: the entrance it is behind in the original game."""
        return ENTRANCES[interior].own_interior

    def fits(rules: entrance_shuffle.Rules) -> bool:
        for entrance, interior in behind.items():
            can_be = [name for name in rules.can_lead_to[entrance] if number_of(name) == interior]
            if not can_be:
                return False
            # What the type places along with the entrance. Not for an interior that several entrances share in the
            # original game, which has no one name
            placed_with = rules.found_with(entrance, can_be[0]) if len(can_be) == 1 else {}
            if any(other in behind and behind[other] != number_of(other_interior) for other, other_interior in placed_with.items()):
                return False
        for cave in rules.same_world_caves:
            numbers = {number_of(interior) for interior in cave}
            if len({entrances[entrance].in_dark_world for entrance, interior in behind.items() if interior in numbers}) > 1:
                return False
        return True

    fitting = []
    for shuffle, _label in entrance_shuffle.TYPES:
        for shuffles_house in (False, True):
            type_settings = {**settings, "entrance_shuffle": shuffle, "shuffle_links_house": shuffles_house}
            rules = entrance_shuffle.rules(type_settings, DARK_ENTRANCES[is_inverted])
            if rules.coupled and fits(rules):
                # How much the type leaves open: the interiors each entrance can lead to, then whether a cave's
                # entrances can be in both worlds, then whether two entrances need not swap
                open_to = (sum(map(len, rules.can_lead_to.values())), -len(rules.same_world_caves), not rules.swapped)
                fitting.append((open_to, shuffle, shuffles_house))
    if not behind or not fitting:
        return {}
    _open_to, shuffle, shuffles_house = min(fitting, key=lambda fit: fit[0])
    return {"entrance_shuffle": shuffle, "shuffle_links_house": shuffles_house}


def nearest_entrance(
    entrances: Mapping[str, Entrance], in_dark_world: bool, x: float, y: float, reach: float, is_hole: bool | None = None
) -> str | None:
    """The one of these entrances closest to a position, or None if none is within reach.

    is_hole: True to consider only holes, False to consider only doors, None to consider both."""
    nearest, nearest_distance = None, reach
    for entrance in entrances.values():
        if entrance.in_dark_world != in_dark_world or (is_hole is not None and entrance.is_hole != is_hole):
            continue
        distance = math.hypot(x - entrance.x, y - entrance.y)
        if distance <= nearest_distance:
            nearest, nearest_distance = entrance.name, distance
    return nearest


@dataclass(frozen=True)
class PlayerOutside:
    """The player's position on the overworld."""

    in_dark_world: bool
    x: float
    y: float


class Overworld:
    """Which interior each entrance leads to in the seed being played, where that is known."""

    def __init__(self, settings: Mapping[str, Any], progress: Progress, drops: SeedDrops):
        self.settings = settings  # the tracker's settings. "show_checks" and the seed's are read
        self.progress = progress  # the tracker's. Its collected checks include the overworld's, by Check.name
        self.drops = drops  # the tracker's: which pots and enemies are checks in the seed
        # Entrance -> what it leads to: the name of an interior, or one of KINDS. Only used for an entrance that the
        # seed shuffles
        self.found: dict[str, str] = {}
        # Entrance -> the entrance it was recorded along with, for those of found that record() worked out from
        # another and that have not been recorded for themselves since. Not saved: after loading a file there is none
        self.recorded_with: dict[str, str] = {}
        # Entrance -> the icon it is marked with, one of ENTRANCE_ICONS: a note of the player's, beside what the
        # entrance leads to. Only used for an entrance that the seed shuffles
        self.icons: dict[str, str] = {}
        # MedallionSpot.name -> the medallion that opens the dungeon, one of MEDALLIONS, for each the player has
        # found out
        self.medallions: dict[str, str] = {}
        # One of CRYSTAL_GOALS -> how many crystals it takes, for each the player has found out
        self.crystals_needed: dict[str, int] = {}
        self.player: PlayerOutside | None = None  # None while the player is inside, or is not tracked
        # What the dungeons' maps add to where the player can get to: the dungeon entrances they can walk to from
        # inside a dungeon, by their names in DUNGEON_WAYS_IN, and what they can do in the dungeons that a rule
        # asks for. Set by set_reached_in_dungeons
        self.ways_out_of_dungeons: frozenset[str] = frozenset()
        # More of those entrances, which the player can only walk to as a bunny
        self.bunny_ways_out_of_dungeons: frozenset[str] = frozenset()
        self.done_in_dungeons: frozenset[str] = frozenset()
        # Gives each dungeon's counts of checks, by the dungeon's name, for map_counts. Set by the tracker, which
        # has the dungeons' maps
        self.dungeon_check_counts: Callable[[], Mapping[str, CheckCounts]] = dict
        # Gives the supertile that each way into a dungeon comes into, by its name in DUNGEON_WAYS_IN, for those a
        # dungeon's map has as an entrance: for interior_preview. Set by the tracker
        self.dungeon_way_in_tiles: Callable[[], Mapping[str, tuple[int, int]]] = dict
        # Gives GraphModel.ways_in_joined of each dungeon's map, in a set order, for cave_lines. Set by the tracker
        self.dungeon_ways_in_joined: Callable[[], Sequence[Mapping[str, frozenset[str]]]] = list

    def drops_left_inside(self, interior: str | None) -> list[Drop]:
        """The pots and the enemies of an interior's cave or house that have a square and are not done with: what
        the Caves tab goes by too."""
        return [drop for drop in DROPS_BY_INTERIOR.get(interior, ()) if self.drops.has_square(drop) and not self.drops.is_cleared(drop.name)]

    def checks_left_inside(self, interior: str | None) -> list[str]:
        """The checks of an interior's cave or house that are not collected yet: its locations, and
        drops_left_inside."""
        locations = sorted(CHECKS_BY_INTERIOR.get(interior, frozenset()) - self.progress.collected)
        return locations + [drop.name for drop in self.drops_left_inside(interior)]

    def check_state(self, name: str, reached: overworld_reach.Reached) -> CheckState:
        """Whether a check outside the dungeons can be collected: a location of the overworld or of a cave, or a
        pot or an enemy of a cave, which is a location to overworld_reach. reached: what reached() gave."""
        if name not in reached.connected_locations:
            return CheckState.UNROUTED
        drop = DROPS_BY_NAME.get(name)
        # What the kill rule asks of a region is taken as met: the overworld's reach has no crystal barriers
        is_killed = drop is None or holds(self.drops.kill_rule(drop), self.held())
        return CheckState.OPEN if name in reached.locations and is_killed else CheckState.BLOCKED

    def leads_to(self, entrance: str) -> str | None:
        """What an entrance leads to: the name of an interior, or one of KINDS. None if the seed shuffles the entrance
        and it has not been found."""
        if self.is_shuffled(entrance):
            return self.found.get(entrance)
        if self.is_inverted and entrance in INVERTED_SWAP:
            (entrance,) = set(INVERTED_SWAP) - {entrance}
        return INTERIOR_NAMES[ENTRANCES[entrance].own_interior]

    @property
    def is_inverted(self) -> bool:
        return self.settings["mode"] == "inverted"

    @property
    def shuffle(self) -> entrance_shuffle.Rules:
        """What the seed's type of entrance shuffle does with the entrances."""
        return entrance_shuffle.rules(self.settings, DARK_ENTRANCES[self.is_inverted])

    def is_shuffled(self, entrance: str) -> bool:
        """Whether the seed shuffles an entrance. One it does not shuffle leads to its own interior."""
        return entrance not in self.shuffle.unshuffled

    def interiors_offered(self, entrance: str) -> frozenset[str]:
        """What the picker offers for an entrance, of LEADS_TO_NAMES: the interiors that the seed's type of entrance
        shuffle can put behind it. In a type that keeps a cave's entrances in one world, a cave found to have an
        entrance in the other world is left out. KINDS are offered unless every interior is a way into a dungeon."""
        shuffle = self.shuffle
        interiors = set(shuffle.can_lead_to[entrance])
        # A cave's interiors are found by their own names: see CAVES_WITH_SEVERAL_INTERIORS
        entrances_found = {leads_to: found_entrance for found_entrance, leads_to in self.found.items() if self.is_shuffled(found_entrance)}
        in_dark_world = self.entrances[entrance].in_dark_world
        for cave in shuffle.same_world_caves:
            if any(self.entrances[entrances_found[interior]].in_dark_world != in_dark_world for interior in cave if interior in entrances_found):
                interiors -= cave
        names = {INTERIOR_NAMES[ENTRANCES[interior].own_interior] for interior in interiors}
        return frozenset(names | set(KINDS) if names - WAYS_INTO_DUNGEONS.keys() else names)

    @property
    def entrances(self) -> dict[str, Entrance]:
        """Every entrance by name, where the seed has it."""
        return INVERTED_ENTRANCES if self.is_inverted else ENTRANCES

    def interiors_found(self) -> frozenset[str]:
        """The interiors that an entrance has been found to lead to, by name. A seed puts each behind one entrance,
        so the picker shows these as already picked. One of KINDS is behind many entrances and is never among them."""
        return frozenset(self.found.values()) - frozenset(KINDS)

    def icon_at(self, entrance: str) -> str | None:
        """The icon an entrance is marked with. None if it has none, or if the seed does not shuffle the entrance."""
        return self.icons.get(entrance) if self.is_shuffled(entrance) else None

    def record(self, entrance: str, leads_to: str) -> bool:
        """Record what an entrance leads to: the name of an interior, or one of KINDS. Its icon is left as it is.
        Does nothing for an entrance that the seed does not shuffle. What the seed's type of entrance shuffle places
        along with the entrance is recorded too, where nothing recorded already says otherwise: see
        entrance_shuffle.Rules.found_with. If only one entrance can lead to the interior, any other entrance recorded
        as leading to it is cleared. What was recorded along with an entrance is cleared with it, here and in forget,
        unless it has been recorded for itself since. Returns True if anything changed."""
        if leads_to not in LEADS_TO_NAMES:
            raise ValueError(f"{entrance!r} leads to {leads_to!r}")
        if not self.is_shuffled(entrance):
            return False
        if self.found.get(entrance) == leads_to:
            # What was recorded along with another entrance is now recorded for itself
            self.recorded_with.pop(entrance, None)
            return False
        self._clear(entrance)
        if leads_to in SINGLE_INTERIORS:
            for other in [other for other, behind in self.found.items() if behind == leads_to]:
                self._clear(other)
        self.found[entrance] = leads_to
        for other, interior in self._found_with(entrance, leads_to).items():
            if other not in self.found and interior not in self.found.values():
                self.found[other] = interior
                self.recorded_with[other] = entrance
        return True

    def _clear(self, entrance: str) -> None:
        """Clear what an entrance is recorded as leading to, and what was recorded along with it, unless that has
        been recorded for itself since."""
        self.found.pop(entrance, None)
        self.recorded_with.pop(entrance, None)
        for other in [other for other, recorded_with in self.recorded_with.items() if recorded_with == entrance]:
            del self.recorded_with[other]
            self.found.pop(other, None)

    def _found_with(self, entrance: str, leads_to: str) -> dict[str, str]:
        """What the seed's type of entrance shuffle places along with an entrance that leads to an interior or one
        of KINDS: other entrance -> the name of its interior."""
        if leads_to not in SINGLE_INTERIORS:
            return {}
        # The name of an interior that only one entrance leads to is that of its own entrance
        found_with = self.shuffle.found_with(entrance, leads_to)
        return {other: INTERIOR_NAMES[ENTRANCES[interior].own_interior] for other, interior in found_with.items()}

    def forget(self, entrance: str) -> bool:
        """Clear what an entrance is recorded as leading to, and what was recorded along with it: see record. Its
        icon is left as it is. Returns True if anything changed."""
        if not self.is_shuffled(entrance) or entrance not in self.found:
            return False
        self._clear(entrance)
        return True

    def mark(self, entrance: str, icon: str) -> bool:
        """Mark an entrance with one of ENTRANCE_ICONS. What it leads to is left as it is. Does nothing for an
        entrance that the seed does not shuffle. Returns True if anything changed."""
        if icon not in ENTRANCE_ICONS:
            raise ValueError(f"{entrance!r} is marked {icon!r}")
        if not self.is_shuffled(entrance) or self.icons.get(entrance) == icon:
            return False
        self.icons[entrance] = icon
        return True

    def unmark(self, entrance: str) -> bool:
        """Take the icon off an entrance. Returns True if it had one."""
        return self.is_shuffled(entrance) and self.icons.pop(entrance, None) is not None

    def entered(self, came_from: PlayerOutside, interior: int) -> bool:
        """Record that the player went inside at came_from and is now in the interior with this number. The entrance
        they used is the closest hole if the interior is one the player falls into, and the closest door otherwise.
        Returns True if anything changed."""
        if interior not in INTERIOR_NAMES or not self.settings["track_entrances"]:
            return False
        entrance = nearest_entrance(self.entrances, came_from.in_dark_world, came_from.x, came_from.y, ENTRANCE_REACH, interior in HOLE_INTERIORS)
        return entrance is not None and self.record(entrance, INTERIOR_NAMES[interior])

    def came_out_of_dungeon(self, came_out_at: PlayerOutside, way_in: str) -> bool:
        """Record that the player walked out of a dungeon to came_out_at, by the entrance with this name in
        DUNGEON_WAYS_IN. Returns True if anything changed."""
        return self._came_out(came_out_at, DUNGEON_WAYS_IN.get(way_in))

    def came_out_of_room(self, came_out_at: PlayerOutside, room: int) -> bool:
        """Record that the player walked out of a cave or a house to came_out_at, from the room with this number.
        Returns True if anything changed."""
        return self._came_out(came_out_at, INTERIORS_BY_EXIT_ROOM.get(room))

    def _came_out(self, came_out_at: PlayerOutside, interior: str | None) -> bool:
        """Record the door closest to came_out_at as leading to the interior with this name. None: the interior the
        player left is not known, and nothing is recorded. Nor is anything in a seed whose type of entrance shuffle
        has the door out of an interior lead elsewhere than to the entrance into it."""
        if interior is None or not self.settings["track_entrances"] or not self.shuffle.coupled:
            return False
        entrance = nearest_entrance(self.entrances, came_out_at.in_dark_world, came_out_at.x, came_out_at.y, ENTRANCE_REACH, False)
        return entrance is not None and self.record(entrance, interior)

    def start_entrances(self) -> list[str]:
        """The entrances the player comes out of after starting the game inside: those that lead to one of
        START_INTERIORS. The old man's house is one only once the old man is returned to it, which the player is
        given OLD_MAN_CHECK for. In a seed that shuffles the lobbies, the sanctuary's room is not behind the sanctuary's
        entrance, and where the player comes out from it is for the castle's map to say."""
        interiors = START_INTERIORS[self.is_inverted]
        if self.settings["lobby_shuffle"]:
            interiors -= {SANCTUARY_INTERIOR}
        if OLD_MAN_CHECK not in self.progress.collected:
            interiors -= {OLD_MAN_START_INTERIOR}
        return [entrance for entrance in self.entrances if self.leads_to(entrance) in interiors]

    def reached(self) -> overworld_reach.Reached:
        """What the player can get to with the items they hold, starting from where the game lets them start.

        Of the entrances that the seed shuffles, only those that have been found lead anywhere: the player gets
        nowhere from a house they start in until the entrance it is behind is found."""
        inverted = self.is_inverted
        own_targets = INVERTED_TARGETS if inverted else UNSHUFFLED_TARGETS
        targets = {entrance: own_targets[entrance] for entrance in self.shuffle.unshuffled}
        # A kind has no way on and no check
        targets |= {entrance: INTERIOR_TARGETS[leads_to] for entrance, leads_to in self.found.items() if self.is_shuffled(entrance) and leads_to in INTERIOR_TARGETS}
        connections = [
            connection for entrance, target in targets.items() for connection in overworld_reach.entrance_connections(entrance, target, inverted)
        ]
        if inverted:
            connections += [
                (INVERTED_WAYS_OUT[target], overworld_reach.region_with_exit(entrance, inverted))
                for entrance, target in targets.items()
                if target in INVERTED_WAYS_OUT
            ]
        if not self.settings["lobby_shuffle"]:
            # In a seed that shuffles the lobbies, the way out of the sanctuary is whatever the castle's map shows
            connections.append(SANCTUARY_DOOR)
        inside_dungeon_entrances, inside_as_bunny = (
            frozenset(DUNGEON_WAY_IN_REGIONS[way_in] for way_in in ways_out if way_in in DUNGEON_WAY_IN_REGIONS)
            for ways_out in (self.ways_out_of_dungeons, self.bunny_ways_out_of_dungeons)
        )
        return overworld_reach.reached(self.held(), frozenset(connections), inside_dungeon_entrances, inside_as_bunny)

    def held(self) -> frozenset[str]:
        """What a rule can ask for that the player holds: their items, what the settings make true of the seed, the
        dungeons their medallions and crystals open, and what they can do in the dungeons. A dungeon whose medallion
        is not known takes all three, and Ganon's Tower takes every crystal while its number is not known."""
        items = self.progress.items
        needed = {spot.opens: (self.medallions[spot.name],) if spot.name in self.medallions else MEDALLIONS for spot in MEDALLION_SPOTS}
        dungeons_opened = {opens for opens, medallions in needed.items() if items.issuperset(medallions)}
        if len(items & CRYSTALS) >= self.crystals_needed.get(GANONS_TOWER, len(CRYSTALS)):
            dungeons_opened.add(GANONS_TOWER_CRYSTALS)
        return items | seed_settings.facts(self.settings) | seed_settings.opened(self.settings, items) | dungeons_opened | self.done_in_dungeons

    def medallion_of(self, dungeon: str) -> str:
        """The medallion that opens a dungeon, or UNKNOWN_MEDALLION. dungeon: a MedallionSpot.name."""
        return self.medallions.get(dungeon, UNKNOWN_MEDALLION)

    def set_medallion(self, dungeon: str, medallion: str) -> bool:
        """Record the medallion that opens a dungeon, or with UNKNOWN_MEDALLION that it is not known. Returns
        whether that changed anything."""
        if medallion == self.medallion_of(dungeon):
            return False
        if medallion == UNKNOWN_MEDALLION:
            del self.medallions[dungeon]
        else:
            self.medallions[dungeon] = medallion
        return True

    def step_crystals_needed(self, goal: str, step: int) -> None:
        """Move the number of crystals one of CRYSTAL_GOALS takes along CRYSTAL_COUNTS: by 1 for a click, by -1 for
        a right click."""
        count = CRYSTAL_COUNTS[(CRYSTAL_COUNTS.index(self.crystals_needed.get(goal)) + step) % len(CRYSTAL_COUNTS)]
        if count is None:
            del self.crystals_needed[goal]
        else:
            self.crystals_needed[goal] = count

    def set_reached_in_dungeons(self, ways_out: frozenset[str], done: frozenset[str], bunny_ways_out: frozenset[str] = frozenset()) -> bool:
        """Set ways_out_of_dungeons, done_in_dungeons and bunny_ways_out_of_dungeons. Returns True if any changed."""
        now = (ways_out, done, bunny_ways_out)
        changed = now != (self.ways_out_of_dungeons, self.done_in_dungeons, self.bunny_ways_out_of_dungeons)
        self.ways_out_of_dungeons, self.done_in_dungeons, self.bunny_ways_out_of_dungeons = now
        return changed

    def dungeon_ways_in_as_bunny(self) -> frozenset[str]:
        """The ways into a dungeon, by their names on the dungeons' maps, that the player can only get to as a bunny."""
        reached = self.reached()
        return frozenset(
            way_in for way_in, region in DUNGEON_WAY_IN_REGIONS.items() if region in reached.regions and region not in reached.regions_as_link
        )

    def done_outside(self) -> frozenset[str]:
        """What the player can do outside the dungeons that a rule can ask for, like opening the floodgate."""
        return self.reached().done

    def dungeon_ways_in_reached(self) -> dict[str, bool]:
        """Way into a dungeon, by its name on the dungeons' maps -> whether the player can get to it.

        A way in that this map cannot tell that of is left out: one whose entrance the seed shuffles and that has not
        been found."""
        reached = self.reached()
        interiors_known = self.entrances_into()
        ways_in = {
            way_in: region in reached.regions
            for way_in, region in DUNGEON_WAY_IN_REGIONS.items()
            if region in reached.regions or DUNGEON_WAYS_IN[way_in] in interiors_known
        }
        # The mirror route is on the map of the dungeon the sanctuary is in, for starting the game in the sanctuary
        ways_in[MIRROR_ROUTE_ENTRANCE] = SANCTUARY_ROOM in reached.regions
        return ways_in

    def entrance_into_dungeon(self, way_in: str) -> Entrance | None:
        """The entrance on the overworld that leads to a way into a dungeon, by the way in's name on the dungeons'
        maps. None for any other name, and until that entrance has been found if the seed shuffles it."""
        interior = DUNGEON_WAYS_IN.get(way_in)
        return None if interior is None else self.entrances_into().get(interior)

    def entrances_into(self) -> dict[str, Entrance]:
        """What an entrance leads to, as leads_to gives it -> the entrance that leads there. The first, for what
        several lead to."""
        found: dict[str, Entrance] = {}
        for name, entrance in self.entrances.items():
            leads_to = self.leads_to(name)
            if leads_to is not None:
                found.setdefault(leads_to, entrance)
        return found

    def way_in_outside(self, way_in: str) -> DoorOutside | None:
        """Where a way into a dungeon is outside: outside_of what entrance_into_dungeon gives, and None where that
        is."""
        entrance = self.entrance_into_dungeon(way_in)
        return None if entrance is None else outside_of(entrance)

    def reset(self) -> None:
        self.found = {}
        self.recorded_with = {}
        self.icons = {}
        self.medallions = {}
        self.crystals_needed = {}
        self.player = None

    def save(self) -> dict[str, Any]:
        """The overworld map's entry in a tracker file: each found entrance with what it leads to, each marked
        entrance with its icon, each dungeon's medallion that is known, and each number of crystals that is."""
        kept = {"found": self.found, "icons": self.icons, "medallions": self.medallions, "crystals_needed": self.crystals_needed}
        return {name: dict(sorted(entries.items())) for name, entries in kept.items()}

    def load(self, data: Any) -> None:
        """Load what save() returned. Raises ValueError for anything else, and then changes nothing."""
        # A file from an older version has no icons, no medallions and no numbers of crystals
        if not isinstance(data, dict):
            raise ValueError(f"{TAB}: {data!r}")
        found, icons, medallions, crystals_needed = (data.get(name, {}) for name in ("found", "icons", "medallions", "crystals_needed"))
        if not all(isinstance(entries, dict) for entries in (found, icons, medallions, crystals_needed)):
            raise ValueError(f"{TAB}: {data!r}")
        for dungeon, medallion in medallions.items():
            if dungeon not in OLD_MEDALLION_SETTINGS.values() or medallion not in MEDALLIONS:
                raise ValueError(f"{TAB}: {medallion!r} opens {dungeon!r}")
        for goal, count in crystals_needed.items():
            if goal not in CRYSTAL_GOALS or count not in CRYSTAL_COUNTS[1:]:
                raise ValueError(f"{TAB}: {goal!r} takes {count!r} crystals")
        found = {entrance: OLD_KINDS.get(leads_to, leads_to) for entrance, leads_to in found.items()}
        for entrance, leads_to in found.items():
            if entrance not in ENTRANCES or leads_to not in LEADS_TO_NAMES:
                raise ValueError(f"{TAB}: {entrance!r} leads to {leads_to!r}")
        for entrance, icon in icons.items():
            if entrance not in ENTRANCES or icon not in ENTRANCE_ICONS:
                raise ValueError(f"{TAB}: {entrance!r} is marked {icon!r}")
        self.reset()
        self.found, self.icons, self.medallions, self.crystals_needed = found, icons, dict(medallions), dict(crystals_needed)


# ------------------------------------------------------------------ drawing


def picture_point(in_dark_world: bool, x: float, y: float) -> tuple[float, float]:
    """Convert a position in a world to picture pixels."""
    left = PICTURE_WORLD_SIDE if in_dark_world else 0
    return left + x / GAME_PIXELS_PER_PICTURE_PIXEL, y / GAME_PIXELS_PER_PICTURE_PIXEL


# The pictures of the worlds go on past the game's map: tools/make_overworld.py continues the land this far beyond
# each world's edges, but for the edge where the two worlds meet. In picture pixels
PICTURE_BORDER = 64.0
# Where the picture of both worlds with that border is drawn, as (left, top, width, height) in picture pixels
PICTURE_WITH_BORDER = (-PICTURE_BORDER, -PICTURE_BORDER, PICTURE_WIDTH + 2 * PICTURE_BORDER, PICTURE_HEIGHT + 2 * PICTURE_BORDER)


# Past that border the picture is continued by repeating the strip along each of its edges. The border's land repeats
# every 6 of the game's blocks at its outer edges, which is EDGE_STRIP, and the sky above the light world's Death
# Mountain every 16, which is SKY_STRIP. SKY_ACROSS is that sky's left and right. All in picture pixels
EDGE_STRIP = 6 * 16 / GAME_PIXELS_PER_PICTURE_PIXEL
SKY_STRIP = 16 * 16 / GAME_PIXELS_PER_PICTURE_PIXEL
SKY_ACROSS = (3 * AREA_SIDE / GAME_PIXELS_PER_PICTURE_PIXEL, float(PICTURE_WORLD_SIDE))


@dataclass(frozen=True)
class FillPastPicture:
    """A part of the view outside the picture, and the part of the picture to fill it with: tile, repeated both
    ways from where it is. Both as (left, top, width, height) in picture pixels. The filled part goes under the
    picture as far as the tile does, so that no line shows where they meet if the picture is drawn after it."""

    tile: tuple[float, float, float, float]
    filled: tuple[float, float, float, float]


def preview_in_world_file(preview: tuple[float, float, float]) -> tuple[int, int, int, int]:
    """Where surroundings_preview's square is in the file of its world's picture: (0 for the light world's file and 1
    for the dark world's, left, top, side), in the file's pixels. A file is at the game's size and has the border on
    the world's outer sides: the light world's on its left, the dark world's on its right, and both above and below."""
    left, top, side = preview
    world = int(left >= PICTURE_WORLD_SIDE)
    in_file_left = left - world * PICTURE_WORLD_SIDE + (0 if world else PICTURE_BORDER)
    file_left, file_top, file_side = (round(length * GAME_PIXELS_PER_PICTURE_PIXEL) for length in (in_file_left, top + PICTURE_BORDER, side))
    return world, file_left, file_top, file_side


def screen_on_picture(entrance: Entrance) -> tuple[float, float, float]:
    """The screen of the overworld that an entrance is on, as (left, top, side) in picture pixels: the area the game
    scrolls over before it loads the next one."""
    column, row = int(entrance.x // AREA_SIDE), int(entrance.y // AREA_SIDE)
    side = AREA_SIDE
    for large_screen in LARGE_SCREENS:
        large_row, large_column = divmod(large_screen, AREAS_ACROSS)
        if row - large_row in (0, 1) and column - large_column in (0, 1):
            column, row, side = large_column, large_row, AREA_SIDE * 2
    left, top = picture_point(entrance.in_dark_world, column * AREA_SIDE, row * AREA_SIDE)
    return left, top, side / GAME_PIXELS_PER_PICTURE_PIXEL


def surroundings_preview(entrance: Entrance) -> tuple[float, float, float]:
    """The square of the overworld's picture with the surroundings of an entrance, which a map of rooms draws for a
    door that leads out by it. (left, top, side) in picture pixels.

    The entrance is in the middle of the square, unless that would take the square over the edge of the screen the
    entrance is on: the square shows nothing of the screens next to it."""
    x, y = picture_point(entrance.in_dark_world, entrance.x, entrance.y)
    screen_left, screen_top, screen_side = screen_on_picture(entrance)
    left = min(max(x - DOOR_PREVIEW_SIDE / 2, screen_left), screen_left + screen_side - DOOR_PREVIEW_SIDE)
    top = min(max(y - DOOR_PREVIEW_SIDE / 2, screen_top), screen_top + screen_side - DOOR_PREVIEW_SIDE)
    return left, top, DOOR_PREVIEW_SIDE


def outside_of(entrance: Entrance) -> DoorOutside:
    """What a map of rooms shows of the overworld for a door that leads out by an entrance."""
    left, top, side = surroundings_preview(entrance)
    x, y = picture_point(entrance.in_dark_world, entrance.x, entrance.y)
    return DoorOutside(entrance.name, (left, top, side), ((x - left) / side, (y - top) / side))


@dataclass(frozen=True)
class Fit:
    """Where the picture is drawn in a view."""

    scale: float  # view pixels per picture pixel
    left: float  # the picture's top left corner, in view pixels
    top: float

    def view_point(self, x: float, y: float) -> tuple[float, float]:
        """Convert picture pixels to view pixels."""
        return self.left + x * self.scale, self.top + y * self.scale

    def picture_point(self, view_x: float, view_y: float) -> tuple[float, float]:
        """Convert view pixels to picture pixels. Not to be called if scale is 0."""
        return (view_x - self.left) / self.scale, (view_y - self.top) / self.scale


# This much of the picture's border is fitted in the view on each side of the two worlds, in picture pixels. A group
# of checks that is moved by hand can be partly on the border
FIT_MARGIN = 8.0


def fit(view: View) -> Fit:
    """Fit the picture, with FIT_MARGIN around it, in the part of the view that neither panel covers, so that
    nothing on the map is under a panel. Two rectangles are clear of both panels: the one to the left of them, and
    the one between them. The picture is centred in whichever of the two it is drawn larger in."""
    left_of_panels = (0.0, 0.0, view.width - max(view.top_panel_width, view.bottom_panel_width), view.height)
    between_panels = (0.0, view.top_panel_height, view.width, view.height - view.top_panel_height - view.bottom_panel_height)

    def scale_in(area: tuple[float, float, float, float]) -> float:
        _left, _top, width, height = area
        return max(0.0, min(width / (PICTURE_WIDTH + 2 * FIT_MARGIN), height / (PICTURE_HEIGHT + 2 * FIT_MARGIN)))

    left, top, width, height = max(left_of_panels, between_panels, key=scale_in)
    scale = scale_in((left, top, width, height))
    return Fit(scale, left + (width - PICTURE_WIDTH * scale) / 2, top + (height - PICTURE_HEIGHT * scale) / 2)


def fills_past_picture(view: View) -> list[FillPastPicture]:
    """What to draw where a view shows more than the picture with its border."""
    fitted = fit(view)
    if not fitted.scale:
        return []
    view_left, view_top = fitted.picture_point(0, 0)
    view_right, view_bottom = fitted.picture_point(view.width, view.height)
    left, top, width, height = PICTURE_WITH_BORDER
    right, bottom = left + width, top + height
    # Each part across the view and each part down it: (where it starts, where it ends, where its tile starts, how
    # long its tile is). The parts along the picture take a tile as long as they are
    before_across = (view_left, left + EDGE_STRIP, left, EDGE_STRIP)
    after_across = (right - EDGE_STRIP, view_right, right - EDGE_STRIP, EDGE_STRIP)
    before_down = (view_top, top + EDGE_STRIP, top, EDGE_STRIP)
    after_down = (bottom - EDGE_STRIP, view_bottom, bottom - EDGE_STRIP, EDGE_STRIP)
    along_across = (left, right, left, width)
    along_down = (top, bottom, top, height)
    sky_left, sky_right = SKY_ACROSS
    parts = [(across, down) for across in (before_across, after_across) for down in (before_down, along_down, after_down)]
    parts.append((along_across, after_down))
    # Above the picture the sky takes a deeper strip than the land on either side of it
    parts += [((start, end, start, end - start), before_down) for start, end in ((left, sky_left), (sky_right, right))]
    parts.append(((sky_left, sky_right, sky_left, sky_right - sky_left), (view_top, top + SKY_STRIP, top, SKY_STRIP)))
    return [
        FillPastPicture((tile_left, tile_top, tile_width, tile_height), (start_across, start_down, end_across - start_across, end_down - start_down))
        for (start_across, end_across, tile_left, tile_width), (start_down, end_down, tile_top, tile_height) in parts
        if end_across > start_across and end_down > start_down
    ]


def spot_picture_point(spot: Spot) -> tuple[float, float]:
    """Where the centre of an entrance's marker, of a check's square or of a medallion's icon is drawn, in picture
    pixels.

    An entrance, and a check on the overworld itself, is drawn at its position. A medallion's icon is drawn above
    or below the entrance of its dungeon. A check in a cave or a house is drawn in its group above its entrance:
    rows of squares, each touching the next. Each row is centred on the entrance, and moved sideways as far as it
    takes to keep every square of it inside the picture of the entrance's world. The group is moved down for that.
    A group in CHECK_GROUP_OFFSETS is moved by its offset instead."""
    x, y = picture_point(spot.in_dark_world, spot.x, spot.y)
    if isinstance(spot, MedallionSpot):
        return x, y + spot.below_entrance
    if isinstance(spot, Entrance) or (isinstance(spot, Check) and spot.row_length == 0):
        return x, y
    world_left, world_top = picture_point(spot.in_dark_world, 0, 0)
    world_right = world_left + PICTURE_WORLD_SIDE
    row_width = spot.row_length * CHECK_SIDE
    # The lowest row is CHECK_ROW_ABOVE_ENTRANCE above the entrance, and the others are above it
    row_left = x - row_width / 2
    group_top = y - CHECK_ROW_ABOVE_ENTRANCE - (spot.rows_in_group - 0.5) * CHECK_SIDE
    if spot.entrance in CHECK_GROUP_OFFSETS:
        # Placed by hand, so it stays where its offset puts it, which can be on the picture's border
        moved_right, moved_down = CHECK_GROUP_OFFSETS[spot.entrance]
        row_left, group_top = row_left + moved_right, group_top + moved_down
    else:
        row_left, group_top = min(max(row_left, world_left), world_right - row_width), max(group_top, world_top)
    rows_above = spot.rows_in_group - 1 - spot.rows_under
    return row_left + (spot.place_in_row + 0.5) * CHECK_SIDE, group_top + (rows_above + 0.5) * CHECK_SIDE


# The outline of a house, for a radius of 1: the marker of an entrance the player comes out of after starting the
# game inside. It covers about what a circle of that radius does
HOLE_ICON_RISE = 0.25  # how far above the centre of a hole's triangle its icon is drawn, for a radius of 1
HOUSE_ICON_DROP = 0.3  # how far below the house's centre its icon is drawn, for a radius of 1: in its walls, under the roof
HOUSE_CORNERS: drawing.Corners = ((0.0, -1.4), (1.4, -0.1), (1.0, -0.1), (1.0, 1.1), (-1.0, 1.1), (-1.0, -0.1), (-1.4, -0.1))


# The start menu's exit to the world the game does not start in, by the randomizer's name: the player with the mirror
# who has beaten Agahnim can start on the pyramid, or on the castle in an inverted seed. That is by the pyramid's
# hole, which an inverted seed has on the castle: this many picture pixels right of it
OTHER_WORLD_START = "Other World S&Q"
OTHER_WORLD_START_HOLE = "Pyramid Hole"
OTHER_WORLD_START_RIGHT_OF_HOLE = {False: 18.0, True: -18.0}  # by whether the seed is inverted: left of it, clear of the castle's markers


@dataclass(frozen=True)
class Marker:
    """An entrance's dot on the map, or the house of OTHER_WORLD_START. Everything is in picture pixels."""

    entrance: str  # or OTHER_WORLD_START
    x: float  # the dot's centre
    y: float
    look: DoorLook
    # True for the one the mouse is over, and for those of the other entrances of its cave or dungeon. They are drawn
    # on top of everything else on the map, over the cave's lines
    is_under_mouse: bool = False
    # What the dot holds, drawn on it before the next marker is drawn, so that a marker over this one covers all of
    # it: the lines of a dungeon's abbreviation, and over them the icon the entrance is marked with
    texts: "tuple[MapText, ...]" = ()
    icon: "MapIcon | None" = None


def has_something_inside(overworld: Overworld, interior: str | None) -> bool:
    """Whether what an entrance leads to has something for the player: one of INTERIORS_ALWAYS_OF_USE, or a check
    that is not collected, a pot or an enemy that is one included. interior: as Overworld.leads_to gives it."""
    return interior in INTERIORS_ALWAYS_OF_USE or bool(overworld.checks_left_inside(interior))


def is_cleared(overworld: Overworld, entrance: Entrance) -> bool:
    """Whether an entrance has been found and has nothing left inside. One found to be a dark room is not: what is
    in it is not known."""
    interior = overworld.leads_to(entrance.name)
    return interior is not None and interior != DARK_ROOM and not has_something_inside(overworld, interior)


def entrances_drawn(overworld: Overworld) -> list[Entrance]:
    """The entrances that have a marker: those the seed shuffles, but for the cleared ones with the Hide Cleared Icons
    setting on. One the seed does not shuffle leads to its own interior, and has none. One the player can start
    from is never hidden: it is of use with nothing left inside."""
    hide_cleared = overworld.settings["hide_cleared"]
    start_entrances = set(overworld.start_entrances())
    return [
        entrance
        for entrance in overworld.entrances.values()
        if overworld.is_shuffled(entrance.name) and not (hide_cleared and entrance.name not in start_entrances and is_cleared(overworld, entrance))
    ]


def checks_drawn(overworld: Overworld) -> list[Check]:
    """The checks that have a square: see is_check_drawn."""
    return [check for check in CHECKS.values() if is_check_drawn(overworld.settings, check.name in overworld.progress.collected)]


def markers(overworld: Overworld, under_mouse: Spot | None) -> list[Marker]:
    """The marker of each entrance in entrances_drawn, and a house where the player can start outside: see
    OTHER_WORLD_START.

    A hole's marker is the triangle of a hole in a dungeon. One of Overworld.start_entrances has the outline of a
    house, as large as a marker that holds an icon. An entrance that has been found is drawn like a linked
    door, in another colour if there is something inside: a dungeon, a cave with another entrance, or a check
    that is not collected. That colour is a blocked door's while the player cannot get to the entrance. Any other is
    drawn like a door of a dungeon that is not linked yet: one the player can go in by, one their items do not let them go in by, or one nothing found so far leads to. One found to be a
    dark room has no marker: map_icons has a lamp there. One found to lead into a dungeon has a larger marker of its
    shape, which holds the dungeon's abbreviation as Marker.texts. One marked with an icon has a marker as large in the same
    colours, which holds the icon as Marker.icon: over the abbreviation if it has one, and in place of a dark room's
    lamp. One with no
    icon that is found to lead to checks not all collected has a chest there instead, unless it leads into a
    dungeon: a red chest if the player can have none of those checks. A pot or an enemy that is a check counts."""
    reached = overworld.reached()
    interiors_with_lines_under_mouse = _interiors_with_lines_under_mouse(overworld, under_mouse)
    start_entrances = set(overworld.start_entrances())
    drawn = []
    for entrance in entrances_drawn(overworld):
        interior = overworld.leads_to(entrance.name)
        if interior is not None:
            state = DoorState.LINKED
        elif entrance.name not in reached.connected_exits:
            state = DoorState.UNROUTED
        else:
            state = DoorState.OPEN if entrance.name in reached.exits else DoorState.BLOCKED
        house_corners = HOUSE_CORNERS if entrance.name in start_entrances else ()
        corners = drawing.HOLE_CORNERS if entrance.is_hole else house_corners
        look = drawing.dot_look(state, False, corners)
        # An entrance the player can start from is of use with nothing left inside
        if has_something_inside(overworld, interior) or house_corners:
            fill = style.ENTRANCE_WITH_SOMETHING_INSIDE if entrance.name in reached.exits else style.BLOCKED
            look = dataclasses.replace(look, fill=fill)
        if entrance == under_mouse:
            look = drawing.under_mouse(look)
        large_marker = dataclasses.replace(look, radius=large_marker_radius(entrance, under_mouse))
        is_on_top = entrance == under_mouse or interior in interiors_with_lines_under_mouse
        point = spot_picture_point(entrance)
        icon_name = overworld.icon_at(entrance.name)
        icon = None
        # An icon is in the wide part of a house or of a hole's triangle
        icon_drop = HOUSE_ICON_DROP if house_corners else -HOLE_ICON_RISE if entrance.is_hole else 0
        icon_point = (point[0], point[1] + icon_drop * large_marker.radius)
        icon_side = ENTRANCE_ICON_SIDE + (HOT_CHECK_GROWTH if entrance == under_mouse else 0)
        checks_left = overworld.checks_left_inside(interior)
        if icon_name is not None:
            icon = MapIcon(*icon_point, icon_side, drawing.Picture("entrance_icon", icon_name), is_under_mouse=entrance == under_mouse)
        elif checks_left and interior not in WAY_IN_LABELS:
            can_collect_one = any(overworld.check_state(name, reached) is CheckState.OPEN for name in checks_left)
            chest = CHEST_PICTURE if can_collect_one else BLOCKED_CHEST_PICTURE
            icon = MapIcon(*icon_point, icon_side, drawing.Picture("item", chest), is_under_mouse=entrance == under_mouse)
        if interior in WAY_IN_LABELS:
            texts = _way_in_label_lines(entrance, interior, under_mouse)
            drawn.append(Marker(entrance.name, *point, large_marker, is_on_top, texts, icon))
        elif icon is not None:
            drawn.append(Marker(entrance.name, *point, large_marker, is_on_top, icon=icon))
        elif interior != DARK_ROOM:
            # A house is drawn large, to be told from a circle
            drawn.append(Marker(entrance.name, *point, large_marker if house_corners else look, is_on_top))
    # A map of Castle Tower that leads to Agahnim counts him as beaten for what can be reached, and the player cannot
    # start here until he is
    if OTHER_WORLD_START in reached.exits and BEAT_AGAHNIM in overworld.progress.items:
        # Not an entrance: the player starts outside. It is drawn in the blue of a found entrance that is of use, as a
        # cave with another entrance is
        hole_x, hole_y = spot_picture_point(overworld.entrances[OTHER_WORLD_START_HOLE])
        found = drawing.dot_look(DoorState.LINKED, False, HOUSE_CORNERS)
        house = dataclasses.replace(found, fill=style.ENTRANCE_WITH_SOMETHING_INSIDE, radius=LARGE_MARKER_RADIUS)
        drawn.append(Marker(OTHER_WORLD_START, hole_x + OTHER_WORLD_START_RIGHT_OF_HOLE[overworld.is_inverted], hole_y, house))
    # The one the mouse is over is the last, over the others of its cave. A medallion's spot has the name of its
    # dungeon's entrance, and is not an entrance
    entrance_under_mouse = under_mouse.name if isinstance(under_mouse, Entrance) else None
    return sorted(drawn, key=lambda marker: marker.entrance == entrance_under_mouse)


@dataclass(frozen=True)
class CaveLine:
    """A line between the markers of two entrances that lead into the same cave or dungeon, or between one of three or
    more such markers and the point in the middle of them. Everything is in picture pixels."""

    x: float  # one end: a marker's centre, or the middle point
    y: float
    other_x: float  # the other end
    other_y: float
    # The line is a cubic curve with these control points: the first end's and the other's. It is straight if each
    # is at its end
    control_x: float
    control_y: float
    other_control_x: float
    other_control_y: float
    colour: str
    # The chevrons along the line, if the player can only walk along it from the first end to the other: each is one
    # back corner, the point and the other back corner, drawn over the line as two thin strokes. Empty if they can
    # walk both ways
    chevrons: tuple[tuple[drawing.Vector, drawing.Vector, drawing.Vector], ...] = ()
    chevron_colour: str = style.CAVE_CHEVRON
    chevron_width: float = CAVE_CHEVRON_WIDTH
    width: float = CAVE_LINE_WIDTH
    # The line is drawn on a wider one of this colour, so that it shows on any part of the picture
    edge: str = style.CAVE_LINE_EDGE
    edge_width: float = CAVE_LINE_WIDTH + 2 * CAVE_LINE_EDGE
    # True for the lines of the cave or dungeon that the entrance under the mouse leads into. They are drawn over
    # the markers, squares and icons that the mouse is not over, and the others under them
    is_under_mouse: bool = False


def cave_line_groups(lines: Sequence[CaveLine]) -> list[list[CaveLine]]:
    """cave_lines' lines, each cave's or dungeon's together. A UI draws the edges of all of a group's lines and then
    the lines themselves, so that lines that meet have one edge around them and none between them. All of a group's
    lines have the same is_under_mouse."""
    return [list(group) for _colour, group in itertools.groupby(lines, key=lambda line: line.colour)]


CubicCurve = tuple[drawing.Vector, drawing.Vector, drawing.Vector, drawing.Vector]  # start, two control points, end


def _points_along(curve: CubicCurve) -> list[drawing.Vector]:
    """A cubic curve as CAVE_LINE_CURVE_PIECES short straight pieces: the points they join."""
    xs, ys = zip(*curve)
    points = []
    for piece in range(CAVE_LINE_CURVE_PIECES + 1):
        share = piece / CAVE_LINE_CURVE_PIECES
        rest = 1 - share
        weights = (rest**3, 3 * rest**2 * share, 3 * rest * share**2, share**3)
        points.append((sum(weight * x for weight, x in zip(weights, xs)), sum(weight * y for weight, y in zip(weights, ys))))
    return points


def cave_line_curve(line: CaveLine) -> CubicCurve:
    """A connector line as the curve it is drawn as."""
    return (line.x, line.y), (line.control_x, line.control_y), (line.other_control_x, line.other_control_y), (line.other_x, line.other_y)


def _chevrons_along(curve: CubicCurve) -> tuple[tuple[drawing.Vector, drawing.Vector, drawing.Vector], ...]:
    """The chevrons along a cubic curve. They point from the start to the end, are CAVE_CHEVRON_SPACING apart along the
    curve, and are the same distance from each end. There is at least one."""
    points = _points_along(curve)
    lengths_to = [0.0, *itertools.accumulate(math.dist(point, following) for point, following in itertools.pairwise(points))]
    count = max(1, int(lengths_to[-1] // CAVE_CHEVRON_SPACING))
    first_at = (lengths_to[-1] - (count - 1) * CAVE_CHEVRON_SPACING) / 2
    chevrons = []
    piece = 0
    for number in range(count):
        length_to_chevron = first_at + number * CAVE_CHEVRON_SPACING
        while lengths_to[piece + 1] < length_to_chevron:
            piece += 1
        (piece_x, piece_y), (piece_end_x, piece_end_y) = points[piece], points[piece + 1]
        piece_length = lengths_to[piece + 1] - lengths_to[piece]
        along_x, along_y = (piece_end_x - piece_x) / piece_length, (piece_end_y - piece_y) / piece_length
        # The chevron's point is ahead of its place on the curve by half its length, so that its middle is there
        back, aside = CAVE_CHEVRON_SIDE * math.cos(CAVE_CHEVRON_HALF_ANGLE), CAVE_CHEVRON_SIDE * math.sin(CAVE_CHEVRON_HALF_ANGLE)
        ahead = (length_to_chevron - lengths_to[piece]) + back / 2
        point_x, point_y = piece_x + along_x * ahead, piece_y + along_y * ahead
        back_x, back_y = point_x - along_x * back, point_y - along_y * back
        chevrons.append(((back_x - along_y * aside, back_y + along_x * aside), (point_x, point_y), (back_x + along_y * aside, back_y - along_x * aside)))
    return tuple(chevrons)


def _dungeons_as_caves(overworld: Overworld) -> list[dict[str, frozenset[str]]]:
    """Each dungeon's map as CAVES_WITH_SEVERAL_INTERIORS has a cave: the interior of each of its entrances -> the
    interiors of the others that the map leads to from it."""
    return [
        {
            DUNGEON_WAYS_IN[way_in]: frozenset(DUNGEON_WAYS_IN[other] for other in joined if other in DUNGEON_WAYS_IN)
            for way_in, joined in ways_in_joined.items()
            if way_in in DUNGEON_WAYS_IN
        }
        for ways_in_joined in overworld.dungeon_ways_in_joined()
    ]


def _groups_walked_between(interiors: Sequence[str], walked_to: Mapping[str, frozenset[str]]) -> list[list[str]]:
    """These interiors of a cave in groups: two are in the same group if the player can walk from one to the other
    inside, directly or by way of others of them. Only the groups of two or more."""
    group_of = {interior: [interior] for interior in interiors}
    for interior, other in itertools.combinations(interiors, 2):
        if (other in walked_to[interior] or interior in walked_to[other]) and group_of[interior] is not group_of[other]:
            joined = group_of[interior] + group_of[other]
            for member in joined:
                group_of[member] = joined
    groups = []
    for group in group_of.values():
        if len(group) > 1 and group not in groups:
            groups.append(group)
    return groups


def _interiors_with_lines_under_mouse(overworld: Overworld, under_mouse: Spot | None) -> frozenset[str]:
    """The interiors of the cave or dungeon that the entrance under the mouse leads into, if cave_lines draws its
    lines: the markers of the entrances that lead to them are drawn over those lines."""
    interior_under_mouse = overworld.leads_to(under_mouse.name) if isinstance(under_mouse, Entrance) else None
    if overworld.settings["cave_lines"] == CAVE_LINES_NEVER:
        return frozenset()
    caves = [*CAVES_WITH_SEVERAL_INTERIORS, *_dungeons_as_caves(overworld)]
    return frozenset(interior for walked_to in caves if interior_under_mouse in walked_to for interior in walked_to)


def cave_lines(overworld: Overworld, under_mouse: Spot | None) -> list[CaveLine]:
    """The lines between the entrances in entrances_drawn that are found to lead into the same cave or dungeon, where
    the player can walk from one to another inside it: see CAVES_WITH_SEVERAL_INTERIORS, and GraphModel.ways_in_joined
    for a dungeon, which goes by its map. Two entrances have a line between them. Three or more each have a line to
    the point in the middle of them. Each cave and dungeon has its own colour, whichever of its entrances are found.

    The Connector Lines setting says which lines are drawn: every cave's and dungeon's, only those of the one that
    the entrance under the mouse leads into, or none."""
    when_drawn = overworld.settings["cave_lines"]
    if when_drawn == CAVE_LINES_NEVER:
        return []
    interior_under_mouse = overworld.leads_to(under_mouse.name) if isinstance(under_mouse, Entrance) else None
    entrance_found_for = {overworld.leads_to(entrance.name): entrance for entrance in entrances_drawn(overworld)}
    caves = [*CAVES_WITH_SEVERAL_INTERIORS, *_dungeons_as_caves(overworld)]
    lines = []

    def add_line(start: drawing.Vector, end: drawing.Vector, one_way: bool, cave: tuple[str, bool], curved_below: float = 0.0) -> None:
        colour, is_under_mouse = cave
        (x, y), (other_x, other_y) = start, end
        along_x, along_y = other_x - x, other_y - y
        length = math.hypot(along_x, along_y)
        # How far the middle of the line is moved off the straight line, and which way: at a right angle to it
        moved = max(0.0, curved_below - length) * CAVE_LINE_CURVE
        aside_x, aside_y = (along_y / length, -along_x / length) if length else (0.0, -1.0)
        # Each end's control point is aside from it, and outwards from the other end by CAVE_LINE_WIDENED of that: the
        # curve is wider than the ends are apart, and is along the straight line around its middle. Its middle is
        # three quarters as far aside as the control points
        control_aside_x, control_aside_y = aside_x * moved * 4 / 3, aside_y * moved * 4 / 3
        outwards_x, outwards_y = -control_aside_y * CAVE_LINE_WIDENED, control_aside_x * CAVE_LINE_WIDENED
        controls = (
            x + control_aside_x - outwards_x,
            y + control_aside_y - outwards_y,
            other_x + control_aside_x + outwards_x,
            other_y + control_aside_y + outwards_y,
        )
        chevrons = _chevrons_along((start, controls[:2], controls[2:], end)) if one_way and length else ()
        lines.append(CaveLine(x, y, other_x, other_y, *controls, colour, chevrons, is_under_mouse=is_under_mouse))

    for walked_to, cave_colour in zip(caves, style.link_colours(len(caves)), strict=True):
        colour = (cave_colour, interior_under_mouse in walked_to)
        if when_drawn == CAVE_LINES_ON_HOVER and interior_under_mouse not in walked_to:
            continue
        interiors_found = [interior for interior in sorted(walked_to) if interior in entrance_found_for]
        for group in _groups_walked_between(interiors_found, walked_to):
            marker = {interior: spot_picture_point(entrance_found_for[interior]) for interior in group}
            if len(group) == 2:
                interior, other = group
                walked_there, walked_back = other in walked_to[interior], interior in walked_to[other]
                walked_from, walked_into = (interior, other) if walked_there else (other, interior)
                add_line(marker[walked_from], marker[walked_into], not (walked_there and walked_back), colour, CAVE_LINE_CURVED_BELOW)
                continue
            middle = (sum(x for x, _y in marker.values()) / len(group), sum(y for _x, y in marker.values()) / len(group))
            for interior in group:
                others = set(group) - {interior}
                walks_out, is_walked_to = bool(walked_to[interior] & others), any(interior in walked_to[other] for other in others)
                if is_walked_to and not walks_out:
                    add_line(middle, marker[interior], True, colour)
                else:
                    add_line(marker[interior], middle, not is_walked_to, colour)
    return lines


@dataclass(frozen=True)
class CheckSquare:
    """A check's square on the map. Everything is in picture pixels."""

    check: str
    x: float  # the square's centre
    y: float
    side: float
    outline: float  # width of the square's outline
    colours: style.CheckStyle
    is_under_mouse: bool = False  # as Marker's


def check_squares(overworld: Overworld, under_mouse: Spot | None) -> list[CheckSquare]:
    """The square of each check in checks_drawn, drawn like a dungeon's check: collected, one the player can
    collect, one their items do not let them collect, or one nothing found so far leads to."""
    reached = overworld.reached()
    drawn = []
    for check in checks_drawn(overworld):
        if check.name in overworld.progress.collected:
            colours = style.CHECK_COLLECTED
        else:
            colours = style.CHECK_STYLES[overworld.check_state(check.name, reached)]
        hot = check == under_mouse
        side, outline = (CHECK_SIDE + HOT_CHECK_GROWTH, style.HOT_DOT_OUTLINE) if hot else (CHECK_SIDE, CHECK_OUTLINE)
        drawn.append(CheckSquare(check.name, *spot_picture_point(check), side, outline, colours, hot))
    return drawn


@dataclass(frozen=True)
class MapIcon:
    """A picture drawn on the map: a dungeon's medallion, a lamp on an entrance found to be a dark room, or the icon
    an entrance is marked with. Everything is in picture pixels."""

    x: float  # the icon's centre
    y: float
    side: float  # of the square the picture is drawn in, as large as fits with its own proportions, in the middle
    # Of kind "item", "entrance_icon" for the icon an entrance is marked with, or "icon" before a cave's count
    picture: drawing.Picture
    disc: DoorLook | None = None  # a circle drawn behind the picture, with the same centre. None: there is none
    is_under_mouse: bool = False  # as Marker's


# Where each dungeon's counts of checks are drawn: dungeon -> (an entrance of it in the original game, how far the
# text's centre is right of the entrance's position and how far below it, in picture pixels)
DUNGEON_COUNT_PLACES = {
    "Hyrule_Castle": ("Hyrule Castle Entrance (South)", 0, 12),
    "Eastern_Palace": ("Eastern Palace", 0, 12),
    "Desert_Palace": ("Desert Palace Entrance (South)", 0, 12),
    "Tower_of_Hera": ("Tower of Hera", 0, 12),
    "Castle_Tower": ("Agahnims Tower", 0, -12),
    "Palace_of_Darkness": ("Palace of Darkness", 0, 12),
    "Swamp_Palace": ("Swamp Palace", 0, 12),
    "Skull_Woods": ("Skull Woods First Section Door", 0, 38),  # under the two holes south of it
    "Thieves_Town": ("Thieves Town", 0, 12),
    "Ice_Palace": ("Ice Palace", 0, 12),
    "Misery_Mire": ("Misery Mire", 0, 32),  # under its medallion
    "Turtle_Rock": ("Turtle Rock", 0, 12),
    "Ganons_Tower": ("Ganons Tower", 0, 12),
}
DUNGEON_COUNT_HEIGHT = 9  # of a line of the text, in picture pixels
# The font of the text: a file of the tracker's own, so that both UIs draw the counts alike on any computer. It
# is the font's bold face
DUNGEON_COUNT_FONT = "DejaVu Sans Mono"
DUNGEON_COUNT_FONT_FILE = Path(__file__).parent.parent.parent / "data" / "fonts" / "DejaVuSansMono-Bold.ttf"


@dataclass(frozen=True)
class MapText:
    """A line of text drawn on the map. A line of a dungeon's counts: its checks as collected/in logic/out of logic,
    or under that how many of its doors not linked yet the player can go out by. Or a cave's count of pots or of
    enemies. Or the name of the interior that the
    entrance under the mouse leads to. Everything is in picture pixels."""

    x: float  # the text's centre
    y: float  # the text's baseline: the bottom of its digits
    text: str
    height: float = DUNGEON_COUNT_HEIGHT
    font: str = DUNGEON_COUNT_FONT  # drawn bold. The UIs load it from DUNGEON_COUNT_FONT_FILE
    colour: str = "white"
    edge: str = "black"  # the text is outlined in it, so that it shows on any part of the picture


# Interior that is a way into a dungeon -> the lines of text in the marker of an entrance found to lead to it: the
# way in's WAY_IN_TEXTS text
WAY_IN_LABELS = {interior: WAY_IN_TEXTS[way_in].split("\n") for way_in, interior in DUNGEON_WAYS_IN.items() if way_in in WAY_IN_TEXTS}
LARGE_MARKER_RADIUS = 8  # of a marker that holds that text or an icon, in picture pixels
# The height of the text of a label of one line and of one of two lines, and the gap between two lines, each as a
# fraction of the marker's radius
WAY_IN_LABEL_HEIGHTS, WAY_IN_LABEL_LINE_GAP = (0.9, 0.75), 0.125


def large_marker_radius(entrance: Entrance, under_mouse: Spot | None) -> float:
    """The radius of the circle that holds a dungeon's abbreviation or an icon. It is larger under the mouse."""
    return LARGE_MARKER_RADIUS + (HOT_CHECK_GROWTH / 2 if entrance == under_mouse else 0)


def _way_in_label_lines(entrance: Entrance, interior: str, under_mouse: Spot | None) -> tuple[MapText, ...]:
    """The lines of the abbreviation of the way into a dungeon, in the marker of an entrance found to lead to it.
    interior: the way in, one of WAY_IN_LABELS."""
    lines = WAY_IN_LABELS[interior]
    radius = large_marker_radius(entrance, under_mouse)
    height = radius * WAY_IN_LABEL_HEIGHTS[len(lines) - 1]
    # The capitals are as tall as the digits. The lines together are centred on the entrance
    capital_height, gap = height * DIGIT_HEIGHT, radius * WAY_IN_LABEL_LINE_GAP
    x, y = spot_picture_point(entrance)
    top = y - (len(lines) * capital_height + (len(lines) - 1) * gap) / 2
    return tuple(MapText(x, top + capital_height + line_number * (capital_height + gap), line, height) for line_number, line in enumerate(lines))


DUNGEON_COUNT_PICTURE_SIDE = 9  # of the picture before a line of counts, in picture pixels
DUNGEON_COUNT_PICTURE_GAP = 1.5  # between the picture and the text
# How wide a character of DUNGEON_COUNT_FONT is, as a fraction of the text's height: 1233 of its 2048 units
CHARACTER_WIDTH = 1233 / 2048
# How tall a digit of it is, as the same fraction: 1493 of its 2048 units
DIGIT_HEIGHT = 1493 / 2048


def _dungeon_count_lines(overworld: Overworld) -> list[tuple[MapText, MapIcon]]:
    """Each line of the dungeons' counts with the picture before it: a chest before a dungeon's checks, and on a
    second line a door before its doors not linked yet that the player can go out by, if it has any. A line and
    its picture are centred together on the line's position. None if the Checks setting is off."""
    if not overworld.settings["show_checks"]:
        return []
    drawn = []
    for dungeon, counts in overworld.dungeon_check_counts().items():
        entrance, right_of_entrance, below_entrance = DUNGEON_COUNT_PLACES[dungeon]
        x, y = spot_picture_point(ENTRANCES[entrance])
        x, y = x + right_of_entrance, y + below_entrance
        lines = [(CHEST_PICTURE, f"{counts.collected}/{counts.in_logic}/{counts.out_of_logic}")]
        if counts.open_doors:
            lines.append((DOOR_PICTURE, str(counts.open_doors)))
        # Counts above their entrance go up from the position, so that the second line is not on the entrance
        top = y - (len(lines) - 1) * DUNGEON_COUNT_HEIGHT if below_entrance < 0 else y
        for place, (picture, text) in enumerate(lines):
            drawn.append(_count_line(x, top + place * DUNGEON_COUNT_HEIGHT, drawing.Picture("item", picture), text))
    return drawn


def _count_line(x: float, y: float, picture: drawing.Picture, text: str) -> tuple[MapText, MapIcon]:
    """A line of counts with the picture before it, centred together on (x, y)."""
    text_width = DUNGEON_COUNT_HEIGHT * CHARACTER_WIDTH * len(text)
    left = x - (DUNGEON_COUNT_PICTURE_SIDE + DUNGEON_COUNT_PICTURE_GAP + text_width) / 2
    text_x = left + DUNGEON_COUNT_PICTURE_SIDE + DUNGEON_COUNT_PICTURE_GAP + text_width / 2
    icon = MapIcon(left + DUNGEON_COUNT_PICTURE_SIDE / 2, y, DUNGEON_COUNT_PICTURE_SIDE, picture)
    # The digits' middle is level with the picture's
    return MapText(text_x, y + DUNGEON_COUNT_HEIGHT * DIGIT_HEIGHT / 2, text), icon


DROP_COUNT_KINDS = ("enemy", "pot")  # the order of the counts in interior_preview's box


def map_counts(overworld: Overworld) -> list[MapText]:
    """The text of each line of counts on the map: the dungeons', near each dungeon's entrance in the original
    game."""
    return [count for count, _icon in _dungeon_count_lines(overworld)]


def map_count_pictures(overworld: Overworld) -> list[MapIcon]:
    """The picture before each line of map_counts."""
    return [icon for _count, icon in _dungeon_count_lines(overworld)]


# The interior that the entrance under the mouse leads to is shown in a box by its marker. The longer side of its
# room's picture, how far the box is from the marker's centre, the space between the picture and the name under it,
# the space inside the box around them, and the width of the box's outline. All in picture pixels
INTERIOR_PREVIEW_SIDE, INTERIOR_PREVIEW_FROM_MARKER, INTERIOR_PREVIEW_NAME_GAP = 64, 8, 1
INTERIOR_PREVIEW_PADDING, INTERIOR_PREVIEW_OUTLINE = 3, 1
# Interior that is a way into a dungeon -> that way in, by its name on the dungeons' maps
WAYS_INTO_DUNGEONS = {interior: way_in for way_in, interior in DUNGEON_WAYS_IN.items()}


@dataclass(frozen=True)
class InteriorPreview:
    """What the entrance under the mouse leads to, as drawn by its marker: a box with the picture of the interior's
    room, the interior's name under it, and under that its counts of enemies and pots. Everything is in picture
    pixels."""

    name_lines: tuple[MapText, ...]  # the name, a line of it each, from the top
    # The box
    left: float
    top: float
    width: float
    height: float
    # The picture, stretched over its rectangle: of an interior's room (pictures.interior), or of the supertile that a
    # way into a dungeon comes into. With neither, only the name is drawn
    pictured_interior: str | None = None
    pictured_tile: tuple[int, int] | None = None
    picture_left: float = 0
    picture_top: float = 0
    picture_width: float = 0
    picture_height: float = 0
    fill: str = style.INTERIOR_PREVIEW_FILL
    edge: str = style.INTERIOR_PREVIEW_EDGE
    outline: float = INTERIOR_PREVIEW_OUTLINE  # the width of the box's edge
    # Under the name: how many of the interior's enemies, and of its pots, are checks not collected yet, each a line
    # with its picture, for those it has any of
    counts: tuple[MapText, ...] = ()
    count_pictures: tuple[MapIcon, ...] = ()


def _line_crosses_box(line: CaveLine, left: float, top: float, right: float, bottom: float) -> bool:
    """Whether any of a line is inside a box. The line is taken as the curve it is drawn as."""

    def piece_crosses_box(start: drawing.Vector, end: drawing.Vector) -> bool:
        # The part of the piece inside each pair of the box's sides, as fractions of its length. The piece crosses
        # the box if the two parts overlap
        entered, left_at = 0.0, 1.0
        for start_along, length, low, high in ((start[0], end[0] - start[0], left, right), (start[1], end[1] - start[1], top, bottom)):
            if length == 0:
                if not low <= start_along <= high:
                    return False
                continue
            first, second = sorted(((low - start_along) / length, (high - start_along) / length))
            entered, left_at = max(entered, first), min(left_at, second)
        return entered <= left_at

    return any(piece_crosses_box(start, end) for start, end in itertools.pairwise(_points_along(cave_line_curve(line))))


def interior_preview(overworld: Overworld, under_mouse: Spot | None) -> InteriorPreview | None:
    """The preview of what the entrance under the mouse leads to. None if the mouse is over no entrance, or over one
    that has not been found. It is above the marker, or below it where it would go past the top of the map's picture,
    and is moved sideways to stay in the picture.

    A way into a dungeon has the picture of the supertile it comes into, if a dungeon's map has that entrance."""
    if not isinstance(under_mouse, Entrance):
        return None
    leads_to = overworld.leads_to(under_mouse.name)
    if leads_to is None:
        return None
    pictured_interior, picture_width, picture_height = None, 0.0, 0.0
    pictured_tile = overworld.dungeon_way_in_tiles().get(WAYS_INTO_DUNGEONS.get(leads_to, ""))
    if pictured_tile is not None:
        picture_width = picture_height = float(INTERIOR_PREVIEW_SIDE)
    elif leads_to in INTERIOR_ROOMS:
        pictured_interior = leads_to
        _room, (room_left, room_top, room_right, room_bottom) = INTERIOR_ROOMS[leads_to]
        shrink = INTERIOR_PREVIEW_SIDE / max(room_right - room_left, room_bottom - room_top)
        picture_width, picture_height = (room_right - room_left) * shrink, (room_bottom - room_top) * shrink
    # A name wider than a picture can be is split in two lines, at the space that leaves the longer line shortest.
    # The box is as wide as the name's lines need
    character_width = DUNGEON_COUNT_HEIGHT * CHARACTER_WIDTH
    name_lines = [leads_to]
    words = leads_to.split(" ")
    if character_width * len(leads_to) > INTERIOR_PREVIEW_SIDE and len(words) > 1:
        ways_to_split = [[" ".join(words[:first_of_second_line]), " ".join(words[first_of_second_line:])] for first_of_second_line in range(1, len(words))]
        name_lines = min(ways_to_split, key=lambda lines: max(len(line) for line in lines))
    name_width = character_width * max(len(line) for line in name_lines)
    width = max(picture_width, name_width) + 2 * INTERIOR_PREVIEW_PADDING
    name_height = DUNGEON_COUNT_HEIGHT * len(name_lines)
    drops_left = overworld.drops_left_inside(leads_to) if overworld.settings["show_checks"] else []
    numbers_left = {kind: sum(drop.kind == kind for drop in drops_left) for kind in DROP_COUNT_KINDS}
    counted = [(kind, number) for kind, number in numbers_left.items() if number]
    text_height = name_height + DUNGEON_COUNT_HEIGHT * len(counted)
    height = text_height + (picture_height + INTERIOR_PREVIEW_NAME_GAP if picture_height else 0) + 2 * INTERIOR_PREVIEW_PADDING
    marker_x, marker_y = spot_picture_point(under_mouse)
    # The places the box can have, as its left and top: above the marker, below it, right of it and left of it, each
    # moved along the marker's side to stay in the picture. The first that is in the picture and that no connector
    # line crosses is used, or else the one the fewest lines cross
    beside_x = min(max(marker_x - width / 2, 0), PICTURE_WIDTH - width)
    beside_y = min(max(marker_y - height / 2, 0), PICTURE_HEIGHT - height)
    places = [
        (beside_x, marker_y - INTERIOR_PREVIEW_FROM_MARKER - height),
        (beside_x, marker_y + INTERIOR_PREVIEW_FROM_MARKER),
        (marker_x + INTERIOR_PREVIEW_FROM_MARKER, beside_y),
        (marker_x - INTERIOR_PREVIEW_FROM_MARKER - width, beside_y),
    ]
    places = [(left, top) for left, top in places if 0 <= left <= PICTURE_WIDTH - width and 0 <= top <= PICTURE_HEIGHT - height]
    # Only the lines of the cave or dungeon that this entrance leads into: those in the colour of the line from it
    every_line = cave_lines(overworld, under_mouse)
    own_colours = {line.colour for line in every_line if (marker_x, marker_y) in ((line.x, line.y), (line.other_x, line.other_y))}
    lines = [line for line in every_line if line.colour in own_colours]

    def lines_crossing(place: tuple[float, float]) -> int:
        left, top = place
        return sum(_line_crosses_box(line, left, top, left + width, top + height) for line in lines)

    left, top = min(places, key=lines_crossing)
    centre_x = left + width / 2
    # The digits and capitals of each line of the name are in the middle of the line. The name's lines and then the
    # counts are the last in the box
    text_top = top + height - INTERIOR_PREVIEW_PADDING - text_height
    first_baseline = text_top + DUNGEON_COUNT_HEIGHT * (1 + DIGIT_HEIGHT) / 2
    count_lines = [
        _count_line(centre_x, text_top + name_height + (place + 0.5) * DUNGEON_COUNT_HEIGHT, drawing.COUNT_PICTURES[kind], str(number))
        for place, (kind, number) in enumerate(counted)
    ]
    return InteriorPreview(
        tuple(MapText(centre_x, first_baseline + number * DUNGEON_COUNT_HEIGHT, line) for number, line in enumerate(name_lines)),
        centre_x - width / 2,
        top,
        width,
        height,
        pictured_interior,
        pictured_tile,
        centre_x - picture_width / 2,
        top + INTERIOR_PREVIEW_PADDING,
        picture_width,
        picture_height,
        counts=tuple(count for count, _icon in count_lines),
        count_pictures=tuple(icon for _count, icon in count_lines),
    )


def medallion_picture(medallion: str) -> str:
    """The name of the picture (gui/Doors/items.py) of a medallion, or of UNKNOWN_MEDALLION."""
    return UNKNOWN_MEDALLION_PICTURE if medallion == UNKNOWN_MEDALLION else PICTURE_NAMES.get(medallion, medallion)


def map_icons(overworld: Overworld, under_mouse: Spot | None) -> list[MapIcon]:
    """The icons on the map. Each is larger while the mouse is over it.

    Each of MEDALLION_SPOTS has the medallion recorded for its dungeon. Each entrance found to be a dark room has a
    lamp in place of its marker, in a circle whose outline says whether the player has the lamp to go and look. The
    icon an entrance is marked with is not among them: it is its Marker's, and a dark room marked with one has no
    lamp."""
    lamp_circle_outline = style.DOOR_OPEN if "Lamp" in overworld.progress.items else style.BLOCKED
    dark_rooms = [
        entrance
        for entrance in entrances_drawn(overworld)
        if overworld.leads_to(entrance.name) == DARK_ROOM and overworld.icon_at(entrance.name) is None
    ]

    def growth(spot: Spot) -> float:
        return HOT_CHECK_GROWTH if spot == under_mouse else 0

    def lamp(entrance: Entrance) -> MapIcon:
        side = LAMP_SIDE + growth(entrance)
        circle = DoorLook(LAMP_CIRCLE_FILL, lamp_circle_outline, side / 2 + LAMP_CIRCLE_MARGIN, LAMP_CIRCLE_OUTLINE)
        return MapIcon(*spot_picture_point(entrance), side, drawing.Picture("item", "Lamp"), circle, entrance == under_mouse)

    def medallion(spot: MedallionSpot) -> MapIcon:
        picture = drawing.Picture("item", medallion_picture(overworld.medallion_of(spot.name)))
        return MapIcon(*spot_picture_point(spot), MEDALLION_SIDE + growth(spot), picture, is_under_mouse=spot == under_mouse)

    return [*map(lamp, dark_rooms), *map(medallion, MEDALLION_SPOTS)]


def status_text(overworld: Overworld, under_mouse: Spot | None) -> str:
    """The status line's text while the overworld's tab is shown."""
    if under_mouse is None:
        return ""
    if isinstance(under_mouse, Check):
        return hover.check_text(overworld.progress, under_mouse.name)
    if isinstance(under_mouse, MedallionSpot):
        return f"{under_mouse.name} medallion: {dict(MEDALLION_CHOICES)[overworld.medallion_of(under_mouse.name)]}"
    leads_to = overworld.leads_to(under_mouse.name)
    icon = overworld.icon_at(under_mouse.name)
    notes = [*([f"leads to {leads_to}"] if leads_to is not None else []), *([f"marked {icon}"] if icon is not None else [])]
    return f"{under_mouse.name}: {', '.join(notes)}" if notes else under_mouse.name


def player_on_picture(overworld: Overworld) -> tuple[float, float] | None:
    """The player's position in picture pixels. None if the player is not on the overworld."""
    player = overworld.player
    return None if player is None else picture_point(player.in_dark_world, player.x, player.y)


def spot_at(overworld: Overworld, view_x: float, view_y: float, view: View) -> Spot | None:
    """The entrance or check drawn at a point of the view, or None. If several are within CLICK_REACH of the point,
    the closest one."""
    fitted = fit(view)
    if fitted.scale == 0:
        return None
    mouse_x, mouse_y = fitted.picture_point(view_x, view_y)
    closest, closest_distance = None, float(CLICK_REACH)
    for spot in (*entrances_drawn(overworld), *checks_drawn(overworld), *MEDALLION_SPOTS):
        x, y = spot_picture_point(spot)
        distance = math.hypot(mouse_x - x, mouse_y - y)
        if distance <= closest_distance:
            closest, closest_distance = spot, distance
    return closest
