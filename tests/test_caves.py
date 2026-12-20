"""The Caves tab: which rooms it shows, where it draws them, and what is drawn of their pots and enemies."""

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from gui.Doors import caves, drawing, style
from gui.Doors.overworld import View

# A view with a panel over each of its right corners
VIEW = View(800, 700, 130, 24, 200, 160)


def test_a_room_is_shown_while_a_setting_makes_a_check_of_something_in_it(tracker):
    model = tracker.overworld.model
    assert caves.rooms_shown(model) == ()
    tracker.set_option("enemy_drop_mode", "underworld")
    rooms_with_enemies = caves.rooms_shown(model)
    assert rooms_with_enemies and all(any(drop.kind == "enemy" for drop in room.drops) for room in rooms_with_enemies)
    tracker.set_option("pottery_mode", "lottery")
    assert len(caves.rooms_shown(model)) > len(rooms_with_enemies)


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
    placed = caves.placed_rooms(caves.rooms_shown(model), VIEW)[0]
    enemy = caves.drop_checks(model, placed.room)[0]
    point = placed.view_point(enemy)
    assert caves.drop_at(model, *point, VIEW) == enemy
    assert placed.x <= point[0] <= placed.x + placed.width and placed.y <= point[1] <= placed.y + placed.height
    def square_of_the_enemy(under_mouse):
        (square,) = [check for check in caves.scene(model, VIEW, under_mouse).checks if (check.x, check.y) == point]
        return square

    square = square_of_the_enemy(None)
    assert square.fill != style.CHECK_COLLECTED.fill and square.picture == drawing.SKULL_ICON
    assert square_of_the_enemy(enemy).side > square.side and enemy.name in caves.status_text(model, enemy)
    tracker.set_collected(enemy.name, True)
    assert square_of_the_enemy(None).fill == style.CHECK_COLLECTED.fill


def test_the_desktop_tab_marks_the_enemy_clicked_collected_and_a_right_click_takes_that_back(window, app):
    window.tracker.set_option("enemy_drop_mode", "underworld")
    window.select_dungeon(caves.TAB)
    app.processEvents()
    page, model = window.caves_page, window.tracker.overworld.model
    assert window.tracker.shown == caves.TAB
    placed = caves.placed_rooms(caves.rooms_shown(model), page.view())[0]
    enemy = caves.drop_checks(model, placed.room)[0]
    on_enemy = QPoint(*(round(length) for length in placed.view_point(enemy)))
    QTest.mouseMove(page, on_enemy)
    app.processEvents()
    assert enemy.name in window.status.text()
    QTest.mouseClick(page, Qt.MouseButton.LeftButton, pos=on_enemy)
    assert enemy.name in window.tracker.progress.collected
    page.repaint()
    QTest.mouseClick(page, Qt.MouseButton.RightButton, pos=on_enemy)
    assert enemy.name not in window.tracker.progress.collected
