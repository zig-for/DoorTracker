"""Generate data/mirror: the pictures of the Magic Mirror and the Mirror Scroll, from the game's item menu. Each is the
menu's picture of the mirror at twice the game's size, as the randomizer's item pictures are. The menu draws the mirror
in a black square. The black round the mirror is left out, but for an edge one of the game's pixels wide.

    uv run tools/make_mirrors.py <the game's ROM, Japanese version 1.0>
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from gui.Doors.items import MIRROR_PICTURES, OWN_PICTURES  # noqa: E402
from gui.Doors.logic import MIRROR_SCROLL  # noqa: E402
from tools.make_numbers import SHEET_TABLES, TILE, decompress, palette, tile_pixels  # noqa: E402

MENU_SHEET = 0x71  # the sheet with the item menu's tiles. Compressed, 2 bits per pixel
# The menu's picture of the mirror: four words, one for each tile, in the order top left, top right, bottom left,
# bottom right. A word's low byte is the tile in MENU_SHEET, and bits 10 to 12 are the HUD palette
MIRROR_WORDS = 0x6F7F9
# The HUD palette each picture is drawn in. The Magic Mirror's is read from MIRROR_WORDS. The randomizer's ROM draws
# the scroll as the same mirror in yellow, and this is the HUD's yellow palette
SCROLL_PALETTE = 2
BLACK = 3  # the colour index of the black the menu draws round the mirror and inside its frame
SIDE = TILE * 2  # of the picture, in the game's pixels


def main():
    rom = Path(sys.argv[1]).read_bytes()
    rom = rom[len(rom) % 0x8000 :]  # a ROM file can start with a 512 byte header
    bank, high, low = (rom[table + MENU_SHEET] for table in SHEET_TABLES)
    sheet = decompress(rom, (bank & 0x7F) * 0x8000 + ((high << 8 | low) & 0x7FFF))
    words = [rom[MIRROR_WORDS + place * 2] | rom[MIRROR_WORDS + place * 2 + 1] << 8 for place in range(4)]
    colour_indexes = [[0] * SIDE for _ in range(SIDE)]
    for place, word in enumerate(words):
        for y, row in enumerate(tile_pixels(sheet, word & 0xFF)):
            for x, index in enumerate(row):
                colour_indexes[place // 2 * TILE + y][place % 2 * TILE + x] = index

    def is_background(x, y):
        return colour_indexes[y][x] in (0, BLACK)

    def neighbours(x, y):
        return [(x + dx, y + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)) if 0 <= x + dx < SIDE and 0 <= y + dy < SIDE]

    # The black round the mirror: the background pixels that join up with the picture's border
    outside = {(x, y) for x in range(SIDE) for y in range(SIDE) if (x in (0, SIDE - 1) or y in (0, SIDE - 1)) and is_background(x, y)}
    to_follow = list(outside)
    while to_follow:
        for pixel in neighbours(*to_follow.pop()):
            if pixel not in outside and is_background(*pixel):
                outside.add(pixel)
                to_follow.append(pixel)
    left_out = {pixel for pixel in outside if all(near in outside for near in neighbours(*pixel))}

    palettes = {"Magic Mirror": (words[0] >> 10) & 7, MIRROR_SCROLL: SCROLL_PALETTE}
    for item, picture_name in MIRROR_PICTURES.items():
        colours = palette(rom, palettes[item])
        picture = Image.new("RGBA", (SIDE, SIDE))
        for y in range(SIDE):
            for x in range(SIDE):
                if (x, y) not in left_out:
                    picture.putpixel((x, y), colours[colour_indexes[y][x] or BLACK])
        made = OWN_PICTURES[picture_name]
        made.parent.mkdir(exist_ok=True)
        picture.resize((SIDE * 2, SIDE * 2), Image.Resampling.NEAREST).save(made)


if __name__ == "__main__":
    main()
