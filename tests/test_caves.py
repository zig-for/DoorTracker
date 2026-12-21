"""The Caves tab: which rooms it shows, where it draws them, and what is drawn of their pots and enemies."""

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from gui.Doors import caves, drawing, overworld, style
from gui.Doors.checks import Drop
from gui.Doors.overworld import ENTRANCES, View

# A view with a panel over each of its right corners
VIEW = View(800, 700, 130, 24, 200, 160)


def enemy_drawn(model, view):
    """The first room drawn that has an enemy that is a check, as placed in a view, and that enemy."""
    return next(
        (placed, check)
        for placed in caves.placed_rooms(caves.rooms_shown(model), view)
        for check in caves.checks_drawn(model, placed.room)
        if isinstance(check, Drop)
    )


def test_a_cave_is_shown_while_it_has_a_check_or_a_setting_makes_a_check_of_something_in_it(tracker):
    model = tracker.overworld.model
    caves_with_checks = {room.name for room in caves.ROOMS if room.checks}
    assert {room.name for room in caves.rooms_shown(model)} == caves_with_checks
    tracker.set_option("enemy_drop_mode", "underworld")
    caves_with_enemies = {room.name for room in caves.ROOMS if any(drop.kind == "enemy" for drop in room.drops)}
    assert {room.name for room in caves.rooms_shown(model)} == caves_with_checks | caves_with_enemies
    assert not caves_with_enemies <= caves_with_checks


def test_hide_cleared_icons_leaves_out_collected_checks_and_caves_with_nothing_left(tracker):
    model = tracker.overworld.model
    tracker.set_option("hide_cleared", True)
    (room,) = [room for room in caves.ROOMS if room.name == "Mimic Cave"]
    (chest,) = room.checks
    assert caves.checks_drawn(model, room) == [chest] and room in caves.rooms_shown(model)
    tracker.set_collected(chest.name, True)
    assert caves.checks_drawn(model, room) == [] and room not in caves.rooms_shown(model)
    tracker.set_option("hide_cleared", False)
    assert caves.checks_drawn(model, room) == [chest] and room in caves.rooms_shown(model)


def test_the_rooms_are_drawn_in_the_view_clear_of_each_other_and_of_the_panels(tracker):
    tracker.set_option("pottery_mode", "lottery")
    placed_rooms = caves.placed_rooms(caves.rooms_shown(tracker.overworld.model), VIEW)
    assert len(placed_rooms) == len(caves.rooms_shown(tracker.overworld.model))
    boxes = [(placed.x, placed.y, placed.x + placed.width, placed.y + placed.height) for placed in placed_rooms]
    panels = [(VIEW.width - 130, 0, VIEW.width, 24), (VIEW.width - 200, VIEW.height - 160, VIEW.width, VIEW.height)]

    def overlap(box, other):
        return box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3]

    for number, box in enumerate(boxes):
        assert box[0] >= 0 and box[1] >= 0 and box[2] <= VIEW.width and box[3] <= VIEW.height
        assert not any(overlap(box, other) for other in (*boxes[:number], *panels))


def test_a_pot_or_enemy_is_a_check_square_where_a_click_finds_it_and_grey_once_collected(tracker):
    tracker.set_option("enemy_drop_mode", "underworld")
    model = tracker.overworld.model
    placed, enemy = enemy_drawn(model, VIEW)
    point = placed.view_point(enemy)
    assert caves.spot_at(model, *point, VIEW) == enemy
    assert placed.x <= point[0] <= placed.x + placed.width and placed.y <= point[1] <= placed.y + placed.height

    def square_of_the_enemy(under_mouse):
        (square,) = [check for check in caves.scene(model, VIEW, under_mouse).checks if (check.x, check.y) == point]
        return square

    square = square_of_the_enemy(None)
    assert square.fill != style.CHECK_COLLECTED.fill and square.picture == drawing.SKULL_ICON
    assert square_of_the_enemy(enemy).side > square.side and enemy.name in caves.status_text(model, enemy)
    tracker.set_collected(enemy.name, True)
    assert square_of_the_enemy(None).fill == style.CHECK_COLLECTED.fill


def test_a_door_has_a_dot_that_shows_the_entrance_found_to_lead_in_by_it(tracker):
    tracker.set_option("enemy_drop_mode", "underworld")
    tracker.set_option("entrance_shuffle", "crossed")
    model = tracker.overworld.model
    placed, door = next((placed, door) for placed in caves.placed_rooms(caves.rooms_shown(model), VIEW) for door in placed.room.doors if door.entrance == "Mimic Cave")
    point = placed.view_point(door)
    assert caves.spot_at(model, *point, VIEW) == door

    def dot_of_the_door():
        (dot,) = [dot for dot in caves.scene(model, VIEW, None).doors if (dot.x, dot.y) == point]
        return dot

    # No entrance is found to lead to the cave yet
    fill_before_it_is_found = dot_of_the_door().look.fill
    assert caves.scene(model, VIEW, door).outside_preview is None and "not found" in caves.status_text(model, door)
    assert model.record("Kakariko Shop", "Mimic Cave")
    preview = caves.scene(model, VIEW, door).outside_preview
    assert preview is not None and preview.name.text == "Kakariko Shop" and preview.surroundings == overworld.surroundings_preview(ENTRANCES["Kakariko Shop"])
    assert dot_of_the_door().look.fill != fill_before_it_is_found and caves.status_text(model, door).endswith("Kakariko Shop")


def test_the_desktop_tab_marks_the_enemy_clicked_collected_and_a_right_click_takes_that_back(window, app):
    window.tracker.set_option("enemy_drop_mode", "underworld")
    window.select_dungeon(caves.TAB)
    app.processEvents()
    page, model = window.caves_page, window.tracker.overworld.model
    assert window.tracker.shown == caves.TAB
    placed, enemy = enemy_drawn(model, page.view())
    on_enemy = QPoint(*(round(length) for length in placed.view_point(enemy)))
    QTest.mouseMove(page, on_enemy)
    app.processEvents()
    assert enemy.name in window.status.text()
    QTest.mouseClick(page, Qt.MouseButton.LeftButton, pos=on_enemy)
    assert enemy.name in window.tracker.progress.collected
    page.repaint()
    QTest.mouseClick(page, Qt.MouseButton.RightButton, pos=on_enemy)
    assert enemy.name not in window.tracker.progress.collected
