"""The dungeon checks the tracker shows: where each is drawn, and the memory flag it sets when collected.

Built when the tracker starts. The flags come from the door randomizer's own tables (gui/Doors/randomizer.py).
Chests, bosses and prizes are placed by data/new_location_data.py, and are in `checks`; what it places in a cave or a
house is in CAVE_CHECKS, for the Caves tab. A pot or an enemy is a Drop, whether it has a key, which is a check in every seed, or is one that only some seeds make a check of.

flags: (table, room, mask). The check is collected when any of them is set. Tables:
  "room"   the room's word of save data
  "pot"    the room's word of the randomizer's pot table
  "enemy"  the room's word of the randomizer's enemy drop table
  "prize"  the dungeon prizes word; room is unused

Chests, bosses and prizes set a bit in the room's save data. A pot or an enemy sets a bit in the randomizer's own
pot or enemy table, numbered by its place in the room.
"""

from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any, NamedTuple

from data.new_location_data import underworld_items
from gui.Doors.randomizer import dungeon_regions
from gui.Doors.seed_settings import POTTERY
from gui.Doors.rooms import SUPERTILES, room_of, tile_of

# After gui.Doors.randomizer, which makes these importable
from ALttPDoorRandomizer import PotShuffle  # noqa: E402
from ALttPDoorRandomizer.BaseClasses import PotFlags, PotItem, RegionType  # noqa: E402
from ALttPDoorRandomizer.MultiClient import location_table_boss, location_table_uw  # noqa: E402
from ALttPDoorRandomizer.Regions import valid_pot_location  # noqa: E402
from ALttPDoorRandomizer.source.dungeon.EnemyList import SpriteType, enemy_names, init_enemy_stats, valid_drop_location  # noqa: E402
from ALttPDoorRandomizer.source.enemizer.Enemizer import get_randomize_able_sprites  # noqa: E402
from ALttPDoorRandomizer.source.enemizer.SpriteSheets import init_sprite_requirements  # noqa: E402
from ALttPDoorRandomizer.source.rom.DataTables import get_uw_enemy_table  # noqa: E402

# The rooms whose enemies enemy shuffle leaves alone: the ones randomize_underworld_rooms in Enemizer.py skips
ROOMS_ENEMY_SHUFFLE_SKIPS = frozenset({0, 1, 3, 6, 7, 0xD, 0x14, 0x20, 0x29, 0x30, 0x33, 0x4D, 0x5A, 0x90, 0xA4, 0xAC, 0xC8, 0xDE})

_TABLES = SimpleNamespace(uw_enemy_table=get_uw_enemy_table(), sprite_requirements=init_sprite_requirements())
ORIGINAL_SPRITES = _TABLES.uw_enemy_table.room_map  # room -> its sprites in the original game
# The enemies whose kind enemy shuffle changes, each by its room and its place in the room's list of sprites
SHUFFLED_ENEMIES = frozenset(
    (room, index) for room in ORIGINAL_SPRITES if room not in ROOMS_ENEMY_SHUFFLE_SKIPS for index in get_randomize_able_sprites(room, _TABLES)
)

KINDS = ("chest", "prize")  # what is placed by data/new_location_data.py
SMALL_KEY, BIG_KEY = "small key", "big key"  # Drop.key
KEY_TAKEN = 0x0400  # the bit of a room's word of save data that the original game sets when the room's key is taken
QUADRANTS_SEEN = 0x000F  # and the bits it sets for the quarters of the room that the player has been in


def quarter_of(x: float, y: float) -> int:
    """The bit, of QUADRANTS_SEEN, for the quarter of a room that a place in its supertile (0..512) is in: 8 for
    the top left, 4 the top right, 2 the bottom left and 1 the bottom right."""
    return 8 >> ((y >= 256) * 2 + (x >= 256))


class Check(NamedTuple):
    """An item location that data/new_location_data.py places in a room: a chest, a boss's item or a dungeon's
    prize, and what a person in a cave or a house gives."""

    name: str  # the randomizer's name for the location
    tile: tuple[int, int]  # supertile
    x: int  # position in the supertile, 0..512
    y: int
    # See the module's docstring. Empty for one outside the dungeons, whose flag overworld.Check has
    flags: tuple[tuple[str, int, int], ...] = ()


def is_check_drawn(settings: Mapping[str, Any], is_cleared: bool) -> bool:
    """Whether a check has its square on a map: with the Checks setting on, and not once it is cleared with the
    Hide Cleared Icons setting on. Every tab asks this, of its checks and of the pots and enemies that are checks.
    is_cleared: whether it is collected, or is an enemy picked as a kind that drops nothing."""
    return bool(settings["show_checks"]) and not (settings["hide_cleared"] and is_cleared)


def pot_place(pot) -> tuple[int, int]:
    """Where a pot is in its supertile, 0..512. The randomizer counts its place in half tiles across and two tiles
    down, with the odd row kept in x's top bit; a pot is two tiles wide."""
    return (pot.x & 0x7F) * 4 + 8, (pot.y * 2 + (pot.x >> 7)) * 8 + 8


def sprite_place(sprite) -> tuple[int, int]:
    """Where one of the randomizer's sprites stands in its supertile, 0..512: the middle of its tile."""
    return sprite.tile_x * 16 + 8, sprite.tile_y * 16 + 8


class Drop(NamedTuple):
    """A pot or an enemy that is a check: one with a key, which is a check in every seed, or one that some seeds
    make a check of. It is collected like a check, by its name, and drawn as a check's square."""

    name: str  # as the randomizer's client names the check
    kind: str  # "pot" or "enemy": the table its bit is in, as in a check's flags
    room: int
    mask: int
    x: int  # in the supertile, 0..512
    y: int
    what: str  # what it is, as the randomizer names it: an enemy's kind, or "Pot" or "Large Block"
    # The values of Pottery, or of Enemy Drops, that make it a check. Empty for one with a key, and for a pot over a
    # switch, which is a check only with pots shuffled as well: the tracker has no setting for that, so only a
    # game's own table says so
    modes: frozenset[str]
    region: str  # the randomizer's region it is in
    # An enemy that the original game's kind of makes no check, in a place where enemy shuffle can put a kind that
    # does: a check only in a seed with enemies shuffled
    only_with_enemies_shuffled: bool = False
    # An enemy's place in its room's list of sprites, overlords counted: mask is its bit in the original game. None
    # for a pot
    slot: int | None = None
    key: str | None = None  # SMALL_KEY or BIG_KEY for one that has a key in the original game

    @property
    def sprite(self) -> tuple[int, int] | None:
        """An enemy's room and its place in the room's list of sprites, which kill_rooms knows an enemy by. None for
        a pot."""
        return None if self.slot is None else (self.room, self.slot)

    @property
    def quarter(self) -> int:
        """The quarter of its room it is in: see quarter_of."""
        return quarter_of(self.x, self.y)


def _key_names() -> dict[tuple[str, int, int], tuple[str, str]]:
    """(Drop.kind, room, place in the room's list of pots or of sprites) -> (the check's name, SMALL_KEY or BIG_KEY),
    for each pot and enemy with a key, as the randomizer's key_drop_data has them."""
    found = {}
    for name, data in PotShuffle.key_drop_data.items():
        where = data[1]
        key = BIG_KEY if str(data[3]).startswith("Big Key") else SMALL_KEY
        if isinstance(where, int):
            # A pot: its room, which has the one pot with a key
            (index,) = [k for k, pot in enumerate(PotShuffle.vanilla_pots[where]) if pot.item == PotItem.Key]
            found["pot", where, index] = (name, key)
        else:
            # An enemy: (address, room, its place in the room's list)
            assert isinstance(where, tuple)
            _, room, index = where
            found["enemy", room, index] = (name, key)
    return found


def drops() -> tuple[dict[tuple[int, int], list[Drop]], dict[str, list[Drop]]]:
    """The pots and the enemies with a key, and those that a value of Pottery or of Enemy Drops makes checks of:
    those of the dungeons by supertile, and those of the caves and houses by the randomizer's region. Each has its
    name and its bit as the randomizer's client works them out, in init_lookups."""
    found: dict[tuple[int, int], list[Drop]] = {}
    found_in_caves: dict[str, list[Drop]] = {}
    key_names = _key_names()

    def add(
        name: str, kind: str, room: int, place: int, x: int, y: int, what: str, modes: frozenset[str], region: str, only_with_enemies_shuffled: bool = False, slot: int | None = None, key: str | None = None
    ) -> None:
        tile = tile_of(room)
        drop = Drop(name, kind, room, 0x8000 >> place, x, y, what, modes, region, only_with_enemies_shuffled, slot, key)
        if tile in SUPERTILES:
            found.setdefault(tile, []).append(drop)
        else:
            found_in_caves.setdefault(region, []).append(drop)

    in_dungeons = {region.name for region in dungeon_regions()}

    def region(name: str, _player: int) -> SimpleNamespace:
        return SimpleNamespace(type=RegionType.Dungeon if name in in_dungeons else RegionType.Cave)

    # The randomizer's own test of a pot, asked of a seed with each value of Pottery
    seeds = {value: SimpleNamespace(pottery={1: value}, get_region=region) for value, _label in POTTERY}
    for room, pots in PotShuffle.vanilla_pots.items():
        for place, pot in enumerate(pots):
            if ("pot", room, place) in key_names:
                name, key = key_names["pot", room, place]
                add(name, "pot", room, place, *pot_place(pot), "Pot", frozenset(), pot.room, key=key)
            # As create_pot_location in Regions.py has it
            elif pot.item not in (PotItem.Key, PotItem.Hole):
                what = "Large Block" if pot.flags & PotFlags.Block else "Pot"
                name = f"{pot.room} {what if what == 'Large Block' else f'Pot #{place + 1}'}"
                # Its second argument is the pots that a seed with reduced or clustered pottery picked: any pot can
                # be one, so every pot is taken to be
                modes = frozenset(value for value, seed in seeds.items() if valid_pot_location(pot, [pot], seed, 1))
                add(name, "pot", room, place, *pot_place(pot), what, frozenset() if pot.item == PotItem.Switch else modes, pot.room)
    # And of an enemy, asked of a seed with every enemy's drop shuffled
    seed = SimpleNamespace(dropshuffle={1: "underworld"}, data_tables={1: SimpleNamespace(enemy_stats=init_enemy_stats())})
    for room, sprites in ORIGINAL_SPRITES.items():
        place = 0
        for index, sprite in enumerate(sprites):
            # Overlords are in the list but have no bit
            if sprite.sub_type != SpriteType.Overlord:
                is_check = bool(valid_drop_location(sprite, index, seed, 1))
                # What valid_drop_location asks of an enemy besides whether its kind drops
                has_key = sprite.drops_item and sprite.drop_item_kind in (0xE4, 0xE5)
                # One that enemy shuffle changes is a check if its new kind drops: setup_enemy_locations in
                # EnemyList.py asks valid_drop_location after the shuffle
                can_be_check = (room, index) in SHUFFLED_ENEMIES and not has_key and not sprite.never_drop and not sprite.embedded
                if ("enemy", room, index) in key_names:
                    name, key = key_names["enemy", room, index]
                    add(name, "enemy", room, place, *sprite_place(sprite), enemy_names[sprite.kind], frozenset(), sprite.region, slot=index, key=key)
                elif is_check or can_be_check:
                    name = f"{sprite.region} Enemy #{index + 1}"
                    add(name, "enemy", room, place, *sprite_place(sprite), enemy_names[sprite.kind], frozenset({"underworld"}), sprite.region, not is_check, index)
                place += 1
    return found, found_in_caves


def read() -> tuple[dict[str, Check], dict[str, Check]]:
    """The checks that data/new_location_data.py places: (those of the dungeons, those of the caves and houses),
    each by name."""
    # From the randomizer's client: check -> (room, mask in the room's save data), and dungeon prize -> mask in
    # the prizes word
    in_rooms, prizes = location_table_uw, location_table_boss
    found: dict[str, Check] = {}
    found_in_caves: dict[str, Check] = {}
    for tile, spots in sorted(underworld_items.items()):
        room = room_of(tile)
        for name, spot in spots.items():
            if tile not in SUPERTILES:
                found_in_caves[name] = Check(name, tile, int(spot["x"]), int(spot["y"]))
                continue
            if spot["loc_type"] not in KINDS:
                continue
            flags: list[tuple[str, int, int]] = []
            if name in in_rooms:
                assert in_rooms[name][0] == room, f"{name}: drawn in room {room:#x}, flagged in {in_rooms[name][0]:#x}"
                flags.append(("room", room, in_rooms[name][1]))
            if name in prizes:
                flags.append(("prize", 0, prizes[name]))
            if flags:
                found[name] = Check(name, tile, int(spot["x"]), int(spot["y"]), tuple(flags))
    return found, found_in_caves


checks, CAVE_CHECKS = read()
DROPS, CAVE_DROPS = drops()
# Every pot and enemy that some seeds make a check of, in a dungeon or a cave, by its name
DROPS_BY_NAME = {drop.name: drop for by_place in (DROPS, CAVE_DROPS) for found in by_place.values() for drop in found}
# And by the game's number of their room
DROPS_BY_ROOM: dict[int, list[Drop]] = {}
for _drop in DROPS_BY_NAME.values():
    DROPS_BY_ROOM.setdefault(_drop.room, []).append(_drop)