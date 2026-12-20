"""The seed's settings: what the seed was made with, as far as the tracker asks. Everything that depends on one of
them reads it from here: the rules, the kill rooms, the bosses and the counts of pots and enemies.

They are set in the window's Seed panel, and the ones the game can tell are set from the game. They are kept with
the map. What changes as the seed is played, like the items held or Zelda being delivered, is not a setting.
"""

from collections.abc import Mapping
from typing import Any

from gui.Doors import entrance_shuffle
from gui.Doors.logic import (
    EXPERT_ITEMS,
    GANONS_TOWER_CRYSTALS,
    HARD_ITEMS,
    ITEMS_AT,
    MIRE_MEDALLION,
    NO_SWORDS,
    PRIZES,
    PROGRESS_AT,
    FLUTE_ACTIVATED,
    INVERTED,
    PYRAMID_OPEN,
    SWORD,
    SWORDLESS,
    TURTLE_ROCK_MEDALLION,
    ZELDA_DELIVERED,
)

CRYSTALS = frozenset(prize for prize in PRIZES if prize.startswith("Crystal"))

# The randomizer's values for the settings that have more than two, each with its name for it
MODES = (("open", "Open"), ("standard", "Standard"), ("inverted", "Inverted"))
ITEM_FUNCTIONALITY = (("normal", "Normal"), ("hard", "Hard"), ("expert", "Expert"))
# Reduced and Clustered make checks of some of the dungeon pots, picked for each seed: they go by the value for
# every one
POTTERY = (
    ("none", "None"),
    ("keys", "Keys"),
    ("cave", "Cave"),
    ("cavekeys", "Cave+Keys"),
    ("dungeon", "Dungeon, Reduced, Clustered"),
    ("nonempty", "Nonempty"),
    ("lottery", "Lottery"),
)
ENEMY_DROPS = (("none", "None"), ("keys", "Keys"), ("underworld", "Underworld"))
CRYSTAL_COUNTS = tuple((str(count), str(count)) for count in range(8))
# Which medallion opens a dungeon is picked for each seed, and the game only says at the dungeon
UNKNOWN_MEDALLION = "unknown"
MEDALLIONS = ("Bombos", "Ether", "Quake")
MEDALLION_CHOICES = ((UNKNOWN_MEDALLION, "Unknown"), *((medallion, medallion) for medallion in MEDALLIONS))
TRAP_DOOR_MODES = (
    ("vanilla", "No Removal"),
    ("optional", "Removed If Blocking Path"),
    ("boss", "Also Remove Boss Traps"),
    ("oneway", "Remove All Annoying Traps"),
)
# Setting -> its value in a seed made with the randomizer's own defaults. Named after the randomizer's settings
DEFAULTS: dict[str, Any] = {
    "mode": "open",  # one of MODES
    "swordless": False,
    "item_functionality": "normal",  # one of ITEM_FUNCTIONALITY
    "boss_shuffle": False,
    "enemy_shuffle": False,
    "decoupled_doors": False,
    # A pit can land at any pit's landing in its dungeon: a seed with intensity 4, or pit_warps of "pits" or "both".
    # Otherwise each pit lands where the original game's does
    "drop_shuffle": False,
    # The seed puts each dungeon's entrances on other doors than the original game's: one with intensity 3 or more.
    # With drop_shuffle too, the drops into a dungeon from outside are shuffled with its pits: a drop can land at any
    # landing in its dungeon, a pit can land where the original game lands a drop, and the rooms those drops land in
    # can be in any dungeon (drop_lobbies_locked in the randomizer's source/dungeon/DungeonGenLocalSearch.py)
    "lobby_shuffle": False,
    # The randomizer's shuffle setting, one of entrance_shuffle.TYPES: which overworld entrances lead to other
    # interiors than their own. Where such an entrance leads is unknown until it is found (gui/Doors/overworld.py)
    "entrance_shuffle": entrance_shuffle.VANILLA,
    # The randomizer's shufflelinks: the house the player starts in is shuffled with the entrances around it.
    # Otherwise it is behind its own entrance, whatever the type of entrance shuffle
    "shuffle_links_house": False,
    "trap_door_shuffle": False,  # door_type_mode is "all" or "chaos"
    "trap_door_mode": "optional",  # one of TRAP_DOOR_MODES
    "pottery_mode": "none",  # one of POTTERY
    "enemy_drop_mode": "none",  # one of ENEMY_DROPS
    "crystals_gt": "7",  # how many crystals open Ganon's Tower: one of CRYSTAL_COUNTS
    "mire_medallion": UNKNOWN_MEDALLION,  # one of MEDALLION_CHOICES
    "turtle_rock_medallion": UNKNOWN_MEDALLION,
    "open_pyramid": False,  # the pyramid's hole is open from the start, and not only once Agahnim is beaten in Ganon's Tower
}
# What the tracker has no setting for, and so takes as the randomizer's default wherever it is asked: the bow's
# mode, which in a retro seed has arrows to buy, and enemies' health, which a seed can shuffle


def facts(seed: Mapping[str, Any]) -> frozenset[str]:
    """What holds in a seed with these settings, by the names the rules ask for it by. They are asked for like
    items, so these are held along with the player's own."""
    found = set()
    if seed["swordless"]:
        found.add(SWORDLESS)
    if seed["item_functionality"] == "hard":
        found.add(HARD_ITEMS)
    elif seed["item_functionality"] == "expert":
        found.add(EXPERT_ITEMS)
    # Only a standard seed starts with Zelda still to deliver (init_open_mode_sram in the randomizer's Rom.py)
    if seed["mode"] != "standard":
        found.add(ZELDA_DELIVERED)
    if seed["mode"] == "inverted":
        found.add(INVERTED)
    if seed["open_pyramid"]:
        found.add(PYRAMID_OPEN)
    return frozenset(found)


def opened(seed: Mapping[str, Any], items: frozenset[str]) -> frozenset[str]:
    """What the player's items open in a seed with these settings, by the names the overworld's rules ask for it by:
    the dungeons a medallion opens, and Ganon's Tower. A dungeon whose medallion is not known takes all three."""
    found = set()
    for setting, name in (("mire_medallion", MIRE_MEDALLION), ("turtle_rock_medallion", TURTLE_ROCK_MEDALLION)):
        needed = MEDALLIONS if seed[setting] == UNKNOWN_MEDALLION else (seed[setting],)
        if items.issuperset(needed):
            found.add(name)
    if len(items & CRYSTALS) >= int(seed["crystals_gt"]):
        found.add(GANONS_TOWER_CRYSTALS)
    # An inverted seed's flute works from the start: the bird is freed in the light world, where the player cannot
    # start (ItemList.py puts the activated flute in the pool)
    if seed["mode"] == "inverted" and "Ocarina" in items:
        found.add(FLUTE_ACTIVATED)
    return frozenset(found)


def read(save: bytes) -> dict[str, Any]:
    """The settings a game shows, from the ITEMS_LENGTH bytes of its save data at ITEMS_AT."""
    found: dict[str, Any] = {"swordless": save[SWORD - ITEMS_AT] == NO_SWORDS}
    if save[PROGRESS_AT - ITEMS_AT] < 2:
        # Zelda is still to deliver, which is only so in a standard seed. Once she is, the mode cannot be told
        found["mode"] = "standard"
    return found
