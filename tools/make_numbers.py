"""Generate data/numbers: a picture of each number from 0 to 9. The items panel draws one over the picture of a counted
slot. Each picture is the size of an item picture and is transparent except for the number, which is in its bottom
right corner. 1 to 4 are copied from the randomizer's pictures of the swords, which have the sword's level there.
The other numbers are drawn from DRAWN, in the same font.

    uv run tools/make_numbers.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from gui.Doors.items import EQUIPMENT, NUMBERS, number_file, picture_file  # noqa: E402

SWORDS = EQUIPMENT[0].items  # in order of level, 1 to 4
# A sword's level is drawn at x >= LEVEL_FROM and y >= LEVEL_FROM, in a picture 32 pixels across. No other part of the
# sword is drawn there
LEVEL_FROM = 18
NUMBER_COLOUR = (248, 248, 248, 255)
EDGE_COLOUR = (40, 40, 40, 255)
EDGE = 2  # width of the edge drawn around a number, in pixels. The edge keeps the number readable over a picture
# The numbers that no sword has. Each character is one of the game's pixels, which is 2x2 pixels of an item picture.
# The top left character is drawn at DRAWN_AT, where the swords' levels start
DRAWN = {
    0: (".###.", "##.##", "##.##", "##.##", ".###."),
    5: ("#####", "##...", "####.", "...##", "####."),
    6: (".###.", "##...", "####.", "##.##", ".###."),
    7: ("#####", "...##", "..##.", ".##..", ".##.."),
    8: (".###.", "##.##", ".###.", "##.##", ".###."),
    9: (".###.", "##.##", ".####", "...##", ".###."),
}
DRAWN_AT = (20, 20)


def pixels_of(number: int, size: tuple[int, int]) -> list[tuple[int, int]]:
    """The pixels of a number, in a picture of this size."""
    if number in DRAWN:
        left, top = DRAWN_AT
        return [(left + column * 2 + dx, top + row * 2 + dy) for row, line in enumerate(DRAWN[number]) for column, mark in enumerate(line) if mark == "#" for dx in (0, 1) for dy in (0, 1)]
    with Image.open(picture_file(SWORDS[number - 1])) as file:
        sword = file.convert("RGBA")
    return [(x, y) for x in range(LEVEL_FROM, size[0]) for y in range(LEVEL_FROM, size[1]) if sword.getpixel((x, y)) == NUMBER_COLOUR]


def main():
    with Image.open(picture_file(SWORDS[0])) as sword:
        size = sword.size
    NUMBERS.mkdir(exist_ok=True)
    for number in range(10):
        pixels = pixels_of(number, size)
        picture = Image.new("RGBA", size)
        draw = ImageDraw.Draw(picture)
        for x, y in pixels:
            draw.rectangle((x - EDGE, y - EDGE, x + EDGE, y + EDGE), fill=EDGE_COLOUR)
        draw.point(pixels, fill=NUMBER_COLOUR)
        picture.save(number_file(number))


if __name__ == "__main__":
    main()
