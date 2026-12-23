import pytest
import yaml

from support import new_tracker

from gui.Doors import entrance_shuffle, options, overworld, style
from gui.Doors.choices import interior_choices
from gui.Doors.logic import Progress
from gui.Doors.overworld import ENTRANCES, Overworld, PlayerOutside
from gui.Doors.seed_drops import SeedDrops

CASTLE = ("Hyrule Castle Entrance (South)", "Hyrule Castle Entrance (East)", "Hyrule Castle Entrance (West)", "Agahnims Tower")
DESERT = ("Desert Palace Entrance (South)", "Desert Palace Entrance (East)", "Desert Palace Entrance (West)", "Desert Palace Entrance (North)")
SHUFFLED_TYPES = [shuffle for shuffle, _label in entrance_shuffle.TYPES if shuffle != entrance_shuffle.VANILLA]


def new_overworld(shuffle, mode="open", **settings):
    settings = {**options.DEFAULT_SETTINGS, "entrance_shuffle": shuffle, "mode": mode, **settings}
    progress = Progress()
    return Overworld(settings, progress, SeedDrops(settings, progress))


@pytest.mark.parametrize("shuffle", SHUFFLED_TYPES)
@pytest.mark.parametrize("mode", ["open", "standard", "inverted"])
def test_every_type_has_each_entrance_lead_to_an_interior_and_each_interior_behind_an_entrance(shuffle, mode):
    rules = new_overworld(shuffle, mode).shuffle
    assert rules.can_lead_to.keys() == ENTRANCES.keys() and all(rules.can_lead_to.values())
    assert set().union(*rules.can_lead_to.values()) == ENTRANCES.keys()
    for entrance, interiors in rules.can_lead_to.items():
        # A hole leads to an interior the player falls into, and a door to one they walk into
        assert all(ENTRANCES[interior].is_hole == ENTRANCES[entrance].is_hole for interior in interiors)
        assert (interiors == {entrance}) or entrance not in rules.unshuffled


def test_an_entrance_that_the_type_does_not_shuffle_leads_to_its_own_interior_and_has_no_marker():
    model = new_overworld("dungeonssimple")
    drawn = {entrance.name for entrance in overworld.entrances_drawn(model)}
    assert "Chicken House" not in drawn and {"Eastern Palace", *CASTLE, *DESERT} <= drawn
    assert model.leads_to("Chicken House") == "Chicken House" and model.leads_to("Eastern Palace") is None
    assert not model.record("Chicken House", "Kakariko Shop") and not model.mark("Chicken House", "Hammer")
    # What is behind it counts as found, with nothing recorded
    assert "Chicken House" in model.reached().connected_locations and model.found == {}
    # The house the player starts in is shuffled only in a seed that says so
    for mode, house in (("open", "Links House"), ("inverted", "Big Bomb Shop")):
        for shuffles_house in (False, True):
            crossed = new_overworld("crossed", mode, shuffle_links_house=shuffles_house)
            assert crossed.is_shuffled(house) == shuffles_house and crossed.is_shuffled("Chicken House")
            assert (house in crossed.interiors_offered("Chicken House")) == shuffles_house


def test_the_picker_offers_an_entrance_only_what_its_type_can_put_behind_it():
    model = new_overworld("dungeonssimple")
    # A dungeon with one entrance is behind the entrance of another, and the castle's are behind those of a dungeon
    # with as many, each behind the one in the same place
    offered = interior_choices(False, model.interiors_offered("Eastern Palace"))
    assert {"Eastern Palace", "Palace of Darkness"} <= {choice.leads_to for choice in offered.dungeons}
    assert not offered.kinds and not offered.pictured and not {*CASTLE, *DESERT} & {choice.leads_to for choice in offered.dungeons}
    assert model.interiors_offered(CASTLE[1]) == {CASTLE[1], DESERT[1], "Turtle Rock Isolated Ledge Entrance"}
    # Lite has the caves with items behind each other's entrances
    lite = new_overworld("lite")
    assert "Kakariko Shop" in lite.shuffle.unshuffled and "Blinds Hideout" in lite.interiors_offered("Chicken House")
    assert "Eastern Palace" not in lite.interiors_offered("Chicken House") and "Chicken House" not in lite.interiors_offered("Eastern Palace")
    assert set(overworld.KINDS) <= lite.interiors_offered("Chicken House")


def test_a_cave_with_an_entrance_found_in_one_world_is_not_offered_in_the_other_unless_the_type_crosses_the_worlds():
    for shuffle, crosses_worlds in (("full", False), ("crossed", True)):
        model = new_overworld(shuffle)
        assert model.record("Brewery", "Old Man House (Bottom)")
        assert ("Old Man House (Top)" in model.interiors_offered("Chicken House")) == crosses_worlds
        assert "Old Man House (Top)" in model.interiors_offered("C-Shaped House")


def test_finding_an_entrance_finds_the_others_that_its_type_places_with_it():
    # A hole and the door of its cave
    full = new_overworld("full")
    assert full.record("Kakariko Well Drop", "Bat Cave Drop")
    assert full.found == {"Kakariko Well Drop": "Bat Cave Drop", "Kakariko Well Cave": "Bat Cave Cave"}
    # The entrances of a dungeon that has several, in order
    simple = new_overworld("simple")
    assert simple.record(CASTLE[2], DESERT[2])
    assert simple.found == dict(zip(CASTLE, DESERT))
    # The two entrances of a cave, either way round
    assert simple.record("Elder House (East)", "Bumper Cave (Top)")
    assert simple.found["Elder House (West)"] == "Bumper Cave (Bottom)"
    # Two entrances that are swapped with each other
    swapped = new_overworld("swapped")
    assert swapped.record("Chicken House", "Brewery")
    assert swapped.found == {"Chicken House": "Brewery", "Brewery": "Chicken House"}
    # A type that keeps nothing together
    insanity = new_overworld("insanity")
    assert insanity.record("Kakariko Well Drop", "Bat Cave Drop") and len(insanity.found) == 1


def test_what_is_found_with_an_entrance_leaves_what_is_already_recorded():
    full = new_overworld("full")
    assert full.record("Kakariko Well Cave", "Chicken House") and full.record("Brewery", "North Fairy Cave")
    assert full.record("Kakariko Well Drop", "Bat Cave Drop") and full.record("Lumberjack Tree Tree", "North Fairy Cave Drop")
    assert full.found["Kakariko Well Cave"] == "Chicken House" and "Bat Cave Cave" not in full.found.values()
    assert full.found["Brewery"] == "North Fairy Cave" and "Lumberjack Tree Cave" not in full.found
    # Correcting an entrance takes back what was found with its last interior, but for what was recorded since
    simple = new_overworld("simple")
    assert simple.record(CASTLE[0], DESERT[0]) and simple.record(CASTLE[1], "Fairy")
    assert simple.record(CASTLE[0], "Turtle Rock")
    assert simple.found[CASTLE[1]] == "Fairy" and not set(DESERT) & set(simple.found.values())
    assert simple.found[CASTLE[3]] == "Dark Death Mountain Ledge (East)"
    # So does finding its interior behind another entrance, or clearing it
    simple = new_overworld("simple")
    assert simple.record(CASTLE[0], DESERT[0]) and simple.record(DESERT[0], DESERT[0])
    assert simple.found == {entrance: entrance for entrance in DESERT}
    # What was found with it and has been recorded for itself since is left
    assert not simple.record(DESERT[1], DESERT[1])
    assert simple.forget(DESERT[0]) and simple.found == {DESERT[1]: DESERT[1]}
    # A house the player can start from keeps its marker with Hide Cleared Icons on and nothing left inside
    crossed = new_overworld("crossed", shuffle_links_house=True, hide_cleared=True)
    assert crossed.record("Chicken House", "Links House") and crossed.record("Brewery", "Chicken House")
    crossed.progress.collected |= {"Link's House", "Chicken House"}
    drawn = {entrance.name for entrance in overworld.entrances_drawn(crossed)}
    assert "Chicken House" in drawn and "Brewery" not in drawn


def test_an_inverted_seed_has_the_interiors_of_the_two_towers_behind_each_others_entrances():
    # The castle's entrances are placed with the tower that is on the castle, which is Ganon's
    simple = new_overworld("simple", "inverted")
    assert simple.record(DESERT[0], CASTLE[0])
    assert simple.found[DESERT[3]] == "Ganons Tower"
    assert "Agahnims Tower" in simple.interiors_offered("Eastern Palace") and "Ganons Tower" not in simple.interiors_offered("Eastern Palace")
    # An entrance is swapped with the one that the interior is behind where the seed leaves it
    swapped = new_overworld("swapped", "inverted")
    assert swapped.record("Chicken House", "Ganons Tower")
    assert swapped.found == {"Chicken House": "Ganons Tower", "Agahnims Tower": "Chicken House"}


def test_an_entrance_of_a_dungeon_that_the_type_places_on_its_own_can_be_in_the_other_world():
    model = new_overworld("dungeonsfull")
    assert model.record("Eastern Palace", "Turtle Rock")
    offered_in_the_dark_world = model.interiors_offered("Ice Palace")
    assert "Dark Death Mountain Ledge (East)" in offered_in_the_dark_world and "Turtle Rock Isolated Ledge Entrance" not in offered_in_the_dark_world


def test_the_marker_of_an_entrance_that_leads_to_where_the_player_can_start_is_a_house():
    vanilla = new_overworld("vanilla")
    assert set(vanilla.start_entrances()) == {"Links House", "Sanctuary"}
    assert set(new_overworld("vanilla", "inverted").start_entrances()) == {"Big Bomb Shop", "Dark Sanctuary Hint"}
    # The old man's house, once the player has what he gives for being brought to it
    vanilla.progress.collected.add("Old Man")
    assert set(vanilla.start_entrances()) == {"Links House", "Sanctuary", "Old Man House (Bottom)"}
    # A seed that shuffles the lobbies has the sanctuary's room behind another entrance than the sanctuary's
    assert set(new_overworld("vanilla", lobby_shuffle=True).start_entrances()) == {"Links House"}
    # With the entrances shuffled, it is the entrance found to lead there, and none until one is found
    crossed = new_overworld("crossed", shuffle_links_house=True)
    assert crossed.start_entrances() == []
    assert crossed.record("Brewery", "Sanctuary") and crossed.record("Chicken House", "Links House")
    assert set(crossed.start_entrances()) == {"Brewery", "Chicken House"}
    # Their markers are houses, whether small or large enough to hold a dungeon's abbreviation or a chest
    corners = {marker.entrance: marker.look.corners for marker in overworld.markers(crossed, None)}
    assert corners["Brewery"] == corners["Chicken House"] == overworld.HOUSE_CORNERS
    assert not corners["Links House"] and not corners["Library"]
    # A house stays blue with nothing left inside: the player can still start from it
    crossed.progress.collected.add("Link's House")
    fills = {marker.entrance: marker.look.fill for marker in overworld.markers(crossed, None)}
    assert fills["Chicken House"] == style.ENTRANCE_WITH_SOMETHING_INSIDE
    # The player with the mirror who has beaten Agahnim can start on the pyramid: a house is there, by the hole
    assert overworld.OTHER_WORLD_START not in corners
    crossed.progress = Progress(items=frozenset({"Magic Mirror", "Beat Agahnim 1"}))
    markers = {marker.entrance: marker for marker in overworld.markers(crossed, None)}
    assert markers[overworld.OTHER_WORLD_START].look.corners == overworld.HOUSE_CORNERS


def test_coming_out_of_a_cave_records_nothing_in_a_type_whose_exits_lead_elsewhere():
    door = ENTRANCES["Chicken House"]
    (exit_room,) = [room for room, interior in overworld.INTERIORS_BY_EXIT_ROOM.items() if interior == "Elder House (East)"]
    for shuffle, is_recorded in (("crossed", True), ("insanity", False)):
        model = new_overworld(shuffle)
        assert model.came_out_of_room(PlayerOutside(door.in_dark_world, door.x, door.y), exit_room) == is_recorded


def test_a_file_from_before_the_types_loads_as_vanilla_or_as_the_type_that_assumes_least():
    tracker = new_tracker()
    data = yaml.safe_load(tracker.tracker_file())
    data["seed"]["entrance_shuffle"] = True
    data[overworld.TAB] = {"found": {"Chicken House": "Brewery"}}
    tracker.load_data(data)
    assert tracker.settings["entrance_shuffle"] == "crossed" and tracker.overworld.model.leads_to("Chicken House") == "Brewery"
    data["seed"]["entrance_shuffle"] = False
    tracker.load_data(data)
    assert tracker.settings["entrance_shuffle"] == "vanilla"


def test_the_type_is_told_from_where_a_seeds_entrances_lead():
    def told(swapped, mode="open"):
        """What is told of a seed that has these entrances lead to each other's interiors, and the rest to their own."""
        swapped = swapped | {interior: entrance for entrance, interior in swapped.items()}
        if mode == "inverted":
            swapped = dict(zip(entrance_shuffle.INVERTED_SWAP, reversed(entrance_shuffle.INVERTED_SWAP))) | swapped
        interiors = {entrance: ENTRANCES[swapped.get(entrance, entrance)].own_interior for entrance in ENTRANCES}
        return overworld.shuffle_settings_of(interiors, {**options.DEFAULT_SETTINGS, "mode": mode})

    for mode in ("open", "standard", "inverted"):
        assert told({}, mode) == {"entrance_shuffle": "vanilla", "shuffle_links_house": False}
    # Two dungeons swapped, which the type that shuffles only the dungeons does
    assert told({"Eastern Palace": "Tower of Hera"}) == {"entrance_shuffle": "dungeonssimple", "shuffle_links_house": False}
    # A dungeon behind a house's door takes a type that shuffles the two together
    assert told({"Eastern Palace": "Kakariko Shop"})["entrance_shuffle"] == "full"
    assert told({"Links House": "Kakariko Shop"})["shuffle_links_house"]
    # Nothing is told where no interiors were read
    assert overworld.shuffle_settings_of({}, options.DEFAULT_SETTINGS) == {}
