"""The Caves tab: which rooms it shows, where it places them, and its checks and doors."""

import asyncio

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from gui.Doors import caves, drawing, hover, overworld, style
from gui.Doors.mouse import Hit
from gui.Doors.overworld import ENTRANCES
from gui.Doors.view import View
from gui.Doors.room_map import CheckState, DoorState
from support import At

# A view with a panel over each of its right corners
VIEW = View(800, 700, 130, 24, 200, 160)


def enemy_drawn(cave_map):
    """The first node that has an enemy that is a check, and that enemy's spot."""
    return next((node, spot) for node in cave_map.nodes() for spot in cave_map.checks_drawn(node) if spot.sprite is not None)


def test_a_cave_is_shown_while_it_has_a_check_or_a_setting_makes_a_check_of_something_in_it(tracker):
    model = tracker.overworld.model
    caves_with_checks = {room.name for room in caves.ROOMS if room.checks}
    # Every cave is shown until Hide Useless Caves is on
    assert caves.rooms_shown(model) == tuple(caves.ROOMS)
    tracker.set_option("hide_useless_caves", True)
    assert {room.name for room in caves.rooms_shown(model)} == caves_with_checks
    tracker.set_option("enemy_drop_mode", "underworld")
    caves_with_enemies = {room.name for room in caves.ROOMS if any(drop.kind == "enemy" and not drop.only_with_enemies_shuffled for drop in room.drops)}
    assert {room.name for room in caves.rooms_shown(model)} == caves_with_checks | caves_with_enemies
    assert not caves_with_enemies <= caves_with_checks


def test_hide_cleared_icons_leaves_out_collected_checks_and_caves_with_nothing_left(tracker):
    cave_map = tracker.caves.model
    tracker.set_option("hide_useless_caves", True)
    tracker.set_option("hide_cleared", True)
    (room,) = [room for room in caves.ROOMS if room.name == "Mimic Cave"]
    (chest,) = room.checks
    node = caves.NODES_BY_ROOM[room]

    def names_drawn():
        return [spot.name for spot in cave_map.checks_drawn(node)]

    assert names_drawn() == [chest.name] and node in cave_map.nodes()
    tracker.set_collected(chest.name, True)
    assert names_drawn() == [] and node not in cave_map.nodes()
    tracker.set_option("hide_cleared", False)
    assert names_drawn() == [chest.name] and node in cave_map.nodes()


def test_the_caves_are_placed_in_the_view_clear_of_each_other_and_of_the_panels(tracker):
    tracker.set_option("pottery_mode", "lottery")
    cave_map = tracker.caves.model
    centre_x, centre_y, zoom = tracker.caves.fit_camera(VIEW)

    def in_view(box):
        left, top, right, bottom = box
        return (
            (left - centre_x) * zoom + VIEW.width / 2,
            (top - centre_y) * zoom + VIEW.height / 2,
            (right - centre_x) * zoom + VIEW.width / 2,
            (bottom - centre_y) * zoom + VIEW.height / 2,
        )

    def overlap(box, other):
        return box[0] < other[2] and other[0] < box[2] and box[1] < other[3] and other[1] < box[3]

    frames = [in_view(frame.box) for frame in cave_map.frames()]
    assert len(frames) == len(caves.caves_of(caves.rooms_shown(tracker.overworld.model)))
    panels = [(VIEW.width - 130, 0, VIEW.width, 24), (VIEW.width - 200, VIEW.height - 160, VIEW.width, VIEW.height)]
    for number, frame in enumerate(frames):
        assert frame[0] >= 0 and frame[1] >= 0 and frame[2] <= VIEW.width and frame[3] <= VIEW.height
        assert not any(overlap(frame, other) for other in (*frames[:number], *panels))
    # Every room is in a frame
    for node in cave_map.nodes():
        x, y = cave_map.pos[node]
        box_left, box_top, box_right, box_bottom = cave_map.box(node)  # relative to the node's centre
        left, top, right, bottom = in_view((x + box_left, y + box_top, x + box_right, y + box_bottom))
        assert any(frame[0] <= left and frame[1] <= top and right <= frame[2] and bottom <= frame[3] for frame in frames)


def test_an_enemy_is_a_check_in_its_room_that_a_click_collects_and_a_right_click_takes_back(tracker):
    tracker.set_option("enemy_drop_mode", "underworld")
    cave_map = tracker.caves.model
    node, enemy = enemy_drawn(cave_map)
    assert any(left <= enemy.x <= right and top <= enemy.y <= bottom for left, top, right, bottom in cave_map.pieces(node))
    assert drawing.check_square(cave_map, enemy).picture == drawing.Picture("enemy", "MiniMoldorm")
    assert drawing.check_square(cave_map, enemy).fill != style.CHECK_COLLECTED.fill
    asyncio.run(tracker.caves.mouse.left_click(Hit(node=node, square=enemy)))
    assert enemy.name in tracker.progress.collected and drawing.check_square(cave_map, enemy).fill == style.CHECK_COLLECTED.fill
    asyncio.run(tracker.caves.mouse.right_click(Hit(node=node, square=enemy), 0, 0))
    assert enemy.name not in tracker.progress.collected


def test_an_enemy_the_items_do_not_kill_cannot_be_collected(tracker):
    tracker.set_option("enemy_drop_mode", "underworld")
    tracker.set_option("enemy_shuffle", True)
    cave_map = tracker.caves.model
    enemy = next(spot for node in cave_map.nodes() for spot in cave_map.checks_drawn(node) if spot.sprite is not None and cave_map.check_state(spot.name) is CheckState.OPEN)
    # A Terrorpin has to be flipped with the hammer
    tracker.progress.enemy_kinds[enemy.sprite] = "Terrorpin"
    assert cave_map.check_state(enemy.name) is CheckState.BLOCKED


def test_a_pot_is_judged_as_the_chest_in_its_cave_is(tracker):
    tracker.set_option("pottery_mode", "lottery")
    tracker.set_option("entrance_shuffle", "crossed")
    cave_map = tracker.caves.model
    (room,) = [room for room in caves.ROOMS if room.name == "Chicken House"]
    (chest,), pot = room.checks, room.drops[0]
    # No entrance is found to lead to the house yet
    assert cave_map.check_state(chest.name) is cave_map.check_state(pot.name) is CheckState.UNROUTED
    assert tracker.overworld.model.record("Kakariko Shop", "Chicken House")
    tracker.outside_changed()
    # The chest is behind a wall to bomb
    assert cave_map.check_state(chest.name) is CheckState.BLOCKED and cave_map.check_state(pot.name) is CheckState.OPEN


def test_hide_cleared_icons_leaves_out_a_cave_whose_enemies_all_drop_nothing(tracker):
    tracker.set_option("enemy_drop_mode", "underworld")
    tracker.set_option("enemy_shuffle", True)
    tracker.set_option("hide_useless_caves", True)
    tracker.set_option("hide_cleared", True)
    model = tracker.overworld.model
    with_a_chest = {room.name for room in caves.ROOMS if room.checks}
    cave = next(room.name for room in caves.ROOMS if room.name not in with_a_chest and any(drop.kind == "enemy" for drop in room.drops))
    assert cave in {room.name for room in caves.rooms_shown(model)}
    for room in caves.ROOMS:
        if room.name == cave:
            tracker.progress.enemy_kinds |= {(drop.room, drop.slot): "Keese" for drop in room.drops if drop.kind == "enemy"}
    assert cave not in {room.name for room in caves.rooms_shown(model)}


def test_a_door_shows_the_entrance_found_to_lead_in_by_it(tracker):
    tracker.set_option("entrance_shuffle", "crossed")
    cave_map, door = tracker.caves.model, "Mimic Cave"
    assert any(dot.door == door for dot in cave_map.door_dots(cave_map.node_of_door(door)))
    # No entrance is found to lead to the cave yet
    assert cave_map.door_state(door) is DoorState.UNROUTED and cave_map.door_outside(door) is None
    assert tracker.overworld.model.record("Kakariko Shop", "Mimic Cave")
    tracker.outside_changed()
    outside = cave_map.door_outside(door)
    assert outside is not None and outside.entrance == "Kakariko Shop"
    assert outside == overworld.outside_of(ENTRANCES["Kakariko Shop"])
    assert cave_map.door_state(door) is not DoorState.UNROUTED and "Kakariko Shop" in hover.door_text(cave_map, door)


def test_the_desktop_tab_names_the_enemy_under_the_mouse_and_a_click_collects_it(window, app):
    window.tracker.set_option("enemy_drop_mode", "underworld")
    window.select_tab(caves.TAB)
    app.processEvents()
    page = window.map_pages[caves.TAB]
    assert window.tracker.shown == caves.TAB
    page.fit_view()
    app.processEvents()
    node, enemy = enemy_drawn(page.model)
    x, y = page.model.pos[node]
    on_enemy = page.view.mapFromScene(QPointF(x + enemy.x, y + enemy.y))
    page.set_hover(page.hit_at(At(on_enemy)))
    assert enemy.name in window.status.text()
    viewport = page.view.viewport()
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=on_enemy)
    assert enemy.name in window.tracker.progress.collected
    QTest.mouseClick(viewport, Qt.MouseButton.RightButton, pos=on_enemy)
    assert enemy.name not in window.tracker.progress.collected
