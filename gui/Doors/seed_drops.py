"""What the tracker knows of a seed's pots and enemies: which of them are checks, the kind of each enemy, and what
killing one takes. The tracker has one SeedDrops, which every map asks."""

from collections.abc import Mapping
from typing import Any

from gui.Doors import seed_map
from gui.Doors.checks import DROPS_BY_NAME, DROPS_BY_ROOM, Drop
from gui.Doors.kill_rooms import drops_nothing, has_to_be_killed, is_kind_picked, kind_at, killing
from gui.Doors.logic import Progress, Rule
from gui.Doors.options import COUNTED


class SeedDrops:
    def __init__(self, settings: Mapping[str, Any], progress: Progress):
        self.settings = settings
        self.progress = progress
        # None while no game has been read since the map was loaded or cleared. Otherwise what seed_map.drop_checks
        # gives of the game: Drop.kind -> the ROM's table of which drops of that kind are checks, and "overlords".
        # Not kept with the map: the auto-tracker gives the connected game's on every reading
        self.tables: dict[str, bytes] | None = None
        # What the player has seen of the tables: a pot's or an enemy's name -> whether the game has it as a check,
        # for each one in a quarter of a room that the player has been in while the game was read. Which of a
        # room's pots and enemies are checks is not known to the player before that. Not one with a key. Kept with
        # the map, in its tracker file
        self.seen: dict[str, bool] = {}

    def game_read(self, tables: dict[str, bytes]) -> bool:
        """Take the tables of the game being read. Returns whether they are new. What was seen of other tables is
        forgotten; what a tracker file had is kept, as the file is the game's."""
        if tables == self.tables:
            return False
        if self.tables is not None:
            self.seen = {}
        self.tables = tables
        return True

    def see(self, quarters: Mapping[int, int]) -> bool:
        """Record what the game's tables say of the pots and enemies where the player has been. quarters: the
        game's number of a room -> its bits, of checks.QUADRANTS_SEEN, for the quarters of it they have been in.
        Returns whether that was new of any. Does nothing while no game is read."""
        if self.tables is None:
            return False
        new = {
            drop.name: self._is_check_in_game(drop)
            for room, entered in quarters.items()
            for drop in DROPS_BY_ROOM.get(room, ())
            if drop.quarter & entered and drop.key is None and drop.name not in self.seen
        }
        self.seen |= new
        return bool(new)

    def load(self, seen: Mapping[str, bool]) -> bool:
        """Start from what a tracker file has of `seen`, or from nothing for a cleared map, with no game's tables.
        Returns whether that changed anything."""
        changed = self.tables is not None or self.seen != seen
        self.tables, self.seen = None, dict(seen)
        return changed

    def is_check(self, drop: Drop) -> bool:
        """Whether a pot or an enemy is a check in the seed. One with a key is in every seed. Any other is as the
        game has it once the player has seen it, and until then by the Pottery and Enemy Drops settings: with Enemy
        Shuffle on, every enemy that the shuffle can make a check is one."""
        if drop.key is not None:
            return True
        return self.seen.get(drop.name, self._is_check_by_settings(drop))

    def _is_check_by_settings(self, drop: Drop) -> bool:
        return self.settings[COUNTED[drop.kind]] in drop.modes and (self.settings["enemy_shuffle"] or not drop.only_with_enemies_shuffled)

    def _is_check_in_game(self, drop: Drop) -> bool:
        """Whether the game's tables have a pot or an enemy as a check. Only while a game is read."""
        assert self.tables is not None
        return bool(int.from_bytes(self.tables[drop.kind][drop.room * 2 : drop.room * 2 + 2], "little") & self.mask(drop))

    def is_empty_in_game(self, drop: Drop) -> bool:
        """Whether an enemy that enemy shuffle changes, and that the settings would make a check, was seen to be
        none in the game: the shuffle put something there that drops nothing."""
        if drop.sprite is None or not self.is_kind_picked(*drop.sprite):
            return False
        return self.seen.get(drop.name) is False and self._is_check_by_settings(drop)

    def has_square(self, drop: Drop) -> bool:
        """Whether a pot or an enemy has a square on the maps: a check, or one that is_empty_in_game, which keeps
        its square as a check that is done with, so that the map shows the tracker has the enemy."""
        return self.is_check(drop) or self.is_empty_in_game(drop)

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
        """Whether an enemy is of a kind that drops nothing, or is_empty_in_game. Not one with a key: enemy shuffle
        puts a kind that drops where one is."""
        kind = self.kind_of(drop)
        return (drop.key is None and kind is not None and drops_nothing(kind)) or self.is_empty_in_game(drop)

    def shows_enemies_shuffled(self) -> bool:
        """Whether what the player has seen says the seed shuffled its enemies: the game has a check where the
        original game's enemy drops nothing."""
        return any(is_check and DROPS_BY_NAME[name].only_with_enemies_shuffled for name, is_check in self.seen.items() if name in DROPS_BY_NAME)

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
