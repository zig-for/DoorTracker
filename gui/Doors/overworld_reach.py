"""Which exits and locations outside the dungeons the player can get to with what they hold.

The randomizer's regions are searched from the places the player can start at. An exit leads where the randomizer's
tables connect it in a seed whose overworld is not shuffled, and the rules of the exits and locations are the ones
gui/Doors/rules.py reads from the randomizer. What the entrances lead to differs by seed, and is passed in.

The randomizer works out what a bunny can do while it builds a seed, from that seed's connections, so its result
cannot be read. Here the search keeps track of whether the player is a bunny in each region instead, and applies the
randomizer's lists of what a bunny cannot do.

The search does not go through the dungeons. The regions the player can get to through one are passed in.

Not covered: a seed with overworld shuffle.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache, lru_cache

from gui.Doors import rules
from gui.Doors.checks import CAVE_DROPS
from gui.Doors.logic import (
    BEAT_AGAHNIM,
    FLUTE_ACTIVATED,
    GANONS_TOWER_CRYSTALS,
    INVERTED,
    MIRE_MEDALLION,
    OPEN_FLOODGATE,
    PRIZES,
    TURTLE_ROCK_MEDALLION,
    ZELDA_DELIVERED,
    Rule,
    combine,
    holds,
)
from gui.Doors.randomizer import overworld_edges, regions_by_name, tables_in

# After gui.Doors.randomizer, which makes the randomizer importable
from ALttPDoorRandomizer import OverworldShuffle, Rules  # noqa: E402
from ALttPDoorRandomizer.BaseClasses import RegionType, Terrain  # noqa: E402
from ALttPDoorRandomizer.Regions import location_events  # noqa: E402  location -> the event it gives
from ALttPDoorRandomizer.source.overworld import EntranceShuffle2  # noqa: E402
from ALttPDoorRandomizer.source.overworld.FluteShuffle import default_flute_connections, flute_data  # noqa: E402

# The randomizer's region for the game's start menu. Its exits lead to the places the player can start at
START = "Menu"
# The location ItemList.py adds for freeing the bird, which makes the flute work: (location, region, event). Its
# rule is set in Rules.py
FLUTE_ACTIVATION = ("Flute Activation", "Kakariko Village", FLUTE_ACTIVATED)


@dataclass(frozen=True)
class Passage:
    """A way out of a region."""

    name: str  # the randomizer's name for the exit
    # The region it leads to. None for an exit that a seed connects, like an entrance, and for one that leads
    # nowhere in a seed whose overworld is not shuffled
    leads_to: str | None
    rule: Rule
    bunny_can_use: bool


@dataclass(frozen=True)
class Location:
    name: str
    rule: Rule
    bunny_can_collect: bool
    event: str | None  # what the randomizer counts as held once the player has been here, if anything


@dataclass(frozen=True)
class Region:
    name: str
    kind: RegionType
    is_water: bool
    passages: tuple[Passage, ...]
    locations: tuple[Location, ...]


def _fixed_connections(region_of_exit: dict[str, str], inverted: bool) -> dict[str, str]:
    """Exit -> the region it leads to in every seed whose overworld is not shuffled, and that is inverted or is not.
    An inverted seed has every area of its overworld swapped."""
    leads_to = dict(OverworldShuffle.mandatory_connections)
    leads_to |= dict(EntranceShuffle2.mandatory_connections)  # from one region of a cave to another
    # The start menu's exits, which lead to the places the player can start at. Starting in the sanctuary of a seed
    # that is not inverted puts the player in the sanctuary's room, which is in a dungeon: where they can go from
    # there is for whoever calls reached() to say
    leads_to |= rules.connections_made(OverworldShuffle.link_overworld, inverted)
    for connections_by_swapped in OverworldShuffle.ow_connections.values():
        leads_to |= dict(connections_by_swapped[inverted])
    # Two screen edges that meet: each leads to the region the other is an exit of
    for edge, other_edge in OverworldShuffle.default_connections:
        leads_to[edge], leads_to[other_edge] = region_of_exit[other_edge], region_of_exit[edge]
    for (_area, whirlpool, region), (_other_area, other_whirlpool, other_region) in OverworldShuffle.default_whirlpool_connections:
        leads_to[whirlpool], leads_to[other_whirlpool] = other_region, region
    for spot_number, area in enumerate(default_flute_connections, start=1):
        region_by_swapped, *_placement = flute_data[area]
        leads_to[f"Flute Spot {spot_number}"] = region_by_swapped[inverted]
    return leads_to


@cache
def layout(inverted: bool) -> dict[str, Region]:
    """Every region of the randomizer, by name, with its exits and locations and their rules, for a seed that is
    inverted or is not. A rule that differs between the two asks for logic.INVERTED."""
    randomizer_regions = regions_by_name(inverted)
    ways_out = [(way_out, name) for name, region in randomizer_regions.items() for way_out in region.exits]
    leads_to = _fixed_connections({way_out.name: name for way_out, name in ways_out}, inverted)
    # The exits for the mirror and the flute come connected: see randomizer.regions_by_name
    leads_to |= {way_out.name: way_out.connected_region.name for way_out, _name in ways_out if way_out.connected_region is not None}

    outside_dungeons = {name for name, region in randomizer_regions.items() if region.type != RegionType.Dungeon}
    locations_outside = {location.name for name in outside_dungeons for location in randomizer_regions[name].locations}
    # What a rule can ask for besides items. An event of a location outside the dungeons is held once the search
    # gets to the location. The others are held by whoever calls reached(): the ones done in a dungeon, the ones
    # read from the game, and the ones that go by the seed's settings
    events = {event for location, event in location_events.items() if location in locations_outside}
    events |= {FLUTE_ACTIVATED, BEAT_AGAHNIM, ZELDA_DELIVERED, OPEN_FLOODGATE, *PRIZES, *rules.events}
    events |= {MIRE_MEDALLION, TURTLE_ROCK_MEDALLION, GANONS_TOWER_CRYSTALS}
    reader = rules.Reader(events, randomizer_regions)
    # A mirror's exit comes with its rule
    rules_of_made_exits = {("get_entrance", way_out.name): reader.rule_set(way_out.verbose_rule) for way_out, _name in ways_out}
    rules_of_made_exits = {spot: rule for spot, rule in rules_of_made_exits.items() if rule is not True}
    read_rules, _rules_by_condition = rules.read_rules(reader, rules_of_made_exits)
    exit_rules = {name: rule for (kind, name), rule in read_rules.items() if kind == "get_entrance"}
    location_rules = {name: rule for (kind, name), rule in read_rules.items() if kind == "get_location"}
    # Going from land into water takes the flippers (Rules.ow_terrain_rules)
    for edge in overworld_edges():
        if edge.terrain == Terrain.Land and edge.name in leads_to and randomizer_regions[leads_to[edge.name]].terrain == Terrain.Water:
            exit_rules[edge.name] = "Flippers"
    # A dark cave takes the lamp, to go out by the exits listed for it and to collect what is in it
    # (Rules.add_conditional_lamps). A seed can be set to need no lamp in the dark: the tracker has no setting for it
    (dark_rooms,) = tables_in(Rules.add_conditional_lamps, "dark_rooms")
    # A pot or an enemy that a seed can make a check of is a location of its region, as it is in such a seed
    location_names = {name: [found.name for found in region.locations] for name, region in randomizer_regions.items()}
    for name, drops in CAVE_DROPS.items():
        location_names[name] += [drop.name for drop in drops]
    for name, dark_room in dark_rooms.items():
        if name in outside_dungeons:
            for way_out in dark_room["entrances"]:
                exit_rules[way_out] = combine("all", [exit_rules.get(way_out, True), "Lamp"])
            for found in location_names[name]:
                location_rules[found] = combine("all", [location_rules.get(found, True), "Lamp"])

    # Rules.ow_bunny_rules lists the exits and locations a bunny cannot use, and Rules.set_bunny_rules the caves a
    # bunny cannot get through and the only locations a bunny can collect
    needs_link = rules.spots_passed_to(Rules.ow_bunny_rules, "add_bunny_rule")
    caves_needing_link, bunny_locations = tables_in(Rules.set_bunny_rules, "bunny_impassable_caves", "bunny_accessible_locations")

    def passage(name: str, region: str) -> Passage:
        bunny_can_use = ("get_entrance", name) not in needs_link and region not in caves_needing_link
        return Passage(name, leads_to.get(name), exit_rules.get(name, True), bunny_can_use)

    def location(name: str) -> Location:
        bunny_can_collect = name in bunny_locations and ("get_location", name) not in needs_link
        return Location(name, location_rules.get(name, True), bunny_can_collect, location_events.get(name))

    passages = {name: [passage(way_out.name, name) for way_out in region.exits] for name, region in randomizer_regions.items()}
    locations = {name: [location(found) for found in names] for name, names in location_names.items()}

    # The exits Rules.py adds: where the player starts in a standard seed until Zelda is delivered
    for way_out, region_added_to, region_led_to, holds_in_seeds_with_it in rules.connections_added():
        passages[region_added_to].append(Passage(way_out, region_led_to, holds_in_seeds_with_it, True))
    if not inverted:
        activation, activation_region, activation_event = FLUTE_ACTIVATION
        # Kakariko is in the light world, where the player is no bunny
        locations[activation_region].append(Location(activation, location_rules[activation], True, activation_event))

    return {
        name: Region(name, region.type, region.terrain == Terrain.Water, tuple(passages[name]), tuple(locations[name]))
        for name, region in randomizer_regions.items()
    }


@cache
def _region_of_exit(inverted: bool) -> dict[str, str]:
    return {passage.name: name for name, region in layout(inverted).items() for passage in region.passages}


def region_with_exit(way_out: str, inverted: bool = False) -> str:
    """The region an exit is a way out of. Only the pyramid's two entrances are in another region in an inverted
    seed."""
    return _region_of_exit(inverted)[way_out]


def entrance_connections(entrance: str, target: str, inverted: bool = False) -> list[tuple[str, str]]:
    """What an entrance connects, as [(exit, the region it leads to)].

    target: what the entrance leads to, as EntranceShuffle2's maps name it: a region, or the exit that leads back out
    through the entrance. With an exit, the way back out is connected too."""
    if target in layout(inverted):
        return [(entrance, target)]
    region_of_exit = _region_of_exit(inverted)
    return [(entrance, region_of_exit[target]), (target, region_of_exit[entrance])]


@dataclass(frozen=True)
class Reached:
    """What the player can get to, by the randomizer's names."""

    regions: frozenset[str]  # the regions the player can get to
    regions_as_link: frozenset[str]  # the ones of those they can get to without being a bunny there
    exits: frozenset[str]  # the exits the player can go out by
    locations: frozenset[str]  # the locations whose item the player can collect
    done: frozenset[str]  # what the player can do at those locations that a rule can ask for, like opening the floodgate
    # The exits and locations of the regions the connections lead to at all, whatever the player holds
    connected_exits: frozenset[str]
    connected_locations: frozenset[str]


@lru_cache(maxsize=8)
def reached(
    held: frozenset[str],
    connections: frozenset[tuple[str, str]],
    also_from: frozenset[str] = frozenset(),
    also_from_as_bunny: frozenset[str] = frozenset(),
) -> Reached:
    """What the player can get to from the places they can start at. The seed is inverted if logic.INVERTED is held.

    held: the items the player holds, with what is read from the game of the things the randomizer counts as held.
    connections: (exit, the region it leads to) for the exits a seed connects; see entrance_connections.
    also_from: regions the player can get to by ways the search does not follow: through a dungeon.
    also_from_as_bunny: more of those, which they can only get to as a bunny."""
    inverted = INVERTED in held
    regions = layout(inverted)
    # The world the player is a bunny in without the pearl
    bunny_world = RegionType.LightWorld if inverted else RegionType.DarkWorld
    seed_connections = dict(connections)
    first_states = {(START, False), *((name, False) for name in also_from), *((name, True) for name in also_from_as_bunny)}

    def search(holding: frozenset[str] | None, regions_reached: dict[str, int]) -> tuple[set[tuple[str, bool]], set[str]]:
        """({(region, whether the player is a bunny there)}, the exits the player can go out by).

        holding: what the player holds. None to follow every exit, whatever its rule.
        regions_reached: the regions a rule that asks about a region takes as reached, as logic.holds wants them."""
        has_pearl = holding is None or "Moon Pearl" in holding
        states = set(first_states)
        to_visit = list(states)
        exits_used = set()
        while to_visit:
            name, is_bunny = to_visit.pop()
            for passage in regions[name].passages:
                if holding is not None and ((is_bunny and not passage.bunny_can_use) or not holds(passage.rule, holding, regions_reached)):
                    continue
                leads_to = passage.leads_to or seed_connections.get(passage.name)
                if leads_to is None:
                    exits_used.add(passage.name)
                    continue
                destination = regions[leads_to]
                # The player is Link in one world, and a bunny in the other without the pearl. Inside, they stay
                # what they were when they went in
                if destination.kind == bunny_world:
                    arrives_as_bunny = not has_pearl
                elif destination.kind in (RegionType.LightWorld, RegionType.DarkWorld):
                    arrives_as_bunny = False
                else:
                    arrives_as_bunny = is_bunny
                if arrives_as_bunny and destination.is_water:
                    continue  # a bunny cannot swim
                exits_used.add(passage.name)
                if (leads_to, arrives_as_bunny) not in states:
                    states.add((leads_to, arrives_as_bunny))
                    to_visit.append((leads_to, arrives_as_bunny))
        return states, exits_used

    def locations_in(states: Iterable[tuple[str, bool]], holding: frozenset[str] | None, regions_reached: dict[str, int]) -> set[Location]:
        return {
            location
            for name, is_bunny in states
            for location in regions[name].locations
            if holding is None or ((location.bunny_can_collect or not is_bunny) and holds(location.rule, holding, regions_reached))
        }

    # Getting to a location can give an event, and an event or a region can be what a rule asks for. So the search
    # is run again with what the last run reached, until a run reaches nothing more
    events: frozenset[str] = frozenset()
    regions_reached: dict[str, int] = {}
    while True:
        states, exits_used = search(held | events, regions_reached)
        collectable = locations_in(states, held | events, regions_reached)
        events_now = frozenset(location.event for location in collectable if location.event)
        regions_now = dict.fromkeys((name for name, _is_bunny in states), 0)
        if events_now == events and regions_now.keys() == regions_reached.keys():
            break
        events, regions_reached = events_now, regions_now

    connected_states, connected_exits = search(None, {})
    return Reached(
        frozenset(regions_reached),
        frozenset(name for name, is_bunny in states if not is_bunny),
        frozenset(exits_used),
        frozenset(location.name for location in collectable),
        events,
        frozenset(connected_exits),
        frozenset(location.name for location in locations_in(connected_states, None, {})),
    )
