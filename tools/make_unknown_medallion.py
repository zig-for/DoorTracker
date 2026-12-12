"""Generate data/medallion/unknown.png from the randomizer's medallion pictures: a grey medallion with a question mark
on its face.

    uv run tools/make_unknown_medallion.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from gui.Doors import items  # noqa: E402
from gui.Doors.seed_settings import MEDALLIONS  # noqa: E402

# The two golds of a medallion's picture. Its rim and its symbol are in the light one, the rest of its face in the dark
LIGHT, DARK = (248, 208, 56, 255), (184, 136, 32, 255)
BLOCK = 2  # the side of one of the picture's blocks of a single colour, in pixels
QUESTION_MARK = (
    ".####.",
    "##..##",
    "....##",
    "...##.",
    "..##..",
    "......",
    "..##..",
)
QUESTION_MARK_LEFT, QUESTION_MARK_TOP = 5, 4  # in blocks


def main():
    medallions = [Image.open(items.picture_file(name)).convert("RGBA") for name in MEDALLIONS]
    unknown = medallions[0].copy()
    # The symbol is where the pictures differ. What is left is the outline, the rim and an empty face
    for x in range(unknown.width):
        for y in range(unknown.height):
            if len({medallion.getpixel((x, y)) for medallion in medallions}) > 1:
                unknown.putpixel((x, y), DARK)
    for row, blocks in enumerate(QUESTION_MARK):
        for column, block in enumerate(blocks):
            if block == "#":
                left, top = (QUESTION_MARK_LEFT + column) * BLOCK, (QUESTION_MARK_TOP + row) * BLOCK
                unknown.paste(LIGHT, (left, top, left + BLOCK, top + BLOCK))
    grey = unknown.convert("LA").convert("RGBA")
    items.OWN_PICTURES[items.UNKNOWN_MEDALLION_PICTURE].parent.mkdir(exist_ok=True)
    grey.save(items.OWN_PICTURES[items.UNKNOWN_MEDALLION_PICTURE])


if __name__ == "__main__":
    main()
