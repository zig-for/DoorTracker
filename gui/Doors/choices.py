"""The contents and layout of the door icon picker, the supertile picker and the picker for what an overworld entrance
leads to. Both UIs build their dialogs from this."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

from data.doors_sprite_data import CHICKEN, REACHABLE, dungeon_lobbies
from data.vanilla_data import vanilla_layout_optimized
from data.worlds_data import World
from gui.Doors import overworld
from gui.Doors.rooms import SUPERTILES, Tile

from ALttPDoorRandomizer.source.dungeon.RoomHeader import vanilla_headers  # noqa: E402

Place = tuple[int, int]  # (row, column)

# The icon names in each row of the door icon picker. "Slash Door" is not offered: Fighter Sword marks a slash door.
# Nor is "Drop", which made a door an entrance fallen into: a drop from outside is one of ways_in's, by its name
ICON_ROWS = (
    ("Bomb Door", "Dash Door", "Trap Door", "Skull", "Checkmark", "Crossmark", "Peg Switch", "Blue Peg", "Orange Peg", CHICKEN),
    ("Bow", "Blue Boomerang", "Red Boomerang", "Hookshot", "Bombs", "Mushroom", "Magic Powder", "Fire Rod", "Ice Rod", "Lamp"),
    ("Bombos", "Ether", "Quake", "Hammer", "Shovel", "Ocarina", "Bug Catching Net", "Book of Mudora", "Bottle", "Magic Mirror"),
    ("Cane of Somaria", "Cane of Byrna", "Cape", "Pegasus Boots", "Power Glove", "Titans Mitts", "Flippers", "Moon Pearl", "Key Door", "Big Key Door"),
    ("Fighter Sword", "Master Sword", "Tempered Sword", "Golden Sword", "Blue Shield", "Red Shield", "Mirror Shield", "Green Mail", "Blue Mail", "Red Mail"),
    ("Magic Upgrade (1/2)", "Magic Upgrade (1/4)", "Mirror Scroll"),
)
# The most entrances that are walked in by any dungeon has, and the most drops from outside. ways_in puts REACHABLE in
# this column, after them
MOST_ENTRANCES = 4
# The text on the picker's button for each way in. An entrance has what its picture
# on the icon sheet says, which is how players name it: its dungeon's initials and, on a second line in a dungeon that
# has several, a compass letter. A drop from outside has a hole's triangle on its second line and, for Skull
# Woods, the first letter of where the drop is
WAY_IN_TEXTS = {
    "Hyrule Castle East": "HC\nE",
    "Hyrule Castle South": "HC\nS",
    "Hyrule Castle West": "HC\nW",
    "Sanctuary": "HC\nSNC",
    "Eastern": "EP",
    "Desert Back": "DP\nN",
    "Desert East": "DP\nE",
    "Desert South": "DP\nS",
    "Desert West": "DP\nW",
    "Hera": "TOH",
    "Agahnims Tower": "AT",
    "Palace of Darkness": "POD",
    "Swamp": "SP",
    "Skull 3": "SW\nN",
    "Skull 2 East": "SW\nE",
    "Skull 1": "SW\nS",
    "Skull 2 West": "SW\nW",
    "Thieves Town": "TT",
    "Ice": "IP",
    "Mire": "MM",
    "Turtle Rock Main": "TR\nN",
    "Turtle Rock Chest": "TR\nE",
    "Turtle Rock Eye Bridge": "TR\nS",
    "Turtle Rock Lazy Eyes": "TR\nW",
    "Ganons Tower": "GT",
    REACHABLE: "?",
    "Sewer Drop": "HC\n▼",
    "Skull Drop Entrance Top": "SW\n▼T",
    "Skull Drop Entrance Right": "SW\n▼R",
    "Skull Drop Entrance Left": "SW\n▼L",
    "Skull Drop Entrance Back": "SW\n▼B",
}


def ways_in(world: World, lobbies: bool = True, drops: Sequence[str] = ()) -> dict[str, int]:
    """The last row of the door icon picker, below ICON_ROWS, as icon name -> column. The entrances offered take the
    columns from 0. REACHABLE is always in column MOST_ENTRANCES.

    lobbies: offer the entrances in dungeon_lobbies[world], on a door that can be one. drops: the drops from outside
    to offer otherwise, on a door one can land at. No door can be both, so they share the columns.
    """
    entrances = list(dungeon_lobbies[world]) if lobbies else list(drops)
    return {**{name: column for column, name in enumerate(entrances)}, REACHABLE: MOST_ENTRANCES}


@dataclass(frozen=True)
class InteriorChoice:
    """A button of the picker for what an overworld entrance leads to."""

    leads_to: str  # what overworld.Overworld.record is given: an interior's name, or one of overworld.KINDS
    text: str  # the button's text. A button of InteriorChoices.pictured has it over its picture
    row: int  # the button's place in its grid
    column: int


@dataclass(frozen=True)
class PicturedGrid:
    """A grid of the picker's buttons that have pictures, under a heading."""

    heading: str
    choices: list[InteriorChoice]


@dataclass(frozen=True)
class InteriorChoices:
    """The picker for what an overworld entrance leads to: its grids of buttons, from the top."""

    # The ways into the dungeons, each by its WAY_IN_TEXTS text
    dungeons: list[InteriorChoice]
    # overworld.KINDS, each by its name. A hole has none
    kinds: list[InteriorChoice]
    # The caves and houses, each by the picture of its room (pictures.interior): a grid for each of
    # PICTURED_GRID_HEADINGS. A grid that would be empty is left out
    pictured: list[PicturedGrid]

    def all(self) -> list[InteriorChoice]:
        return [*self.dungeons, *self.kinds, *(choice for grid in self.pictured for choice in grid.choices)]


DUNGEON_CHOICES_ACROSS, KIND_CHOICES_ACROSS, PICTURED_CHOICES_ACROSS = 10, 4, 13
INTERIOR_PICTURE_SIDE = 72  # of the square a pictured choice's picture is scaled to fit in, in the picker
# The set of tiles a room is drawn with is the third byte of its header. The game's houses are drawn with two sets:
# the second is that of the archery game, the blacksmiths' hut and the fortune tellers. Its caves are drawn with two
# others. A room with any other set is drawn with the tiles of a dungeon
TILE_SET_BYTE, HOUSE_TILE_SETS, CAVE_TILE_SETS = 2, (0x03, 0x11), (0x06, 0x14)
# The heading of each grid of InteriorChoices.pictured, in the order of _pictured_grid's numbers
PICTURED_GRID_HEADINGS = ("Indoors", "Caves", "Other")


def _in_rows(texts: dict[str, str], across: int) -> list[InteriorChoice]:
    """A choice for each of texts (leads_to -> text), in that order, row by row."""
    return [InteriorChoice(leads_to, text, place // across, place % across) for place, (leads_to, text) in enumerate(texts.items())]


def _way_in_texts(is_hole: bool) -> dict[str, str]:
    """Interior that is a way into a dungeon -> its WAY_IN_TEXTS text: an entrance of a dungeon, or a drop into one."""
    dungeon_interiors = overworld.DUNGEON_WAYS_IN
    return {
        dungeon_interiors[way_in]: text
        for way_in, text in WAY_IN_TEXTS.items()
        if way_in in dungeon_interiors and overworld.ENTRANCES[dungeon_interiors[way_in]].is_hole == is_hole
    }


def pictured_interiors(is_hole: bool) -> list[str]:
    """The interiors offered by a picture, in the order of their names: those that are not a way into a dungeon."""
    way_in_texts = _way_in_texts(is_hole)
    return sorted(
        name for interior, name in overworld.INTERIOR_NAMES.items() if name not in way_in_texts and (interior in overworld.HOLE_INTERIORS) == is_hole
    )


def _pictured_grid(interior: str) -> int:
    """Which grid of InteriorChoices.pictured an interior is in, as an index of PICTURED_GRID_HEADINGS: 0 for a house,
    1 for a cave, 2 for any other."""
    room, _box = overworld.INTERIOR_ROOMS[interior]
    tile_set = vanilla_headers[room][TILE_SET_BYTE]
    return 0 if tile_set in HOUSE_TILE_SETS else 1 if tile_set in CAVE_TILE_SETS else 2


@cache
def interior_choices(is_hole: bool) -> InteriorChoices:
    """What an entrance can be recorded as leading to. The randomizer connects a hole to one of the interiors the
    player falls into, and a door to one of the others.

    is_hole: True for the choices of a hole, False for those of a door."""
    # No hole leads to an interior that the user cannot tell from another
    kinds = {} if is_hole else {kind: kind for kind in overworld.KINDS}
    pictured = pictured_interiors(is_hole)
    names_by_grid = [{name: name for name in pictured if _pictured_grid(name) == grid} for grid in range(len(PICTURED_GRID_HEADINGS))]
    return InteriorChoices(
        _in_rows(_way_in_texts(is_hole), DUNGEON_CHOICES_ACROSS),
        _in_rows(kinds, KIND_CHOICES_ACROSS),
        [
            PicturedGrid(heading, _in_rows(names, PICTURED_CHOICES_ACROSS))
            for heading, names in zip(PICTURED_GRID_HEADINGS, names_by_grid, strict=True)
            if names
        ],
    )


@dataclass(frozen=True)
class TilePage:
    """One tab of the supertile picker: a dungeon, or "Other Lobby Tiles"."""

    dungeon: str
    title: str
    # The supertiles of the dungeon's vanilla layout, each at its (row, column) in that layout
    layout: dict[Tile, Place]
    # The dungeon's supertiles that are in no vanilla layout. They are in a second grid, which has as many columns as
    # layout and is filled row by row. The pickers draw it below layout
    others: dict[Tile, Place]


@cache
def tile_pages() -> list[TilePage]:
    in_layouts = {tile for layout in vanilla_layout_optimized.values() for tile in layout["tiles"]}
    pages = []
    for dungeon, layout in vanilla_layout_optimized.items():
        if not layout["tiles"]:
            continue
        columns, rows = zip(*(placement["map_tile"] for placement in layout["tiles"].values()))
        left, top, width = min(columns), min(rows), max(columns) - min(columns) + 1
        others = [tile for tile in sorted(SUPERTILES) if tile not in in_layouts and SUPERTILES[tile].dungeon == dungeon]
        pages.append(
            TilePage(
                dungeon,
                "Other Lobby Tiles" if dungeon == "Lobbyable_Tiles" else dungeon.replace("_", " "),
                {tile: (placement["map_tile"][1] - top, placement["map_tile"][0] - left) for tile, placement in layout["tiles"].items()},
                {tile: divmod(place, width) for place, tile in enumerate(others)},
            )
        )
    return pages
