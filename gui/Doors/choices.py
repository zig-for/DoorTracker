"""The contents and layout of the door icon picker, the supertile picker and the picker for what an overworld entrance
leads to. Both UIs build their dialogs from this."""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

from data.doors_sprite_data import CHICKEN, REACHABLE, dungeon_lobbies
from data.vanilla_data import vanilla_layout_optimized
from data.worlds_data import World
from gui.Doors import overworld
from gui.Doors.randomizer import doors_and_portals
from gui.Doors.rooms import SUPERTILES, Tile
from gui.Doors.seed_map import DROP_LANDINGS

Place = tuple[int, int]  # (row, column)

# The icon names in each row of the door icon picker. "Slash Door" is not offered: Fighter Sword marks a slash door.
# Nor is "Drop", which made a door an entrance fallen into: a drop from outside is one of ways_in's, by its name
ICON_ROWS = (
    ("Bomb Door", "Dash Door", "Trap Door", "Skull", "Checkmark", "Crossmark", "Peg Switch", "Blue Peg", "Orange Peg", CHICKEN),
    ("Bow", "Blue Boomerang", "Red Boomerang", "Hookshot", "Bombs", "Mushroom", "Magic Powder", "Fire Rod", "Ice Rod", "Lamp"),
    ("Bombos", "Ether", "Quake", "Hammer", "Shovel", "Ocarina", "Bug Catching Net", "Book of Mudora", "Bottle", "Magic Mirror"),
    ("Cane of Somaria", "Cane of Byrna", "Cape", "Pegasus Boots", "Power Glove", "Titans Mitts", "Flippers", "Moon Pearl", "Key Door", "Big Key Door"),
    ("Fighter Sword", "Master Sword", "Tempered Sword", "Golden Sword", "Blue Shield", "Red Shield", "Mirror Shield", "Green Mail", "Blue Mail", "Red Mail"),
    ("Magic Upgrade (1/2)", "Magic Upgrade (1/4)"),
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
    text: str  # the button's text
    row: int  # the button's place in its grid
    column: int


@dataclass(frozen=True)
class InteriorChoices:
    """The picker for what an overworld entrance leads to. It has two grids."""

    # The ways into the dungeons, each by its WAY_IN_TEXTS text
    dungeons: list[InteriorChoice]
    # overworld.KINDS in the first row, and under them the caves and houses, each by its name
    named: list[InteriorChoice]


DUNGEON_CHOICES_ACROSS, NAMED_CHOICES_ACROSS = 10, 4


def _in_rows(texts: dict[str, str], across: int, first_row: int = 0) -> list[InteriorChoice]:
    """A choice for each of texts (leads_to -> text), in that order, row by row from first_row."""
    return [InteriorChoice(leads_to, text, first_row + place // across, place % across) for place, (leads_to, text) in enumerate(texts.items())]


@cache
def interior_choices(is_hole: bool) -> InteriorChoices:
    """What an entrance can be recorded as leading to. The randomizer connects a hole to one of the interiors the
    player falls into, and a door to one of the others.

    is_hole: True for the choices of a hole, False for those of a door."""
    _doors, portals = doors_and_portals()
    # The interior behind each of WAY_IN_TEXTS's ways in: an entrance of a dungeon, or a drop into one
    dungeon_interiors = {portal.name: portal.ent_offset for portal in portals}
    dungeon_interiors |= {drop: entrance_number for drop, (entrance_number, _landing) in DROP_LANDINGS.items()}
    dungeon_texts = {
        overworld.INTERIOR_NAMES[dungeon_interiors[way_in]]: text
        for way_in, text in WAY_IN_TEXTS.items()
        if way_in in dungeon_interiors and (dungeon_interiors[way_in] in overworld.HOLE_INTERIORS) == is_hole
    }
    other_names = sorted(
        name
        for interior, name in overworld.INTERIOR_NAMES.items()
        if name not in dungeon_texts and (interior in overworld.HOLE_INTERIORS) == is_hole
    )
    # No hole leads to an interior that the user cannot tell from another
    kinds = [] if is_hole else _in_rows({kind: kind for kind in overworld.KINDS}, NAMED_CHOICES_ACROSS)
    names = _in_rows({name: name for name in other_names}, NAMED_CHOICES_ACROSS, first_row=1 if kinds else 0)
    return InteriorChoices(_in_rows(dungeon_texts, DUNGEON_CHOICES_ACROSS), [*kinds, *names])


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
