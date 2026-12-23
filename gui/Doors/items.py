"""The contents of the items panel: its slots and their positions, the picture for each state, and what a click changes.
Drawn by gui/qt/items_panel.py and web/items.js.
"""

from dataclasses import dataclass
from pathlib import Path

from gui.Doors.logic import BEAT_AGAHNIM, BOTTLES, MAGIC_BARS, MIRROR_SCROLL, OPEN_FLOODGATE, PRIZES, SHINING_LIGHT, ZELDA_DELIVERED
from gui.Doors.randomizer import FOLDER

PICTURES = FOLDER / "data" / "itemgfx"  # the randomizer's item pictures, 32 pixels high
UNKNOWN_MEDALLION_PICTURE = "unknown-medallion"  # for a dungeon's medallion that is not known
# Pictures the randomizer does not have: name -> file. The attic's are from CodeTracker (data/attic/LICENSE)
_DATA = Path(__file__).parent.parent.parent / "data"
OWN_PICTURES = {name: _DATA / "attic" / f"{name}.png" for name in ("attic", "attic-opened")}
OWN_PICTURES[UNKNOWN_MEDALLION_PICTURE] = _DATA / "medallion" / "unknown.png"
# item -> picture name, for the two mirrors. Their pictures are the game's own, made by tools/make_mirrors.py: the
# scroll is the same mirror in yellow
MIRROR_PICTURES = {"Magic Mirror": "magic-mirror", MIRROR_SCROLL: "mirror-scroll"}
OWN_PICTURES |= {picture_name: _DATA / "mirror" / f"{picture_name}.png" for picture_name in MIRROR_PICTURES.values()}
# The pictures beside a dungeon's counts on the overworld, made by tools/make_count_pictures.py
CHEST_PICTURE, DOOR_PICTURE = "chest", "door"
BLOCKED_CHEST_PICTURE = "chest-blocked"  # the chest in red, from the same tool: on an entrance whose checks cannot be had
COUNT_PICTURES = (CHEST_PICTURE, BLOCKED_CHEST_PICTURE, DOOR_PICTURE)
OWN_PICTURES |= {picture_name: _DATA / "counts" / f"{picture_name}.png" for picture_name in COUNT_PICTURES}
AGAHNIM_PICTURE = "agahnim"  # made by tools/make_agahnim.py
OWN_PICTURES[AGAHNIM_PICTURE] = _DATA / "events" / f"{AGAHNIM_PICTURE}.png"
NUMBERS = _DATA / "numbers"  # the pictures made by tools/make_numbers.py
RED_CRYSTALS = ("Crystal 5", "Crystal 6")  # the two that the bomb shop asks for
# item -> picture name, for the items whose picture is not named after the item
PICTURE_NAMES = {
    "Blue Boomerang": "Boomerang",
    "Bombs": "Bomb",
    "Bug Catching Net": "Bug Net",
    "Cane of Somaria": "Somaria",
    "Cane of Byrna": "Byrna",
    "Cape": "Magic Cape",
    "Titans Mitts": "Titans Mitt",
    **MIRROR_PICTURES,
    "Red Shield": "Fire Shield",
    "Magic Upgrade (1/2)": "Half Magic",
    "Magic Upgrade (1/4)": "Quarter Magic",
    **dict.fromkeys(BOTTLES, "Bottle"),
    OPEN_FLOODGATE: "Whirlpool",
    ZELDA_DELIVERED: "Zelda (Head)",
    SHINING_LIGHT: "attic-opened",
    BEAT_AGAHNIM: AGAHNIM_PICTURE,
    **{prize: "Red Crystal" if prize in RED_CRYSTALS else "Crystal" for prize in PRIZES if prize.startswith("Crystal")},
}
SMALL_KEY_PICTURE, BIG_KEY_PICTURE, HEART_PICTURE = "Small Key", "Big Key", "Heart Container"


@dataclass(frozen=True)
class Slot:
    """One cell of the panel, and the items it can show."""

    items: tuple[str, ...]
    # True: the slot has two independent items, and either or both can be held.
    # False: items is an upgrade chain, in which holding one item means holding all the items before it
    together: bool = False
    # An item that the player has from the start and that is not in items (Green Mail). Its picture is shown lit while
    # none of items is held
    start: str | None = None
    # Picture shown greyed out while none of items is held. None: the first item's picture is used
    empty: str | None = None
    # True: items are interchangeable copies of one item (the bottles). The slot shows one picture, with the number held
    # drawn on it
    counted: bool = False


@dataclass(frozen=True)
class SlotContents:
    pictures: list[str]  # picture names: two if both items of a together slot are held, otherwise one
    lit: bool  # False: the pictures are drawn greyed out
    count: int  # number drawn on the picture. 0 for no number
    tip: str


def one(item: str) -> Slot:
    return Slot((item,))


# MENU holds the slots of the item grid in the game's menu, one list per row. ABILITIES, UPGRADES and EQUIPMENT hold the
# slots of the menu's other sections
MENU = [
    [one("Bow"), Slot(("Blue Boomerang", "Red Boomerang"), together=True), one("Hookshot"), one("Bombs"), Slot(("Mushroom", "Magic Powder"), together=True)],
    [one("Fire Rod"), one("Ice Rod"), one("Bombos"), one("Ether"), one("Quake")],
    [one("Lamp"), one("Hammer"), Slot(("Shovel", "Ocarina"), together=True), one("Bug Catching Net"), one("Book of Mudora")],
    [Slot(tuple(BOTTLES), counted=True), one("Cane of Somaria"), one("Cane of Byrna"), one("Cape"), Slot((MIRROR_SCROLL, "Magic Mirror"))],
]
ABILITIES = [one("Pegasus Boots"), Slot(("Power Glove", "Titans Mitts")), one("Flippers"), one("Moon Pearl")]
UPGRADES = [Slot(tuple(MAGIC_BARS))]
EQUIPMENT = [
    Slot(("Fighter Sword", "Master Sword", "Tempered Sword", "Golden Sword")),
    Slot(("Blue Shield", "Red Shield", "Mirror Shield")),
    Slot(("Blue Mail", "Red Mail"), start="Green Mail"),
]
# sword -> its picture made by tools/make_numbers.py, which is used in place of the randomizer's picture of the sword
SWORD_PICTURES = {sword: _DATA / "swords" / f"{sword}.png" for sword in EQUIPMENT[0].items}
SLOTS = [slot for row in (*MENU, ABILITIES, EQUIPMENT, UPGRADES) for slot in row]
# Slots for events the player has triggered, which are tracked like items. Not in SLOTS. Drawn below UPGRADES, in the
# same column
DONE = [one(OPEN_FLOODGATE), Slot((SHINING_LIGHT,), empty="attic"), one(BEAT_AGAHNIM), one(ZELDA_DELIVERED)]
# Slots for the dungeons' prizes, which are tracked like items. Not in SLOTS. Drawn in a row below MENU. Which crystal
# is held only matters for the two red ones, so each kind is one slot with the number held
PRIZE_SLOTS = [
    one("Green Pendant"),
    one("Blue Pendant"),
    one("Red Pendant"),
    Slot(tuple(prize for prize in PRIZES if prize.startswith("Crystal") and prize not in RED_CRYSTALS), counted=True),
    Slot(RED_CRYSTALS, counted=True),
]
# (slot, (row, column)) for every slot in SLOTS, DONE and PRIZE_SLOTS. MENU's rows are on the left, with PRIZE_SLOTS in a
# row below them. To their right are three columns: ABILITIES, then EQUIPMENT, then UPGRADES followed by DONE
PLACES = [
    *((slot, (row, column)) for row, slots in enumerate([*MENU, PRIZE_SLOTS]) for column, slot in enumerate(slots)),
    *((slot, (row, len(MENU[0]) + place)) for place, slots in enumerate((ABILITIES, EQUIPMENT, [*UPGRADES, *DONE])) for row, slot in enumerate(slots)),
]
HEARTS_PLACE = (len(EQUIPMENT), len(MENU[0]) + 1)  # (row, column) of the heart count's cell, below the EQUIPMENT column


@dataclass(frozen=True)
class CrystalGoalCell:
    """The cell for how many crystals one of overworld.CRYSTAL_GOALS takes: a crystal with the number's picture on
    it, as a counted slot has, and greyed out while the number is not known."""

    place: tuple[int, int]  # (row, column)
    label: str  # written on the cell, above the number
    name: str  # in the cell's tip


# Goal -> its cell, right of PRIZE_SLOTS
CRYSTAL_GOAL_CELLS = {
    "Ganons Tower": CrystalGoalCell((len(MENU), len(PRIZE_SLOTS)), "GT", "Ganon's Tower"),
    "Ganon": CrystalGoalCell((len(MENU), len(PRIZE_SLOTS) + 1), "Ganon", "Ganon"),
}
CRYSTAL_GOAL_PICTURE = "Crystal"
# The items that pictures.icon makes a 16x16 icon for: each slot's start and its items. A counted slot's items share
# one picture, so only its first item is listed
ITEMS =[item for slot in SLOTS for item in (*([slot.start] if slot.start else []), *(slot.items[:1] if slot.counted else slot.items))]
# dungeon -> its label in the keys row, in tab order
SHORT_NAMES = {
    "Hyrule_Castle": "HC",
    "Eastern_Palace": "EP",
    "Desert_Palace": "DP",
    "Tower_of_Hera": "TH",
    "Castle_Tower": "AT",
    "Palace_of_Darkness": "PD",
    "Swamp_Palace": "SP",
    "Skull_Woods": "SW",
    "Thieves_Town": "TT",
    "Ice_Palace": "IP",
    "Misery_Mire": "MM",
    "Turtle_Rock": "TR",
    "Ganons_Tower": "GT",
}


def picture_file(name: str) -> Path:
    """The file for a picture name: one of OWN_PICTURES or SWORD_PICTURES, otherwise a randomizer item picture."""
    return OWN_PICTURES.get(name) or SWORD_PICTURES.get(name) or PICTURES / f"{name}.gif"


def number_file(number: int) -> Path:
    """The picture of a number from 0 to 9, which is drawn over the picture of a counted slot. It is the size of an
    item picture, with the number in its bottom right corner."""
    return NUMBERS / f"{number}.png"


def crystal_goal_tip(goal: str, count: int | None) -> str:
    """The tip of a goal's cell. count: how many crystals the goal takes, None while not known."""
    name = CRYSTAL_GOAL_CELLS[goal].name
    return f"{name}: crystals not known" if count is None else f"{name}: {count} crystal{'' if count == 1 else 's'}"


def is_shown(slot: Slot, mode: str) -> bool:
    """Whether the panel shows a slot in this mode. The Zelda slot is only shown in standard mode."""
    return mode == "standard" or ZELDA_DELIVERED not in slot.items


def slot_contents(slot: Slot, held: frozenset[str]) -> SlotContents:
    """What a slot shows, given the items held. A together slot shows every held item. Any other slot shows the last
    held item of slot.items. If none is held, the picture is slot.start, else slot.empty, else the first item's."""
    held_items = [item for item in slot.items if item in held]
    shown = held_items if slot.together else held_items[-1:]
    return SlotContents(
        pictures=[PICTURE_NAMES.get(item, item) for item in shown] or [slot.start or slot.empty or PICTURE_NAMES.get(slot.items[0], slot.items[0])],
        lit=bool(held_items or slot.start),
        count=len(held_items) if slot.counted else 0,
        tip=", ".join(shown) or slot.start or slot.items[0],
    )


def states(slot: Slot) -> list[frozenset[str]]:
    """The sets of a slot's items that can be held, in the order clicks cycle through them."""
    if slot.together:
        first, second = slot.items
        return [frozenset(), frozenset({first}), frozenset({second}), frozenset({first, second})]
    # An upgrade chain: each state holds an item together with every item before it. logic.items_held reports the game's
    # items the same way
    return [frozenset(slot.items[:count]) for count in range(len(slot.items) + 1)]


def clicked(slot: Slot, held: frozenset[str], step: int) -> frozenset[str]:
    """The items held after a click (step 1) or a right click (step -1) on a slot."""
    choices = states(slot)
    held_in_slot = held & frozenset(slot.items)
    now = choices.index(held_in_slot) if held_in_slot in choices else 0
    return (held - held_in_slot) | choices[(now + step) % len(choices)]
