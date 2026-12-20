"""The paths of the page's pictures. build.py writes the files, and page.py sends the paths to page.js."""

# The picture of each world of the overworld, the light world first, and the same of an inverted seed:
# gui/Doors/pictures.py's WORLD_PICTURE_FILES and INVERTED_WORLD_PICTURE_FILES
WORLD_PATHS = ("overworld/lightworld.png", "overworld/darkworld.png")
INVERTED_WORLD_PATHS = ("overworld/lightworld_inverted.png", "overworld/darkworld_inverted.png")


def world_paths(inverted: bool) -> tuple[str, ...]:
    return INVERTED_WORLD_PATHS if inverted else WORLD_PATHS


def icon_path(name: str) -> str:
    """An icon's file. "/" is replaced because two item names contain it."""
    return f"icons/{name.replace('/', ' of ')}.png"


def entrance_icon_path(name: str) -> str:
    """The file of gui/Doors/pictures.py's entrance_icon."""
    return f"entrance_icons/{name.replace('/', ' of ')}.png"


def item_path(picture: str) -> str:
    """A picture in the items panel, by its name in gui/Doors/items.py."""
    return f"items/{picture}.png"


def number_path(number: int) -> str:
    """The picture of a number from 0 to 9: gui/Doors/items.py's number_file."""
    return f"numbers/{number}.png"


def boss_path(name: str) -> str:
    return f"bosses/{name}.png"


def enemy_path(kind: str) -> str:
    return f"enemies/{kind}.png"


def interior_path(name: str) -> str:
    """The picture of an interior's room, for the overworld's entrance picker."""
    return f"interiors/{name}.webp"


def room_path(tile: tuple[int, int], trimmed: bool = False) -> str:
    """A supertile's picture. trimmed: with its dead rooms painted over, for View -> Trim Rooms."""
    x, y = tile
    return f"rooms/{x}_{y}{'_trimmed' if trimmed else ''}.webp"
