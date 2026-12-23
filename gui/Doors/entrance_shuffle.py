"""The types of entrance shuffle, and what each one does with the overworld's entrances.

The randomizer shuffles a seed's entrances in pools (link_entrances_new in its source/overworld/EntranceShuffle2.py):
the entrances of a pool lead to each other's interiors. Each type has its own pools, in the randomizer's modes table,
and rules() walks that table as the randomizer does. An entrance and an interior are both named by the entrance: an
interior by the entrance that leads to it in the original game.

The randomizer's settings that the tracker has no setting for are taken at their defaults: Skull Woods is shuffled
within itself, Ganon's Tower and the back of the tavern are shuffled, and shops, take-any caves and bonk drops are
not checks.
"""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from typing import Any

from gui.Doors import randomizer  # noqa: F401  (before anything from ALttPDoorRandomizer)

from ALttPDoorRandomizer.source.overworld import EntranceShuffle2  # noqa: E402

VANILLA = "vanilla"  # no entrance is shuffled
# The randomizer's values for its shuffle setting, each with its name for it
TYPES = (
    (VANILLA, "Vanilla"),
    ("simple", "Simple"),
    ("restricted", "Restricted"),
    ("full", "Full"),
    ("lite", "Lite"),
    ("lean", "Lean"),
    ("district", "District"),
    ("swapped", "Swapped"),
    ("crossed", "Crossed"),
    # Where the door out of an interior leads is not tracked, and this type has it lead elsewhere than back
    ("insanity", "Insanity (unsupported)"),
    ("dungeonsfull", "Dungeons Full"),
    ("dungeonssimple", "Dungeons Simple"),
)
assert {value for value, _label in TYPES} == {VANILLA, *EntranceShuffle2.modes}
# The type that a file from an older version has, if it says no more than that the entrances are shuffled: every type
# that puts an entrance and its exit on the same door does what this one does, or less
OLD_SHUFFLED_TYPE = "crossed"

# Entrance name -> what the randomizer connects it to in an unshuffled seed: the name of a region, or of the exit that
# leads back out through the entrance
UNSHUFFLED_TARGETS = {**EntranceShuffle2.entrance_map, **EntranceShuffle2.single_entrance_map, **EntranceShuffle2.drop_map}
_ENTRANCE_OF_TARGET = {target: entrance for entrance, target in UNSHUFFLED_TARGETS.items()}
assert len(_ENTRANCE_OF_TARGET) == len(UNSHUFFLED_TARGETS), "two entrances have the same target"
HOLES = frozenset(EntranceShuffle2.drop_map)
# Hole -> the door of the cave it lands in. Skull Woods' are left out: its holes and doors are shuffled apart
_LINKED_DROPS = {hole: door for hole, door in EntranceShuffle2.linked_drop_map.items() if hole not in EntranceShuffle2.sw_linked_drop_map}
# The caves and dungeons whose entrances are all in the same world, in a type that does not cross the worlds
SAME_WORLD_CAVES = tuple(frozenset(_ENTRANCE_OF_TARGET[way_out] for way_out in cave) for cave in EntranceShuffle2.Connector_List)
# An inverted seed has the interiors of these two entrances behind each other's, where it does not shuffle them
# (is_atgt_swapped in the randomizer)
INVERTED_SWAP = ("Ganons Tower", "Agahnims Tower")
# The house the player starts in, in a seed that is not inverted and in one that is
STARTING_HOUSE, INVERTED_STARTING_HOUSE = "Links House", "Big Bomb Shop"


@dataclass(frozen=True)
class Together:
    """Entrances that a type places together: their interiors are behind the entrances of another such group, or of
    this one."""

    entrances: tuple[str, ...]
    # True: each leads to the interior with the same place in the other group. False: in any order
    in_order: bool


@dataclass(frozen=True)
class Rules:
    """What a type does with the entrances, in every seed of that type."""

    # Entrance -> the interiors it can lead to. One in unshuffled has only its own
    can_lead_to: Mapping[str, frozenset[str]]
    unshuffled: frozenset[str]  # the entrances that lead to their own interiors
    # Entrance -> the group it is placed with, and interior -> the group whose entrances it is placed behind
    entrances_together: Mapping[str, Together]
    interiors_together: Mapping[str, Together]
    swapped: bool  # if one entrance leads to the interior of another, that one leads to the interior of the first
    coupled: bool  # the door out of an interior leads to the entrance that leads into it
    # The caves and dungeons that each have their entrances in one world: their interiors
    same_world_caves: tuple[frozenset[str], ...]
    # Entrance -> the interior behind it where the seed does not shuffle it, and that interior -> the entrance, for
    # those that are not behind their own entrance: INVERTED_SWAP's, both ways, in an inverted seed
    moved_interiors: Mapping[str, str]

    def found_with(self, entrance: str, leads_to: str) -> dict[str, str]:
        """What else is known once an entrance is found to lead to an interior: other entrance -> its interior."""
        found = {entrance: leads_to}
        group, led_to_group = self.entrances_together.get(entrance), self.interiors_together.get(leads_to)
        if group is not None and led_to_group is not None and len(group.entrances) == len(led_to_group.entrances):
            place, led_to_place = group.entrances.index(entrance), led_to_group.entrances.index(leads_to)
            if group.in_order and place == led_to_place:
                found.update(zip(group.entrances, led_to_group.entrances, strict=True))
            elif not group.in_order and len(group.entrances) == 2:
                found[group.entrances[1 - place]] = led_to_group.entrances[1 - led_to_place]
        if self.swapped:
            # The entrance that an interior is behind where unshuffled leads to the interior that is behind this one
            moved = self.moved_interiors
            found.update({moved.get(interior, interior): moved.get(found_entrance, found_entrance) for found_entrance, interior in found.items()})
        return {other: interior for other, interior in found.items() if other != entrance}


class _Pools:
    """The entrances and interiors that the randomizer has not placed yet as it goes through a type's pools, and what
    it has done with the others. An interior is named here by the entrance it is behind where the seed does not
    shuffle it, as in the randomizer's pools: Rules.moved_interiors has those that are not behind their own."""

    def __init__(self, linked_drops: bool, house_kept: str | None):
        self.linked_drops = linked_drops  # a hole and the door of its cave are placed together
        self.house_kept = house_kept  # the house the player starts in, if the seed does not shuffle it
        self.same_world_caves = list(SAME_WORLD_CAVES)
        self.entrances_left = set(UNSHUFFLED_TARGETS)
        self.interiors_left = set(UNSHUFFLED_TARGETS)
        self.can_lead_to: dict[str, set[str]] = {entrance: set() for entrance in UNSHUFFLED_TARGETS}
        self.unshuffled: set[str] = set()
        self.entrances_together: dict[str, Together] = {}
        self.interiors_together: dict[str, Together] = {}

    def left(self, names: Iterable[str]) -> tuple[list[str], list[str]]:
        """Those of names that are not placed yet: as entrances, and as interiors."""
        names = list(names)
        return [name for name in names if name in self.entrances_left], [name for name in names if name in self.interiors_left]

    def place(self, entrances: Collection[str], interiors: Collection[str], uses_entrances: bool = True, uses_interiors: bool = True) -> None:
        """Each of these entrances can lead to any of these interiors. uses_entrances and uses_interiors: False if
        the randomizer places only some of them here, and the rest later."""
        for entrance in entrances:
            self.can_lead_to[entrance].update(interiors)
        if uses_entrances:
            self.entrances_left.difference_update(entrances)
        if uses_interiors:
            self.interiors_left.difference_update(interiors)

    def keep(self, entrances: Iterable[str]) -> None:
        """do_vanilla_connect: each of these entrances not placed yet leads to its own interior."""
        for entrance in entrances:
            if entrance in self.entrances_left:
                self.place([entrance], [entrance])
                self.unshuffled.add(entrance)

    def place_together(self, groups: Iterable[tuple[str, ...]], in_order: bool, as_entrances: bool = True, as_interiors: bool = True) -> None:
        for group in groups:
            for name in group:
                if as_entrances:
                    self.entrances_together[name] = Together(group, in_order)
                if as_interiors:
                    self.interiors_together[name] = Together(group, in_order)

    def shuffle_holes(self, among: Iterable[str]) -> None:
        """do_holes_and_linked_drops: the holes among these lead to each other's interiors. With linked drops, so do
        the doors of their caves, and a hole and its door are placed together."""
        among = list(among)
        entrances, interiors = self.left(among)
        if self.linked_drops:
            linked_entrances = [(hole, door) for hole, door in _LINKED_DROPS.items() if hole in entrances and door in entrances]
            linked_interiors = [(hole, door) for hole, door in _LINKED_DROPS.items() if hole in interiors and door in interiors]
            for hole_or_door in (0, 1):
                self.place([linked[hole_or_door] for linked in linked_entrances], [linked[hole_or_door] for linked in linked_interiors])
            self.place_together(linked_entrances, True, as_interiors=False)
            self.place_together(linked_interiors, True, as_entrances=False)
        self.place(*self.left(name for name in among if name in HOLES))

    def shuffle(self, among: Iterable[str]) -> None:
        """do_main_shuffle: the holes among these as shuffle_holes has them, and the doors among them lead to each
        other's interiors. The house the player starts in stays behind its own entrance (do_links_house), unless
        the seed shuffles it."""
        among = list(among)
        if self.house_kept in among and self.house_kept in self.interiors_left:
            self.keep([self.house_kept])
        self.shuffle_holes(among)
        self.place(*self.left(among))


def rules(settings: Mapping[str, Any], dark_entrances: frozenset[str]) -> Rules:
    """The rules of the type of entrance shuffle that a seed with these settings has.

    dark_entrances: the entrances that are in the dark world in that seed."""
    enemy_drops_are_checks = settings["enemy_drop_mode"] not in ("none", "keys")
    # The conditions of the randomizer's pools that hold in the seed: see _rules. Its pottery setting has more values
    # than the tracker's, whose "dungeon" stands for some that make checks of the pots in caves and some that do not
    conditions = {
        "pottery": settings["pottery_mode"] not in ("none", "keys"),
        "dropshuffle": enemy_drops_are_checks,
        "enemy_drop": enemy_drops_are_checks and settings["enemy_shuffle"],
    }
    conditions_held = frozenset(condition for condition, holds in conditions.items() if holds)
    return _rules(settings["entrance_shuffle"], settings["mode"], settings["shuffle_links_house"], dark_entrances, conditions_held)


@cache
def _rules(shuffle: str, mode: str, shuffles_house: bool, dark_entrances: frozenset[str], conditions_held: frozenset[str]) -> Rules:
    """conditions_held: the conditions that hold, of those a pool that stays unshuffled names. The pool is shuffled if
    one of its conditions holds: do_vanilla_connect has what each means."""
    everything = frozenset(UNSHUFFLED_TARGETS)
    moved_interiors = dict(zip(INVERTED_SWAP, reversed(INVERTED_SWAP), strict=True)) if mode == "inverted" else {}

    def moved(name: str) -> str:
        """An interior's name in the pools from its own, or its own from that."""
        return moved_interiors.get(name, name)

    if shuffle == VANILLA:
        return Rules({entrance: frozenset({moved(entrance)}) for entrance in everything}, everything, {}, {}, False, True, (), moved_interiors)
    type_rules: dict[str, Any] = EntranceShuffle2.modes[shuffle]
    linked_drops = type_rules.get("keep_drops_together", "on") == "on"
    starting_house = INVERTED_STARTING_HOUSE if mode == "inverted" else STARTING_HOUSE
    pools = _Pools(linked_drops, None if shuffles_house else starting_house)

    def interior_with_exit(way_out: str) -> str:
        """The name in the pools of the interior that an exit leads out of."""
        return moved(_ENTRANCE_OF_TARGET[way_out])

    if mode == "standard":
        # do_standard_connections: the way from the player's house to Zelda's cell is as in the original game
        pools.keep(["Links House", "Hyrule Castle Secret Entrance Drop"])
        castle_and_passage = ["Hyrule Castle Entrance (South)", "Hyrule Castle Secret Entrance Stairs"]
        if linked_drops:
            pools.keep(castle_and_passage)
        else:
            pools.place(castle_and_passage, castle_and_passage)
    for pool in type_rules.get("pools", {}).values():
        special = pool.get("special")
        if special in ("drops", "skull"):
            # Skull Woods' holes, and its doors. District has them in its districts' pools instead
            if shuffle != "district":
                pools.place(*pools.left(pool["entrances"]))
        elif special == "normal_drops":
            pools.shuffle_holes(sorted(pools.entrances_left | pools.interiors_left))
        elif special == "fixed_shuffle":
            # do_fixed_shuffle: each set of entrances leads to the interiors of one of the sets, in the same order. A
            # set that has fewer entrances left than the others stays as it is
            sets = [tuple(entrance for entrance in entrance_set if entrance in pools.entrances_left) for entrance_set in pool["entrances"]]
            most = max(len(entrance_set) for entrance_set in sets)
            sets_moved = [entrance_set for entrance_set in sets if len(entrance_set) == most]
            for entrance_set in sets:
                if len(entrance_set) < most:
                    pools.keep(entrance_set)
            for place in range(most):
                pools.place(*pools.left(entrance_set[place] for entrance_set in sets_moved))
            pools.place_together(sets_moved, True)
        elif special == "same_world":
            # do_same_world_shuffle: only the pool's connectors are kept in one world. An entrance it lists on its own
            # can be in either, though the same dungeon's others are a connector
            in_pool = {*pool["entrances"], *(entrance for cave in pool["connectors"] for entrance in cave)}
            pools.place(*pools.left(sorted(in_pool)))
            pools.same_world_caves = [cave for cave in pools.same_world_caves if not {moved(interior) for interior in cave} & in_pool]
            pools.same_world_caves += [frozenset(moved(interior) for interior in cave) for cave in pool["connectors"]]
        elif special == "simple_connector":
            # do_connector_shuffle: the two entrances of each of these caves lead to the two interiors of one of the
            # options
            caves = [tuple(cave) for cave in (*pool["directional"], *pool["connectors"])]
            options = [tuple(cave) for cave in pool["options"]]
            entrances, _interiors = pools.left(entrance for cave in caves for entrance in cave)
            _entrances, interiors = pools.left(entrance for cave in options for entrance in cave)
            pools.place(entrances, interiors, uses_interiors=False)
            pools.place_together(caves, False, as_interiors=False)
            pools.place_together(options, False, as_entrances=False)
        elif special == "old_man_cave_east":
            # do_old_man_cave_exit: the pool names an exit, which goes behind one of the doors that are left
            interiors = [interior_with_exit(way_out) for way_out in pool["entrances"] if interior_with_exit(way_out) in pools.interiors_left]
            pools.place(sorted(pools.entrances_left - HOLES - {pools.house_kept}), interiors, uses_entrances=False)
        elif special == "limited":
            # do_limited_shuffle: these entrances lead to the interiors that the pool's options are exits of. The one
            # type with such a pool has as many of those left as it has of these entrances, so none is placed later
            entrances, _interiors = pools.left(pool["entrances"])
            _entrances, interiors = pools.left(interior_with_exit(way_out) for way_out in pool["options"])
            pools.place(entrances, interiors)
        elif special in ("limited_lw", "limited_dw"):
            # do_limited_shuffle_exclude_drops: these interiors are behind entrances of one world. An inverted seed
            # has them in the other
            in_dark_world = (special == "limited_dw") != (mode == "inverted")
            _entrances, interiors = pools.left(pool["entrances"])
            entrances = [entrance for entrance in sorted(pools.entrances_left) if (entrance in dark_entrances) == in_dark_world]
            pools.place(entrances, interiors, uses_entrances=False)
        elif special == "vanilla":
            pool_conditions = [pool["condition"]] if isinstance(pool["condition"], str) else pool["condition"]
            if not conditions_held.intersection(pool_conditions):
                pools.keep(pool["entrances"])
        elif special == "district":
            # A district's pool is listed with the entrances of both worlds, and has those of the world it names
            in_dark_world = pool["condition"] == "darkworld"
            doors = [entrance for entrance in pool["entrances"] if (entrance in dark_entrances) == in_dark_world]
            holes = [hole for hole in pool.get("drops", []) if (EntranceShuffle2.combine_linked_drop_map[hole] in dark_entrances) == in_dark_world]
            pools.shuffle([*doors, *holes])
        else:
            pools.shuffle(pool["entrances"])
    # What is in no pool
    if type_rules["undefined"] == "vanilla":
        pools.keep(sorted(pools.entrances_left))
    elif type_rules["undefined"] in ("shuffle", "swap"):
        pools.shuffle(sorted(pools.entrances_left | pools.interiors_left))
    # Out of the pools' names for the interiors, into their own
    interiors_together = {
        moved(interior): Together(tuple(moved(other) for other in group.entrances), group.in_order) for interior, group in pools.interiors_together.items()
    }
    return Rules(
        {entrance: frozenset(moved(interior) for interior in interiors) for entrance, interiors in pools.can_lead_to.items()},
        frozenset(pools.unshuffled),
        pools.entrances_together,
        interiors_together,
        type_rules["undefined"] == "swap",
        type_rules.get("decoupled") != "on",
        () if type_rules.get("cross_world") == "on" else tuple(pools.same_world_caves),
        moved_interiors,
    )
