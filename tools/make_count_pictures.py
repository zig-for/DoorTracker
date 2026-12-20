"""Generate data/counts: the chest and the doorway drawn beside a dungeon's counts on the overworld, cut from the
EG map picture, which has one pixel per game pixel. The chest is made a second time in red, for an entrance whose
checks the player cannot have.

    uv run tools/make_count_pictures.py
"""

from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
WHOLE = ROOT / "data" / "maps" / "egmap.png"
OUT = ROOT / "data" / "counts"
BLOCKED = "#e0262c"  # style.BLOCKED
MAP_CHEST = (1264, 3728, 16, 16)  # the map chest of Hyrule Castle
# Picture -> ((left, top, width, height) of it in the EG map picture, the width of the border put round it, the
# colour its own colours are turned into shades of, or None to keep them). The border is so that the picture shows
# on any part of the overworld's picture. The doorway is drawn at half the chest's scale, so its border is twice as
# wide to come out the same
CUTS = {
    "chest": (MAP_CHEST, 1, None),
    "chest-blocked": (MAP_CHEST, 1, BLOCKED),
    "door": ((752, 3104, 32, 24), 2, None),  # the doorway to the north stairs of Hyrule Castle's lobby
}
BORDER_COLOUR = "white"


def main() -> None:
    OUT.mkdir(exist_ok=True)
    with Image.open(WHOLE) as whole:
        for name, ((left, top, width, height), border, shade_of) in CUTS.items():
            cut = whole.crop((left, top, left + width, top + height)).convert("RGB")
            if shade_of is not None:
                # From black through the colour to white, by how light each pixel is
                cut = ImageOps.colorize(ImageOps.autocontrast(cut.convert("L")), "black", "white", mid=shade_of)
            bordered = Image.new("RGBA", (width + 2 * border, height + 2 * border), BORDER_COLOUR)
            bordered.paste(cut, (border, border))
            # On a clear square, as the overworld draws its pictures square
            side = max(bordered.size)
            square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            square.paste(bordered, ((side - bordered.width) // 2, (side - bordered.height) // 2))
            square.save(OUT / f"{name}.png")


if __name__ == "__main__":
    main()
