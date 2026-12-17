"""Generate data/overworld: a picture of the light world and one of the dark world, drawn from the game's own map data,
tiles and palettes. A world is 8 areas by 8, and an area is 512 pixels each way, so a world is drawn 4096 pixels each
way and then reduced to the side asked for. The pictures show the map as it is when the game starts: no sprites, no
overlays, and the animated tiles in their first frame. The sky behind Death Mountain and the pyramid is drawn.

Each world is drawn twice: as it is in the game, and as an inverted seed of the door randomizer has it, which is the
game's map with the randomizer's changes of blocks for a seed whose every area is swapped.

    uv run tools/make_overworld.py <the game's ROM, Japanese version 1.0> [side of each picture, 4096 if not given]
"""

import json
import math
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

import gui.Doors.randomizer  # noqa: E402, F401  (has to be imported before the randomizer's own modules)
from ALttPDoorRandomizer.source.overworld import OWTileChanges  # noqa: E402
from gui.Doors.overworld import GAME_PIXELS_PER_PICTURE_PIXEL, PICTURE_BORDER  # noqa: E402
from tools.make_numbers import SHEET_TABLES, TILE, decompress  # noqa: E402

OVERWORLD = ROOT / "data" / "overworld"
# The border of each world, as tools/edit_overworld_border.py saves it. While the file is there the pictures have its
# border, and without it they have the one that extend_world makes
BORDER_FILE = ROOT / "tools" / "overworld_border.json"
WORLD_NAMES = ("lightworld", "darkworld")  # the dark world's areas are the light world's + DARK_WORLD
INVERTED_SUFFIX = "_inverted"  # added to a world's name for the picture of it in an inverted seed
DARK_WORLD = 0x40
AREAS_ACROSS = 8  # a world is this many areas each way
AREA_SIDE = 512  # of an area, in pixels
FULL_SIDE = AREAS_ACROSS * AREA_SIDE
DEFAULT_SIDE = FULL_SIDE

# An area's map is 16 by 16 blocks of 32 pixels. A block's number is two bytes, and the map's high bytes and low bytes
# are compressed apart. Each table has a 3 byte SNES address for each area: MAP_HIGH_BYTES of the high bytes and
# MAP_LOW_BYTES of the low bytes
MAP_HIGH_BYTES = 0x176B1
MAP_LOW_BYTES = 0x17891
BLOCKS_ACROSS = 16
BLOCK_SIDE = TILE * 2  # of a 16 pixel block
AREA_BLOCKS = BLOCKS_ACROSS * 2  # an area is this many 16 pixel blocks each way
WORLD_BLOCKS = AREAS_ACROSS * AREA_BLOCKS
# The pictures go on past the game's map: the land is continued this many 16 pixel blocks beyond each world's edges,
# but for the edge where the two worlds are drawn side by side
BORDER_BLOCKS = round(PICTURE_BORDER * GAME_PIXELS_PER_PICTURE_PIXEL) // BLOCK_SIDE
CANDIDATES = 48  # how many blocks are tried at each place of the border
# What a block costs next to one that the game's map never has it next to: more than anything else a line can cost,
# so that it is chosen only where no block fits. The cost of a block that the map does have there is the logarithm
# of how often, and is under 9: a world has under e^9 blocks
NEVER_ADJACENT_COST = 100000.0
# The same for a block on the outer side of one that the map never has it there of. It is less, so that where the
# line before has two blocks that do not fit, this line puts in a block that fits them both rather than repeat them
NEVER_OUTWARD_COST = 50000.0
CANDIDATES_AFTER = 4  # how many blocks are tried after each block of a pair that does not fit
FEWEST_TOGETHER = 3  # see count_steps_to
STEP_COST = 8.0  # what a block costs that open ground can follow (see find_own_cost in extend_world)
PLAIN_GROUND_COST = 3.0  # what a block of open ground costs that is not a forest's leaves
LEAVES_BESIDE_ANY_COST = 15.0  # see cost_after in continue_line
# A cliff meets the top edge of each world's map between the woods and Death Mountain, in the same columns of both
# worlds. The forest rules would close it over, so it is set by hand: in the border above the map the two blocks of
# the cliff's side are repeated straight up, and those columns and the high ground behind them are not made forest
CLIFF_BESIDE_WOODS = (81, 82)
NOT_FOREST_ABOVE_MAP = range(81, 96)
EDGE_OF_FOREST_SHARE = 0.1  # of a block's neighbours in the map are leaves, if it is the edge of a forest
FOREST_SHARE = 0.1  # see forests in extend_world
GROUND_OF_FOREST_SHARE = 0.1  # see ground_of_forest in extend_world
CLOSE_FOREST_COST = 2.0  # see leaves in extend_world
# A block is open ground if the world has at least FEWEST_OF_OPEN_GROUND of it, and at least OPEN_GROUND_SHARE of
# them have the same block again at one of OPEN_GROUND_REPEATS across, and as many at one of them down. A forest's
# leaves repeat every 3 blocks across and every 6 down
FEWEST_OF_OPEN_GROUND = 50
OPEN_GROUND_SHARE = 0.35
OPEN_GROUND_REPEATS = [(0, 1), (0, 2), (0, 3), (1, 0), (2, 0), (3, 0), (4, 0), (5, 0), (6, 0)]  # (rows on, columns on)
# Above each Death Mountain the border settles into open sky, which is this block in that world. A block there
# costs RARE times PLAIN_WEIGHT_PER_BLOCK for each block of distance from the game's map, and open sky next to a
# block that the map never has it next to costs CUT_TO_OPEN_SKY_COST
OPEN_SKY = {0: 0x110, DARK_WORLD: 0x84D}
RARE = 8.0
PLAIN_WEIGHT_PER_BLOCK = 0.15
CUT_TO_OPEN_SKY_COST = 15.0
# The four 16 pixel blocks that a 32 pixel block is made of, one table for each: top left, top right, bottom left and
# bottom right. A table has 6 bytes for every four 32 pixel blocks: the low byte of each one's 16 pixel block, then two
# bytes with the top 4 bits of each
QUARTER_TABLES = (0x18000, 0x1B3C0, 0x20000, 0x233C0)
# The four tiles of each 16 pixel block, a word each, in the order top left, top right, bottom left, bottom right. A
# word's low 10 bits are the tile, bits 10 to 12 are the palette, bit 14 flips the tile left to right and bit 15 top to
# bottom
BLOCK_TILES = 0x78000
# One byte for each light world area: 0x20 if it is the top left quarter of a large area, which is four areas drawn
# with the tiles and palettes of that quarter
LARGE_AREAS = 0x1273B
IS_LARGE = 0x20

# The background's tiles are eight sheets of 64. Each of these tables has a row of sheets for each tileset
MAIN_TILESETS = 0x60B3  # eight sheets, one for each place
AUX_TILESETS = 0x5DD7  # four sheets, for places 3 to 6. A sheet of 0 leaves the main tileset's sheet in its place
AREA_AUX_TILESETS = 0x7C9C  # one byte for each area: its row in AUX_TILESETS
MAIN_TILESET = {0: 0x20, DARK_WORLD: 0x21}  # a world -> its row in MAIN_TILESETS
SHEET_TILES = 64
SHEET_BYTES = SHEET_TILES * 24  # a sheet has 3 bits per pixel: 24 bytes for each tile
# The sheets in these places are drawn with the second eight colours of a palette, the others with the first eight
SECOND_HALF_PLACES = (0, 3, 4, 5)
# The first 32 tiles of the last place are the animated ones. The game copies each frame there from another sheet.
# This is the sheet with the first frame: the first is for Death Mountain, the second for every other area
ANIMATED_SHEETS = (0x59, 0x5B)
ANIMATED_TILES = 32
# The areas of Death Mountain that are an area of their own or the top left quarter of a large one. Add DARK_WORLD for
# the dark world's
DEATH_MOUNTAIN = (0x03, 0x05, 0x07)

# A colour is two bytes: 5 bits each of red, green and blue. The background is drawn with palettes 2 to 7 of the
# game's 16, which have 16 colours each. Colour 0 of a palette is transparent and shows BACKDROP
MAIN_PALETTES = 0xDE6C8  # 35 colours each: colours 1 to 7 of palettes 2 to 6
AUX_PALETTES = 0xDE86C  # 21 colours each: colours 9 to 15 of three palettes. An area has two, for 2 to 4 and 5 to 7
ANIMATED_PALETTES = 0xDE604  # 7 colours each: colours 1 to 7 of palette 7
AREA_PALETTE_SETS = 0x7D1C  # one byte for each area: its row in PALETTE_SETS
# Four bytes a row: the first aux palette, the second and the animated palette. An aux palette of 0x80 or more leaves
# the colours as they were, and no area's map uses the colours of an aux palette that its row leaves out
PALETTE_SETS = 0x67E74
# The main palette of each world, and of its Death Mountain
MAIN_PALETTE = {0: 0, DARK_WORLD: 1}
DEATH_MOUNTAIN_MAIN_PALETTE = {0: 2, DARK_WORLD: 3}
# The colour behind the map in each world, from the code at 0x5FEA8
BACKDROP = {0: 0x2669, DARK_WORLD: 0x2A32}
# An area the game draws a second map behind, where the area's own map is transparent -> the number of that map: the
# sky of each Death Mountain and of the pyramid. The colour behind both maps is black
BACKGROUNDS = {0x03: 0x95, 0x05: 0x95, 0x07: 0x95, 0x43: 0x9C, 0x45: 0x9C, 0x47: 0x9C, 0x5B: 0x96}

# The randomizer's changes to an area's map are a list of words (see OWTileChanges). A change gives a 16 pixel block
# and the address the game keeps that block's place at while the area is loaded: MAP_IN_MEMORY for the top left block
# of the area, 2 more for each block to the right and ROW_IN_MEMORY more for each block down. A row in memory is as
# long as a large area is wide, and a change to a large area is listed under its top left quarter.
MAP_IN_MEMORY = 0x2000
ROW_IN_MEMORY = 0x80
# The low 2 bits of a command word are its kind, with OWW_STOP set, and bits 8 to 14 are the number of blocks of a
# repeated one
COMMAND_KIND = OWTileChanges.OWW_STOP | 3
PLAYER = 1
# The randomizer's base patch, data/base2current.bps, has a second table of changes, which is in none of its Python
# modules: the patched ROM has an address for each area from 0x122741. Most of its changes wait for something to
# happen in the game. These are the ones it makes to a swapped area from the start: an area -> each address and the
# block put there.
BASE_PATCH_CHANGES = {
    # The ledge in front of Turtle Rock has no ladder until the area's flag 0x10 is set
    0x07: [(0x2A20, 0x152), (0x2A22, 0x152), (0x2AA0, 0x0E3), (0x2AA2, 0x0E3)],
    # The ground south of the pyramid where a portal is once Agahnim is beaten
    0x5B: [(0x3BBE, 0x034)],
}


class InvertedSeed:
    """As much of the randomizer's world as choosing an area's changes asks of one: an inverted seed with no glitches
    in its logic, whose overworld is not shuffled."""

    logic = {PLAYER: "noglitches"}
    owLayout = {PLAYER: "vanilla"}
    owCrossed = {PLAYER: "none"}
    owMixed = {PLAYER: False}

    def is_tile_swapped(self, area: int, player: int) -> bool:
        return True

    def is_atgt_swapped(self, player: int) -> bool:
        return True

    def check_for_owedge(self, name: str, player: int) -> None:
        return None  # the randomizer takes this as an edge that is connected, which every edge of this seed is


def read_word(rom: bytes, at: int) -> int:
    return rom[at] | rom[at + 1] << 8


def decompress_sheet(rom: bytes, sheet: int) -> bytes:
    bank, high, low = (rom[table + sheet] for table in SHEET_TABLES)
    return decompress(rom, (bank & 0x7F) * 0x8000 + ((high << 8 | low) & 0x7FFF))[:SHEET_BYTES]


def decompress_map(rom: bytes, start: int) -> bytes:
    """Half of an area's map, which is compressed in the ROM from start. The commands are those of a graphics sheet
    (see decompress in make_numbers), but for the offset of a copy, whose high byte is first here."""
    half = bytearray()
    at = start
    while rom[at] != 0xFF:
        kind, length = rom[at] >> 5, (rom[at] & 0x1F) + 1
        if kind == 7:
            kind, length = (rom[at] >> 2) & 7, (((rom[at] & 3) << 8) | rom[at + 1]) + 1
            at += 1
        at += 1
        if kind == 0:
            half += rom[at : at + length]
            at += length
        elif kind == 1:
            half += rom[at : at + 1] * length
            at += 1
        elif kind == 2:
            half += bytes(rom[at + (place & 1)] for place in range(length))
            at += 2
        elif kind == 3:
            half += bytes((rom[at] + place) & 0xFF for place in range(length))
            at += 1
        else:
            source = rom[at] << 8 | rom[at + 1]
            for place in range(length):
                half.append(half[source + place])
            at += 2
    return bytes(half)


def decode_tile(sheet: bytes, tile: int, add: int) -> list[bytes]:
    """A tile's colour indexes, by row. A tile is 24 bytes: two bytes for each row, one bit plane each, then a byte for
    each row with the third bit plane. The leftmost pixel is in bit 7. add is added to every index but 0."""
    rows = []
    for y in range(TILE):
        low, middle, high = sheet[tile * 24 + y * 2], sheet[tile * 24 + y * 2 + 1], sheet[tile * 24 + 16 + y]
        row = bytearray()
        for x in range(TILE):
            shift = 7 - x
            index = ((low >> shift) & 1) | ((middle >> shift) & 1) << 1 | ((high >> shift) & 1) << 2
            row.append(index + add if index else 0)
        rows.append(bytes(row))
    return rows


def convert_colour(word: int) -> tuple[int, int, int]:
    return (word & 0x1F) * 8, (word >> 5 & 0x1F) * 8, (word >> 10 & 0x1F) * 8


def read_colours(rom: bytes, at: int, count: int) -> list[tuple[int, int, int]]:
    return [convert_colour(read_word(rom, at + index * 2)) for index in range(count)]


def find_parents(rom: bytes) -> list[int]:
    """For each light world area, the area whose tiles and palettes it is drawn with: the top left quarter of the large
    area it is in, or itself."""
    parents = list(range(DARK_WORLD))
    for area in range(DARK_WORLD):
        if rom[LARGE_AREAS + area] == IS_LARGE and parents[area] == area:
            for quarter in (area + 1, area + AREAS_ACROSS, area + AREAS_ACROSS + 1):
                parents[quarter] = area
    return parents


def read_tiles(rom: bytes, world: int, parent: int, sheets: dict[int, bytes]) -> list[list[bytes]]:
    """The 512 background tiles of an area."""
    places = list(rom[MAIN_TILESETS + MAIN_TILESET[world] * 8 :][:8])
    aux = rom[AUX_TILESETS + rom[AREA_AUX_TILESETS + world + parent] * 4 :][:4]
    for place, sheet in enumerate(aux, start=3):
        if sheet:
            places[place] = sheet
    tiles = []
    for place, sheet in enumerate(places):
        if sheet not in sheets:
            sheets[sheet] = decompress_sheet(rom, sheet)
        add = 8 if place in SECOND_HALF_PLACES else 0
        tiles += [decode_tile(sheets[sheet], tile, add) for tile in range(SHEET_TILES)]
    animated = ANIMATED_SHEETS[0 if parent in DEATH_MOUNTAIN else 1]
    if animated not in sheets:
        sheets[animated] = decompress_sheet(rom, animated)
    for tile in range(ANIMATED_TILES):
        tiles[7 * SHEET_TILES + tile] = decode_tile(sheets[animated], tile, 0)
    return tiles


def read_palette(rom: bytes, world: int, parent: int) -> list[tuple[int, int, int]]:
    """The 256 colours an area is drawn with: 16 palettes of 16. The colours the map does not use are left black."""
    colours = [(0, 0, 0)] * 256
    on_death_mountain = parent in DEATH_MOUNTAIN
    main = (DEATH_MOUNTAIN_MAIN_PALETTE if on_death_mountain else MAIN_PALETTE)[world]
    for index, colour in enumerate(read_colours(rom, MAIN_PALETTES + main * 70, 35)):
        colours[(2 + index // 7) * 16 + 1 + index % 7] = colour
    first_aux, second_aux, animated = rom[PALETTE_SETS + rom[AREA_PALETTE_SETS + world + parent] * 4 :][:3]
    for aux, first_palette in ((first_aux, 2), (second_aux, 5)):
        if aux < 0x80:
            for index, colour in enumerate(read_colours(rom, AUX_PALETTES + aux * 42, 21)):
                colours[(first_palette + index // 7) * 16 + 9 + index % 7] = colour
    colours[7 * 16 + 1 : 7 * 16 + 8] = read_colours(rom, ANIMATED_PALETTES + animated * 14, 7)
    backdrop = 0 if world + parent in BACKGROUNDS else BACKDROP[world]
    for palette in range(16):
        colours[palette * 16] = convert_colour(backdrop)
    return colours


def read_blocks(rom: bytes, area: int) -> list[int]:
    """The 32 by 32 blocks of 16 pixels of an area's map, by row."""
    halves = []
    for table in (MAP_HIGH_BYTES, MAP_LOW_BYTES):
        bank, address = rom[table + area * 3 + 2], read_word(rom, table + area * 3)
        halves.append(decompress_map(rom, (bank & 0x7F) * 0x8000 + (address & 0x7FFF)))
        assert len(halves[-1]) == BLOCKS_ACROSS**2, (hex(area), len(halves[-1]))
    blocks = [0] * (BLOCKS_ACROSS * 2) ** 2
    for place in range(BLOCKS_ACROSS**2):
        large = halves[0][place] << 8 | halves[1][place]
        for quarter, table in enumerate(QUARTER_TABLES):
            at = table + large // 4 * 6
            top_bits = rom[at + 4 + large % 4 // 2]
            top_bits = top_bits & 0xF if large % 2 else top_bits >> 4
            row = place // BLOCKS_ACROSS * 2 + quarter // 2
            blocks[row * BLOCKS_ACROSS * 2 + place % BLOCKS_ACROSS * 2 + quarter % 2] = top_bits << 8 | rom[at + large % 4]
    return blocks


def list_block_changes(words: list[int]) -> list[tuple[int, int]]:
    """The changes that the randomizer's list of words for an area makes, in order: the address of a block's place
    and the block put there."""
    changes = []
    remaining = iter(words)
    for command in remaining:
        if command == OWTileChanges.OWW_END:
            break
        if command < OWTileChanges.OWW_STOP:  # one block, then its address
            changes.append((next(remaining), command))
            continue
        kind = command & COMMAND_KIND
        step = ROW_IN_MEMORY if command & OWTileChanges.OWW_VERTICAL else 2
        if kind == OWTileChanges.OWW_ARB_TILE_COPY:  # one block, then every address it goes to
            block = next(remaining)
            for address in remaining:
                changes.append((address & ~OWTileChanges.OWW_STOP, block))
                if address & OWTileChanges.OWW_STOP:
                    break
        elif kind == OWTileChanges.OWW_STRIPE:  # an address, then the blocks of a line from it
            address = next(remaining)
            for block in remaining:
                if block != OWTileChanges.OWW_SKIP:
                    changes.append((address, block & ~OWTileChanges.OWW_STOP))
                    if block & OWTileChanges.OWW_STOP:
                        break
                address += step
        else:  # a block and an address: a line of that block, or of the blocks that follow it in number
            first_block, address = next(remaining), next(remaining)
            block_step = 1 if kind == OWTileChanges.OWW_STRIPE_RLE_INC else 0
            for place in range(command >> 8 & 0x7F):
                changes.append((address + place * step, first_block + place * block_step))
    return changes


def find_inverted_changes() -> dict[int, dict[int, int]]:
    """The blocks an inverted seed of the randomizer changes: an area -> a place in the area's map, as read_blocks
    orders them -> the block the seed has there.

    Rom.py also writes the blocks and the tiles of the hole in the castle (set_inverted_mode, lines 3257 to 3272).
    They change nothing here: the hole is not open when the game starts, and the tiles they replace are those of the
    eye on the castle's wall, which the changes take off the map."""
    changed_blocks: dict[int, dict[int, int]] = {}
    seed = InvertedSeed()
    for parent in range(DARK_WORLD * 2):
        words = OWTileChanges.build_screen_overlay(parent, seed, PLAYER) or []
        for address, block in list_block_changes(words) + BASE_PATCH_CHANGES.get(parent, []):
            row, column = divmod((address - MAP_IN_MEMORY) // 2, ROW_IN_MEMORY // 2)
            area = parent + row // (BLOCKS_ACROSS * 2) * AREAS_ACROSS + column // (BLOCKS_ACROSS * 2)
            place = row % (BLOCKS_ACROSS * 2) * BLOCKS_ACROSS * 2 + column % (BLOCKS_ACROSS * 2)
            changed_blocks.setdefault(area, {})[place] = block
    return changed_blocks


def draw_block(rom: bytes, block: int, tiles: list[list[bytes]]) -> list[bytes]:
    """The 16 rows of a 16 pixel block, a byte for each pixel: its place in the area's 256 colours."""
    halves = []
    for quarter in range(4):
        word = read_word(rom, BLOCK_TILES + block * 8 + quarter * 2)
        rows = tiles[word & 0x1FF]
        if word & 0x8000:
            rows = rows[::-1]
        if word & 0x4000:
            rows = [row[::-1] for row in rows]
        palette = (word >> 10 & 7) * 16
        halves.append([bytes(index + palette if index else 0 for index in row) for row in rows])
    return [left + right for top in (0, 2) for left, right in zip(halves[top], halves[top + 1])]


def draw_blocks(rom: bytes, rows: list[list[int]], tiles: list[list[bytes]], drawn: dict[int, list[bytes]]) -> bytes:
    """Rows of 16 pixel blocks, a byte for each pixel: its place in the 256 colours. drawn holds the blocks drawn so
    far with these tiles."""
    pixels = bytearray()
    for in_row in rows:
        for block in in_row:
            if block not in drawn:
                drawn[block] = draw_block(rom, block, tiles)
        for y in range(BLOCK_SIDE):
            pixels += b"".join(drawn[block][y] for block in in_row)
    return bytes(pixels)


def read_world_blocks(rom: bytes, world: int, changed_blocks: dict[int, dict[int, int]]) -> dict[tuple[int, int], int]:
    """A world's map: (row, column) -> the 16 pixel block there. changed_blocks is as find_inverted_changes gives it,
    or empty for the game's own map."""
    in_world = {}
    for area in range(DARK_WORLD):
        blocks = read_blocks(rom, world + area)
        for place, block in changed_blocks.get(world + area, {}).items():
            blocks[place] = block
        top, left = area // AREAS_ACROSS * AREA_BLOCKS, area % AREAS_ACROSS * AREA_BLOCKS
        for place, block in enumerate(blocks):
            in_world[top + place // AREA_BLOCKS, left + place % AREA_BLOCKS] = block
    return in_world


def area_at(row: int, column: int) -> int:
    """The area that a block of a world's map is in. A block of the border is drawn as one of the nearest area."""
    nearest_row, nearest_column = (min(max(place, 0), WORLD_BLOCKS - 1) // AREA_BLOCKS for place in (row, column))
    return nearest_row * AREAS_ACROSS + nearest_column


def cost_of_count(counts: Counter, block: int) -> float:
    """What a block costs where it is as common as counts has it: more the rarer it is."""
    return -math.log(counts[block] / counts.total())


def count_steps_to(outward: dict[int, Counter], last: frozenset[int]) -> dict[int, int]:
    """Each block that the game's map has a line of blocks from to one of last, each on the outer side of the one
    before -> how many blocks that line has after the first, at the least.

    Two blocks that the map has together less than FEWEST_TOGETHER times are not taken as a way to go on: they are
    an odd spot of the map. One wall of the light world is right above flat ground, and taken as a rule that would
    let any wall stop dead."""
    often_outward = {
        block: {other for other, count in beside.items() if count >= FEWEST_TOGETHER} for block, beside in outward.items()
    }
    steps = dict.fromkeys(last, 0)
    while True:
        more = {block for block, beside in often_outward.items() if block not in steps and not steps.keys().isdisjoint(beside)}
        if not more:
            return steps
        steps |= dict.fromkeys(more, max(steps.values()) + 1)


def continue_line(
    inner: list[int],
    own_cost: list[dict[int, float]],
    outward: dict[int, Counter],
    along: dict[int, Counter],
    open_sky: int,
    leading_to_settled: Sequence[dict[int, int]],
    leaves: Sequence[frozenset[int]],
    cost_of_leaves_after: dict[int, float],
) -> list[int]:
    """The line of blocks that goes best on the outer side of a line of blocks, inner.

    outward has, for a block, how often each block is on its outer side in the game's map, and along how often each
    block comes after it in the line's direction. A block is chosen for each place so that the whole line is as
    likely as it can be by those counts: each block next to inner's, and each next to the one before it. So where
    the game's map has a block beside another, the line has it there too, and a tree or a cliff that the edge cut
    is finished the way the game finishes it.

    own_cost has, for each place, the blocks that can be drawn there and what each costs apart from its neighbours.
    leading_to_settled has, for each place, what count_steps_to gives for what the border settles into there: open
    ground, or open sky. Those follow at their own cost alone a block of inner that is not in leading_to_settled:
    the game's map cuts such a thing off at its edge, as it does the Tower of Hera, and has no way to finish it.
    Open sky can follow any other block too, at CUT_TO_OPEN_SKY_COST.

    leaves has, for each place, the blocks of a forest's leaves if the place is in a forest and no blocks if not.
    There they can follow any block without the map having them after it: cost_of_leaves_after has what that
    costs for some blocks, and for the others it is LEAVES_BESIDE_ANY_COST."""
    settled_with_steps = {id(steps): [block for block, lines in steps.items() if not lines] for steps in leading_to_settled}
    settled = [
        [block for block in settled_with_steps[id(steps)] if block in costs] for steps, costs in zip(leading_to_settled, own_cost)
    ]
    candidates = []
    for place, inner_block in enumerate(inner):
        beside = [block for block, _ in outward.get(inner_block, Counter()).most_common() if block in own_cost[place]]
        tried = beside[:CANDIDATES] or sorted(own_cost[place], key=own_cost[place].__getitem__)[:CANDIDATES]
        candidates.append(tried + [block for block in settled[place] if block not in tried])
    # Where two blocks of inner are a pair that the game's map never has, one area of the game meets another and
    # their land does not fit: the face of a cliff runs up into flat ground. The blocks that the map has after
    # the first of the pair are tried in place of the second, so that the cliff gets its rim there
    for place in range(1, len(inner)):
        if not along.get(inner[place - 1], Counter())[inner[place]]:
            for before in candidates[place - 1][:]:
                after = [block for block, _ in along.get(before, Counter()).most_common(CANDIDATES_AFTER) if block in own_cost[place]]
                candidates[place] += [block for block in after if block not in candidates[place]]

    def cost_beside(counts_beside: dict[int, Counter], place: int, first: int, block: int, never_cost: float) -> float:
        """What block costs next to first, by how often the map has it there."""
        # The map has a great deal of open ground. A block that it has next to open ground less than
        # FEWEST_TOGETHER times is an odd spot of it and does not count as going with it: one wall of the light
        # world is right above flat ground, and taken as a rule that would stop any wall dead
        is_by_open_ground = open_sky not in own_cost[place] and (first in settled[place] or block in settled[place])
        count = counts_beside.get(first, Counter())[block]
        if count >= (FEWEST_TOGETHER if is_by_open_ground else 1):
            return cost_of_count(counts_beside[first], block)
        return CUT_TO_OPEN_SKY_COST if open_sky in (first, block) else never_cost

    def cost_at(place: int, block: int) -> float:
        is_settled = block in settled[place]
        if is_settled and inner[place] not in leading_to_settled[place]:
            return own_cost[place][block]
        # A forest's leaves can follow some blocks that the map never has them after, so that the forest of the
        # line before goes on sideways over the gaps in it, and the border's forest is solid
        if block in leaves[place] and not outward.get(inner[place], Counter())[block]:
            # After any other block they cost more than that block does, so that a cliff several blocks wide
            # goes on with leaves on both sides of it, and a single path or trunk is closed over
            cost_after_any = own_cost[place].get(inner[place], 0.0) + LEAVES_BESIDE_ANY_COST
            return cost_of_leaves_after.get(inner[place], cost_after_any)
        return cost_beside(outward, place, inner[place], block, NEVER_OUTWARD_COST) + own_cost[place][block]

    # best[block]: the least cost of a line that ends in block at this place, and that line. A line is kept as (the
    # line before its last block, its last block), so that the lines of a place share what they have in common
    best = {block: (cost_at(0, block), (None, block)) for block in candidates[0]}
    for place in range(1, len(inner)):
        best_here = {}
        for block in candidates[place]:

            def cost_after(before: int) -> float:
                # A forest's leaves can be next to any block in the line that is not open ground, so that a
                # forest fills the border up to the cliff beside it and does not narrow away from it
                is_leaf_before, is_leaf = before in leaves[place - 1], block in leaves[place]
                other = block if is_leaf_before else before
                is_cut_by_leaves = is_leaf_before != is_leaf and other not in settled[place]
                never_cost = LEAVES_BESIDE_ANY_COST if is_cut_by_leaves else NEVER_ADJACENT_COST
                return best[before][0] + cost_beside(along, place, before, block, never_cost)

            before = min(best, key=cost_after)
            best_here[block] = (cost_after(before) + cost_at(place, block), (best[before][1], block))
        best = best_here
    _, line = min(best.values(), key=lambda end: end[0])
    blocks = []
    while line is not None:
        line, block = line
        blocks.append(block)
    return blocks[::-1]


def extend_world(
    rom: bytes, world: int, in_world: dict[tuple[int, int], int], parents: list[int]
) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """Add the border to a world's map: BORDER_BLOCKS more blocks on the world's outer side, above it and below it.
    Returns the misfits of the border: each two places next to each other, at least one of them in the border,
    whose blocks the game's map never has next to each other that way. An edge of the land is unfinished there."""
    left_of, right_of, above, below = ({} for _ in range(4))
    used_with_tileset: dict[tuple, Counter] = {}
    # Two blocks are counted as adjacent only where they are in the same area, or the same large one. Where one area
    # meets another the game's land does not always fit: the face of a cliff can run up into the flat ground of
    # the area above
    for (row, column), block in in_world.items():
        parent = parents[area_at(row, column)]
        used_with_tileset.setdefault(find_tileset(rom, world, parent), Counter())[block] += 1
        if column + 1 < WORLD_BLOCKS and parents[area_at(row, column + 1)] == parent:
            right = in_world[row, column + 1]
            right_of.setdefault(block, Counter())[right] += 1
            left_of.setdefault(right, Counter())[block] += 1
        if row + 1 < WORLD_BLOCKS and parents[area_at(row + 1, column)] == parent:
            under = in_world[row + 1, column]
            below.setdefault(block, Counter())[under] += 1
            above.setdefault(under, Counter())[block] += 1

    open_sky = OPEN_SKY[world]
    # Open ground is what the land is filled with: grass, sand, water, the flat top of the high land, and the
    # leaves of a forest. Its blocks are the ones that the game's map mostly has again a few blocks on, both across
    # and down: the next block for plain ground, and up to OPEN_GROUND_REPEATS on for a forest, whose leaves repeat
    # every few blocks. The side of a cliff or a row of trunks comes again one way only
    used_in_world = Counter(in_world.values())
    same_again = {step: Counter() for step in OPEN_GROUND_REPEATS}  # (rows on, columns on) -> a block -> how often
    for (row, column), block in in_world.items():
        for rows_on, columns_on in same_again:
            if in_world.get((row + rows_on, column + columns_on)) == block:
                same_again[rows_on, columns_on][block] += 1
    open_ground = frozenset(
        block
        for block, count in used_in_world.items()
        if count >= FEWEST_OF_OPEN_GROUND
        and all(
            any(same_again[step][block] >= OPEN_GROUND_SHARE * count for step in same_again if step[is_across] > 0)
            for is_across in (0, 1)
        )
    )
    comes_again_at = {
        step: {block for block in open_ground if same_again[step][block] >= OPEN_GROUND_SHARE * used_in_world[block]}
        for step in same_again
    }
    plain_ground = comes_again_at[0, 1] & comes_again_at[1, 0]
    # A forest's leaves are the open ground that comes again no sooner than 3 blocks on, either way: ground with a
    # pattern of dots or flowers comes again after 2. Leaves follow plain ground at no cost, and the edge of a
    # forest at CLOSE_FOREST_COST: a block that the map has beside leaves
    leaves = open_ground.difference(*(comes_again_at[step] for step in ((0, 1), (0, 2), (1, 0), (2, 0))))
    beside_block = {block: sum((counts.get(block, Counter()) for counts in (left_of, right_of, above, below)), Counter()) for block in used_in_world}
    beside_leaves = {
        block
        for block, beside in beside_block.items()
        if sum(beside[leaf] for leaf in leaves) >= EDGE_OF_FOREST_SHARE * beside.total() > 0
    }
    # The forest is made solid only in the border of an area that is a forest: one that has leaves in at least
    # FOREST_SHARE of its blocks
    blocks_of_area: dict[int, Counter] = {}
    for (row, column), block in in_world.items():
        blocks_of_area.setdefault(parents[area_at(row, column)], Counter())[block in leaves] += 1
    forests = {parent for parent, is_leaf in blocks_of_area.items() if is_leaf[True] >= FOREST_SHARE * is_leaf.total()}
    # The ground of a forest is the plain ground that is next to the edges of forests: a kind of it that has at
    # least GROUND_OF_FOREST_SHARE of all the places where plain ground is next to one. The flat top of a cliff
    # is plain ground too, and leaves do not follow it
    edges_of_forest = beside_leaves - leaves
    beside_edges = Counter({block: sum(beside_block[block][edge] for edge in edges_of_forest) for block in plain_ground})
    ground_of_forest = {block for block, count in beside_edges.items() if count >= GROUND_OF_FOREST_SHARE * beside_edges.total()}
    cost_of_leaves_after = dict.fromkeys(edges_of_forest, CLOSE_FOREST_COST) | dict.fromkeys(ground_of_forest, 0.0)
    beside_open_sky = {block for counts in (left_of, right_of, above, below) for block, beside in counts.items() if beside[open_sky]}
    steps_to_block: dict[tuple[int, frozenset[int]], dict[int, int]] = {}  # (which of the four counts, last) -> count_steps_to

    def count_steps(outward: dict[int, Counter], last: frozenset[int]) -> dict[int, int]:
        if (id(outward), last) not in steps_to_block:
            steps_to_block[id(outward), last] = count_steps_to(outward, last)
        return steps_to_block[id(outward), last]

    def find_own_cost(tileset: tuple[int, bool], outward: dict[int, Counter], distance: int) -> dict[int, float]:
        """What each block of a tileset costs in a line that is distance blocks out from the game's map, apart
        from its neighbours."""
        used = used_with_tileset[tileset]
        if tileset[1]:
            # On Death Mountain the border settles into open sky. A block that the game's map has next to open sky
            # is the edge of a cloud or of the land, and costs half of what the others do, so that a cloud narrows
            # as it goes out. The cost grows with the distance: far enough out, open sky follows whatever is still
            # there
            weight = PLAIN_WEIGHT_PER_BLOCK * distance
            return {block: weight * (RARE / 2 if block in beside_open_sky else RARE) for block in used} | {open_sky: 0.0}
        # Elsewhere it settles into open ground, which costs nothing. A block that open ground can follow costs
        # STEP_COST. One that it cannot follow would go on to the end of the border, as a wall or a cliff's face
        # does: it costs STEP_COST for each of the lines that are left. With that a cliff is closed where the
        # game's map has a block that closes it in the next line. One that needs more lines than that costs the
        # same whatever is done with it, and so runs on as it is
        steps = count_steps(outward, open_ground)
        lines_left = BORDER_BLOCKS - distance
        cost_of_lines_needed = (0.0, STEP_COST, STEP_COST * (1 + lines_left))
        own_cost = {block: cost_of_lines_needed[min(steps.get(block, 2), 2)] for block in used}
        # Plain ground costs a little, and a forest's leaves nothing, so that the gap between two clumps of a
        # forest closes as the forest goes out
        return own_cost | {block: PLAIN_GROUND_COST for block in used if block in open_ground - leaves}

    def add_line(places: list[tuple[int, int]], inner_step: tuple[int, int], outward: dict, along: dict, distance: int) -> None:
        tilesets = [find_tileset(rom, world, parents[area_at(*place)]) for place in places]
        own_cost_with_tileset = {tileset: find_own_cost(tileset, outward, distance) for tileset in set(tilesets)}
        own_cost = [own_cost_with_tileset[tileset] for tileset in tilesets]
        inner = [in_world[row + inner_step[0], column + inner_step[1]] for row, column in places]
        is_above_map = inner_step == (1, 0)
        for index, (_, column) in enumerate(places):
            if is_above_map and column in CLIFF_BESIDE_WOODS:
                own_cost[index] = {inner[index]: 0.0}
        leading_to_settled = [
            count_steps(outward, frozenset({open_sky}) if on_death_mountain else open_ground)
            for _, on_death_mountain in tilesets
        ]
        leaves_at = [
            leaves
            if parents[area_at(row, column)] in forests and not (is_above_map and column in NOT_FOREST_ABOVE_MAP)
            else frozenset()
            for row, column in places
        ]
        chosen = continue_line(inner, own_cost, outward, along, open_sky, leading_to_settled, leaves_at, cost_of_leaves_after)
        in_world.update(zip(places, chosen))

    rows = range(WORLD_BLOCKS)
    for distance in range(1, BORDER_BLOCKS + 1):
        if world == DARK_WORLD:
            add_line([(row, WORLD_BLOCKS - 1 + distance) for row in rows], (0, -1), right_of, below, distance)
        else:
            add_line([(row, -distance) for row in rows], (0, 1), left_of, below, distance)
    columns = sorted({column for _, column in in_world})
    for distance in range(1, BORDER_BLOCKS + 1):
        add_line([(-distance, column) for column in columns], (1, 0), above, right_of, distance)
        add_line([(WORLD_BLOCKS - 1 + distance, column) for column in columns], (-1, 0), below, right_of, distance)

    def is_in_map(row: int, column: int) -> bool:
        return 0 <= row < WORLD_BLOCKS and 0 <= column < WORLD_BLOCKS

    misfits = []
    for (row, column), block in in_world.items():
        for step, counts in (((0, 1), right_of), ((1, 0), below)):
            beside = (row + step[0], column + step[1])
            both_in_map = is_in_map(row, column) and is_in_map(*beside)
            if beside in in_world and not both_in_map and not counts.get(block, Counter())[in_world[beside]]:
                misfits.append(((row, column), beside))
    return misfits


def find_tileset(rom: bytes, world: int, parent: int) -> tuple[int, bool]:
    """What tells an area's tiles from another's: areas with the same one draw every block alike, but for its
    colours."""
    return rom[AREA_AUX_TILESETS + world + parent], parent in DEATH_MOUNTAIN


def draw_part(
    rom: bytes,
    world: int,
    in_world: dict[tuple[int, int], int],
    rows: range,
    columns: range,
    parents: list[int],
    sheets: dict[int, bytes],
    drawn_blocks: dict,
) -> Image.Image:
    """The picture of a part of a world's map that is all in one area, or all in the border by one."""
    area = area_at(rows[0], columns[0])
    parent = parents[area]
    tileset = find_tileset(rom, world, parent)
    if tileset not in drawn_blocks:
        drawn_blocks[tileset] = (read_tiles(rom, world, parent, sheets), {})
    tiles, drawn = drawn_blocks[tileset]
    pixels = draw_blocks(rom, [[in_world[row, column] for column in columns] for row in rows], tiles, drawn)
    if world + parent in BACKGROUNDS:
        blocks = read_blocks(rom, BACKGROUNDS[world + parent])
        background = draw_blocks(rom, [blocks[row * AREA_BLOCKS :][:AREA_BLOCKS] for row in range(AREA_BLOCKS)], tiles, drawn)
        # The background is one area each way. It is repeated behind the border. It is not repeated below itself:
        # the lower half of a large area has the background's bottom row behind it, which is the ground under the
        # pyramid's sky
        in_lower_half = area >= parent + AREAS_ACROSS
        behind = bytearray()
        for y in range(rows[0] * BLOCK_SIDE, (rows[-1] + 1) * BLOCK_SIDE):
            background_row = background[(AREA_SIDE - 1 if in_lower_half else y % AREA_SIDE) * AREA_SIDE :][:AREA_SIDE]
            behind += bytes(background_row[x % AREA_SIDE] for x in range(columns[0] * BLOCK_SIDE, (columns[-1] + 1) * BLOCK_SIDE))
        pixels = bytes(front or back for front, back in zip(pixels, behind))
    picture = Image.frombytes("P", (len(columns) * BLOCK_SIDE, len(rows) * BLOCK_SIDE), pixels)
    picture.putpalette([part for colour in read_palette(rom, world, parent) for part in colour])
    return picture.convert("RGB")


def find_border_places(world: int) -> list[tuple[int, int]]:
    """The places of a world's border, row by row from the top, and each row from the left."""
    rows = range(-BORDER_BLOCKS, WORLD_BLOCKS + BORDER_BLOCKS)
    columns = range(WORLD_BLOCKS + BORDER_BLOCKS) if world == DARK_WORLD else range(-BORDER_BLOCKS, WORLD_BLOCKS)
    in_map = range(WORLD_BLOCKS)
    return [(row, column) for row in rows for column in columns if row not in in_map or column not in in_map]


def read_saved_borders() -> dict[int, dict[tuple[int, int], int]]:
    """BORDER_FILE: a world -> the block of each place of its border. The file has, for each world's name, its
    border's rows from the top, and a row is the blocks of its border places from the left, in hexadecimal."""
    if not BORDER_FILE.exists():
        return {}
    saved = json.loads(BORDER_FILE.read_text())
    borders = {}
    for world, name in zip((0, DARK_WORLD), WORLD_NAMES):
        if name in saved:
            blocks = [int(block, 16) for row in saved[name] for block in row.split()]
            borders[world] = dict(zip(find_border_places(world), blocks, strict=True))
    return borders


def save_borders(in_worlds: dict[int, dict[tuple[int, int], int]]) -> None:
    """Write BORDER_FILE from each world's blocks, which are those of its map and its border."""
    saved = {}
    for world, name in zip((0, DARK_WORLD), WORLD_NAMES):
        blocks_of_row: dict[int, list[str]] = {}
        for row, column in find_border_places(world):
            blocks_of_row.setdefault(row, []).append(f"{in_worlds[world][row, column]:03X}")
        saved[name] = [" ".join(blocks) for blocks in blocks_of_row.values()]
    BORDER_FILE.write_text(json.dumps(saved, indent=1) + "\n")


def read_world_with_border(
    rom: bytes, world: int, changed_blocks: dict[int, dict[int, int]], parents: list[int]
) -> tuple[dict[tuple[int, int], int], int | None]:
    """The blocks of a world's map and of its border, and how many misfits the border has (see extend_world). The
    border is the one in BORDER_FILE if the file has one for the world, and then the misfits are not counted.
    Otherwise it is made by extend_world."""
    in_world = read_world_blocks(rom, world, changed_blocks)
    saved_border = read_saved_borders().get(world)
    if saved_border:
        return in_world | saved_border, None
    return in_world, len(extend_world(rom, world, in_world, parents))


def split_at_areas(places: range) -> list[range]:
    """A range of rows or of columns, in the parts of it that are each in one area, or in the border on one side."""
    edges = [-BORDER_BLOCKS, *range(0, WORLD_BLOCKS + 1, AREA_BLOCKS), WORLD_BLOCKS + BORDER_BLOCKS]
    parts = [range(max(start, places.start), min(end, places.stop)) for start, end in zip(edges, edges[1:])]
    return [part for part in parts if part]


def draw_places(
    rom: bytes,
    world: int,
    in_world: dict[tuple[int, int], int],
    rows: range,
    columns: range,
    parents: list[int],
    sheets: dict[int, bytes],
    drawn_blocks: dict,
) -> Image.Image:
    """The picture of a rectangle of a world's map and border. It is drawn an area at a time, and the border beside
    each area with it."""
    picture = Image.new("RGB", (len(columns) * BLOCK_SIDE, len(rows) * BLOCK_SIDE))
    for rows_of_part in split_at_areas(rows):
        for columns_of_part in split_at_areas(columns):
            drawn = draw_part(rom, world, in_world, rows_of_part, columns_of_part, parents, sheets, drawn_blocks)
            picture.paste(drawn, ((columns_of_part[0] - columns[0]) * BLOCK_SIDE, (rows_of_part[0] - rows[0]) * BLOCK_SIDE))
    return picture


def draw_world(rom: bytes, world: int, changed_blocks: dict[int, dict[int, int]]) -> tuple[Image.Image, int | None]:
    """A world's picture, with its border, and the border's misfits as read_world_with_border gives them.
    changed_blocks is as find_inverted_changes gives it, or empty for the game's own map."""
    parents = find_parents(rom)
    in_world, misfits = read_world_with_border(rom, world, changed_blocks, parents)
    top, left = min(in_world)
    bottom, right = max(in_world)
    return draw_places(rom, world, in_world, range(top, bottom + 1), range(left, right + 1), parents, {}, {}), misfits


def main():
    rom = Path(sys.argv[1]).read_bytes()
    rom = rom[len(rom) % 0x8000 :]  # a ROM file can start with a 512 byte header
    side = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_SIDE
    OVERWORLD.mkdir(exist_ok=True)
    for suffix, changed_blocks in (("", {}), (INVERTED_SUFFIX, find_inverted_changes())):
        for world, name in zip((0, DARK_WORLD), WORLD_NAMES):
            file = f"{name}{suffix}.png"
            picture, misfits = draw_world(rom, world, changed_blocks)
            if side != FULL_SIDE:
                reduced_size = (picture.width * side // FULL_SIDE, picture.height * side // FULL_SIDE)
                picture = picture.resize(reduced_size, Image.Resampling.BOX)
            # Saved with a palette of 256 colours. The full picture has fewer colours than that, so it loses nothing.
            # A reduced one has more, from the averaging, and loses a little: under 1 in 255 on average
            picture = picture.quantize(256, dither=Image.Dither.NONE)
            picture.save(OVERWORLD / file, optimize=True)
            size = (OVERWORLD / file).stat().st_size
            border = f"border from {BORDER_FILE.name}" if misfits is None else f"{misfits} misfits in the border"
            print(f"{file}: {picture.width} by {picture.height} pixels, {size} bytes, {border}")


if __name__ == "__main__":
    main()
