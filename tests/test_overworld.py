"""The overworld's map: which interior is behind each entrance, set by hand, read from the game, and saved."""

import asyncio

import pytest
import yaml
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from gui.Doors import overworld
from gui.Doors.overworld import ENTRANCES, INTERIOR_NAMES, Overworld, PlayerOutside
from gui.Doors.tracker import FORGET_ENTRANCE
from support import new_tracker
from test_tracker import play, reading

SHOP, WELL_CAVE, WELL_DROP = "Kakariko Shop", "Kakariko Well Cave", "Kakariko Well Drop"
VIEW = (overworld.PICTURE_WIDTH * 2, overworld.PICTURE_HEIGHT * 2)  # a view the picture is drawn in at twice its size


def shuffled_overworld():
    return Overworld({"entrance_shuffle": True})


def standing_at(entrance):
    """The player just outside an entrance."""
    place = ENTRANCES[entrance]
    return PlayerOutside(place.in_dark_world, place.x + 6, place.y - 10)


def view_point_of(entrance):
    """Where an entrance's marker is drawn in VIEW."""
    place = ENTRANCES[entrance]
    return overworld.fit(*VIEW).view_point(*overworld.picture_point(place.in_dark_world, place.x, place.y))


def test_every_entrance_leads_to_its_own_interior_in_a_seed_that_shuffles_nothing():
    unshuffled = Overworld({"entrance_shuffle": False})
    assert all(unshuffled.interior_behind(name) == entrance.own_interior for name, entrance in ENTRANCES.items())
    # Nothing is recorded for such a seed
    assert not unshuffled.entered(standing_at(SHOP), ENTRANCES[WELL_CAVE].own_interior)
    assert not unshuffled.click(SHOP)
    assert unshuffled.found == {} and unshuffled.selected is None


def test_entering_records_the_interior_behind_the_entrance_the_player_stood_at():
    shuffled = shuffled_overworld()
    assert shuffled.interior_behind(SHOP) is None
    assert shuffled.entered(standing_at(SHOP), ENTRANCES[WELL_CAVE].own_interior)
    assert shuffled.interior_behind(SHOP) == ENTRANCES[WELL_CAVE].own_interior
    # Told the same again, nothing changes
    assert not shuffled.entered(standing_at(SHOP), ENTRANCES[WELL_CAVE].own_interior)


def test_entering_far_from_every_entrance_records_nothing():
    shuffled = shuffled_overworld()
    shop = ENTRANCES[SHOP]
    far_from_the_shop = PlayerOutside(shop.in_dark_world, shop.x, shop.y + overworld.ENTRANCE_REACH + 1)
    assert overworld.nearest_entrance(far_from_the_shop.in_dark_world, far_from_the_shop.x, far_from_the_shop.y, overworld.ENTRANCE_REACH) is None
    assert not shuffled.entered(far_from_the_shop, ENTRANCES[WELL_CAVE].own_interior)
    assert shuffled.found == {}


def test_an_interior_that_is_fallen_into_is_recorded_for_the_hole_and_not_the_door_beside_it():
    hole, door = ENTRANCES["Lost Woods Hideout Drop"], ENTRANCES["Lost Woods Hideout Stump"]
    between = PlayerOutside(hole.in_dark_world, (hole.x + door.x) / 2, (hole.y + door.y) / 2)
    shuffled = shuffled_overworld()
    assert shuffled.entered(between, ENTRANCES[WELL_DROP].own_interior)
    assert shuffled.entered(between, ENTRANCES[SHOP].own_interior)
    assert shuffled.found == {hole.name: ENTRANCES[WELL_DROP].own_interior, door.name: ENTRANCES[SHOP].own_interior}


def test_an_interior_behind_one_entrance_only_is_taken_from_the_entrance_it_was_recorded_for_before():
    shuffled = shuffled_overworld()
    shop_interior, fairy_interior = ENTRANCES[SHOP].own_interior, ENTRANCES["Lake Hylia Fairy"].own_interior
    shuffled.set_interior(WELL_CAVE, shop_interior)
    shuffled.set_interior("Blinds Hideout", shop_interior)
    assert shuffled.found == {"Blinds Hideout": shop_interior}
    # A fairy fountain is behind several entrances
    shuffled.set_interior(WELL_CAVE, fairy_interior)
    shuffled.set_interior(SHOP, fairy_interior)
    assert shuffled.found == {"Blinds Hideout": shop_interior, WELL_CAVE: fairy_interior, SHOP: fairy_interior}


def test_two_clicks_set_the_interior_and_a_click_elsewhere_cancels():
    shuffled = shuffled_overworld()
    assert shuffled.click(SHOP) and shuffled.selected == SHOP
    assert shuffled.click(None) and shuffled.selected is None and shuffled.found == {}
    shuffled.click(SHOP)
    assert shuffled.click(WELL_CAVE)
    assert shuffled.selected is None and shuffled.found == {SHOP: ENTRANCES[WELL_CAVE].own_interior}
    # Clicking the selected entrance itself says it leads to its own interior
    shuffled.click(WELL_CAVE)
    shuffled.click(WELL_CAVE)
    assert shuffled.found[WELL_CAVE] == ENTRANCES[WELL_CAVE].own_interior


def test_the_marker_at_a_point_of_the_view_is_the_entrance_drawn_there():
    for name in (SHOP, "Pyramid Hole", "Paradox Cave (Bottom)", "Hookshot Fairy"):
        x, y = view_point_of(name)
        assert overworld.entrance_at(x, y, *VIEW) == name
    x, y = view_point_of(SHOP)
    assert overworld.entrance_at(x, y + overworld.CLICK_REACH + 1, *VIEW) is None
    # The light world is the left half of the picture and the dark world the right half
    assert x < VIEW[0] / 2 < view_point_of("Pyramid Hole")[0]


def test_the_markers_and_the_status_line_show_what_is_known():
    shuffled = shuffled_overworld()
    shuffled.set_interior(SHOP, ENTRANCES[WELL_CAVE].own_interior)
    shuffled.click(WELL_CAVE)
    looks = {marker.entrance: marker.look for marker in overworld.markers(shuffled, entrance_under_mouse=None)}
    assert len({looks[SHOP].fill, looks[WELL_CAVE].fill, looks["Blinds Hideout"].fill}) == 3  # found, selected, not found
    # The entrance being set is named first, then the one under the mouse
    assert overworld.status_text(shuffled, SHOP).startswith(f"Linking {WELL_CAVE}")
    assert overworld.status_text(shuffled, SHOP).endswith(f"{SHOP}: leads to {WELL_CAVE}")
    shuffled.click(None)
    assert overworld.status_text(shuffled, "Blinds Hideout") == "Blinds Hideout"
    assert overworld.status_text(shuffled, None) == ""
    assert overworld.status_text(Overworld({"entrance_shuffle": False}), SHOP) == SHOP


def test_the_map_is_saved_and_loaded_with_the_tracker_file(tracker):
    tracker.set_option("entrance_shuffle", True)
    tracker.overworld.click(SHOP)
    tracker.overworld.click(WELL_CAVE)
    saved = tracker.tracker_file()
    assert yaml.safe_load(saved)[overworld.TAB] == {"found": {SHOP: WELL_CAVE}}

    other = new_tracker()
    other.load_data(yaml.safe_load(saved))
    assert other.settings["entrance_shuffle"]
    assert other.overworld.model.found == {SHOP: ENTRANCES[WELL_CAVE].own_interior}
    # A file from before the overworld was tracked has nothing of it
    other.load_data({})
    assert other.overworld.model.found == {}


def test_a_file_naming_an_entrance_that_does_not_exist_is_not_loaded(tracker):
    tracker.set_option("entrance_shuffle", True)
    tracker.overworld.click(SHOP)
    tracker.overworld.click(WELL_CAVE)
    with pytest.raises(ValueError):
        tracker.load_data({overworld.TAB: {"found": {"No Such Cave": WELL_CAVE}}})
    assert tracker.overworld.model.found == {SHOP: ENTRANCES[WELL_CAVE].own_interior}


def test_an_entrance_found_can_be_forgotten_from_its_menu():
    tracker = new_tracker(picks=[FORGET_ENTRANCE])
    tracker.set_option("entrance_shuffle", True)
    tracker.overworld.click(SHOP)
    tracker.overworld.click(WELL_CAVE)
    asyncio.run(tracker.overworld.right_click(SHOP))
    assert tracker.overworld.model.found == {}
    # An entrance that is not found has no menu
    asyncio.run(tracker.overworld.right_click(SHOP))
    assert tracker.ui.offered == [(FORGET_ENTRANCE,)]


def outside(entrance):
    """What the tracker reads with the player on the overworld, just outside an entrance."""
    player = standing_at(entrance)

    def little_endian(pixels):
        return round(pixels).to_bytes(2, "little").hex()

    position = {"link_x": little_endian(player.x), "link_y": little_endian(player.y), "overworld_area": "40" if player.in_dark_world else "00"}
    return reading((0, 0), 0, 0, indoors=False, dungeon="ff") | {"gamemode": "09"} | position


def inside(interior):
    """What the tracker reads with the player in a cave or a house, having come in to this interior."""
    return reading((0, 0), 100, 100, dungeon="ff", entrance=f"{interior:02x}")


def test_walking_in_from_the_overworld_records_the_interior_the_game_names(tracker, monkeypatch):
    tracker.set_option("entrance_shuffle", True)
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
    assert tracker.overworld.model.found == {SHOP: well_interior}
    assert standing_at(SHOP) in seen_outside
    assert tracker.overworld.model.player is None


def test_coming_back_inside_after_saving_and_quitting_records_nothing(tracker, monkeypatch):
    tracker.set_option("entrance_shuffle", True)
    steps = [
        (None, outside(SHOP)),
        (None, outside(SHOP) | {"gamemode": "17"}),
        (None, inside(ENTRANCES["Links House"].own_interior)),
    ]
    play(tracker, monkeypatch, steps, outside_first=False)
    assert tracker.overworld.model.found == {}


def test_falling_down_a_hole_in_the_dark_world_records_the_interior_the_game_names(tracker, monkeypatch):
    tracker.set_option("entrance_shuffle", True)
    well_drop_interior = ENTRANCES[WELL_DROP].own_interior
    play(tracker, monkeypatch, [(None, outside("Pyramid Hole")), (None, inside(well_drop_interior))], outside_first=False)
    assert tracker.overworld.model.found == {"Pyramid Hole": well_drop_interior}


def test_the_desktop_tab_passes_the_mouse_to_the_marker_under_it(window, app):
    window.tracker.set_option("entrance_shuffle", True)
    window.select_dungeon(overworld.TAB)
    app.processEvents()
    page = window.overworld_page
    assert window.tracker.shown == overworld.TAB

    def page_point_of(entrance):
        place = ENTRANCES[entrance]
        x, y = overworld.fit(page.width(), page.height()).view_point(*overworld.picture_point(place.in_dark_world, place.x, place.y))
        return QPoint(round(x), round(y))

    QTest.mouseMove(page, page_point_of(SHOP))
    app.processEvents()
    assert window.status.text() == SHOP
    QTest.mouseClick(page, Qt.MouseButton.LeftButton, pos=page_point_of(SHOP))
    assert window.status.text().startswith(f"Linking {SHOP}")
    QTest.mouseClick(page, Qt.MouseButton.LeftButton, pos=page_point_of(WELL_CAVE))
    assert window.tracker.overworld.model.found == {SHOP: ENTRANCES[WELL_CAVE].own_interior}


def test_every_interior_has_a_name_of_its_own():
    assert len(set(INTERIOR_NAMES.values())) == len(INTERIOR_NAMES)
