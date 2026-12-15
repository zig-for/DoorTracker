"""Generate the picture of the Mirror Scroll: the randomizer's picture of the Magic Mirror with its blue frame made
yellow, as the game draws the scroll.

    uv run tools/make_mirror_scroll.py
"""

import colorsys
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

from gui.Doors.items import MIRROR_SCROLL_PICTURE, OWN_PICTURES, PICTURES  # noqa: E402

BLUE_HUES = (0.5, 0.75)  # the hues of the mirror's frame, as shares of the colour wheel
YELLOW_HUE = 0.14


def main():
    with Image.open(PICTURES / "Magic Mirror.gif") as file:
        picture = file.convert("RGBA")
    # Four bytes a pixel: red, green, blue and how opaque it is
    original = picture.tobytes()
    recoloured = bytearray(original)
    for at in range(0, len(original), 4):
        red, green, blue = original[at : at + 3]
        hue, saturation, value = colorsys.rgb_to_hsv(red / 255, green / 255, blue / 255)
        if saturation > 0 and BLUE_HUES[0] <= hue <= BLUE_HUES[1]:
            recoloured[at : at + 3] = bytes(round(share * 255) for share in colorsys.hsv_to_rgb(YELLOW_HUE, saturation, value))
    made = OWN_PICTURES[MIRROR_SCROLL_PICTURE]
    made.parent.mkdir(exist_ok=True)
    Image.frombytes("RGBA", picture.size, bytes(recoloured)).save(made)


if __name__ == "__main__":
    main()
