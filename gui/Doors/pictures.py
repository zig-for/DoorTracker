"""Crops the pictures drawn on the maps out of their source files. The desktop crops each one on first use. web/build.py
crops them all at build time: the web page has no PIL, so it does not import this module.
"""

import functools
from pathlib import Path

from PIL import Image, ImageDraw

from data.doors_sprite_data import CHICKEN, ITEM_SHEET_PATH, POT, POT_PATH, all_icons
from data.room_bounds import room_bounds
from gui.Doors import bosses, items, kill_rooms
from gui.Doors.rooms import SUPERTILE, Tile, has_dead_rooms

ICON = 16  # side of a door icon, in pixels
SWORDS = items.EQUIPMENT[0].items  # each sword's picture has the sword's level, 1 to 4, in its bottom right corner
# The level is drawn at x >= NUMBER_FROM and y >= NUMBER_FROM, in a picture 32 pixels across. No other part of the
# sword is drawn there
NUMBER_FROM = 18
NUMBER_COLOUR = (248, 248, 248, 255)
NUMBER_EDGE_COLOUR = (40, 40, 40, 255)
NUMBER_EDGE = 2  # width of the edge that count_number draws around a number, in pixels


@functools.cache
def _read(path: Path) -> Image.Image:
    """A picture file as RGBA. The result is cached, so callers must not modify it."""
    with Image.open(path) as picture:
        return picture.convert("RGBA")


def room(whole: Image.Image, tile: Tile, trimmed: bool = False) -> Image.Image:
    """A supertile's picture, cropped from whole, the EG map picture. trimmed: paint over the supertile's dead rooms
    with its background colour."""
    x, y = tile
    picture = whole.crop((x * SUPERTILE, y * SUPERTILE, (x + 1) * SUPERTILE, (y + 1) * SUPERTILE)).convert("RGB")
    if trimmed and has_dead_rooms(tile):
        bounds = room_bounds[tile]
        draw = ImageDraw.Draw(picture)
        for left, top, right, bottom in bounds["dead"]:
            draw.rectangle((left - 2, top - 2, right + 1, bottom + 1), fill=tuple(bounds["background"]))
    return picture


def item(name: str) -> Image.Image:
    """A picture in the items panel, by its name in items.py."""
    return _read(items.picture_file(name))


@functools.cache
def count_number(count: int) -> Image.Image:
    """The number that the items panel draws over the picture of a counted slot: count, from 1 to 4. It is copied
    from the picture of the sword of that level. The picture returned is the size of an item picture and is
    transparent except for the number, which is in its bottom right corner.

    The number has an edge of NUMBER_EDGE pixels all round it, so that it can be read over another picture. The
    result is cached, so callers must not modify it.
    """
    sword = item(SWORDS[count - 1])
    marks = [(x, y) for x in range(NUMBER_FROM, sword.width) for y in range(NUMBER_FROM, sword.height) if sword.getpixel((x, y)) == NUMBER_COLOUR]
    picture = Image.new("RGBA", sword.size)
    draw = ImageDraw.Draw(picture)
    for x, y in marks:
        draw.rectangle((x - NUMBER_EDGE, y - NUMBER_EDGE, x + NUMBER_EDGE, y + NUMBER_EDGE), fill=NUMBER_EDGE_COLOUR)
    draw.point(marks, fill=NUMBER_COLOUR)
    return picture


def icon(name: str) -> Image.Image | None:
    """A 16x16 icon: a door icon, an item, CHICKEN or POT. None if the name has no picture. REACHABLE has none: the UIs
    draw it as "?"."""
    if name == POT:
        return _read(POT_PATH).copy()
    if name in items.ITEMS or name == CHICKEN:
        # Item pictures are twice the game's size. Halve them and put them on a black square, to match the icons
        # cropped from the icon sheet below
        whole = item(items.PICTURE_NAMES.get(name, name))
        half = whole.resize((whole.width // 2, whole.height // 2), Image.Resampling.NEAREST)
        picture = Image.new("RGBA", (ICON, ICON), "black")
        picture.alpha_composite(half, ((ICON - half.width) // 2, (ICON - half.height) // 2))
        return picture
    if name in all_icons:
        row, column = all_icons[name]
        return _read(ITEM_SHEET_PATH).crop((column * ICON, row * ICON, (column + 1) * ICON, (row + 1) * ICON))
    return None


def boss(name: str) -> Image.Image:
    place = bosses.BOSSES.index(name)
    return _read(bosses.SHEET_PATH).crop((place * bosses.ICON, 0, (place + 1) * bosses.ICON, bosses.ICON))


def enemy(kind: str) -> Image.Image:
    """kind: one of kill_rooms.PICKS."""
    return _read(kill_rooms.PICTURES / f"{kind}.png").copy()
