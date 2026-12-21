"""What a seed did with the doors, the falls and the bosses, read out of its ROM: which door leads to which, which
door each dungeon entrance comes in by, where each hole and each drop from outside lands, which boss is in each
boss room, which interior each door and hole outside leads to, and which medallion opens each dungeon that takes one.

The randomizer writes, for every door a seed can move, where it leads (Rom.py: door.getAddress() gets
door.dest.getTarget(door)), and for every dungeon entrance the room and door it comes in by. This reads those back
into door names, with the randomizer's own doors to say where each is kept. A boss is put first among its room's
sprites (Bossmizer.py), and is read back from there. Where the falls land is read as HOLE_LANDINGS says.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field

from gui.Doors.randomizer import doors_and_portals
from gui.Doors.rooms import MANUAL_DROPS, tile_of
from gui.Doors.seed_settings import MEDALLIONS

# After gui.Doors.randomizer, which makes the randomizer importable
from ALttPDoorRandomizer.BaseClasses import Direction, DoorType  # noqa: E402
from ALttPDoorRandomizer.DoorShuffle import default_one_way_connections  # noqa: E402
from ALttPDoorRandomizer.source.dungeon.EnemyList import EnemySprite, SpriteType  # noqa: E402
from ALttPDoorRandomizer.source.dungeon.RoomList import boss_rooms, gt_boss_room  # noqa: E402
from ALttPDoorRandomizer.source.enemizer import Bossmizer  # noqa: E402
from ALttPDoorRandomizer.source.overworld.EntranceData import door_addresses  # noqa: E402
from ALttPDoorRandomizer.source.rom.DataTables import get_uw_enemy_table  # noqa: E402
from ALttPDoorRandomizer.Utils import snes_to_pc  # noqa: E402

# Doors that are only come out of: nothing leads back through them
NO_WAY_BACK = {out for _into, out in default_one_way_connections}
# The kinds of door whose link a ROM holds
LINKED = (DoorType.Normal, DoorType.SpiralStairs, DoorType.Open, DoorType.StraightStairs, DoorType.Ladder)
OPPOSITE = {Direction.North: Direction.South, Direction.South: Direction.North, Direction.West: Direction.East, Direction.East: Direction.West}
# Two bytes for each entrance, by its number: the room it comes into, and how far the screen is scrolled across
# that room, which says which of the room's south doors it is
ENTRANCE_ROOMS, ENTRANCE_SCROLLS = 0x14577, 0x14AA9
# One byte: the number of the entrance the player comes in by when they start the game in the sanctuary, which is
# also where the mirror takes them from there. A seed that puts the sanctuary's room in another dungeon writes one of
# that dungeon's entrances here (Rom.py, where it writes world.sanc_portal)
SANCTUARY_START_ENTRANCE = 0x159A6
# Where the game keeps the address of its table of each room's sprites, in bank 9, and the bank the randomizer puts
# every room's list of sprites in: DataTables.py's pointer_addresses["uw_sprites"], and EnemyList.py's
# write_sprite_data_to_rom
SPRITE_TABLE_AT, SPRITE_TABLE_BANK, SPRITE_BANK = 0x09C298, 0x090000, 0x280000

# Where the falls land in a seed that shuffles them. A landing is told by its room and where in it the player is put:
# (room, y, x). These are the "pits" of data/terminals.yaml, on the randomizer's NewGeneration branch.
# Hole that is a door -> (its row in the ROM's table of landings, the landing it has in the original game). The
# seed writes the landing of each hole to its row: Rom.py's write_pitwarps
HOLE_LANDINGS = {
    "Eastern Courtyard Potholes": (0x12, (0x89, 0x1070, 0x12D8)),
    "Hera Beetles Holes Landing": (0x1C, (0x77, 0x0F58, 0x0F68)),
    "Hera Startile Corner Holes Landing": (0x1B, (0x77, 0x0F88, 0x0E80)),
    "Hera Startile Wide Holes": (0x1A, (0x77, 0x0EA8, 0x0EF8)),
    "Hera Big Chest Landing Holes": (0x05, (0x31, 0x0678, 0x02F8)),
    "Hera 5F Star Hole": (0x29, (0x27, 0x0488, 0x0EF7)),
    "Hera 5F Pothole Chain": (0x28, (0xA7, 0x1450, 0x0EA8)),
    "Hera 5F Normal Holes": (0x2A, (0x27, 0x04D8, 0x0EE0)),
    "Hera Boss Outer Hole": (0x00, (0x17, 0x0288, 0x0EF8)),
    "PoD Pit Room Freefall": (0x2B, (0x0A, 0x00D6, 0x1590)),
    "PoD Pit Room Bomb Hole": (0x2C, (0x0A, 0x00A8, 0x1470)),
    "PoD Big Key Landing Hole": (0x2D, (0x0A, 0x007C, 0x154E)),
    "Swamp Attic Right Pit": (0x1E, (0x34, 0x0678, 0x0948)),
    "Swamp Attic Left Pit": (0x1D, (0x34, 0x0680, 0x0888)),
    "Skull Final Drop Hole": (0x06, (0x29, 0x0580, 0x1380)),
    "Ice Bomb Drop Hole": (0x04, (0x3E, 0x0668, 0x1D80)),
    "Ice Falling Square Hole": (0x0B, (0x7E, 0x0E48, 0x1DB0)),
    "Ice Freezors Hole": (0x0D, (0x9E, 0x1368, 0x1C40)),
    "Ice Crystal Block Hole": (0x23, (0xBE, 0x1778, 0x1D70)),
    "Ice Backwards Room Hole": (0x22, (0x4F, 0x0868, 0x1FA0)),
    "Ice Antechamber Hole": (0x14, (0xDE, 0x1AB0, 0x1D40)),
    "Mire Attic Hint Hole": (0x21, (0xD1, 0x1B78, 0x0390)),
    "Mire Torches Top Holes": (0x1F, (0xD1, 0x1A40, 0x02A8)),
    "Mire Torches Bottom Holes": (0x20, (0xD1, 0x1BA0, 0x02A0)),
    "GT Bob's Room Hole": (0x0F, (0x1C, 0x03B8, 0x19B0)),
    "GT Falling Torches Hole": (0x07, (0x96, 0x1330, 0x0D60)),
    "GT Moldorm Hole": (0x09, (0xA6, 0x1498, 0x0CB0)),
}
# Drop into a dungeon from outside, by its name in rooms.DROPS_IN -> (the number of the entrance it comes in by, the
# landing it has in the original game). The seed writes the landing of each drop to its entrance: Rom.py's
# write_drop_entrances
DROP_LANDINGS = {
    "Skull Drop Entrance Top": (0x76, (0x58, 0x0A69, 0x1190)),
    "Skull Drop Entrance Left": (0x77, (0x67, 0x0C68, 0x0E80)),
    "Skull Drop Entrance Right": (0x78, (0x68, 0x0C96, 0x1100)),
    "Skull Drop Entrance Back": (0x79, (0x56, 0x0A68, 0x0D40)),
    "Sewer Drop": (0x81, (0x11, 0x031A, 0x0393)),
}
# Landing -> the door a fall that has it lands at
LANDING_DOORS = {landing: MANUAL_DROPS[hole] for hole, (_row, landing) in HOLE_LANDINGS.items()} | {landing: drop for drop, (_number, landing) in DROP_LANDINGS.items()}
# The table of landings, as the game addresses it. A row starts with its landing: three words
LANDING_ROWS_AT, LANDING_ROW_SIZE = 0xA7C940, 25
# Two bytes for each entrance, by its number: where in its room the player is put
ENTRANCE_YS, ENTRANCE_XS = 0x14CBD, 0x14DC7
# What is read of the entrances that drops come in by, by name in READS: the table each is read from
DROP_READS = {"drop_rooms": ENTRANCE_ROOMS, "drop_ys": ENTRANCE_YS, "drop_xs": ENTRANCE_XS}
FIRST_DROP_ENTRANCE = min(number for number, _landing in DROP_LANDINGS.values())
# One byte for each door outside, by its number in the randomizer's door_addresses: the number of the interior it
# leads to. Rom.py writes each where it patches the door table
OUTSIDE_DOOR_INTERIORS = 0xDBB73
# One byte for each dungeon a medallion opens: the medallion's place in MEDALLIONS. Rom.py writes them where it
# patches the medallion requirements. Setting -> the byte's address
MEDALLION_ADDRESSES = {"mire_medallion": 0x180022, "turtle_rock_medallion": 0x180023}
# Door outside -> its number, and hole outside -> the first of the addresses its interior's number is written at
OUTSIDE_DOOR_NUMBERS = {name: place for name, (place, *_rest) in door_addresses.items() if not isinstance(place, list)}
OUTSIDE_HOLE_ADDRESSES = {name: place[0] for name, (place, *_rest) in door_addresses.items() if isinstance(place, list)}
ROOMS = 0x128
# Every room's list of sprites is found in two steps: the ROM says where its table of rooms is, and that says where
# each room's list is. This is the first read, and next_reads gives the rest: sprite_lists takes all three
SPRITE_READS = {"sprite_table_at": (snes_to_pc(SPRITE_TABLE_AT), 2)}
LONGEST_SPRITE_LIST = 0x100  # more bytes than a room's list of sprites has
MOST_SPRITES = 32  # more than a room has: the bits for each room in drop_checks' "overlords"
# The overlord that drops wallmasters: enemy shuffle makes one of each enemy it turns into a wallmaster (Enemizer.py)
WALLMASTER_OVERLORD = 0x09


def _reads() -> dict[str, tuple[int, int]]:
    doors, portals = doors_and_portals()
    places = [door.getAddress() for door in doors if door.type in LINKED]
    numbers = [portal.ent_offset for portal in portals]
    entrances = (max(numbers) - min(numbers) + 1) * 2
    rows = max(row for row, _landing in HOLE_LANDINGS.values()) + 1
    drop_entrances = (max(number for number, _landing in DROP_LANDINGS.values()) - FIRST_DROP_ENTRANCE + 1) * 2
    return {
        "links": (min(places), max(places) + 4 - min(places)),  # the longest link is four bytes
        "entrance_rooms": (ENTRANCE_ROOMS + min(numbers) * 2, entrances),
        "entrance_scrolls": (ENTRANCE_SCROLLS + min(numbers) * 2, entrances),
        "sanctuary_start_entrance": (SANCTUARY_START_ENTRANCE, 1),
        **SPRITE_READS,
        "landings": (snes_to_pc(LANDING_ROWS_AT), rows * LANDING_ROW_SIZE),
        **{name: (table + FIRST_DROP_ENTRANCE * 2, drop_entrances) for name, table in DROP_READS.items()},
        **{setting: (address, 1) for setting, address in MEDALLION_ADDRESSES.items()},
        "outside_door_interiors": (OUTSIDE_DOOR_INTERIORS, max(OUTSIDE_DOOR_NUMBERS.values()) + 1),
        "outside_hole_interiors": (min(OUTSIDE_HOLE_ADDRESSES.values()), max(OUTSIDE_HOLE_ADDRESSES.values()) + 1 - min(OUTSIDE_HOLE_ADDRESSES.values())),
    }


# What to read of a ROM first, by name: (address, length). See next_reads for the rest
READS = _reads()
# The part of READS that says which door each dungeon entrance comes in by, and which entrance a start in the
# sanctuary comes in by: what entrance_doors and sanctuary_start_entrance take
ENTRANCE_READS = {name: READS[name] for name in ("entrance_rooms", "entrance_scrolls", "sanctuary_start_entrance")}


def _boss_sprites() -> dict[int, str]:
    """Sprite -> the boss it is part of, from what the randomizer puts in a room for each boss."""
    found = {}
    for boss, (add, _sprite) in Bossmizer.boss_addition_table.items():
        added: list = []
        add(added, 0)
        found |= {int(sprite.kind): boss for sprite in added if sprite.sub_type != SpriteType.Overlord}
    return found


BOSS_SPRITES = _boss_sprites()
BOSS_ROOM_NUMBERS = sorted(room[0] for room in (*boss_rooms.values(), *gt_boss_room.values()))
# Boss room, as a supertile -> the boss it has in a seed without bosses shuffled: the one first among its sprites in
# the randomizer's table of the original game's
OWN_BOSSES = {tile_of(room): BOSS_SPRITES[int(get_uw_enemy_table().room_map[room][0].kind)] for room in BOSS_ROOM_NUMBERS}
# One word for each room, each a bit for each of its pots, and the same for its enemies: set for the ones the seed
# made checks of. PotShuffle.py's write_pot_data_to_rom and EnemyList.py's write_sprite_data_to_rom write them. The
# bits are in the order of the tables that mark them collected
#
# And every room's list of sprites: an enemy's bit is its place among its room's sprites that are not overlords, and
# enemy shuffle makes an overlord of each enemy it turns into a wallmaster
DROP_CHECK_READS = {
    "pot": (snes_to_pc(0x28AA60), ROOMS * 2),
    "enemy": (snes_to_pc(0x28ACB0), ROOMS * 2),
    **SPRITE_READS,
}
OVERLORDS_WORD = MOST_SPRITES // 8  # bytes for each room in drop_checks' "overlords"


def next_reads(memory: Mapping[str, bytes]) -> dict[str, tuple[int, int]]:
    """What to read of the ROM next, given what has been read of READS or of DROP_CHECK_READS; nothing when that is
    all. See SPRITE_READS."""
    if "sprite_table" not in memory:
        table = SPRITE_TABLE_BANK | int.from_bytes(memory["sprite_table_at"], "little")
        return {"sprite_table": (snes_to_pc(table), ROOMS * 2)}
    if "sprite_lists" not in memory:
        lists = _sprite_list_addresses(memory["sprite_table"])
        return {"sprite_lists": (snes_to_pc(min(lists)), max(lists) - min(lists) + LONGEST_SPRITE_LIST)}
    return {}


def _sprite_list_addresses(table: bytes | bytearray) -> list[int]:
    """Where each room's list of sprites is, as the game addresses it, from the ROM's table of rooms."""
    return [SPRITE_BANK | int.from_bytes(table[room * 2 : room * 2 + 2], "little") for room in range(ROOMS)]


def sprite_lists(memory: Mapping[str, bytes | bytearray]) -> dict[int, list[tuple[int, int]]] | None:
    """Room -> (kind of sprite, which sprite it is) of each of its sprites, for every room: empty for one with none.
    As write_sprite_data_to_rom writes a room's list: a byte, its sprites and 0xFF. A sprite is two bytes of place
    and kind of sprite, and one of which sprite it is; one that holds an item has three more bytes, the last 0xF8
    or 0xF9. None if a list does not read as that, or has more than MOST_SPRITES.

    memory: what was read of the ROM, by name in SPRITE_READS and as next_reads names the rest."""
    addresses = _sprite_list_addresses(memory["sprite_table"])
    lists, first = memory["sprite_lists"], min(addresses)
    found: dict[int, list[tuple[int, int]]] = {}
    for room, address in enumerate(addresses):
        at = address - first + 1
        sprites = found[room] = []
        while at < len(lists) and lists[at] != 0xFF:
            if at + 3 > len(lists) or len(sprites) == MOST_SPRITES:
                return None
            sprites.append(((lists[at] >> 2 & 0x18) | lists[at + 1] >> 5, lists[at + 2]))
            at += 3
            if at + 2 < len(lists) and lists[at] != 0xFF and lists[at + 2] in (0xF8, 0xF9):
                at += 3
        if at >= len(lists):
            return None
    return found


def drop_checks(read: Mapping[str, bytes | bytearray]) -> dict[str, bytes]:
    """What a tracker keeps of DROP_CHECK_READS and what next_reads has read after them: the "pot" and "enemy"
    tables as they are, and "overlords", which is OVERLORDS_WORD bytes for each room with a bit set for each of its
    sprites that is an overlord, the lowest bit for the first sprite. Without "overlords" where the lists of sprites
    were not read or are not as sprite_lists expects: the enemies' bits are then taken to be the original game's."""
    kept = {kind: bytes(read[kind]) for kind in ("pot", "enemy")}
    rooms = sprite_lists(read) if "sprite_lists" in read else None
    if rooms is None:
        return kept
    words = bytearray(ROOMS * OVERLORDS_WORD)
    for room, sprites in rooms.items():
        overlords = sum(1 << slot for slot, (sprite_type, _sprite) in enumerate(sprites) if sprite_type == SpriteType.Overlord)
        words[room * OVERLORDS_WORD : (room + 1) * OVERLORDS_WORD] = overlords.to_bytes(OVERLORDS_WORD, "little")
    return kept | {"overlords": bytes(words)}


def enemy_kinds(rooms: Mapping[int, list[tuple[int, int]]]) -> dict[tuple[int, int], int | None]:
    """An enemy, by its room and its place in the room's list of sprites -> its kind in the seed, by the game's
    number for it. A wallmaster for the overlord that drops them, and None for any other overlord. rooms: what
    sprite_lists gives."""

    def kind(sprite_type: int, sprite: int) -> int | None:
        if sprite_type != SpriteType.Overlord:
            return sprite
        return int(EnemySprite["Wallmaster"].value) if sprite == WALLMASTER_OVERLORD else None

    return {(room, slot): kind(*sprite) for room, sprites in rooms.items() for slot, sprite in enumerate(sprites)}


@dataclass(frozen=True)
class SeedMap:
    leads: dict[str, str]  # door -> the door going through it comes out of
    entrances: dict[str, str]  # dungeon entrance, as the randomizer names it -> the door it comes in by
    bosses: dict[tuple[int, int], str]  # boss room's supertile -> its boss
    # Hole that is a door -> the door it lands at, and the same for each drop from outside, by its name in
    # rooms.DROPS_IN. Only a ROM says these, and only of a fall whose landing it has: a seed that does not shuffle the
    # holes leaves their landings as the base ROM has them, which need not be one of LANDING_DOORS
    falls: dict[str, str] = field(default_factory=dict)
    drops: dict[str, str] = field(default_factory=dict)
    # The dungeon entrance a start in the sanctuary comes in by: see sanctuary_start_entrance. None where the seed was
    # not read from a ROM
    sanctuary_start_entrance: str | None = None
    # Door or hole outside, as the randomizer's door_addresses names it -> the number of the interior it leads to.
    # Empty where the seed was not read from a ROM
    outside_interiors: dict[str, int] = field(default_factory=dict)
    # The medallion that opens each of the two dungeons one opens, by the dungeon's setting. Empty where the seed was
    # not read from a ROM
    medallions: dict[str, str] = field(default_factory=dict)
    # What enemy_kinds gives of the seed. Empty where the seed was not read from a ROM
    enemy_kinds: dict[tuple[int, int], int | None] = field(default_factory=dict)

    def links(self, decoupled: bool) -> list[tuple[str, str]]:
        """The doors the seed joined, as (door, the door it leads to).

        Two that lead to each other are in it once. One that leads to a door that does not lead back is in it
        when that door never does, as into a boss's room. Any other is taken for a door the seed walled off, whose
        link is whatever was left there.

        decoupled: the seed has each door lead its own way, so every door is in it with where it leads.
        """
        if decoupled:
            return list(self.leads.items())
        return [(a, b) for a, b in self.leads.items() if (self.leads.get(b) == a and a <= b) or (self.leads.get(b) != a and b in NO_WAY_BACK)]


def _place(door) -> tuple:
    """What a link names a door by: how getTarget in the randomizer's BaseClasses.py writes it."""
    if door.type is DoorType.SpiralStairs:
        return ("spiral", door.roomIndex, door.quadrant, door.direction is Direction.Up, door.shiftX, door.shiftY)
    if door.type is DoorType.Open:
        return ("open", door.roomIndex, door.direction, door.edge_id)
    if door.type is DoorType.Ladder:
        return ("ladder", door.roomIndex, door.doorIndex)
    return ("door", door.roomIndex, door.direction, door.doorIndex)


def entrance_doors(memory: Mapping[str, bytes]) -> dict[str, str]:
    """Dungeon entrance, as the randomizer names it -> the door it comes in by.

    memory: what was read of the ROM, by name in ENTRANCE_READS."""
    doors, portals = doors_and_portals()
    by_place = {_place(door): door for door in doors if door.type in LINKED}
    first = min(portal.ent_offset for portal in portals)
    entrances = {}
    for portal in portals:
        at = (portal.ent_offset - first) * 2
        room, scroll = memory["entrance_rooms"][at], memory["entrance_scrolls"][at : at + 2]
        # As Portal.scroll_x writes it: the left door, the middle one, or the right
        index = 1 if scroll[0] == 0x80 else 0 if scroll[1] == (room & 0x0F) * 2 else 2
        door = by_place.get(("door", room, Direction.South, index))
        # An entrance the seed left alone is not written; if what is there is no door for an entrance, it is
        # the entrance's own
        entrances[portal.name] = door.name if door is not None and door.portalAble else portal.door.name
    return entrances


def sanctuary_start_entrance(memory: Mapping[str, bytes]) -> str | None:
    """The dungeon entrance the player comes in by when they start in the sanctuary, as the randomizer names it. None
    if the ROM has no dungeon entrance's number there.

    memory: what was read of the ROM, by name in ENTRANCE_READS."""
    _doors, portals = doors_and_portals()
    names = {portal.ent_offset: portal.name for portal in portals}
    return names.get(memory["sanctuary_start_entrance"][0])


def decode(memory: Mapping[str, bytes]) -> SeedMap:
    """memory: what was read of the ROM, by name in READS."""
    doors, _portals = doors_and_portals()
    linked = [door for door in doors if door.type in LINKED]
    by_place = {_place(door): door for door in linked}
    table, start = memory["links"], READS["links"][0]
    leads = {}
    for door in linked:
        at = door.getAddress() - start
        room, flags = table[at], table[at + 1]
        if door.type is DoorType.SpiralStairs:
            place = ("spiral", room, flags & 0x03, bool(flags & 0x80), table[at + 2], table[at + 3])
        elif flags & 0x80:
            place = ("open", room, OPPOSITE[door.direction], flags & 0x0F)
        elif flags & 0x03 == 0x03:
            place = ("ladder", room, (flags >> 3) & 0x07)
        else:
            place = ("door", room, OPPOSITE[door.direction], flags & 0x03)
        # A door the seed walled off keeps whatever was there, which need not name a door
        if place in by_place:
            leads[door.name] = by_place[place].name

    entrances = entrance_doors(memory)

    sprites = sprite_lists(memory) or {}
    bosses = {}
    for room in BOSS_ROOM_NUMBERS:
        # A boss is first among its room's sprites
        boss = BOSS_SPRITES.get(sprites[room][0][1]) if sprites.get(room) else None
        if boss is not None:
            bosses[tile_of(room)] = boss

    def word(table: bytes, at: int) -> int:
        return int.from_bytes(table[at : at + 2], "little")

    falls = {}
    for hole, (row, _landing) in HOLE_LANDINGS.items():
        table, at = memory["landings"], row * LANDING_ROW_SIZE
        door = LANDING_DOORS.get((word(table, at), word(table, at + 2), word(table, at + 4)))
        if door is not None:
            falls[hole] = door
    drops = {}
    for drop, (number, _landing) in DROP_LANDINGS.items():
        at = (number - FIRST_DROP_ENTRANCE) * 2
        door = LANDING_DOORS.get((word(memory["drop_rooms"], at), word(memory["drop_ys"], at), word(memory["drop_xs"], at)))
        if door is not None:
            drops[drop] = door
    first_hole_address = READS["outside_hole_interiors"][0]
    outside_interiors = {name: memory["outside_door_interiors"][number] for name, number in OUTSIDE_DOOR_NUMBERS.items()}
    outside_interiors |= {name: memory["outside_hole_interiors"][address - first_hole_address] for name, address in OUTSIDE_HOLE_ADDRESSES.items()}
    medallions = {setting: MEDALLIONS[memory[setting][0]] for setting in MEDALLION_ADDRESSES if memory[setting][0] < len(MEDALLIONS)}
    return SeedMap(leads, entrances, bosses, falls, drops, sanctuary_start_entrance(memory), outside_interiors, medallions, enemy_kinds(sprites))
