"""Generate data/numbers: a picture of each number from 0 to 9, in the digits of the game's HUD. The items panel draws
one over the picture of a counted slot. Each picture is the size of an item picture and is transparent except for the
number, which is in its bottom right corner at twice the game's size, as the item pictures are. The number has a dark
grey edge of the same width on every side, in place of the game's shadow.

Also generate data/swords: the randomizer's picture of each sword, with the level in its corner replaced by the picture
of that number.

    uv run tools/make_numbers.py <the game's ROM, Japanese version 1.0>
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from gui.Doors.items import NUMBERS, PICTURES, SWORD_PICTURES, number_file  # noqa: E402

# Three tables with one byte per graphics sheet: the bank, the high byte and the low byte of the sheet's SNES address
SHEET_TABLES = (0x4FC0, 0x509F, 0x517E)
HUD_SHEET = 0x72  # the sheet with the HUD's tiles 0x80 to 0xFF. Compressed, 2 bits per pixel
FIRST_DIGIT = 0x10  # the tile of "0" in HUD_SHEET. The tiles of "1" to "9" follow it
TILE = 8  # side of a tile, in pixels
HUD_PALETTES = 0xDD660  # the HUD's palettes: four colours each, two bytes per colour
DIGIT_PALETTE = 1  # the palette the HUD draws its counters with: white digits with a black shadow
DIGIT = 2  # the colour index of a digit's own pixels
# The game draws a black shadow to the right of a digit and below it, and a digit with only that shadow cannot be read
# over the white lines of an item picture. So the pictures leave the game's shadow out and have an edge of EDGE pixels
# on every side of the digit
EDGE = 2  # one of the game's pixels
EDGE_COLOUR = (40, 40, 40, 255)  # the dark grey that the randomizer's item pictures are outlined and filled with
# The randomizer's picture of a sword has the sword's level at x >= LEVEL_FROM and y >= LEVEL_FROM, in a picture 32
# pixels across. No other part of the sword is drawn there
LEVEL_FROM = 18


def decompress(rom: bytes, start: int) -> bytes:
    """A graphics sheet, which is compressed in the ROM from start. The data is a list of commands that ends at 0xFF.
    A command's first byte holds its kind in the top 3 bits and its length - 1 in the other 5. If the kind is 7, the
    kind is in the next 3 bits instead, and the length - 1 is the last 2 bits followed by the next byte."""
    sheet = bytearray()
    at = start
    while rom[at] != 0xFF:
        kind, length = rom[at] >> 5, (rom[at] & 0x1F) + 1
        if kind == 7:
            kind, length = (rom[at] >> 2) & 7, (((rom[at] & 3) << 8) | rom[at + 1]) + 1
            at += 1
        at += 1
        if kind == 0:  # the next length bytes, as they are
            sheet += rom[at : at + length]
            at += length
        elif kind == 1:  # one byte, repeated
            sheet += rom[at : at + 1] * length
            at += 1
        elif kind == 2:  # two bytes, alternating
            sheet += bytes(rom[at + (place & 1)] for place in range(length))
            at += 2
        elif kind == 3:  # one byte, increased by 1 each time
            sheet += bytes((rom[at] + place) & 0xFF for place in range(length))
            at += 1
        else:  # a copy of bytes already in the sheet, from the offset given. The copy can overlap its source
            source = rom[at] | rom[at + 1] << 8
            for place in range(length):
                sheet.append(sheet[source + place])
            at += 2
    return bytes(sheet)


def tile_pixels(sheet: bytes, tile: int) -> list[list[int]]:
    """A tile's colour indexes, by row. A row is two bytes: one bit plane each, with the leftmost pixel in bit 7."""
    rows = []
    for y in range(TILE):
        low, high = sheet[tile * TILE * 2 + y * 2 : tile * TILE * 2 + y * 2 + 2]
        rows.append([((low >> (7 - x)) & 1) | (((high >> (7 - x)) & 1) << 1) for x in range(TILE)])
    return rows


def palette(rom: bytes, number: int) -> list[tuple[int, int, int, int]]:
    """One of the HUD's palettes as RGBA. A colour is 5 bits each of red, green and blue. Colour 0 is transparent."""
    colours = []
    for index in range(4):
        at = HUD_PALETTES + (number * 4 + index) * 2
        word = rom[at] | rom[at + 1] << 8
        red, green, blue = (((word >> shift) & 0x1F) * 8 for shift in (0, 5, 10))
        colours.append((red, green, blue, 255 if index else 0))
    return colours


def main():
    rom = Path(sys.argv[1]).read_bytes()
    rom = rom[len(rom) % 0x8000 :]  # a ROM file can start with a 512 byte header
    bank, high, low = (rom[table + HUD_SHEET] for table in SHEET_TABLES)
    sheet = decompress(rom, (bank & 0x7F) * 0x8000 + ((high << 8 | low) & 0x7FFF))
    colours = palette(rom, DIGIT_PALETTE)
    swords = {}
    for sword in SWORD_PICTURES:
        with Image.open(PICTURES / f"{sword}.gif") as file:
            swords[sword] = file.convert("RGBA")
    size = next(iter(swords.values())).size
    tiles = [tile_pixels(sheet, FIRST_DIGIT + number) for number in range(10)]
    # The rightmost column of each digit. The "1" is narrower than the others and ends a column before them, so each
    # digit is moved right until it ends at the same column as the widest
    last_columns = [max(x for row in tile for x, index in enumerate(row) if index == DIGIT) for tile in tiles]
    numbers = []
    for tile, last_column in zip(tiles, last_columns):
        left, top = size[0] - TILE * 2, size[1] - TILE * 2
        digit = Image.new("RGBA", size)
        edge = Image.new("RGBA", size)
        draw_digit, draw_edge = ImageDraw.Draw(digit), ImageDraw.Draw(edge)
        for y, row in enumerate(tile):
            for x, index in enumerate(row, start=max(last_columns) - last_column):
                if index == DIGIT:
                    pixel = (left + x * 2, top + y * 2, left + x * 2 + 1, top + y * 2 + 1)
                    draw_digit.rectangle(pixel, fill=colours[DIGIT])
                    draw_edge.rectangle((pixel[0] - EDGE, pixel[1] - EDGE, pixel[2] + EDGE, pixel[3] + EDGE), fill=EDGE_COLOUR)
        numbers.append(Image.alpha_composite(edge, digit))
    NUMBERS.mkdir(exist_ok=True)
    for number, picture in enumerate(numbers):
        picture.save(number_file(number))
    for level, (sword, picture) in enumerate(swords.items(), start=1):
        picture.paste((0, 0, 0, 0), (LEVEL_FROM, LEVEL_FROM, *size))
        made = SWORD_PICTURES[sword]
        made.parent.mkdir(exist_ok=True)
        Image.alpha_composite(picture, numbers[level]).save(made)


if __name__ == "__main__":
    main()
