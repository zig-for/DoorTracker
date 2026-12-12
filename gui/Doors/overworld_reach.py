"""Which exits and locations outside the dungeons the player can get to with what they hold.

The randomizer's regions are searched from the places the player can start at. An exit leads where the randomizer's
tables connect it in a seed whose overworld is not shuffled, and the rules of the exits and locations are the ones
gui/Doors/rules.py reads from the randomizer. What the entrances lead to differs by seed, and is passed in.

The randomizer works out what a bunny can do while it builds a seed, from that seed's connections, so its result
cannot be read. Here the search keeps track of whether the player is a bunny in each region instead, and applies the
randomizer's lists of what a bunny cannot do.

Not covered: an inverted seed, a seed with overworld shuffle, and going through a dungeon from one of its entrances
to another.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache, lru_cache

from gui.Doors import rules
from gui.Doors.logic import (
    BEAT_AGAHNIM,
    FLUTE_ACTIVATED,
    GANONS_TOWER_CRYSTALS,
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
# The randomizer's region for flying with the flute. Its exits lead to the places the bird sets the player down at
FLUTE_SKY = "Flute Sky"
# The regions the randomizer gives no mirror exit and no flute exit
NO_MIRROR_OR_FLUTE = ("Zoras Domain", "Master Sword Meadow", "Hobo Bridge")
# Start menu exit -> the region it leads to, for the ones OverworldShuffle.mandatory_connections does not have. They
# are set in link_overworld
START_CONNECTIONS = {"Links House S&Q": "Links House", "Other World S&Q": "Pyramid Area"}
# Starting in the sanctuary puts the player in the sanctuary's room, which is in a dungeon. The search does not go
# through dungeons, so where that leads is for the caller of reached() to say. SANCTUARY_DOOR is the connection in a
# seed where the room's own door is the sanctuary's entrance
SANCTUARY_START = "Sanctuary S&Q"
SANCTUARY_DOOR = (SANCTUARY_START, "Sanctuary Portal")
# Where the player starts in a standard seed until Zelda is delivered: (exit, region, rule). Rules.standard_rules
# adds the exit to the start menu
UNCLE_START = ("Uncle S&Q", "Hyrule Castle Secret Entrance", ("not", ZELDA_DELIVERED))
# The location ItemList.py adds for freeing the bird, which makes the flute work: (location, region, rule, event)
FLUTE_ACTIVATION = ("Flute Activation", "Kakariko Village", "Ocarina", FLUTE_ACTIVATED)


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


def _fixed_connections(region_of_exit: dict[str, str]) -> dict[str, str]:
    """Exit -> the region it leads to in every seed whose overworld is not shuffled."""
    leads_to = dict(OverworldShuffle.mandatory_connections)
    leads_to |= dict(EntranceShuffle2.mandatory_connections)  # from one region of a cave to another
    leads_to |= START_CONNECTIONS
    for connections, _connections_if_swapped in OverworldShuffle.ow_connections.values():
        leads_to |= dict(connections)
    # Two screen edges that meet: each leads to the region the other is an exit of
    for edge, other_edge in OverworldShuffle.default_connections:
        leads_to[edge], leads_to[other_edge] = region_of_exit[other_edge], region_of_exit[edge]
    for (_area, whirlpool, region), (_other_area, other_whirlpool, other_region) in OverworldShuffle.default_whirlpool_connections:
        leads_to[whirlpool], leads_to[other_whirlpool] = other_region, region
    for spot_number, area in enumerate(default_flute_connections, start=1):
        (light_world_region, _dark_world_region), *_placement = flute_data[area]
        leads_to[f"Flute Spot {spot_number}"] = light_world_region
    return leads_to


@cache
def layout() -> dict[str, Region]:
    """Every region of the randomizer, by name, with its exits and locations and their rules."""
    randomizer_regions = regions_by_name()
    region_of_exit = {way_out.name: name for name, region in randomizer_regions.items() for way_out in region.exits}
    leads_to = _fixed_connections(region_of_exit)

    outside_dungeons = {name for name, region in randomizer_regions.items() if region.type != RegionType.Dungeon}
    locations_outside = {location.name for name in outside_dungeons for location in randomizer_regions[name].locations}
    # What a rule can ask for besides items. An event of a location outside the dungeons is held once the search
    # gets to the location. The others are held by whoever calls reached(): the ones done in a dungeon, the ones
    # read from the game, and the ones that go by the seed's settings
    events = {event for location, event in location_events.items() if location in locations_outside}
    events |= {FLUTE_ACTIVATED, BEAT_AGAHNIM, ZELDA_DELIVERED, OPEN_FLOODGATE, *PRIZES, *rules.events}
    events |= {MIRE_MEDALLION, TURTLE_ROCK_MEDALLION, GANONS_TOWER_CRYSTALS}
    read_rules, _rules_by_condition = rules.read_rules(rules.Reader(events, randomizer_regions))
    exit_rules = {name: rule for (kind, name), rule in read_rules.items() if kind == "get_entrance"}
    location_rules = {name: rule for (kind, name), rule in read_rules.items() if kind == "get_location"}
    # Going from land into water takes the flippers (Rules.ow_terrain_rules)
    for edge in overworld_edges():
        if edge.terrain == Terrain.Land and edge.name in leads_to and randomizer_regions[leads_to[edge.name]].terrain == Terrain.Water:
            exit_rules[edge.name] = "Flippers"
    # A dark cave takes the lamp, to go out by the exits listed for it and to collect what is in it
    # (Rules.add_conditional_lamps). A seed can be set to need no lamp in the dark: the tracker has no setting for it
    (dark_rooms,) = tables_in(Rules.add_conditional_lamps, "dark_rooms")
    for name, dark_room in dark_rooms.items():
        if name in outside_dungeons:
            for way_out in dark_room["entrances"]:
                exit_rules[way_out] = combine("all", [exit_rules.get(way_out, True), "Lamp"])
            for found in randomizer_regions[name].locations:
                location_rules[found.name] = combine("all", [location_rules.get(found.name, True), "Lamp"])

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
    locations = {name: [location(found.name) for found in region.locations] for name, region in randomizer_regions.items()}

    start_exit, start_region, start_rule = UNCLE_START
    passages[START].append(Passage(start_exit, start_region, start_rule, True))
    activation, activation_region, activation_rule, activation_event = FLUTE_ACTIVATION
    locations[activation_region].append(Location(activation, activation_rule, True, activation_event))
    for name, region in randomizer_regions.items():
        if name in NO_MIRROR_OR_FLUTE:
            continue
        # The mirror takes the player from the dark world to the same place in the light world, and a bunny can
        # use it (OverworldShuffle.create_dynamic_mirror_exits)
        if region.type == RegionType.DarkWorld:
            for light_world_region in OverworldShuffle.mirror_connections.get(name, []):
                in_water = Terrain.Water in (region.terrain, randomizer_regions[light_world_region].terrain)
                rule: Rule = ("all", "Flippers", "Moon Pearl", "Magic Mirror") if in_water else "Magic Mirror"
                passages[name].append(Passage(f"Mirror From {name} To {light_world_region}", light_world_region, rule, True))
        # The flute is played on land in the light world. The rule for flying is on the exits of FLUTE_SKY
        # (FluteShuffle.create_dynamic_flute_exits)
        if region.type == RegionType.LightWorld and region.terrain == Terrain.Land:
            passages[name].append(Passage(f"Flute From {name}", FLUTE_SKY, True, True))

    return {
        name: Region(name, region.type, region.terrain == Terrain.Water, tuple(passages[name]), tuple(locations[name]))
        for name, region in randomizer_regions.items()
    }


@cache
def _region_of_exit() -> dict[str, str]:
    return {passage.name: name for name, region in layout().items() for passage in region.passages}


def entrance_connections(entrance: str, target: str) -> list[tuple[str, str]]:
    """What an entrance connects, as [(exit, the region it leads to)].

    target: what the entrance leads to, as EntranceShuffle2's maps name it: a region, or the exit that leads back out
    through the entrance. With an exit, the way back out is connected too."""
    if target in layout():
        return [(entrance, target)]
    region_of_exit = _region_of_exit()
    return [(entrance, region_of_exit[target]), (target, region_of_exit[entrance])]


@dataclass(frozen=True)
class Reached:
    """What the player can get to, by the randomizer's names."""

    regions: frozenset[str]  # the regions the player can get to
    exits: frozenset[str]  # the exits the player can go out by
    locations: frozenset[str]  # the locations whose item the player can collect
    done: frozenset[str]  # what the player can do at those locations that a rule can ask for, like opening the floodgate
    # The exits and locations of the regions the connections lead to at all, whatever the player holds
    connected_exits: frozenset[str]
    connected_locations: frozenset[str]


@lru_cache(maxsize=8)
def reached(held: frozenset[str], connections: frozenset[tuple[str, str]], also_from: frozenset[str] = frozenset()) -> Reached:
    """What the player can get to from the places they can start at.

    held: the items the player holds, with what is read from the game of the things the randomizer counts as held.
    connections: (exit, the region it leads to) for the exits a seed connects; see entrance_connections.
    also_from: regions the player can get to by ways the search does not follow: through a dungeon."""
    regions = layout()
    seed_connections = dict(connections)
    # Whether the player is a bunny in one of also_from does not matter: each is inside a dungeon's entrance, and
    # what they are once outside goes by where they come out
    first_states = {(START, False), *((name, False) for name in also_from)}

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
                # The player is Link in the light world, and a bunny in the dark world without the pearl. Inside,
                # they stay what they were when they went in
                if destination.kind == RegionType.LightWorld:
                    arrives_as_bunny = False
                elif destination.kind == RegionType.DarkWorld:
                    arrives_as_bunny = not has_pearl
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
        frozenset(exits_used),
        frozenset(location.name for location in collectable),
        events,
        frozenset(connected_exits),
        frozenset(location.name for location in locations_in(connected_states, None, {})),
    )
