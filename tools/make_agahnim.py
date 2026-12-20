"""Generate data/events/agahnim.png: Agahnim as the picture of the dungeons' rooms shows him in his room of Castle
Tower, without the floor behind him. It is 32 pixels high, as the randomizer's item pictures are.

    uv run tools/make_agahnim.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from gui.Doors.bosses import AGAHNIM_ROOM, AGAHNIM_X, AGAHNIM_Y  # noqa: E402
from gui.Doors.items import AGAHNIM_PICTURE, OWN_PICTURES  # noqa: E402
from gui.Doors.rooms import SUPERTILE  # noqa: E402

EG_MAP_PATH = ROOT / "data" / "maps" / "egmap.png"

SIDE = 32  # of the square cut round him, in the picture's pixels
FLOOR_MARGIN = 8  # the floor's colours are read from this much round the square


def main():
    column, row = AGAHNIM_ROOM
    left, top = column * SUPERTILE + AGAHNIM_X - SIDE // 2, row * SUPERTILE + AGAHNIM_Y - SIDE // 2
    rooms = Image.open(EG_MAP_PATH).convert("RGBA")
    cut = rooms.crop((left, top, left + SIDE, top + SIDE))
    reach = range(-FLOOR_MARGIN, SIDE + FLOOR_MARGIN)
    floor_colours = {rooms.getpixel((left + x, top + y)) for x in reach for y in reach if not (0 <= x < SIDE and 0 <= y < SIDE)}
    for x in range(SIDE):
        for y in range(SIDE):
            if cut.getpixel((x, y)) in floor_colours:
                cut.putpixel((x, y), (0, 0, 0, 0))
    made = OWN_PICTURES[AGAHNIM_PICTURE]
    made.parent.mkdir(exist_ok=True)
    cut.crop(cut.getbbox()).save(made)


if __name__ == "__main__":
    main()
