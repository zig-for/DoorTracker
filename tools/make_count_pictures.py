"""Generate data/counts: the chest and the doorway drawn beside a dungeon's counts on the overworld, cut from the
EG map picture, which has one pixel per game pixel.

    uv run tools/make_count_pictures.py
"""

from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
WHOLE = ROOT / "data" / "maps" / "egmap.png"
OUT = ROOT / "data" / "counts"
# Picture -> (left, top, width, height) of it in the EG map picture
CUTS = {
    "chest": (1264, 3728, 16, 16),  # the map chest of Hyrule Castle
    "door": (752, 3104, 32, 24),  # the doorway to the north stairs of Hyrule Castle's lobby
}


def main() -> None:
    OUT.mkdir(exist_ok=True)
    with Image.open(WHOLE) as whole:
        for name, (left, top, width, height) in CUTS.items():
            cut = whole.crop((left, top, left + width, top + height)).convert("RGBA")
            # On a clear square, as the overworld draws its pictures square
            side = max(width, height)
            square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            square.paste(cut, ((side - width) // 2, (side - height) // 2))
            square.save(OUT / f"{name}.png")


if __name__ == "__main__":
    main()
