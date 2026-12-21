"""What the tracker knows of a seed's pots and enemies: which of them are checks, the kind of each enemy, and what
killing one takes. The tracker has one SeedDrops, which every map asks."""

from collections.abc import Mapping
from typing import Any

from gui.Doors import seed_map
from gui.Doors.checks import DROPS_BY_NAME, Drop
from gui.Doors.kill_rooms import drops_nothing, has_to_be_killed, is_kind_picked, kind_at, killing
from gui.Doors.logic import Progress, Rule
from gui.Doors.options import COUNTED


class SeedDrops:
    def __init__(self, settings: Mapping[str, Any], progress: Progress):
        self.settings = settings
        self.progress = progress
        # None until a game has been read for the map. Otherwise what seed_map.drop_checks gives: Drop.kind -> the
        # ROM's table of which drops of that kind are checks, and "overlords". The tracker sets it: see
        # Tracker.game_drops
        self.tables: dict[str, bytes] | None = None

    def is_check(self, drop: Drop) -> bool:
        """Whether a pot or an enemy is a check in the seed. One with a key is in every seed. Any other is by the
        game's tables once a game has been read for the map, and otherwise by the Pottery and Enemy Drops settings:
        with Enemy Shuffle on, every enemy that the shuffle can make a check is one."""
        if drop.key is not None:
            return True
        if self.tables is None:
            return self.settings[COUNTED[drop.kind]] in drop.modes and (self.settings["enemy_shuffle"] or not drop.only_with_enemies_shuffled)
        return bool(int.from_bytes(self.tables[drop.kind][drop.room * 2 : drop.room * 2 + 2], "little") & self.mask(drop))

    def mask(self, drop: Drop) -> int:
        """The bit of a pot or an enemy in its room's word of the game's tables, or 0 if it has none. An enemy's is
        its place among its room's sprites that are not overlords in the seed (the tables' "overlords"), which enemy
        shuffle changes."""
        overlords = (self.tables or {}).get("overlords")
        if drop.slot is None or overlords is None:
            return drop.mask
        at = drop.room * seed_map.OVERLORDS_WORD
        in_room = int.from_bytes(overlords[at : at + seed_map.OVERLORDS_WORD], "little")
        if in_room >> drop.slot & 1:
            return 0
        return 0x8000 >> (drop.slot - (in_room & ((1 << drop.slot) - 1)).bit_count())

    def kind_at(self, room: int, slot: int) -> str | None:
        """The kind of the enemy at a place in a room's list of sprites: see kill_rooms.kind_at."""
        return kind_at(room, slot, self.settings, self.progress)

    def is_kind_picked(self, room: int, slot: int) -> bool:
        """Whether the kind of the enemy at a place in a room's list of sprites is for the player to pick."""
        return is_kind_picked(room, slot, self.settings)

    def kind_of(self, drop: Drop) -> str | None:
        """The kind of an enemy that is a check, as kind_at has it. None for a pot."""
        return None if drop.sprite is None else self.kind_at(*drop.sprite)

    def need_not_be_killed(self, room: int, slot: int) -> bool:
        """Whether the enemy at a place in a room's list of sprites is of a kind that is known, and that a kill
        room does not take killing."""
        kind = self.kind_at(room, slot)
        return kind is not None and not has_to_be_killed(kind)

    def drops_nothing(self, drop: Drop) -> bool:
        """Whether an enemy is of a kind that drops nothing, which makes it no check. Not one with a key: enemy
        shuffle puts a kind that drops where one is."""
        kind = self.kind_of(drop)
        return drop.key is None and kind is not None and drops_nothing(kind)

    def has_item(self, drop: Drop) -> bool:
        """Whether a pot or an enemy is a check with something to collect: the dungeons' counts and the overworld
        go by these."""
        return self.is_check(drop) and not self.drops_nothing(drop)

    def is_cleared(self, check: str) -> bool:
        """Whether a check is done with: collected, or an enemy of a kind that drops nothing. check: the name of
        any check, a pot or an enemy or not."""
        drop = DROPS_BY_NAME.get(check)
        return check in self.progress.collected or (drop is not None and self.drops_nothing(drop))

    def kill_rule(self, drop: Drop) -> Rule:
        """What killing an enemy for what it drops takes, as the randomizer's drop_rules has it. Nothing for a pot,
        for an enemy whose kind is not known, and for one that drops nothing."""
        kind = self.kind_of(drop)
        if drop.sprite is None or kind is None or drops_nothing(kind):
            return True
        return killing(*drop.sprite, kind, self.settings["swordless"])
