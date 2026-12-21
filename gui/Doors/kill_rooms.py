"""The kill rooms: the rooms whose doors, or whose chest, the randomizer's logic has open once their enemies are
killed, and what killing them takes.

Which rooms, which of their enemies and which doors and chests are from Rules.py. What killing a room's enemies
takes is worked out by the randomizer's own defeat_rule_multiple, run on them.

A seed with enemies shuffled has other enemies in the same places. The game does not say which until the player
sees them, so the player picks. Until then an enemy is not known, and counts as one that need not be killed.
In any other seed a room's enemies are the original game's, and only those the player cannot kill are shown.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from gui.Doors.checks import SHUFFLED_ENEMIES, checks, sprite_place
from gui.Doors.logic import READABLE, Progress, Rule, combine, enough_magic
from gui.Doors.rooms import SUPERTILES, Tile, tile_of

# After gui.Doors.rooms, which goes by gui.Doors.randomizer: that makes these importable
from ALttPDoorRandomizer.Items import item_table  # noqa: E402
from ALttPDoorRandomizer.Rules import kill_chests, std_kill_rooms  # noqa: E402
from ALttPDoorRandomizer.source.dungeon.EnemyList import EnemySprite, SpriteType, init_enemy_stats  # noqa: E402
from ALttPDoorRandomizer.source.dungeon.RoomConstants import GT_MimicsRooms, PoD_Mimics_MovingWallRoom, PoD_Warps_SouthMimicsRoom  # noqa: E402
from ALttPDoorRandomizer.source.enemizer import EnemyLogic  # noqa: E402
from ALttPDoorRandomizer.source.enemizer.DamageTables import DamageTable  # noqa: E402
from ALttPDoorRandomizer.source.enemizer.SpriteSheets import init_sprite_requirements  # noqa: E402
from ALttPDoorRandomizer.source.logic.Rule import RuleType  # noqa: E402
from ALttPDoorRandomizer.source.rom.DataTables import get_uw_enemy_table  # noqa: E402

# One for each of PICKS, by its name. The game draws some kinds from either of two sheets of graphics, whichever
# the room has, and they look different on each: the picture of one of those is half of each look
PICTURES = Path(__file__).parent.parent.parent / "data" / "enemies"
# The kinds whose picture is too long and thin to make out in the enemy picker. Each has a square one for it as
# well, in PICTURES / "icons"
KINDS_WITH_PICKER_ICON = frozenset({"RollerVerticalUp", "RollerVerticalDown", "RollerHorizontalLeft", "RollerHorizontalRight"})


def picker_picture(kind: str) -> str:
    """The name of the picture of a kind in the enemy picker, among PICTURES. kind: one of PICKS."""
    return f"icons/{kind}" if kind in KINDS_WITH_PICKER_ICON else kind

# In place of a kind: anything that need not be killed, like a Beamos
NA = "N/A"
# A kind that looks the same as another and takes the same to kill -> the other, which is the one to pick
TWINS = {"Octorok4Way": "Octorok", "Popo2": "Popo"}
# The game has one kind for an Eyegore and a mimic, and draws it as a mimic in the rooms it has mimics in, which
# the randomizer names. The randomizer has a mimic as a kind of its own as well, for enemy shuffle to place
MIMIC_ROOMS = {PoD_Mimics_MovingWallRoom, PoD_Warps_SouthMimicsRoom, GT_MimicsRooms}
MIMICS = {"GreenEyegoreMimic": "GreenMimic", "RedEyegoreMimic": "RedMimic"}

_STATS = init_enemy_stats()
_SPRITES = get_uw_enemy_table().room_map
_REQUIREMENTS = init_sprite_requirements()


def _picks() -> list[str]:
    """What an enemy can be picked as: every kind that enemy shuffle can put in a dungeon or a cave, as
    find_candidate_sprites in Enemizer.py has it, by the randomizer's names for them, in the game's order."""
    found = set()
    for requirement in _REQUIREMENTS.values():
        # A dict is a kind that differs by room, which is not an enemy: the shopkeeper
        if isinstance(requirement, dict) or requirement.static or requirement.dont_use or not requirement.uw_valid:
            continue
        if requirement.sprite.name not in TWINS:
            found.add(requirement.sprite)
    return [kind.name for kind in sorted(found, key=lambda kind: kind.value)]


PICKS = _picks()


_PICKS_BY_NUMBER = {int(EnemySprite[kind].value): pick for kind, pick in [*zip(PICKS, PICKS), *TWINS.items()]}


def pick_for(sprite: int | None) -> str:
    """What the player would pick for an enemy that a seed has as a kind: one of PICKS, or NA for a kind that is
    none of them. sprite: the game's number for the kind, or None for no enemy."""
    return _PICKS_BY_NUMBER.get(sprite, NA) if sprite is not None else NA


def shown_as(room: int, kind: str) -> str | None:
    """The kind whose picture shows an enemy of a kind in a room. None for NA, which has no picture."""
    if kind == NA:
        return None
    return MIMICS.get(kind, kind) if room in MIMIC_ROOMS else TWINS.get(kind, kind)


@dataclass(frozen=True)
class Enemy:
    number: int  # its place in the room's list of sprites
    x: int  # where it stands in the supertile, 0..512
    y: int


@dataclass(frozen=True)
class KillRoom:
    room: int  # the game's number for the room it is in
    enemies: tuple[Enemy, ...]  # the ones a seed can have to be killed
    ways: tuple[str, ...] = ()  # the doors out of it that take killing them
    trap_ways: tuple[str, ...] = ()  # and those that take it only in a seed that has made them trap doors
    checks: tuple[str, ...] = ()  # the checks that take it

    @property
    def tile(self) -> Tile:
        return tile_of(self.room)


def _rooms() -> dict[str, KillRoom]:
    listed = {name: (room, numbers, {"ways": tuple(ways), "trap_ways": tuple(traps)}) for name, (ways, traps, room, numbers) in std_kill_rooms.items()}
    listed |= {name: (room, numbers, {"checks": tuple(names)}) for name, (names, room, numbers) in kill_chests.items()}
    found = {}
    for name, (room, numbers, opens) in listed.items():
        enemies = []
        for number in numbers:
            sprite = _SPRITES[room][number]
            counts = not _STATS[sprite.kind].ignore_for_kill_room
            # One that neither counts nor can be changed never has to be killed: a statue that shoots
            if sprite.sub_type != SpriteType.Overlord and (counts or (room, number) in SHUFFLED_ENEMIES):
                enemies.append(Enemy(number, *sprite_place(sprite)))
        # Not the caves, and not a room with none: it is listed for a seed with enemies' health shuffled
        if tile_of(room) in SUPERTILES and enemies:
            assert all(check in checks for check in opens.get("checks", ())), name
            found[name] = KillRoom(room, tuple(enemies), **opens)
    return found


KILL_ROOMS = _rooms()
ROOMS_BY_TILE: dict[Tile, list[str]] = {}
for _name, _room in KILL_ROOMS.items():
    ROOMS_BY_TILE.setdefault(_room.tile, []).append(_name)
# An enemy, by its room and its place in the room's list of sprites -> its kill room. None is in two
KILL_ROOMS_BY_SPRITE = {(room.room, enemy.number): name for name, room in KILL_ROOMS.items() for enemy in room.enemies}
KILL_CHECKS = {check: name for name, room in KILL_ROOMS.items() for check in room.checks}  # check -> its kill room


@cache
def _world(swordless: bool) -> SimpleNamespace:
    """The seed, as the randomizer's kill rule asks about one.

    swordless: the seed's setting (gui/Doors/seed_settings.py).
    What the tracker has no setting for is as the randomizer's defaults have it: the bow takes no arrows bought,
    and enemies have the original game's health. Bombs take room for them, which a seed without a bomb bag
    starts with. The kill rule only passes difficulty_adjustments on to its rule for magic, and that goes by the
    seed's Item Functionality when it is asked (see _rule).
    """
    return SimpleNamespace(
        damage_table={1: DamageTable()},
        data_tables={1: SimpleNamespace(enemy_stats=_STATS)},
        swords={1: "swordless" if swordless else "random"},
        bow_mode={1: "progressive"},
        bombbag={1: True},
        difficulty_adjustments={1: "normal"},
        shops={1: []},
    )


class _Region:
    """A dungeon's region. The randomizer has it in the light world, the dark, or both, by what the seed joins
    it to, and some enemies have less health in one. Which is not known: in both, it takes the lesser."""

    is_light_world = is_dark_world = True


_REGION = _Region()
BOMB_BAG = "Bomb Upgrade (+10)"


def _rule(rule) -> Rule:
    """One of the randomizer's rules, as built by its own code, as a Rule."""
    kind = rule.rule_type
    if kind in (RuleType.Conjunction, RuleType.Disjunction):
        # With nothing in it either is met, as the randomizer evaluates it
        return combine("all" if kind == RuleType.Conjunction else "any", [_rule(part) for part in rule.sub_rules]) if rule.sub_rules else True
    if kind == RuleType.Static:
        return bool(rule.principal)
    if kind == RuleType.Item:
        item = rule.principal
        if item == BOMB_BAG:
            return "Bombs"
        # The randomizer asks for a "Red_Boomerang", which is no item and so never held
        if item not in item_table:
            return False
        return item if item in READABLE else True
    # More magic than one bar holds: the only other kind of rule the randomizer's kill rules are made of
    assert kind == RuleType.ExtendMagic, kind
    # What a bottle is good for goes by the seed's Item Functionality when the rule is asked, not by the world's
    return enough_magic(rule.principal, rule.flag)


class _Choices:
    """Stands in for the randomizer's random numbers: makes the choices it is told to and then the first of each,
    and notes how many each choice was between."""

    def __init__(self, path: tuple[int, ...]) -> None:
        self.path = path
        self.sizes: list[int] = []

    def choice(self, options: list):
        at = len(self.sizes)
        self.sizes.append(len(options))
        return options[self.path[at] if at < len(self.path) else 0]


@cache
def clearing(name: str, kinds: tuple[str, ...], swordless: bool) -> Rule:
    """What killing a kill room's enemies takes.

    kinds: the kind of each of the room's enemies, in their order, or NA.
    swordless: whether the seed is: its enemies are not killed with a medallion.
    Where the randomizer finds several ways as good as each other it picks one at random, which a seed does not
    record: any of them is taken as enough.
    """
    room = KILL_ROOMS[name]
    pairs = []
    for enemy, kind in zip(room.enemies, kinds, strict=True):
        if has_to_be_killed(kind):
            # As enemy shuffle leaves it: where it was, with another kind
            sprite = _SPRITES[room.room][enemy.number].copy()
            sprite.kind = EnemySprite[kind]
            pairs.append((sprite, _REGION))
    if not pairs:
        return True
    world = _world(swordless)
    return _by_any_choice(lambda: EnemyLogic.defeat_rule_multiple(world, 1, pairs))


def has_to_be_killed(kind: str) -> bool:
    """Whether an enemy of a kind counts among those a kill room has to be cleared of. Not NA, not a kind that
    get_challenge_rule in Rules.py leaves out, and not one that cannot be killed: a roller. Enemy shuffle puts
    none of those where an enemy has to be killed, and the randomizer has no kill rule for them."""
    if kind == NA:
        return False
    sprite = EnemySprite[kind]
    requirement = _REQUIREMENTS.get((sprite, 0))
    cannot_be_killed = requirement is not None and not isinstance(requirement, dict) and not requirement.killable
    return not _STATS[sprite].ignore_for_kill_room and not cannot_be_killed


def _by_any_choice(make_rule: Callable[[], Any]) -> Rule:
    """One of the randomizer's kill rules, as met by any of the rules it can come to by its random choices."""
    found = []
    paths: list[tuple[int, ...]] = [()]
    # The randomizer's module makes its choices by its own random numbers: ours stand in for them for as long as
    # this takes
    its_own = EnemyLogic.random
    try:
        while paths:
            path = paths.pop()
            choices = _Choices(path)
            setattr(EnemyLogic, "random", choices)
            found.append(_rule(make_rule()))
            # Every other choice it could have made after the ones it was told to
            for at in range(len(path), len(choices.sizes)):
                paths += [(*path, *[0] * (at - len(path)), other) for other in range(1, choices.sizes[at])]
    finally:
        setattr(EnemyLogic, "random", its_own)
    return combine("any", found)


@cache
def killing(room: int, slot: int, kind: str, swordless: bool) -> Rule:
    """What killing one enemy for what it drops takes, as the randomizer's drop_rules has it.

    room, slot: where it is, as Drop has it. kind: its kind, one that drops (see drops_nothing).
    """
    sprite = _SPRITES[room][slot].copy()
    sprite.kind = EnemySprite[kind]
    world = _world(swordless)
    return _by_any_choice(lambda: EnemyLogic.defeat_rule_single(world, 1, sprite, _REGION))


def is_kind_picked(room: int, slot: int, settings: Mapping[str, Any]) -> bool:
    """Whether the kind of the enemy at a place in a room's list of sprites is for the player to pick: in a seed
    with enemies shuffled, if the shuffle changes it."""
    return bool(settings["enemy_shuffle"]) and (room, slot) in SHUFFLED_ENEMIES


def kind_at(room: int, slot: int, settings: Mapping[str, Any], progress: Progress) -> str | None:
    """The kind of the enemy at a place in a room's list of sprites, for a kill room's enemy and for one that is a
    check alike. Where is_kind_picked, what the player picked for it: one of PICKS or NA, or None for one not
    picked. Otherwise its kind in the original game."""
    if is_kind_picked(room, slot, settings):
        return progress.enemy_kinds.get((room, slot))
    return _SPRITES[room][slot].kind.name


def drops_nothing(kind: str) -> bool:
    """Whether an enemy of a kind drops nothing. kind: the randomizer's name for it, or NA."""
    return kind == NA or not _STATS[EnemySprite[kind]].drop_flag


@cache
def picture_height(kind: str) -> int:
    """The height of a kind's picture among PICTURES, in pixels: the game's, as the enemy is in a room. Read from
    the file's header: a PNG has its width and height after 16 bytes."""
    with (PICTURES / f"{kind}.png").open("rb") as file:
        return int.from_bytes(file.read(24)[20:24], "big")
