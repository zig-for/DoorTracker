"""The overworld's map: which interior is behind each entrance, set by hand, read from the game, and saved."""

import asyncio
import itertools
import math

import pytest
import yaml
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QToolButton

from data.doors_data import door_coordinates, doors_data
from data.doors_sprite_data import REACHABLE
from gui.Doors import drawing, mouse, options, overworld, pictures, rooms, style
from gui.Doors.choices import CLEAR, interior_choices
from gui.Doors.graph_model import CheckCounts, CheckState
from gui.Doors.items import BLOCKED_CHEST_PICTURE, CHEST_PICTURE, DOOR_PICTURE, UNKNOWN_MEDALLION_PICTURE, crystal_goal_tip, picture_file
from gui.Doors import logic
from gui.Doors.logic import BEAT_AGAHNIM, ITEMS_AT, ITEMS_LENGTH, MIRROR_SCROLL, READABLE, STARTING_ITEMS, Progress
from gui.Doors.overworld import CHECKS, ENTRANCES, INTERIOR_NAMES, Overworld, PlayerOutside
from gui.Doors.seed_drops import SeedDrops
from gui.Doors.view import View
from gui.Doors.rooms import DOORS, MIRROR_ROUTE, MIRROR_ROUTE_ENTRANCE, ORIGINAL_LOBBIES, SUPERTILE
from gui.qt.pickers import InteriorPicker
from data.doors_data import default_one_way_connections
from data.doors_sprite_data import dungeon_lobbies
from gui.Doors import seed_map
from support import VANILLA, a_rom, new_tracker
from test_tracker import play, reading

SHOP, WELL_CAVE, WELL_DROP = "Kakariko Shop", "Kakariko Well Cave", "Kakariko Well Drop"
MIDDLE = "the middle point"  # an end of a connector line that is not at an entrance
VIEW = View(overworld.PICTURE_WIDTH * 2, overworld.PICTURE_HEIGHT * 2)  # a view the picture is drawn in at twice its size


def new_overworld(entrance_shuffle="crossed", show_checks=True, mode="open", items=()):
    settings = {**options.DEFAULT_SETTINGS, "entrance_shuffle": entrance_shuffle, "show_checks": show_checks, "mode": mode}
    progress = Progress(items=frozenset(items))
    return Overworld(settings, progress, SeedDrops(settings, progress))


def shuffled_overworld():
    return new_overworld()


def standing_at(entrance):
    """The player just outside an entrance."""
    place = ENTRANCES[entrance]
    return PlayerOutside(place.in_dark_world, place.x + 6, place.y - 10)


def view_point_of(spot, view=VIEW):
    """Where an entrance's marker or a check's square is drawn in a view."""
    return overworld.fit(view).view_point(*overworld.spot_picture_point(spot))


def test_every_entrance_leads_to_its_own_interior_in_a_seed_that_shuffles_nothing():
    unshuffled = new_overworld(entrance_shuffle="vanilla")
    assert all(unshuffled.leads_to(name) == INTERIOR_NAMES[entrance.own_interior] for name, entrance in ENTRANCES.items())
    # Nothing is recorded for such a seed
    assert not unshuffled.entered(standing_at(SHOP), ENTRANCES[WELL_CAVE].own_interior)
    assert not unshuffled.record(SHOP, WELL_CAVE)
    assert unshuffled.found == {}
    # No entrance has a marker, so the mouse is over none
    assert overworld.markers(unshuffled, None) == []
    assert overworld.spot_at(unshuffled, *view_point_of(ENTRANCES[SHOP]), VIEW) is None


def test_entering_records_the_interior_behind_the_entrance_the_player_stood_at():
    shuffled = shuffled_overworld()
    assert shuffled.leads_to(SHOP) is None
    assert shuffled.entered(standing_at(SHOP), ENTRANCES[WELL_CAVE].own_interior)
    assert shuffled.leads_to(SHOP) == WELL_CAVE
    # Told the same again, nothing changes
    assert not shuffled.entered(standing_at(SHOP), ENTRANCES[WELL_CAVE].own_interior)


def test_entering_far_from_every_entrance_records_nothing():
    shuffled = shuffled_overworld()
    shop = ENTRANCES[SHOP]
    far_from_the_shop = PlayerOutside(shop.in_dark_world, shop.x, shop.y + overworld.ENTRANCE_REACH + 1)
    assert overworld.nearest_entrance(ENTRANCES, far_from_the_shop.in_dark_world, far_from_the_shop.x, far_from_the_shop.y, overworld.ENTRANCE_REACH) is None
    assert not shuffled.entered(far_from_the_shop, ENTRANCES[WELL_CAVE].own_interior)
    assert shuffled.found == {}


def test_an_interior_that_is_fallen_into_is_recorded_for_the_hole_and_not_the_door_beside_it():
    hole, door = ENTRANCES["Lost Woods Hideout Drop"], ENTRANCES["Lost Woods Hideout Stump"]
    between = PlayerOutside(hole.in_dark_world, (hole.x + door.x) / 2, (hole.y + door.y) / 2)
    shuffled = shuffled_overworld()
    assert shuffled.entered(between, ENTRANCES[WELL_DROP].own_interior)
    assert shuffled.entered(between, ENTRANCES[SHOP].own_interior)
    assert shuffled.found == {hole.name: WELL_DROP, door.name: SHOP}


def test_an_interior_behind_one_entrance_only_is_taken_from_the_entrance_it_was_recorded_for_before():
    shuffled = shuffled_overworld()
    shuffled.record(WELL_CAVE, SHOP)
    shuffled.record("Blinds Hideout", SHOP)
    assert shuffled.found == {"Blinds Hideout": SHOP}
    # A fairy fountain is behind several entrances, and so is anything recorded by its kind only
    shuffled.record(WELL_CAVE, "Fairy Fountain")
    shuffled.record(SHOP, "Fairy Fountain")
    shuffled.record("Chicken House", "Dark room")
    shuffled.record("Library", "Dark room")
    assert shuffled.found == {"Blinds Hideout": SHOP, WELL_CAVE: "Fairy Fountain", SHOP: "Fairy Fountain", "Chicken House": "Dark room", "Library": "Dark room"}
    with pytest.raises(ValueError):
        shuffled.record(SHOP, "No Such Cave")


def test_the_icon_above_a_dungeons_entrance_shows_and_sets_its_medallion():
    tracker = new_tracker(picks=["Ether", None, "Bombos"])
    model = tracker.overworld.model
    mire, turtle_rock = overworld.MEDALLION_SPOTS
    # The icon is clear of the entrance's marker, and the mouse finds it there
    x, y = overworld.spot_picture_point(mire)
    entrance_x, entrance_y = overworld.spot_picture_point(ENTRANCES["Misery Mire"])
    assert x == entrance_x and abs(y - entrance_y) > overworld.MEDALLION_SIDE / 2
    assert overworld.spot_at(model, *overworld.fit(VIEW).view_point(x, y), VIEW) == mire

    def pictures():
        return [icon.picture.name for icon in overworld.map_icons(model, None)]

    unknown = UNKNOWN_MEDALLION_PICTURE
    assert pictures() == [unknown, unknown] and overworld.status_text(model, mire) == "Misery Mire medallion: Unknown"
    asyncio.run(tracker.overworld.click(mire))
    assert model.medallions == {"Misery Mire": "Ether"} and pictures() == ["Ether", unknown]
    # It is kept with the map, and is not a setting
    assert tracker.tracker_data()[overworld.TAB]["medallions"] == {"Misery Mire": "Ether"} and "mire_medallion" not in tracker.settings
    # The menu has each medallion's picture beside its name
    assert tracker.ui.menu_pictures == {"Unknown": unknown, "Bombos": "Bombos", "Ether": "Ether", "Quake": "Quake"}
    assert all(picture_file(picture).exists() for picture in tracker.ui.menu_pictures.values())
    assert overworld.status_text(model, mire) == "Misery Mire medallion: Ether"
    # Closing the menu changes nothing, and a right click sets the medallion back to unknown
    asyncio.run(tracker.overworld.click(mire))
    assert model.medallions == {"Misery Mire": "Ether"}
    # A file of an older version has the medallions among the seed's settings
    old_file = tracker.tracker_data()
    del old_file[overworld.TAB]["medallions"]
    old_file["seed"] |= {"mire_medallion": "unknown", "turtle_rock_medallion": "Quake"}
    tracker.load_data(old_file)
    assert model.medallions == {"Turtle Rock": "Quake"}
    asyncio.run(tracker.overworld.right_click(turtle_rock))
    assert model.medallions == {} and pictures() == [unknown, unknown]
    # A medallion is gone with the map
    asyncio.run(tracker.overworld.click(mire))
    tracker._clear_map()
    assert model.medallions == {} and model.found == {}


def test_a_click_in_the_items_panel_steps_how_many_crystals_a_goal_takes():
    tracker = new_tracker()
    model = tracker.overworld.model
    assert crystal_goal_tip("Ganon", model.crystals_needed.get("Ganon")) == "Ganon: crystals not known"
    tracker.overworld.click_crystals_needed("Ganon", 1)
    tracker.overworld.click_crystals_needed("Ganons Tower", -1)
    assert model.crystals_needed == {"Ganon": 0, "Ganons Tower": 7}
    assert crystal_goal_tip("Ganons Tower", 7) == "Ganon's Tower: 7 crystals"
    # They are kept with the map
    other = new_tracker()
    other.load_data(yaml.safe_load(tracker.tracker_file()))
    assert other.overworld.model.crystals_needed == model.crystals_needed
    tracker.overworld.click_crystals_needed("Ganon", -1)
    assert model.crystals_needed == {"Ganons Tower": 7}
    # A file of an older version has the tower's number among the seed's settings
    old_file = tracker.tracker_data()
    del old_file[overworld.TAB]["crystals_needed"]
    old_file["seed"]["crystals_gt"] = "3"
    tracker.load_data(old_file)
    assert model.crystals_needed == {"Ganons Tower": 3}
    # They are gone with the map, and the items panel is drawn again without them
    drawn = []
    tracker.ui.held_changed = lambda: drawn.append(dict(model.crystals_needed))
    tracker._clear_map()
    assert model.crystals_needed == {} and drawn[-1] == {}


def test_an_entrance_found_to_be_a_dark_room_has_a_lamp_in_a_circle_that_says_whether_the_player_has_one():
    model = new_overworld()
    model.record(SHOP, "Dark room")

    def lamp(under_mouse=None):
        (icon,) = [icon for icon in overworld.map_icons(model, under_mouse) if icon.picture.name == "Lamp"]
        assert icon.disc is not None
        return icon, icon.disc

    # The lamp is in place of the entrance's marker, and its picture is inside the circle
    icon, circle = lamp()
    assert (icon.x, icon.y) == overworld.spot_picture_point(ENTRANCES[SHOP])
    assert SHOP not in [marker.entrance for marker in overworld.markers(model, None)]
    assert circle.radius > icon.side / 2 and circle.edge == style.BLOCKED
    model.progress.items |= {"Lamp"}
    assert lamp()[1].edge == style.DOOR_OPEN
    # Both are larger while the mouse is over the entrance
    icon_under_mouse, circle_under_mouse = lamp(ENTRANCES[SHOP])
    assert icon_under_mouse.side > icon.side and circle_under_mouse.radius > circle.radius
    # A medallion has no circle
    assert [icon.disc for icon in overworld.map_icons(model, None) if icon.picture.name != "Lamp"] == [None, None]


def test_a_click_on_an_entrance_records_what_is_picked_for_it():
    tracker = new_tracker(picks=["Dark room", None, CLEAR])
    # Without entrance shuffle there is nothing to pick
    asyncio.run(tracker.overworld.click(ENTRANCES[SHOP]))
    assert tracker.ui.offered == []
    tracker.set_option("entrance_shuffle", "crossed")
    asyncio.run(tracker.overworld.click(ENTRANCES[SHOP]))
    assert tracker.overworld.model.found == {SHOP: "Dark room"}
    # Closing the picker changes nothing
    asyncio.run(tracker.overworld.click(ENTRANCES[SHOP]))
    assert tracker.overworld.model.found == {SHOP: "Dark room"} and tracker.ui.offered == ["interior", "interior"]
    # The picker's Clear button clears what is recorded
    asyncio.run(tracker.overworld.click(ENTRANCES[SHOP]))
    assert tracker.overworld.model.found == {}


def test_the_picker_offers_a_door_every_interior_walked_into_and_a_hole_every_interior_fallen_into():
    for_door, for_hole = interior_choices(is_hole=False), interior_choices(is_hole=True)
    for offered in (for_door, for_hole):
        for grid in (offered.dungeons, offered.kinds, *(pictured_grid.choices for pictured_grid in offered.pictured)):
            assert len({(choice.row, choice.column) for choice in grid}) == len(grid)  # no two buttons in one place
    offered_to_door = [choice.leads_to for choice in for_door.all()]
    offered_to_hole = [choice.leads_to for choice in for_hole.all()]
    assert sorted(offered_to_door + offered_to_hole) == sorted([*INTERIOR_NAMES.values(), *overworld.KINDS])
    assert [choice.leads_to for choice in for_door.kinds] == list(overworld.KINDS) and not for_hole.kinds
    assert {INTERIOR_NAMES[interior] for interior in overworld.HOLE_INTERIORS} == set(offered_to_hole)
    # Each cave and house has a picture of its room, which is inside its supertile's picture
    pictured = {choice.leads_to for offered in (for_door, for_hole) for grid in offered.pictured for choice in grid.choices}
    assert pictured == set(pictures.INTERIOR_ROOMS)
    # They are in a grid for the houses, one for the caves and one for the rooms drawn with a dungeon's tiles
    assert [grid.heading for grid in for_door.pictured] == ["Indoors", "Caves", "Other"]
    houses, caves, others = ([choice.leads_to for choice in grid.choices] for grid in for_door.pictured)
    assert {"Links House", "Kakariko Shop", "Blacksmiths Hut"} <= set(houses) and {"Spiral Cave", "Cave Shop"} <= set(caves) and {"Dam", "Blinds Hideout"} <= set(others)
    assert houses == sorted(houses) and [grid.heading for grid in for_hole.pictured] == ["Caves", "Other"]  # no hole leads to a house
    for _room, (left, top, right, bottom) in pictures.INTERIOR_ROOMS.values():
        assert 0 <= left < right <= SUPERTILE and 0 <= top < bottom <= SUPERTILE
    # A way into a dungeon is offered by the text players name it by
    texts = {choice.leads_to: choice.text for choice in (*for_door.dungeons, *for_hole.dungeons)}
    assert texts["Hyrule Castle Entrance (East)"] == "HC\nE" and texts["Sanctuary Grave"] == "HC\n▼"
    assert texts["Dark Death Mountain Ledge (West)"] == "TR\nW"


def test_the_spot_at_a_point_of_the_view_is_the_entrance_or_check_drawn_there():
    shuffled = shuffled_overworld()
    spots = [ENTRANCES[name] for name in (SHOP, "Pyramid Hole", "Paradox Cave (Bottom)", "Hookshot Fairy")] + [CHECKS["Maze Race"], CHECKS["Catfish"]]
    for spot in spots:
        assert overworld.spot_at(shuffled, *view_point_of(spot), VIEW) == spot
    # The reach of a click grows with the picture, which VIEW draws at twice its size
    x, y = view_point_of(ENTRANCES["Hookshot Fairy"])
    assert overworld.spot_at(shuffled, x, y + overworld.CLICK_REACH * 2 - 1, VIEW) == ENTRANCES["Hookshot Fairy"]
    assert overworld.spot_at(shuffled, x, y + overworld.CLICK_REACH * 2 + 1, VIEW) is None
    x, y = view_point_of(ENTRANCES[SHOP])
    # The light world is the left half of the picture and the dark world the right half
    assert x < VIEW.width / 2 < view_point_of(ENTRANCES["Pyramid Hole"])[0]


def test_the_picture_is_fitted_clear_of_the_panels_over_the_views_corners():
    def covers(left, top, right, bottom, fitted):
        """Whether the rectangle overlaps the picture."""
        picture_right, picture_bottom = fitted.view_point(overworld.PICTURE_WIDTH, overworld.PICTURE_HEIGHT)
        return left < picture_right and fitted.left < right and top < picture_bottom and fitted.top < bottom

    for width, height in ((1900, 950), (1100, 1100), (700, 300)):
        view = View(width, height, top_panel_width=200, top_panel_height=30, bottom_panel_width=290, bottom_panel_height=260)
        fitted = overworld.fit(view)
        assert fitted.scale > 0 and fitted.left >= 0 and fitted.top >= 0
        assert not covers(width - 200, 0, width, 30, fitted)
        assert not covers(width - 290, height - 260, width, height, fitted)
    # With no panels the picture and the margin around it fill the view's height, and are centred across it
    margin = overworld.FIT_MARGIN
    scale = VIEW.height / (overworld.PICTURE_HEIGHT + 2 * margin)
    fitted = overworld.fit(VIEW)
    assert (fitted.scale, fitted.left, fitted.top) == pytest.approx((scale, (VIEW.width - overworld.PICTURE_WIDTH * scale) / 2, margin * scale))


def test_a_line_joins_the_entrances_found_to_lead_into_the_same_cave():
    shuffled = shuffled_overworld()
    # One end of a cave, and a house that is not part of one
    shuffled.record(SHOP, "Old Man Cave (West)")
    shuffled.record("Blinds Hideout", "Chicken House")
    assert overworld.cave_lines(shuffled, None) == []
    # The cave's other end, and a hole: the door out of where it lands is found with it
    shuffled.record("Library", "Old Man Cave (East)")
    shuffled.record("Pyramid Hole", WELL_DROP)
    assert shuffled.found["Pyramid Entrance"] == WELL_CAVE
    def lines_by_ends():
        """(the entrance a line starts at, the entrance it ends at) -> the line."""
        entrance_at = {overworld.spot_picture_point(entrance): entrance.name for entrance in ENTRANCES.values()}
        drawn = overworld.cave_lines(shuffled, None)
        return {(entrance_at.get((line.x, line.y), MIDDLE), entrance_at.get((line.other_x, line.other_y), MIDDLE)): line for line in drawn}

    # Both caves can only be walked through one way: from the west end down off a ledge to the east end, and from
    # where the hole lands out by the door. Their lines start where the player goes in
    lines = lines_by_ends()
    assert lines.keys() == {(SHOP, "Library"), ("Pyramid Hole", "Pyramid Entrance")}
    assert lines[SHOP, "Library"].colour != lines["Pyramid Hole", "Pyramid Entrance"].colour
    for line in lines.values():
        # The chevrons along the line point at the end the player comes out by, and each is further along than the last
        assert line.chevrons
        for back_corner, point, other_back_corner in line.chevrons:
            for corner in (back_corner, other_back_corner):
                assert math.dist(corner, (line.other_x, line.other_y)) > math.dist(point, (line.other_x, line.other_y))
        distances_left = [math.dist(point, (line.other_x, line.other_y)) for _back_corner, point, _other_back_corner in line.chevrons]
        assert distances_left == sorted(distances_left, reverse=True)
    # A cave with three entrances that can be walked through every way has a line from each to the point in the
    # middle of them, and no chevrons
    paradox_entrances = ("Chicken House", "Bush Covered House", "Light World Bomb Hut")
    for entrance, end in zip(paradox_entrances, ("Top", "Middle", "Bottom")):
        shuffled.record(entrance, f"Paradox Cave ({end})")
    paradox_lines = {ends: line for ends, line in lines_by_ends().items() if ends not in lines}
    assert paradox_lines.keys() == {(entrance, MIDDLE) for entrance in paradox_entrances}
    assert not any(line.chevrons for line in paradox_lines.values())
    markers = [overworld.spot_picture_point(ENTRANCES[entrance]) for entrance in paradox_entrances]
    middle = (sum(x for x, _y in markers) / 3, sum(y for _x, y in markers) / 3)
    assert all((line.other_x, line.other_y) == pytest.approx(middle) for line in paradox_lines.values())
    # Two entrances of a cave have no line if the player cannot walk from either to the other: both of these drop
    # down to a third
    shuffled.record("Tavern North", "Spectacle Rock Cave Peak")
    shuffled.record("Snitch Lady (East)", "Spectacle Rock Cave")
    assert len(lines_by_ends()) == 5
    # With the third found, each of the two has a line to the middle, and the middle has one to the third: all one way
    shuffled.record("Snitch Lady (West)", "Spectacle Rock Cave (Bottom)")
    spectacle_lines = {ends: line for ends, line in lines_by_ends().items() if ends not in lines and ends not in paradox_lines}
    assert spectacle_lines.keys() == {("Tavern North", MIDDLE), ("Snitch Lady (East)", MIDDLE), (MIDDLE, "Snitch Lady (West)")}
    assert all(line.chevrons for line in spectacle_lines.values())


def test_the_entrances_a_dungeons_map_joins_have_lines_between_them(tracker):
    tracker.set_option("entrance_shuffle", "crossed")
    model = tracker.overworld.model
    # Desert Palace's map has nothing linked yet, so it leads from none of its entrances to another
    for entrance, interior in ((SHOP, "Desert Palace Entrance (West)"), ("Library", "Desert Palace Entrance (South)"), ("Sanctuary", "Desert Palace Entrance (East)")):
        model.record(entrance, interior)
    assert overworld.cave_lines(model, None) == []
    # With the dungeon's rooms on its map, as the original game has them, the three are joined
    seed = seed_map.decode(a_rom(VANILLA, default_one_way_connections))
    desert = tracker.maps["Desert_Palace"].model
    desert.show_seed(seed.links(decoupled=False), {name: door for name, door in seed.entrances.items() if name in dungeon_lobbies[desert.tab_world]})
    lines = overworld.cave_lines(model, None)
    ends = {overworld.spot_picture_point(ENTRANCES[entrance]) for entrance in (SHOP, "Library", "Sanctuary")}
    assert {(line.x, line.y) for line in lines} == ends and len({(line.other_x, line.other_y) for line in lines}) == 1


def test_the_line_between_two_entrances_close_together_is_curved():
    def distance_between(pair):
        return math.dist(*(overworld.spot_picture_point(entrance) for entrance in pair))

    def control_point_from_its_end(pair):
        shuffled = shuffled_overworld()
        for entrance, interior in zip(pair, ("Elder House (East)", "Elder House (West)")):
            shuffled.record(entrance.name, interior)
        (line,) = overworld.cave_lines(shuffled, None)
        return math.dist((line.control_x, line.control_y), (line.x, line.y))

    pairs = sorted(itertools.combinations(ENTRANCES.values(), 2), key=distance_between)
    assert control_point_from_its_end(pairs[0]) > 0
    assert control_point_from_its_end(pairs[-1]) == 0


def test_the_connector_lines_setting_says_which_caves_lines_are_drawn():
    shuffled = shuffled_overworld()
    for entrance, interior in ((SHOP, "Elder House (East)"), ("Library", "Elder House (West)"), ("Sanctuary", "Bumper Cave (Top)"), ("Dam", "Bumper Cave (Bottom)")):
        shuffled.record(entrance, interior)
    assert [line.is_under_mouse for line in overworld.cave_lines(shuffled, None)] == [False, False]
    # The lines of the cave that the entrance under the mouse leads into are marked, to be drawn over the markers
    hot_groups = [group for group in overworld.cave_line_groups(overworld.cave_lines(shuffled, ENTRANCES["Dam"])) if group[0].is_under_mouse]
    ((hot_line,),) = hot_groups
    assert {(hot_line.x, hot_line.y), (hot_line.other_x, hot_line.other_y)} == {overworld.spot_picture_point(ENTRANCES[name]) for name in ("Sanctuary", "Dam")}
    # The markers at both ends of those lines are drawn over them, the one under the mouse last
    raised = [marker.entrance for marker in overworld.markers(shuffled, ENTRANCES["Dam"]) if marker.is_under_mouse]
    assert raised == ["Sanctuary", "Dam"]
    shuffled.settings["cave_lines"] = options.CAVE_LINES_ON_HOVER
    assert overworld.cave_lines(shuffled, None) == []
    # Only the lines of the cave that the entrance under the mouse leads into
    (line,) = overworld.cave_lines(shuffled, ENTRANCES["Library"])
    assert {(line.x, line.y), (line.other_x, line.other_y)} == {overworld.spot_picture_point(ENTRANCES[name]) for name in (SHOP, "Library")}
    # An entrance that leads into no such cave, and a check
    assert overworld.cave_lines(shuffled, ENTRANCES["Kings Grave"]) == overworld.cave_lines(shuffled, CHECKS["Chicken House"]) == []
    shuffled.settings["cave_lines"] = options.CAVE_LINES_NEVER
    assert overworld.cave_lines(shuffled, ENTRANCES["Library"]) == []


def test_an_entrance_found_has_another_colour_while_there_is_something_inside():
    shuffled = shuffled_overworld()
    # A fairy, a house with one check, and one end of a cave
    for entrance, interior in ((SHOP, "Fairy Fountain"), ("Library", "Chicken House"), ("Sanctuary", "Elder House (East)")):
        shuffled.record(entrance, interior)

    def fill(entrance):
        return next(marker.look.fill for marker in overworld.markers(shuffled, None) if marker.entrance == entrance)

    assert fill(SHOP) == style.DOOR_LINKED
    assert fill("Library") == fill("Sanctuary") == style.ENTRANCE_WITH_SOMETHING_INSIDE
    # An entrance that is not found keeps its own colour
    assert fill("Kings Grave") not in (style.DOOR_LINKED, style.ENTRANCE_WITH_SOMETHING_INSIDE)
    shuffled.progress.collected.add("Chicken House")
    assert fill("Library") == style.DOOR_LINKED
    # The shop the big bomb is bought in is of use with no check inside
    shuffled.record("Library", "Big Bomb Shop")
    assert fill("Library") == style.ENTRANCE_WITH_SOMETHING_INSIDE


def test_the_markers_and_the_status_line_show_what_is_known():
    shuffled = shuffled_overworld()
    shuffled.record(SHOP, WELL_CAVE)
    looks = {marker.entrance: marker.look for marker in overworld.markers(shuffled, None)}
    assert looks[SHOP].fill != looks["Blinds Hideout"].fill  # found, not found
    # Not found: one the player can go in by, and one behind a rock they cannot lift
    assert looks["Blinds Hideout"].fill != looks["Kings Grave"].fill
    # A hole's marker is a triangle and a door's is a circle
    assert looks["Pyramid Hole"].corners and not looks[SHOP].corners
    # One found to have something inside has a blocked door's colour while the player cannot get to it. One found to
    # have nothing keeps its own
    def fill_of_the_grave_leading_to(interior):
        shuffled.record("Kings Grave", interior)
        return next(marker.look.fill for marker in overworld.markers(shuffled, None) if marker.entrance == "Kings Grave")

    assert fill_of_the_grave_leading_to("Chicken House") == style.BLOCKED
    assert fill_of_the_grave_leading_to("Fairy") == style.DOOR_LINKED
    shuffled.progress = Progress(items=frozenset({"Titans Mitts", "Pegasus Boots"}))
    assert fill_of_the_grave_leading_to("Chicken House") == style.ENTRANCE_WITH_SOMETHING_INSIDE
    assert overworld.status_text(shuffled, ENTRANCES[SHOP]) == f"{SHOP}: leads to {WELL_CAVE}"
    assert overworld.status_text(shuffled, ENTRANCES["Blinds Hideout"]) == "Blinds Hideout"
    assert overworld.status_text(shuffled, None) == ""


def test_a_check_on_the_overworld_is_collected_by_a_click_and_uncollected_by_a_right_click(tracker):
    maze_race = CHECKS["Maze Race"]
    model = tracker.overworld.model

    def colours_of(check):
        return {square.check: square.colours for square in overworld.check_squares(model, None)}[check.name]

    before = colours_of(maze_race)
    asyncio.run(tracker.overworld.click(maze_race))
    assert tracker.progress.collected == {"Maze Race"}
    assert colours_of(maze_race) != before and colours_of(CHECKS["Catfish"]) == before
    assert overworld.status_text(model, maze_race) == "Maze Race   (collected)"
    asyncio.run(tracker.overworld.right_click(maze_race))
    assert tracker.progress.collected == set()
    # The Checks setting hides the squares, and then the mouse is over none
    tracker.set_option("show_checks", False)
    assert overworld.check_squares(model, None) == []
    assert overworld.spot_at(model, *view_point_of(maze_race), VIEW) is None


def test_the_checks_of_a_cave_are_drawn_in_a_group_above_its_entrance_in_the_original_game():
    hideout = ENTRANCES["Blinds Hideout"]
    in_hideout = [check for check in CHECKS.values() if check.name.startswith("Blind's Hideout")]
    assert len(in_hideout) == 5
    entrance_x, entrance_y = overworld.spot_picture_point(hideout)
    points = [overworld.spot_picture_point(check) for check in in_hideout]
    # The four chests in the room the player comes into are a row of squares that touch, above the entrance and
    # centred on it. The chest behind the wall to bomb is in a row of its own over that one
    side = overworld.CHECK_SIDE
    lower_row = entrance_y - overworld.CHECK_ROW_ABOVE_ENTRANCE
    first_x = entrance_x - 1.5 * side
    assert points == [pytest.approx((first_x + place * side, lower_row)) for place in range(4)] + [pytest.approx((entrance_x, lower_row - side))]
    # Sahasrahla, who gives his item, is in a row over his hut's three chests
    in_hut = {name: overworld.spot_picture_point(CHECKS[name]) for name in ("Sahasrahla", "Sahasrahla's Hut - Middle")}
    assert in_hut["Sahasrahla"] == pytest.approx((in_hut["Sahasrahla's Hut - Middle"][0], in_hut["Sahasrahla's Hut - Middle"][1] - side))
    # Kakariko Well's drop is beside the picture's left edge. Its row is moved to keep every square on the picture
    well_x = sorted(overworld.spot_picture_point(check)[0] for check in CHECKS.values() if check.name.startswith("Kakariko Well"))
    assert len(well_x) == 5 and well_x[0] >= overworld.CHECK_SIDE / 2
    # A cave with more than one entrance has its checks above one of them
    paradox = {(check.x, check.y) for check in CHECKS.values() if check.name.startswith("Paradox Cave")}
    assert paradox == {(ENTRANCES["Paradox Cave (Bottom)"].x, ENTRANCES["Paradox Cave (Bottom)"].y)}
    # A dungeon's checks are on its own tab
    assert not any(name.startswith(("Eastern Palace", "Sanctuary", "Sewers")) for name in CHECKS)


def test_the_map_is_saved_and_loaded_with_the_tracker_file(tracker):
    tracker.set_option("entrance_shuffle", "crossed")
    found = {SHOP: WELL_CAVE, "Blinds Hideout": "Dark room"}
    for entrance, leads_to in found.items():
        tracker.overworld.model.record(entrance, leads_to)
    saved = tracker.tracker_file()
    assert yaml.safe_load(saved)[overworld.TAB] == {"found": found, "icons": {}, "medallions": {}, "crystals_needed": {}}

    other = new_tracker()
    other.load_data(yaml.safe_load(saved))
    assert other.settings["entrance_shuffle"] == "crossed"
    assert other.overworld.model.found == found
    # A file from when a dark room was named a dark cave
    other.load_data({overworld.TAB: {"found": {SHOP: "Dark cave"}}})
    assert other.overworld.model.found == {SHOP: "Dark room"}
    # A file from before the overworld was tracked has nothing of it
    other.load_data({})
    assert other.overworld.model.found == {}


def test_a_file_naming_an_entrance_that_does_not_exist_is_not_loaded(tracker):
    tracker.set_option("entrance_shuffle", "crossed")
    tracker.overworld.model.record(SHOP, WELL_CAVE)
    with pytest.raises(ValueError):
        tracker.load_data({overworld.TAB: {"found": {"No Such Cave": WELL_CAVE}}})
    assert tracker.overworld.model.found == {SHOP: WELL_CAVE}


def test_a_right_click_on_an_entrance_picks_its_icon_and_the_pickers_clear_button_takes_it_off():
    tracker = new_tracker(picks=["Hammer", "Skull", CLEAR, None])
    model = tracker.overworld.model
    # Without entrance shuffle there is nothing to mark
    asyncio.run(tracker.overworld.right_click(ENTRANCES[SHOP]))
    assert tracker.ui.offered == []
    tracker.set_option("entrance_shuffle", "crossed")
    model.record(SHOP, WELL_CAVE)
    asyncio.run(tracker.overworld.right_click(ENTRANCES[SHOP]))
    assert (model.found, model.icons) == ({SHOP: WELL_CAVE}, {SHOP: "Hammer"})
    asyncio.run(tracker.overworld.right_click(ENTRANCES[SHOP]))
    assert model.icons == {SHOP: "Skull"}
    asyncio.run(tracker.overworld.right_click(ENTRANCES[SHOP]))
    assert (model.found, model.icons, tracker.ui.offered) == ({SHOP: WELL_CAVE}, {}, ["entrance icon"] * 3)
    # Closing the picker changes nothing
    asyncio.run(tracker.overworld.right_click(ENTRANCES[SHOP]))
    assert (model.found, model.icons) == ({SHOP: WELL_CAVE}, {})


def outside(entrance):
    """What the tracker reads with the player on the overworld, just outside an entrance."""
    player = standing_at(entrance)

    def little_endian(pixels):
        return round(pixels).to_bytes(2, "little").hex()

    position = {"link_x": little_endian(player.x), "link_y": little_endian(player.y), "overworld_area": "40" if player.in_dark_world else "00"}
    return reading((0, 0), 0, 0, indoors=False, dungeon="ff") | {"gamemode": "09"} | position


def inside(interior, room=0):
    """What the tracker reads with the player in a room of a cave or a house, having come in to this interior."""
    return reading((0, 0), 100, 100, dungeon="ff", entrance=f"{interior:02x}", room=room)


def test_walking_in_from_the_overworld_records_the_interior_the_game_names(tracker, monkeypatch):
    tracker.set_option("entrance_shuffle", "crossed")
    well_interior = ENTRANCES[WELL_CAVE].own_interior
    seen_outside = []
    steps = [
        ("outside", outside(SHOP)),
        ("at the door", outside(SHOP)),
        # The screen closing in on the door is not a mode the player walks about in
        (None, outside(SHOP) | {"gamemode": "0f"}),
        ("inside", inside(well_interior)),
        ("still inside", inside(well_interior)),
    ]
    play(tracker, monkeypatch, steps, outside_first=False, before_reading=lambda: seen_outside.append(tracker.overworld.model.player))
    assert tracker.overworld.model.found == {SHOP: WELL_CAVE}
    assert standing_at(SHOP) in seen_outside
    assert tracker.overworld.model.player is None


def test_coming_back_inside_after_saving_and_quitting_records_nothing(tracker, monkeypatch):
    tracker.set_option("entrance_shuffle", "crossed")
    steps = [
        (None, outside(SHOP)),
        (None, outside(SHOP) | {"gamemode": "17"}),
        (None, inside(ENTRANCES["Links House"].own_interior)),
    ]
    play(tracker, monkeypatch, steps, outside_first=False)
    assert tracker.overworld.model.found == {}


def test_walking_out_of_a_dungeon_records_the_entrance_the_player_comes_out_at(tracker, monkeypatch):
    tracker.set_option("entrance_shuffle", "crossed")
    lobby_door = ORIGINAL_LOBBIES["Palace of Darkness"]
    (entry,) = [entry for entry in door_coordinates[DOORS[lobby_door].tile] if entry["name"] == lobby_door]
    at_the_lobby_door = reading(DOORS[lobby_door].tile, entry["x"], entry["y"], layer=doors_data[lobby_door][2])
    # Tracking starts with the player in the dungeon, as after starting the game inside one: no entrance was walked in by
    steps = [(None, at_the_lobby_door), (None, at_the_lobby_door), (None, outside(SHOP)), (None, outside(SHOP))]
    play(tracker, monkeypatch, steps, outside_first=False)
    assert tracker.overworld.model.found == {SHOP: overworld.DUNGEON_WAYS_IN["Palace of Darkness"]}


def test_walking_out_of_a_cave_records_the_entrance_the_player_comes_out_at(tracker, monkeypatch):
    tracker.set_option("entrance_shuffle", "crossed")
    # The elder's house has a door at each end, in two rooms. In by the west door and out by the east one
    west, east = "Elder House (West)", "Elder House (East)"
    west_room, east_room = 0xF2, 0xF3
    came_in_to = ENTRANCES[west].own_interior
    steps = [
        (None, outside(SHOP)),
        (None, inside(came_in_to, west_room)),
        (None, inside(came_in_to, east_room)),
        (None, outside(WELL_CAVE)),
        (None, outside(WELL_CAVE)),
    ]
    play(tracker, monkeypatch, steps, outside_first=False)
    assert tracker.overworld.model.found == {SHOP: west, WELL_CAVE: east}


def test_nothing_is_recorded_from_the_game_with_autotrack_entrances_off():
    shuffled = shuffled_overworld()
    shuffled.settings["track_entrances"] = False
    assert not shuffled.entered(standing_at(SHOP), ENTRANCES[WELL_CAVE].own_interior)
    assert not shuffled.came_out_of_room(standing_at(SHOP), 0xF2)
    assert not shuffled.came_out_of_dungeon(standing_at(SHOP), "Palace of Darkness")
    assert shuffled.found == {}
    # An entrance can still be set by hand
    assert shuffled.record(SHOP, WELL_CAVE)


def test_falling_down_a_hole_in_the_dark_world_records_the_interior_the_game_names(tracker, monkeypatch):
    tracker.set_option("entrance_shuffle", "crossed")
    well_drop_interior = ENTRANCES[WELL_DROP].own_interior
    play(tracker, monkeypatch, [(None, outside("Pyramid Hole")), (None, inside(well_drop_interior))], outside_first=False)
    # The seed's type keeps a hole and the door of its cave together, so the door is found with it
    assert tracker.overworld.model.found == {"Pyramid Hole": WELL_DROP, "Pyramid Entrance": WELL_CAVE}


def test_the_desktop_tab_passes_the_mouse_to_the_marker_under_it(window, app, monkeypatch):
    window.tracker.set_option("entrance_shuffle", "crossed")
    window.select_tab(overworld.TAB)
    app.processEvents()
    page = window.overworld_page
    assert window.tracker.shown == overworld.TAB

    def page_point_of(entrance):
        x, y = view_point_of(ENTRANCES[entrance], page.view())
        return QPoint(round(x), round(y))

    QTest.mouseMove(page, page_point_of(SHOP))
    app.processEvents()
    assert window.status.text() == SHOP
    # The picker is not opened: it would wait for a click
    picked_for = []

    async def pick_interior(entrance):
        picked_for.append(entrance)
        return WELL_CAVE

    monkeypatch.setattr(window, "pick_interior", pick_interior)
    QTest.mouseClick(page, Qt.MouseButton.LeftButton, pos=page_point_of(SHOP))
    assert picked_for == [SHOP] and window.tracker.overworld.model.found == {SHOP: WELL_CAVE}
    assert window.status.text() == f"{SHOP}: leads to {WELL_CAVE}"


def test_the_desktop_picker_has_a_button_for_each_choice(window):
    for entrance in (SHOP, "Pyramid Hole"):
        offered = interior_choices(ENTRANCES[entrance].is_hole)
        picker = InteriorPicker(window, window.assets, entrance)
        buttons = {button.objectName(): button for button in picker.findChildren(QToolButton)}
        assert set(buttons) == {choice.leads_to for choice in offered.all()} | {CLEAR}
        # A cave or a house has a picture, which its name is drawn on
        first_pictured = offered.pictured[0].choices[0].leads_to
        assert not buttons[first_pictured].text() and not buttons[first_pictured].icon().isNull()
        # Each grid of pictures has its heading
        assert [label.text() for label in picker.findChildren(QLabel)] == [grid.heading for grid in offered.pictured]
        buttons[first_pictured].click()
        assert picker.choice == first_pictured

    # An interior that an entrance has been found to lead to is darkened, and can be picked
    castle_east, castle_west = "Hyrule Castle Entrance (East)", "Hyrule Castle Entrance (West)"
    model = window.tracker.overworld.model
    model.settings["entrance_shuffle"] = "crossed"
    model.record("Lumberjack House", "Fairy")
    model.record(SHOP, WELL_CAVE)
    model.record("Brewery", castle_east)
    assert model.interiors_found() == {WELL_CAVE, castle_east}

    def buttons_of(already_found):
        picker = InteriorPicker(window, window.assets, "Lumberjack House", already_found)
        return picker, {button.objectName(): button for button in picker.findChildren(QToolButton)}

    def text_colour(button):
        return button.palette().color(QPalette.ColorGroup.Active, QPalette.ColorRole.ButtonText)

    def picture(button):
        return button.icon().pixmap(button.iconSize()).toImage()

    picker, buttons = buttons_of(model.interiors_found())
    _plain_picker, plain_buttons = buttons_of(())
    # A way into a dungeon has a disabled button's text colour
    assert text_colour(buttons[castle_east]) == picker.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText)
    assert text_colour(buttons[castle_east]) != text_colour(buttons[castle_west])
    # A cave has a darker picture
    assert picture(buttons[WELL_CAVE]) != picture(plain_buttons[WELL_CAVE])
    assert picture(buttons["Blinds Hideout"]) == picture(plain_buttons["Blinds Hideout"])
    buttons[WELL_CAVE].click()
    assert picker.choice == WELL_CAVE


def got_to(model):
    """(the entrances the player can go in by, the checks they can collect)."""
    reached = model.reached()
    return {name for name in ENTRANCES if name in reached.exits}, {name for name in CHECKS if name in reached.locations}


def test_what_the_player_can_get_to_goes_by_the_items_they_hold():
    entrances, checks = got_to(new_overworld(entrance_shuffle="vanilla"))
    assert "Link's House" in checks and "Kakariko Well Cave" in entrances
    # The king's grave is behind a dark rock, and opens to a dash
    assert "Kings Grave" not in entrances and "King's Tomb" not in checks
    entrances, checks = got_to(new_overworld(entrance_shuffle="vanilla", items={"Pegasus Boots", "Power Glove", "Titans Mitts"}))
    assert "Kings Grave" in entrances and "King's Tomb" in checks
    # Agahnim's defeat, read from the game, opens the gate in front of the castle
    assert "Pyramid" in got_to(new_overworld(entrance_shuffle="vanilla", items={BEAT_AGAHNIM}))[1]


def test_starting_in_the_sanctuary_leads_out_by_its_door_unless_the_lobbies_are_shuffled():
    # With entrance shuffle and nothing found, no entrance outside leads to the sanctuary
    ways_in = new_overworld().dungeon_ways_in_reached()
    assert ways_in[MIRROR_ROUTE_ENTRANCE] and ways_in["Sanctuary"]
    with_lobbies_shuffled = new_overworld()
    with_lobbies_shuffled.settings["lobby_shuffle"] = True
    ways_in = with_lobbies_shuffled.dungeon_ways_in_reached()
    assert ways_in[MIRROR_ROUTE_ENTRANCE] and "Sanctuary" not in ways_in
    # A standard seed does not start there until Zelda is delivered
    assert not new_overworld(mode="standard").dungeon_ways_in_reached()[MIRROR_ROUTE_ENTRANCE]


def test_what_opens_a_dungeon_goes_by_the_seeds_settings():
    everything = READABLE | {BEAT_AGAHNIM}

    def entrances(items, medallions=None, **settings):
        model = new_overworld(entrance_shuffle="vanilla", items=items)
        model.settings |= settings
        model.medallions = medallions or {}
        return got_to(model)[0]

    # A medallion that is not known takes all three
    assert "Misery Mire" in entrances(everything)
    assert "Misery Mire" not in entrances(everything - {"Quake"})
    assert "Misery Mire" in entrances(everything - {"Quake"}, {"Misery Mire": "Ether"})
    assert "Misery Mire" not in entrances(everything - {"Ether"}, {"Misery Mire": "Ether"})
    assert "Turtle Rock" in entrances(everything - {"Ether", "Bombos"}, {"Turtle Rock": "Quake"})
    assert "Turtle Rock" not in entrances(everything - {"Quake"}, {"Turtle Rock": "Quake"})

    def tower_opens(crystals, crystals_needed):
        model = new_overworld(entrance_shuffle="vanilla", items=everything | crystals)
        model.crystals_needed = crystals_needed
        return "Ganons Tower" in got_to(model)[0]

    # A number of crystals that is not known takes all seven
    assert not tower_opens(overworld.CRYSTALS - {"Crystal 4"}, {}) and tower_opens(overworld.CRYSTALS, {})
    assert not tower_opens({"Crystal 1", "Crystal 5"}, {"Ganons Tower": 3})
    assert tower_opens({"Crystal 1", "Crystal 5", "Crystal 7"}, {"Ganons Tower": 3})
    assert tower_opens(set(), {"Ganons Tower": 0})

    assert "Pyramid Hole" not in entrances(everything)
    assert "Pyramid Hole" in entrances(everything, open_pyramid=True)


def test_what_is_done_in_a_dungeon_counts_outside_it(tracker):
    tower = tracker.maps["Castle_Tower"].model
    tracker.set_held(frozenset({"Fighter Sword"}), {})
    assert "Pyramid" not in tracker.overworld.model.reached().locations
    # Agahnim's room, marked as a place the player can get to
    tower.add_tile(DOORS["Tower Agahnim 1 SW"].tile, has_been_lit=True)
    tower.add_lobby_door("Tower Agahnim 1 SW", REACHABLE)
    tower.update()
    assert "Pyramid" in tracker.overworld.model.reached().locations


def count_lines(model):
    """The lines of the map's counts as drawn: (the text, its picture) of each."""
    texts, pictures = overworld.map_counts(model), overworld.map_count_pictures(model)
    return [(count.text, icon.picture.name) for count, icon in zip(texts, pictures, strict=True)]


def test_a_dungeons_counts_are_drawn_as_a_line_for_its_checks_and_one_for_its_open_doors():
    model = new_overworld()
    model.dungeon_check_counts = lambda: {"Desert_Palace": CheckCounts(1, 2, 3, 4), "Eastern_Palace": CheckCounts(0, 1, 0, 0)}
    # The palace with no open door has no second line
    assert count_lines(model) == [("1/2/3", CHEST_PICTURE), ("4", DOOR_PICTURE), ("0/1/0", CHEST_PICTURE)]
    model.settings["show_checks"] = False
    assert count_lines(model) == []


def test_a_line_of_counts_is_centred_with_its_picture_and_level_with_it():
    model = new_overworld()
    model.dungeon_check_counts = lambda: {"Desert_Palace": CheckCounts(1, 2, 13, 4), "Castle_Tower": CheckCounts(0, 0, 5, 6)}
    counts, icons = overworld.map_counts(model), overworld.map_count_pictures(model)
    dungeon_of_each_line = ["Desert_Palace", "Desert_Palace", "Castle_Tower", "Castle_Tower"]
    for count, icon, dungeon in zip(counts, icons, dungeon_of_each_line, strict=True):
        text_width = count.height * overworld.CHARACTER_WIDTH * len(count.text)
        digits_middle = count.y - count.height * overworld.DIGIT_HEIGHT / 2
        assert digits_middle == pytest.approx(icon.y), count.text
        left, right = icon.x - icon.side / 2, count.x + text_width / 2
        entrance, right_of_entrance, _below_entrance = overworld.DUNGEON_COUNT_PLACES[dungeon]
        assert (left + right) / 2 == pytest.approx(overworld.spot_picture_point(ENTRANCES[entrance])[0] + right_of_entrance), count.text
    # The lines go down from the position below an entrance, and up from the one above the tower's
    desert_y = overworld.spot_picture_point(ENTRANCES["Desert Palace Entrance (South)"])[1]
    tower_y = overworld.spot_picture_point(ENTRANCES["Agahnims Tower"])[1]
    assert desert_y < icons[0].y < icons[1].y
    assert icons[2].y < icons[3].y < tower_y


def test_an_entrance_found_to_lead_to_a_cave_with_an_enemy_left_has_a_chest_and_its_box_counts_them(tracker):
    model = tracker.overworld.model
    # None while no setting makes a check of a pot or of an enemy
    assert model.checks_left_inside("Mimic Cave") == ["Mimic Cave"]
    tracker.set_option("enemy_drop_mode", "underworld")
    assert len(model.checks_left_inside("Mimic Cave")) == 5
    # The chest is there with or without a check left
    tracker.set_option("entrance_shuffle", "crossed")
    assert model.record("Kakariko Shop", "Mimic Cave")
    tracker.set_collected("Mimic Cave", True)
    assert {marker.entrance: marker.icon for marker in overworld.markers(model, None)}["Kakariko Shop"] is not None
    # The box of what that entrance leads to has the cave's counts under the name, inside it
    preview = overworld.interior_preview(model, ENTRANCES["Kakariko Shop"])
    assert preview is not None
    assert [count.text for count in preview.counts] == ["4"] and [icon.picture.name for icon in preview.count_pictures] == ["Skull"]
    assert preview.name_lines[-1].y < preview.counts[0].y < preview.top + preview.height


def test_an_entrances_chest_is_red_only_while_the_player_can_have_none_of_what_is_inside():
    model = new_overworld()
    model.record(WELL_CAVE, "Chicken House")

    def chest():
        icon = {marker.entrance: marker.icon for marker in overworld.markers(model, None)}[WELL_CAVE]
        return icon and icon.picture.name

    # The chicken house's chest is behind a wall to bomb
    assert chest() == overworld.BLOCKED_CHEST_PICTURE
    # Its pots take nothing
    model.settings["pottery_mode"] = "lottery"
    assert chest() == overworld.CHEST_PICTURE


def test_hide_cleared_icons_leaves_out_collected_checks_and_found_entrances_with_nothing_left_inside():
    model = new_overworld()
    # A shop has no check, the chicken house has one, and the library's cave leads on to another entrance
    model.record(SHOP, "Shop")
    model.record(WELL_CAVE, "Chicken House")
    model.record("Library", "Old Man Cave (West)")
    model.progress.collected.add("Maze Race")

    def drawn():
        entrances = {marker.entrance for marker in overworld.markers(model, None)}
        return entrances, {square.check for square in overworld.check_squares(model, None)}

    entrances, checks = drawn()
    assert {SHOP, WELL_CAVE, "Library"} <= entrances and "Maze Race" in checks
    model.settings["hide_cleared"] = True
    entrances, checks = drawn()
    # An entrance that has not been found stays
    assert SHOP not in entrances and {WELL_CAVE, "Library", "Chicken House"} <= entrances
    assert "Maze Race" not in checks and "Link's House" in checks
    # What is hidden is not under the mouse either
    assert overworld.spot_at(model, *view_point_of(ENTRANCES[SHOP]), VIEW) != ENTRANCES[SHOP]
    # The entrance to the chicken house is cleared once its check is collected
    model.progress.collected |= overworld.CHECKS_BY_INTERIOR["Chicken House"]
    assert WELL_CAVE not in drawn()[0]


def test_an_entrance_found_to_lead_into_a_dungeon_has_the_dungeons_abbreviation_in_a_larger_marker():
    model = new_overworld()

    def way_in_labels(under_mouse):
        return [text for marker in overworld.markers(model, under_mouse) for text in marker.texts]

    assert way_in_labels(None) == []
    model.record(SHOP, "Eastern Palace")
    model.record("Library", "Desert Palace Entrance (West)")
    model.record("Sanctuary", WELL_CAVE)
    labels = way_in_labels(None)
    shop_x, shop_y = overworld.spot_picture_point(ENTRANCES[SHOP])
    library_x, library_y = overworld.spot_picture_point(ENTRANCES["Library"])
    assert sorted((label.x, label.text) for label in labels) == sorted([(shop_x, "EP"), (library_x, "DP"), (library_x, "W")])
    looks = {marker.entrance: marker.look for marker in overworld.markers(model, None)}
    assert looks[SHOP].radius == looks["Library"].radius > looks["Sanctuary"].radius
    # The lines are centred on the entrance, and every corner of every line is inside the circle
    by_entrance = {(shop_x, shop_y): [], (library_x, library_y): []}
    for label in labels:
        by_entrance[next(point for point in by_entrance if point[0] == label.x)].append(label)
    for (x, y), lines in by_entrance.items():
        tops = [line.y - line.height * overworld.DIGIT_HEIGHT for line in lines]
        assert (min(tops) + max(line.y for line in lines)) / 2 == pytest.approx(y)
        for line, top in zip(lines, tops):
            half_width = line.height * overworld.CHARACTER_WIDTH * len(line.text) / 2
            for corner_y in (top, line.y):
                assert math.hypot(half_width, corner_y - y) <= looks[SHOP].radius
    # Under the mouse the circle and its text are larger
    hot_label = next(label for label in way_in_labels(ENTRANCES[SHOP]) if label.text == "EP")
    hot_look = next(marker.look for marker in overworld.markers(model, ENTRANCES[SHOP]) if marker.entrance == SHOP)
    assert hot_label.height > labels[[label.text for label in labels].index("EP")].height and hot_look.radius > looks[SHOP].radius


def test_an_entrance_found_to_lead_to_checks_has_a_chest_until_they_are_collected():
    model = new_overworld()

    def icon_at(entrance):
        (marker,) = [marker for marker in overworld.markers(model, None) if marker.entrance == entrance]
        return marker.icon and marker.icon.picture

    for entrance, interior in ((SHOP, "Chicken House"), ("Library", "Fairy Fountain"), ("Sanctuary", "Eastern Palace")):
        model.record(entrance, interior)
    # Not one with no checks, nor a dungeon, which has its abbreviation
    assert (icon_at("Library"), icon_at("Sanctuary")) == (None, None)
    # The chest is red where the player can have none of the checks: this one is behind a wall that takes a bomb
    assert icon_at(SHOP) == drawing.Picture("item", BLOCKED_CHEST_PICTURE)
    model.record("Bush Covered House", "Blinds Hideout")
    assert icon_at("Bush Covered House") == drawing.Picture("item", CHEST_PICTURE)
    # The icon the entrance is marked with is drawn in place of the chest
    model.mark(SHOP, "Hammer")
    assert icon_at(SHOP) == drawing.Picture("entrance_icon", "Hammer")
    model.unmark(SHOP)
    model.progress.collected.add("Chicken House")
    assert icon_at(SHOP) is None


def test_an_entrance_marked_with_an_icon_has_the_icon_on_its_marker_and_keeps_what_it_leads_to():
    model = new_overworld()
    shop_point = overworld.spot_picture_point(ENTRANCES[SHOP])

    def shop_markers():
        return [marker for marker in overworld.markers(model, None) if marker.entrance == SHOP]

    def shop_icon():
        # The icon is its circle's, so that the two are drawn together
        (marker,) = [marker for marker in shop_markers() if marker.icon is not None]
        assert (marker.icon.x, marker.icon.y) == (marker.x, marker.y)
        return marker.icon

    def marker_points():
        return [(marker.x, marker.y) for marker in shop_markers()]

    (plain_marker,) = shop_markers()
    assert model.mark(SHOP, "Skull")
    assert overworld.status_text(model, ENTRANCES[SHOP]) == f"{SHOP}: marked Skull"
    # The icon is on a larger circle in the marker's colours, at the entrance
    (icon_circle,) = shop_markers()
    assert (icon_circle.look.fill, icon_circle.look.edge) == (plain_marker.look.fill, plain_marker.look.edge)
    assert icon_circle.look.radius > plain_marker.look.radius and marker_points() == [shop_point]
    assert (shop_icon().x, shop_icon().y, shop_icon().picture) == (*shop_point, drawing.Picture("entrance_icon", "Skull"))
    assert model.record(SHOP, WELL_CAVE) and model.mark(SHOP, "Hammer")
    assert (model.found, model.icons) == ({SHOP: WELL_CAVE}, {SHOP: "Hammer"})
    assert shop_icon().picture.name == "Hammer"
    assert overworld.status_text(model, ENTRANCES[SHOP]) == f"{SHOP}: leads to {WELL_CAVE}, marked Hammer"
    # It is on the entrance's one circle whatever the entrance leads to: over a dungeon's abbreviation, and in place
    # of a dark room's lamp
    for leads_to in ("Eastern Palace", overworld.DARK_ROOM):
        model.record(SHOP, leads_to)
        assert marker_points() == [shop_point] and shop_icon().picture.name == "Hammer"
    assert "Lamp" not in {icon.picture.name for icon in overworld.map_icons(model, None)}
    model.record(SHOP, WELL_CAVE)
    restored = new_overworld()
    restored.load(model.save())
    assert (restored.found, restored.icons) == (model.found, model.icons)
    # Taking the icon off and clearing what the entrance leads to each leave the other
    assert model.unmark(SHOP) and not model.unmark(SHOP) and (model.found, model.icons) == ({SHOP: WELL_CAVE}, {})
    assert model.mark(SHOP, "Hammer") and model.forget(SHOP) and not model.forget(SHOP)
    assert (model.found, model.icons) == ({}, {SHOP: "Hammer"})


def test_the_entrance_under_the_mouse_shows_the_interior_it_leads_to():
    model = new_overworld()
    shop, well = ENTRANCES[SHOP], ENTRANCES[WELL_CAVE]
    # Nothing for an entrance that has not been found, nor with the mouse over none
    assert overworld.interior_preview(model, shop) is None
    assert overworld.interior_preview(model, None) is None
    model.record(SHOP, WELL_CAVE)
    preview = overworld.interior_preview(model, shop)
    assert preview is not None
    # A name wider than the picture can be is split in two lines
    name_top, name_bottom = preview.name_lines
    assert (name_top.text, name_bottom.text) == ("Kakariko", "Well Cave") and preview.pictured_interior == WELL_CAVE
    assert preview.width == overworld.INTERIOR_PREVIEW_SIDE + 2 * overworld.INTERIOR_PREVIEW_PADDING
    # A longer one is split only once, where its two lines are most even, and the box is as wide as they need
    model.record(SHOP, "Hyrule Castle Secret Entrance Stairs")
    long_preview = overworld.interior_preview(model, shop)
    assert long_preview is not None
    assert [line.text for line in long_preview.name_lines] == ["Hyrule Castle Secret", "Entrance Stairs"]
    assert long_preview.width > preview.width
    model.record(SHOP, WELL_CAVE)
    # The box is above the marker and within the map's picture, with the room's picture in it and the name under that
    marker_x, marker_y = overworld.spot_picture_point(shop)
    assert 0 <= preview.top < preview.picture_top < preview.picture_top + preview.picture_height < name_top.y < name_bottom.y < preview.top + preview.height < marker_y
    assert 0 <= preview.left <= preview.picture_left and preview.picture_left + preview.picture_width <= preview.left + preview.width <= overworld.PICTURE_WIDTH
    assert max(preview.picture_width, preview.picture_height) == overworld.INTERIOR_PREVIEW_SIDE
    # What has no picture of a room is named alone: a kind, or a way into a dungeon
    model.record(WELL_CAVE, "Fairy")
    preview = overworld.interior_preview(model, well)
    assert preview is not None
    assert [line.text for line in preview.name_lines] == ["Fairy"] and preview.pictured_interior is None and preview.pictured_tile is None
    # An entrance at the top of the map has its preview below it
    at_the_top = min(ENTRANCES.values(), key=lambda entrance: overworld.spot_picture_point(entrance)[1])
    model.record(at_the_top.name, WELL_CAVE)
    preview = overworld.interior_preview(model, at_the_top)
    assert preview is not None
    assert preview.top > overworld.spot_picture_point(at_the_top)[1]


def test_the_preview_of_an_entrance_is_put_where_no_connector_line_crosses_it():
    model = new_overworld()
    # The other end of the cave is straight above this entrance, where the preview would be
    below, above = sorted((ENTRANCES["Kakariko Well Cave"], ENTRANCES["Kakariko Well Drop"]), key=lambda entrance: overworld.spot_picture_point(entrance)[1], reverse=True)
    model.record(below.name, "Old Man Cave (West)")
    model.record(above.name, "Old Man Cave (East)")
    (line,) = overworld.cave_lines(model, below)
    preview = overworld.interior_preview(model, below)
    assert preview is not None
    assert not overworld._line_crosses_box(line, preview.left, preview.top, preview.left + preview.width, preview.top + preview.height)
    # Without the line it is above the marker
    model.forget(above.name)
    preview = overworld.interior_preview(model, below)
    assert preview is not None and preview.top + preview.height < overworld.spot_picture_point(below)[1]
    # The lines of a cave that the entrance does not lead into do not move it
    model.record(below.name, "Chicken House")
    other_end = min((entrance for entrance in ENTRANCES.values() if entrance not in (below, above)), key=lambda entrance: overworld.spot_picture_point(entrance)[1])
    model.record(above.name, "Old Man Cave (East)")
    model.record(other_end.name, "Old Man Cave (West)")
    (line,) = overworld.cave_lines(model, below)
    preview = overworld.interior_preview(model, below)
    assert preview is not None and preview.top + preview.height < overworld.spot_picture_point(below)[1]
    assert overworld._line_crosses_box(line, preview.left, preview.top, preview.left + preview.width, preview.top + preview.height)


def test_an_entrance_that_leads_into_a_dungeon_shows_the_supertile_it_comes_into(tracker):
    tracker.set_option("entrance_shuffle", "crossed")
    model = tracker.overworld.model
    # Every dungeon's map starts with its own entrances, in a seed that does not shuffle the lobbies
    model.record(SHOP, "Eastern Palace")
    preview = overworld.interior_preview(model, ENTRANCES[SHOP])
    assert preview is not None
    assert preview.pictured_tile == DOORS[ORIGINAL_LOBBIES["Eastern"]].tile and preview.pictured_interior is None
    assert preview.picture_width == preview.picture_height == overworld.INTERIOR_PREVIEW_SIDE
    # With the lobbies shuffled, the entrance is on no map until it is found
    tracker.set_option("lobby_shuffle", True)
    preview = overworld.interior_preview(model, ENTRANCES[SHOP])
    assert preview is not None
    assert preview.pictured_tile is None and [line.text for line in preview.name_lines] == ["Eastern", "Palace"]


def test_a_bunny_walks_about_the_dark_world_and_lifts_no_rock():
    # Through the castle's gate to the pyramid, without the pearl
    without_pearl = {BEAT_AGAHNIM, "Power Glove"}
    entrances, checks = got_to(new_overworld(entrance_shuffle="vanilla", items=without_pearl))
    assert "Palace of Darkness Hint" in entrances and "Pyramid" in checks
    # The catfish is behind a rock
    assert "Catfish" not in checks
    assert "Catfish" in got_to(new_overworld(entrance_shuffle="vanilla", items=without_pearl | {"Moon Pearl"}))[1]


def test_what_is_done_at_a_place_counts_as_done_once_the_player_can_get_there():
    # The old man is found in a dark cave and led to his house, and gives his item once he is there
    assert "Old Man" not in got_to(new_overworld(entrance_shuffle="vanilla", items={"Power Glove"}))[1]
    assert "Old Man" in got_to(new_overworld(entrance_shuffle="vanilla", items={"Power Glove", "Lamp"}))[1]


def test_a_standard_seed_starts_in_the_castle_until_zelda_is_delivered():
    entrances, checks = got_to(new_overworld(entrance_shuffle="vanilla", mode="standard"))
    assert checks == {"Link's Uncle", "Secret Passage"} and "Links House" not in entrances
    assert "Link's House" in got_to(new_overworld(entrance_shuffle="vanilla", mode="standard", items={"Zelda Delivered"}))[1]


def test_an_inverted_seed_starts_in_the_dark_world_and_the_player_is_a_bunny_in_the_light_world():
    def inverted(*items):
        return got_to(new_overworld(entrance_shuffle="vanilla", mode="inverted", items=set(items)))

    # The player starts in the bomb shop and in the dark world's chapel, with no way to the light world
    entrances, checks = inverted()
    assert {"Big Bomb Shop", "Dark Sanctuary Hint", "Thieves Town"} <= entrances and "C-Shaped House" in checks
    assert not {"Links House", "Sanctuary", "Kakariko Shop"} & entrances
    # A portal leads to the light world, where they are a bunny without the pearl: they can go in a door, and
    # cannot open a chest
    for_the_portals = ("Power Glove", "Titans Mitts", "Hammer", "Flippers", "Ocarina")
    entrances, checks = inverted(*for_the_portals)
    assert {"Links House", "Kakariko Shop"} <= entrances and "Link's House" not in checks and "Bottle Merchant" in checks
    assert "Link's House" in inverted(*for_the_portals, "Moon Pearl")[1]
    # The mirror takes them from the light world to the dark world, and not back
    assert "Links House" not in inverted("Magic Mirror")[0]
    # The two towers have each other's place: the one on Death Mountain is Agahnim's, and needs no crystals
    model = new_overworld(entrance_shuffle="vanilla", mode="inverted", items={*for_the_portals, "Moon Pearl"})
    assert model.leads_to("Ganons Tower") == "Agahnims Tower" and model.leads_to("Agahnims Tower") == "Ganons Tower"
    assert "Ganons Tower" in got_to(model)[0] and model.dungeon_ways_in_reached()["Agahnims Tower"]
    # The pyramid's hole and door are on the castle's ledge
    region_with_exit = overworld.overworld_reach.region_with_exit
    assert region_with_exit("Pyramid Hole", True) == region_with_exit("Agahnims Tower", True) != region_with_exit("Pyramid Hole")
    castle_door = ENTRANCES["Hyrule Castle Entrance (South)"]
    for name in ("Pyramid Hole", "Pyramid Entrance"):
        moved = model.entrances[name]
        assert not moved.in_dark_world and math.hypot(moved.x - castle_door.x, moved.y - castle_door.y) < 400
        assert ENTRANCES[name].in_dark_world
    # Falling in the hole on the castle is found as the pyramid's hole
    shuffled = new_overworld(mode="inverted")
    hole = shuffled.entrances["Pyramid Hole"]
    assert shuffled.entered(overworld.PlayerOutside(False, hole.x, hole.y), ENTRANCES["Pyramid Hole"].own_interior)
    assert shuffled.found == {"Pyramid Hole": "Pyramid Hole", "Pyramid Entrance": "Pyramid Entrance"}


def test_in_a_seed_with_entrance_shuffle_only_an_entrance_that_was_found_leads_anywhere():
    shuffled = shuffled_overworld()
    shuffled.settings["shuffle_links_house"] = True

    def colours_of(check):
        return {square.check: square.colours for square in overworld.check_squares(shuffled, None)}[check]

    # The player starts in their house, and gets nowhere from it until the entrance it is behind is found
    assert got_to(shuffled) == (set(), {"Link's House"})
    assert colours_of("Link's House") == style.CHECK_STYLES[CheckState.OPEN]
    # The way out of an interior leads to the entrance it was found behind
    shuffled.record("Chicken House", "Links House")
    assert "Blinds Hideout" in got_to(shuffled)[0]
    assert colours_of("Zora's Ledge") == style.CHECK_STYLES[CheckState.BLOCKED]  # takes the flippers
    assert colours_of("Blind's Hideout - Left") == style.CHECK_STYLES[CheckState.UNROUTED]  # behind no entrance yet
    shuffled.record(SHOP, "Blinds Hideout")
    assert colours_of("Blind's Hideout - Left") == style.CHECK_STYLES[CheckState.OPEN]


def test_a_dungeon_is_walked_from_the_entrances_the_player_can_get_to_outside(tracker):
    desert = tracker.maps["Desert_Palace"].model
    entrance = next(lobby for lobby in desert.lobby_doors if lobby.lobby == "Desert South")
    # The desert palace opens to the book
    assert not desert.is_way_in(entrance) and not desert.ways_out_reached
    tracker.set_held(frozenset({"Book of Mudora"}), {})
    assert desert.is_way_in(entrance) and desert.ways_out_reached == {"Desert South"}
    # A place marked as one the player can get to is a way in whatever they hold
    tracker.set_held(frozenset(), {})
    desert.annotate("Desert Main Lobby S", REACHABLE, [])
    assert desert.is_way_in(next(lobby for lobby in desert.lobby_doors if lobby.door == "Desert Main Lobby S"))


def test_the_way_through_a_dungeon_leads_on_outside(tracker):
    castle = tracker.maps["Hyrule_Castle"].model
    # The castle's west door is on a ledge. Agahnim's tower is entered from the ledge too
    on_ledge = "Hyrule Castle Entrance (West)"

    def ways_in():
        return {entrance.lobby for entrance in castle.lobby_doors if castle.is_way_in(entrance)}

    assert on_ledge not in tracker.overworld.model.reached().exits
    assert ways_in() == {"Hyrule Castle South", "Sanctuary", MIRROR_ROUTE_ENTRANCE}
    castle.add_link("Hyrule Castle Lobby W", "Hyrule Castle West Lobby E")
    castle.update()
    assert on_ledge in tracker.overworld.model.reached().exits
    # The castle's east door is on the ledge as well
    assert ways_in() == {"Hyrule Castle South", "Hyrule Castle West", "Hyrule Castle East", "Sanctuary", MIRROR_ROUTE_ENTRANCE}
    # Without the link the ledge is no longer reached: it was not reached from anywhere else
    castle.door_links = []
    castle.update()
    assert on_ledge not in tracker.overworld.model.reached().exits
    assert ways_in() == {"Hyrule Castle South", "Sanctuary", MIRROR_ROUTE_ENTRANCE}


def test_the_mirror_leads_from_the_sanctuarys_room_to_the_entrance_of_the_dungeon_it_is_in(tracker):
    # A seed that shuffles the lobbies and has the sanctuary's room in Tower of Hera. No door of the room is linked
    tracker.set_option("lobby_shuffle", True)
    hera = tracker.maps["Tower_of_Hera"]
    hera.model.add_tile(DOORS["Sanctuary S"].tile, has_been_lit=True)
    hera.model.update()
    heras_entrance_outside = "Tower of Hera"
    assert hera.model.door_links == [] and heras_entrance_outside not in tracker.overworld.model.reached().exits
    # Once the map has the dungeon's entrance too, the mirror route is linked to it, and the player who starts in the
    # sanctuary gets out by it, onto the mountain
    hera.auto_add_lobby("Hera Lobby S", "Hera")
    assert [(link.door, link.linked_door) for link in hera.model.door_links] == [(MIRROR_ROUTE, "Hera Lobby S")]
    assert "Hera" in hera.model.ways_out_reached
    assert heras_entrance_outside in tracker.overworld.model.reached().exits
    # Only with a mirror: the scroll a new map starts with, or the Magic Mirror
    tracker.set_held(STARTING_ITEMS - {MIRROR_SCROLL}, {})
    assert "Hera" not in hera.model.ways_out_reached and heras_entrance_outside not in tracker.overworld.model.reached().exits
    tracker.set_held(logic.items_held(bytes([2 if address == 0x353 else 0 for address in range(ITEMS_AT, ITEMS_AT + ITEMS_LENGTH)])), {})
    assert "Hera" in hera.model.ways_out_reached

    def mirror_is_greyed():
        return [drawing.picture_is_greyed(hera.model, icon) for icon in drawing.door_icons(hera.model) if icon.door == MIRROR_ROUTE]

    # Its picture is greyed out while the player cannot start in the sanctuary, as in a standard seed before Zelda is
    # there
    assert mirror_is_greyed() == [False]
    tracker.set_option("mode", "standard")
    assert mirror_is_greyed() == [True]
    tracker.set_option("mode", "open")
    # The sanctuary's room is removed like any other the player placed, and the mirror route and its link go with it
    assert hera.model.remove_tile(DOORS[MIRROR_ROUTE].tile)
    hera.model.update()
    assert DOORS[MIRROR_ROUTE].tile not in hera.model.tiles and hera.model.door_links == []
    assert MIRROR_ROUTE not in hera.model.lobby_door_names()
    # In the castle the mirror leads to the sanctuary's own entrance, of the castle's four
    castle = tracker.maps["Hyrule_Castle"]
    castle.auto_add_lobby("Hyrule Castle Lobby S", "Sanctuary")
    castle.model.add_tile(DOORS[MIRROR_ROUTE].tile, has_been_lit=True)
    castle.model.update()
    assert [(link.door, link.linked_door) for link in castle.model.door_links] == [(MIRROR_ROUTE, "Hyrule Castle Lobby S")]


def test_a_dungeons_map_is_told_which_entrances_the_player_only_gets_to_as_a_bunny(tracker):
    # In an inverted seed the player starts in the dark world, and is a bunny in the light world without the pearl
    tracker.set_option("mode", "inverted")
    thieves_town, eastern = tracker.maps["Thieves_Town"].model, tracker.maps["Eastern_Palace"].model
    assert thieves_town.ways_out_reached == {"Thieves Town"} and not thieves_town.bunny_ways_in
    for_the_portals = {"Titans Mitts", "Power Glove", "Hammer", "Flippers", "Ocarina"}
    tracker.set_held(frozenset(for_the_portals), {})
    assert eastern.bunny_ways_in == eastern.bunny_ways_out_reached == {"Eastern"} and not eastern.ways_out_reached
    tracker.set_held(frozenset(for_the_portals | {"Moon Pearl"}), {})
    assert not eastern.bunny_ways_in and eastern.ways_out_reached == {"Eastern"}


def test_in_a_dungeon_with_several_entrances_the_mirror_leads_to_the_entrance_it_is_linked_to(tracker):
    # A seed that shuffles the lobbies and has the sanctuary's room in Desert Palace, which has four entrances
    tracker.set_option("lobby_shuffle", True)
    desert = tracker.maps["Desert_Palace"]
    model = desert.model
    model.add_tile(DOORS["Sanctuary S"].tile, has_been_lit=True)
    model.update()
    desert.auto_add_lobby("Desert West S", "Desert West")
    desert.auto_add_lobby("Desert East Lobby S", "Desert East")
    west_entrance_outside = "Desert Palace Entrance (West)"

    def mirror_links():
        return [link.linked_door for link in model.door_links if link.door == MIRROR_ROUTE]

    # Which entrance the mirror leads to is not known, so it leads to none. The mirror route has a dot to link
    assert MIRROR_ROUTE in [dot.door for dot in model.door_dots(model.rooms.node(MIRROR_ROUTE))]
    assert mirror_links() == [] and west_entrance_outside not in tracker.overworld.model.reached().exits
    # Its marker is the mirror's picture, drawn on that dot in the sanctuary's room, with no name
    (marker,) = [icon for icon in drawing.door_icons(model) if icon.door == MIRROR_ROUTE]
    assert marker.node == model.rooms.node(MIRROR_ROUTE) and (marker.x, marker.y) == model.port_offset(MIRROR_ROUTE)
    assert marker.picture == "Magic Mirror" and marker.lobby is None
    # It is linked to the door of an entrance, and to no other door. A click on the marker starts the link
    asyncio.run(desert.mouse.left_click(mouse.Hit(icon=MIRROR_ROUTE)))
    assert desert.selected_door == MIRROR_ROUTE
    desert.click_door("Desert West Lobby NW")
    assert mirror_links() == []
    desert.click_door("Desert West S")
    assert mirror_links() == ["Desert West S"]
    # The player who starts in the sanctuary gets out by that entrance, onto its ledge
    assert west_entrance_outside in tracker.overworld.model.reached().exits
    # The link goes when its door is no longer an entrance
    desert.remove_annotation("Desert West S")
    assert mirror_links() == []
    # A click on an entrance's own icon ends the link too
    asyncio.run(desert.mouse.left_click(mouse.Hit(icon=MIRROR_ROUTE)))
    asyncio.run(desert.mouse.left_click(mouse.Hit(icon="Desert East Lobby S")))
    assert mirror_links() == ["Desert East Lobby S"]
    # The randomizer does not pick an entrance on a door it has as a dead end
    model.add_tile(DOORS["Desert Boss SW"].tile, has_been_lit=True)
    desert.auto_add_lobby("Desert Boss SW", "Desert Back")
    assert not model.can_link(MIRROR_ROUTE, "Desert Boss SW")
    # And it always picks one that is on the sanctuary's own door
    desert.auto_add_lobby("Sanctuary S", "Desert South")
    assert mirror_links() == ["Sanctuary S"]
    # On the map of a dungeon with one entrance the mirror leads to that entrance. Linking the mirror route to a door
    # says the door is its door
    hera = tracker.maps["Tower_of_Hera"]
    hera.model.add_tile(DOORS["Sanctuary S"].tile, has_been_lit=True)
    hera.model.add_tile(DOORS["Hera Lobby S"].tile, has_been_lit=True)
    asyncio.run(hera.mouse.left_click(mouse.Hit(icon=MIRROR_ROUTE)))
    hera.click_door("Hera Lobby S")
    assert ("Hera Lobby S", "Hera") in [(lobby.door, lobby.lobby) for lobby in hera.model.lobby_doors]
    assert [(link.door, link.linked_door) for link in hera.model.door_links] == [(MIRROR_ROUTE, "Hera Lobby S")]
    # The link goes with the entrance
    hera.remove_annotation("Hera Lobby S")
    assert hera.model.door_links == []


def test_an_entrances_node_shows_the_surroundings_of_its_door_outside(tracker):
    def square(model, way_in):
        outside = model.way_in_outside(way_in)
        assert outside is not None
        return outside.surroundings

    def middle_of_square(model, way_in):
        left, top, side = square(model, way_in)
        return left + side / 2, top + side / 2

    def on_picture(entrance):
        return overworld.picture_point(entrance.in_dark_world, entrance.x, entrance.y)

    # The door is in the middle of the square
    unshuffled = new_overworld(entrance_shuffle="vanilla")
    thieves_town = next(way_in for way_in, entrance in overworld.DUNGEON_WAYS_IN.items() if entrance == "Thieves Town")
    assert middle_of_square(unshuffled, thieves_town) == on_picture(ENTRANCES["Thieves Town"])
    # In a seed that shuffles the entrances, the square is of the door found to lead to the entrance
    shuffled = shuffled_overworld()
    assert shuffled.way_in_outside("Swamp") is None
    shuffled.record("Chicken House", "Swamp Palace")
    assert middle_of_square(shuffled, "Swamp") == on_picture(ENTRANCES["Chicken House"])
    # A square that would go over the edge of the door's screen stays on it. Eastern Palace and the Chicken House are
    # on screens of four areas, the Swamp Palace on a screen of one
    for way_in in overworld.DUNGEON_WAYS_IN:
        left, top, side = square(unshuffled, way_in)
        entrance = unshuffled.entrance_into_dungeon(way_in)
        assert entrance is not None
        screen_left, screen_top, screen_side = overworld.screen_on_picture(entrance)
        assert screen_left <= left <= screen_left + screen_side - side and screen_top <= top <= screen_top + screen_side - side
    assert overworld.screen_on_picture(ENTRANCES["Eastern Palace"]) == (384, 192, 128)
    assert overworld.screen_on_picture(ENTRANCES["Chicken House"]) == (0, 192, 128)
    assert overworld.screen_on_picture(ENTRANCES["Swamp Palace"]) == (512 + 192, 448, 64)
    # The node of an entrance on a dungeon's map has where its door is outside
    model = tracker.maps["Tower_of_Hera"].model
    (entrance_node,) = model.entrance_nodes()
    assert model.room_look(entrance_node).outside == tracker.overworld.model.way_in_outside("Hera")
    # The entrance's marker is then not drawn, and a click on the node is a click on the marker
    hera = tracker.maps["Tower_of_Hera"]
    assert model.is_marker_hidden("Hera Lobby S")
    assert hera.mouse.marker_under(mouse.Hit(node=entrance_node)) == mouse.Hit(icon="Hera Lobby S")
    # The line from the node starts on the door in the picture. The Swamp Palace's door is near the right edge of its
    # screen, and so right of the picture's middle
    swamp = tracker.maps["Swamp_Palace"].model
    (swamp_entrance,) = swamp.entrance_nodes().values()
    left, top, side = square(tracker.overworld.model, "Swamp")
    door_x, door_y = on_picture(ENTRANCES["Swamp Palace"])
    node_side = swamp.size(rooms.ENTRANCE_NODES[swamp_entrance.door])[0]
    way_in_from_outside = rooms.OUTSIDE[swamp_entrance.door]
    assert swamp.port_offset(way_in_from_outside) == pytest.approx(((door_x - left) / side * node_side - node_side / 2, (door_y - top) / side * node_side - node_side / 2))
    assert swamp.port_offset(way_in_from_outside)[0] > 0
    # With the Exit Preview setting off, the node shows no door outside and the marker is drawn
    box_with_preview = model.box(entrance_node)
    tracker.set_option("exit_preview", False)
    assert swamp.port_offset(way_in_from_outside) == (0, 0)
    assert model.room_look(entrance_node).outside is None and model.box(entrance_node) != box_with_preview
    assert not model.is_marker_hidden("Hera Lobby S")
    assert hera.mouse.marker_under(mouse.Hit(node=entrance_node)) == mouse.Hit(node=entrance_node)


def test_every_interior_has_a_name_of_its_own():
    assert len(set(INTERIOR_NAMES.values())) == len(INTERIOR_NAMES)
