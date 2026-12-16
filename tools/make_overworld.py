"""Generate data/overworld: a picture of the light world and one of the dark world, drawn from the game's own map data,
tiles and palettes. A world is 8 areas by 8, and an area is 512 pixels each way, so a world is drawn 4096 pixels each
way and then reduced to the side asked for. The pictures show the map as it is when the game starts: no sprites, no
overlays, and the animated tiles in their first frame. The sky behind Death Mountain and the pyramid is drawn.

Each world is drawn twice: as it is in the game, and as an inverted seed of the door randomizer has it, which is the
game's map with the randomizer's changes of blocks for a seed whose every area is swapped.

    uv run tools/make_overworld.py <the game's ROM, Japanese version 1.0> [side of each picture, 4096 if not given]
"""

import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

import gui.Doors.randomizer  # noqa: E402, F401  (has to be imported before the randomizer's own modules)
from ALttPDoorRandomizer.source.overworld import OWTileChanges  # noqa: E402
from gui.Doors.overworld import GAME_PIXELS_PER_PICTURE_PIXEL, PICTURE_BORDER  # noqa: E402
from tools.make_numbers import SHEET_TABLES, TILE, decompress  # noqa: E402

OVERWORLD = ROOT / "data" / "overworld"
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
CANDIDATES = 16  # how many blocks are tried at each place of the border
# What a block costs next to one that the game's map never has it next to. The cost of one that it does is the
# logarithm of how often, and is under 9: a world has under e^9 blocks
NEVER_ADJACENT_COST = 15.0
# How much a block's own rarity in its area's tiles adds to its cost, for each block of distance from the game's map.
# It makes the border settle into plain ground, woods and water as it goes out: a cliff or a cloud that could go on
# forever is ended, and sooner where the game's map has a way to end it
PLAIN_WEIGHT_PER_BLOCK = 0.15
# The most that weight grows to, but over Death Mountain. A rarity is under 9, so with this the plainest block never
# costs less beside one that the game's map never has it next to than a rare block that the map does have there
MOST_PLAIN_WEIGHT = 1.0
# Above each Death Mountain the border settles into open sky, which is this block in that world. RARE is the rarity
# of a block there that is not by the sky
OPEN_SKY = {0: 0x110, DARK_WORLD: 0x84D}
RARE = 8.0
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


def cost_of_count(counts: Counter | None, block: int) -> float:
    """What a block costs where it is as common as counts has it: more the rarer it is."""
    if not counts or not counts[block]:
        return NEVER_ADJACENT_COST
    return -math.log(counts[block] / counts.total())


def find_blocks_leading_to(outward: dict[int, Counter], last: int) -> set[int]:
    """The blocks that the game's map has a line of blocks from to last, each on the outer side of the one before."""
    leading = {last}
    while True:
        more = {block for block, beside in outward.items() if block not in leading and not leading.isdisjoint(beside)}
        if not more:
            return leading
        leading |= more


def continue_line(
    inner: list[int],
    rarity: list[dict[int, float]],
    outward: dict[int, Counter],
    along: dict[int, Counter],
    plain_weight: list[float],
    leading_to_open_sky: set[int],
) -> list[int]:
    """The line of blocks that goes best on the outer side of a line of blocks, inner.

    outward has, for a block, how often each block is on its outer side in the game's map, and along how often each
    block comes after it in the line's direction. A block is chosen for each place so that the whole line is as
    likely as it can be by those counts: each block next to inner's, and each next to the one before it. So where
    the game's map has a block beside another, the line has it there too, and a tree or a cliff that the edge cut
    is finished the way the game finishes it.

    rarity has, for each place, the blocks that can be drawn there and how rare each is, and plain_weight how much
    of that is added to a block's cost there. Open sky has a rarity of 0. It can follow any block, at the cost of
    two that are never adjacent, and at no cost a block that is not in leading_to_open_sky: the game's map cuts
    such a thing off at its edge, as it does the Tower of Hera, and has no way to finish it."""
    candidates = []
    for place, inner_block in enumerate(inner):
        beside = [block for block, _ in outward.get(inner_block, Counter()).most_common() if block in rarity[place]]
        tried = beside[:CANDIDATES] or sorted(rarity[place], key=rarity[place].__getitem__)[:CANDIDATES]
        candidates.append(tried + [block for block, how_rare in rarity[place].items() if not how_rare and block not in tried])

    def cost_at(place: int, block: int) -> float:
        if not rarity[place][block] and inner[place] not in leading_to_open_sky:
            return 0.0
        return cost_of_count(outward.get(inner[place]), block) + plain_weight[place] * rarity[place][block]

    cost = cost_of_count
    # best[block]: the least cost of a line that ends in block at this place, and that line. A line is kept as (the
    # line before its last block, its last block), so that the lines of a place share what they have in common
    best = {block: (cost_at(0, block), (None, block)) for block in candidates[0]}
    for place in range(1, len(inner)):
        best_here = {}
        for block in candidates[place]:
            before = min(best, key=lambda end: best[end][0] + cost(along.get(end), block))
            total = best[before][0] + cost(along.get(before), block) + cost_at(place, block)
            best_here[block] = (total, (best[before][1], block))
        best = best_here
    _, line = min(best.values(), key=lambda end: end[0])
    blocks = []
    while line is not None:
        line, block = line
        blocks.append(block)
    return blocks[::-1]


def extend_world(rom: bytes, world: int, in_world: dict[tuple[int, int], int], parents: list[int]) -> None:
    """Add the border to a world's map: BORDER_BLOCKS more blocks on the world's outer side, above it and below it."""
    left_of, right_of, above, below = ({} for _ in range(4))
    used_with_tileset: dict[tuple, Counter] = {}
    for (row, column), block in in_world.items():
        used_with_tileset.setdefault(find_tileset(rom, world, parents[area_at(row, column)]), Counter())[block] += 1
        if column + 1 < WORLD_BLOCKS:
            right = in_world[row, column + 1]
            right_of.setdefault(block, Counter())[right] += 1
            left_of.setdefault(right, Counter())[block] += 1
        if row + 1 < WORLD_BLOCKS:
            under = in_world[row + 1, column]
            below.setdefault(block, Counter())[under] += 1
            above.setdefault(under, Counter())[block] += 1

    # How rare each block of a tileset is. On Death Mountain it is how far the block is from open sky: the cloud
    # around the mountain is as common as the sky, and it is the sky that the border has to settle into. A block
    # that the game's map has next to open sky is the edge of a cloud or of the land, and half as rare as the rest,
    # so that a cloud narrows as it goes out
    open_sky = OPEN_SKY[world]
    beside_open_sky = {block for counts in (left_of, right_of, above, below) for block, beside in counts.items() if beside[open_sky]}
    rarity_with_tileset = {}
    for tileset, used in used_with_tileset.items():
        if tileset[1]:
            rarity = {block: RARE / 2 if block in beside_open_sky else RARE for block in used} | {open_sky: 0.0}
        else:
            rarity = {block: cost_of_count(used, block) for block in used}
        rarity_with_tileset[tileset] = rarity
    leading_to_open_sky = {id(outward): find_blocks_leading_to(outward, open_sky) for outward in (left_of, right_of, above, below)}

    def add_line(places: list[tuple[int, int]], inner_step: tuple[int, int], outward: dict, along: dict, distance: int) -> None:
        tilesets = [find_tileset(rom, world, parents[area_at(*place)]) for place in places]
        rarity = [rarity_with_tileset[tileset] for tileset in tilesets]
        inner = [in_world[row + inner_step[0], column + inner_step[1]] for row, column in places]
        # Over Death Mountain the weight has no limit: far enough out, open sky follows whatever is still there
        weight = PLAIN_WEIGHT_PER_BLOCK * distance
        plain_weight = [weight if on_death_mountain else min(weight, MOST_PLAIN_WEIGHT) for _, on_death_mountain in tilesets]
        chosen = continue_line(inner, rarity, outward, along, plain_weight, leading_to_open_sky[id(outward)])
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


def draw_world(rom: bytes, world: int, changed_blocks: dict[int, dict[int, int]]) -> Image.Image:
    """A world's picture, with its border. changed_blocks is as find_inverted_changes gives it, or empty for the
    game's own map."""
    parents = find_parents(rom)
    in_world = read_world_blocks(rom, world, changed_blocks)
    extend_world(rom, world, in_world, parents)
    top, left = min(in_world)
    bottom, right = max(in_world)
    # The map is drawn an area at a time, and the border beside each area with it
    area_starts = range(0, WORLD_BLOCKS, AREA_BLOCKS)
    spans_of_rows = [range(top, 0), *(range(start, start + AREA_BLOCKS) for start in area_starts), range(WORLD_BLOCKS, bottom + 1)]
    spans_of_columns = [range(left, 0), *(range(start, start + AREA_BLOCKS) for start in area_starts), range(WORLD_BLOCKS, right + 1)]
    sheets: dict[int, bytes] = {}
    drawn_blocks: dict = {}
    picture = Image.new("RGB", ((right + 1 - left) * BLOCK_SIDE, (bottom + 1 - top) * BLOCK_SIDE))
    for rows in spans_of_rows:
        for columns in spans_of_columns:
            if rows and columns:
                drawn = draw_part(rom, world, in_world, rows, columns, parents, sheets, drawn_blocks)
                picture.paste(drawn, ((columns[0] - left) * BLOCK_SIDE, (rows[0] - top) * BLOCK_SIDE))
    return picture


def main():
    rom = Path(sys.argv[1]).read_bytes()
    rom = rom[len(rom) % 0x8000 :]  # a ROM file can start with a 512 byte header
    side = int(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_SIDE
    OVERWORLD.mkdir(exist_ok=True)
    for suffix, changed_blocks in (("", {}), (INVERTED_SUFFIX, find_inverted_changes())):
        for world, name in zip((0, DARK_WORLD), WORLD_NAMES):
            file = f"{name}{suffix}.png"
            picture = draw_world(rom, world, changed_blocks)
            if side != FULL_SIDE:
                reduced_size = (picture.width * side // FULL_SIDE, picture.height * side // FULL_SIDE)
                picture = picture.resize(reduced_size, Image.Resampling.BOX)
            # Saved with a palette of 256 colours. The full picture has fewer colours than that, so it loses nothing.
            # A reduced one has more, from the averaging, and loses a little: under 1 in 255 on average
            picture = picture.quantize(256, dither=Image.Dither.NONE)
            picture.save(OVERWORLD / file, optimize=True)
            print(f"{file}: {picture.width} by {picture.height} pixels, {(OVERWORLD / file).stat().st_size} bytes")


if __name__ == "__main__":
    main()
