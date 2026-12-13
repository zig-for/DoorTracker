"""The paths of the page's pictures. build.py writes the files, and page.py sends the paths to page.js."""


def icon_path(name: str) -> str:
    """An icon's file. "/" is replaced because two item names contain it."""
    return f"icons/{name.replace('/', ' of ')}.png"


def item_path(picture: str) -> str:
    """A picture in the items panel, by its name in gui/Doors/items.py."""
    return f"items/{picture}.png"


def count_path(count: int) -> str:
    """The number drawn over a counted slot's picture in the items panel: gui/Doors/pictures.py's count_number."""
    return f"items/count-{count}.png"


def boss_path(name: str) -> str:
    return f"bosses/{name}.png"


def enemy_path(kind: str) -> str:
    return f"enemies/{kind}.png"


def room_path(tile: tuple[int, int], trimmed: bool = False) -> str:
    """A supertile's picture. trimmed: with its dead rooms painted over, for View -> Trim Rooms."""
    x, y = tile
    return f"rooms/{x}_{y}{'_trimmed' if trimmed else ''}.webp"
