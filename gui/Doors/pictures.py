"""Crops the pictures drawn on the maps out of their source files. The desktop crops each one on first use. web/build.py
crops them all at build time: the web page has no PIL, so it does not import this module.
"""

import functools
from pathlib import Path

from PIL import Image, ImageDraw

from data.doors_sprite_data import CHICKEN, ITEM_SHEET_PATH, POT, POT_PATH, all_icons
from data.room_bounds import room_bounds
from gui.Doors import bosses, items, kill_rooms
from gui.Doors.overworld import INTERIOR_ROOMS, PICTURE_WORLD_SIDE
from gui.Doors.rooms import SUPERTILE, Tile, has_dead_rooms, tile_of

ICON = 16  # side of a door icon, in pixels
# The picture of each world, the light world first, made by tools/make_overworld.py. Each is of the whole world, and
# they are the same size: the game's, 4096 pixels each way
OVERWORLD_REDUCTION = 2  # how many times smaller than those files overworld() is
WORLD_PICTURE_FILES = tuple(Path(__file__).parent.parent.parent / "data" / "overworld" / name for name in ("lightworld.png", "darkworld.png"))
# The same of an inverted seed, whose overworld differs in places: the hole and the extra door on the castle, among
# others
INVERTED_WORLD_PICTURE_FILES = tuple(file.with_stem(f"{file.stem}_inverted") for file in WORLD_PICTURE_FILES)


def world_picture_files(inverted: bool) -> tuple[Path, ...]:
    return INVERTED_WORLD_PICTURE_FILES if inverted else WORLD_PICTURE_FILES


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


def interior(whole: Image.Image, name: str, side: int) -> Image.Image:
    """The picture of the room of one of INTERIOR_ROOMS, cropped from whole, the EG map picture, and scaled down to
    fit in a square of side pixels."""
    room_number, (left, top, right, bottom) = INTERIOR_ROOMS[name]
    column, row = tile_of(room_number)
    tile_left, tile_top = column * SUPERTILE, row * SUPERTILE
    picture = whole.crop((tile_left + left, tile_top + top, tile_left + right, tile_top + bottom)).convert("RGB")
    picture.thumbnail((side, side), Image.Resampling.BILINEAR, reducing_gap=2.0)
    return picture


@functools.cache
def _read_world(path: Path) -> Image.Image:
    """A world's picture as its file has it, with a palette: at 4096 pixels each way, that is a quarter of the memory
    of RGBA. The result is cached, so callers must not modify it."""
    with Image.open(path) as picture:
        return picture.copy()


def overworld(inverted: bool) -> Image.Image:
    """The picture of the overworld of a seed that is inverted or is not: both worlds side by side, the light world
    on the left. They are put in one picture so that no line shows where they meet when it is drawn scaled. It is
    half the size of the files: the whole map is not drawn larger than that, and at full size it would take four
    times the memory."""
    worlds = [_read_world(file).convert("RGB").reduce(OVERWORLD_REDUCTION) for file in world_picture_files(inverted)]
    both = Image.new("RGB", (sum(world.width for world in worlds), worlds[0].height))
    for number, world in enumerate(worlds):
        both.paste(world, (number * world.width, 0))
    return both


def door_outside(preview: tuple[float, float, float], inverted: bool) -> Image.Image:
    """The square of a world's picture that overworld.door_outside_preview gave, at the file's full size."""
    left, top, side = preview
    world = int(left >= PICTURE_WORLD_SIDE)
    picture = _read_world(world_picture_files(inverted)[world])
    per_picture_pixel = picture.width / PICTURE_WORLD_SIDE
    file_left, file_top, file_side = (round(length * per_picture_pixel) for length in (left - world * PICTURE_WORLD_SIDE, top, side))
    return picture.crop((file_left, file_top, file_left + file_side, file_top + file_side)).convert("RGB")


def item(name: str) -> Image.Image:
    """A picture in the items panel, by its name in items.py."""
    return _read(items.picture_file(name))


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
