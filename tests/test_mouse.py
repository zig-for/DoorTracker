"""Mouse handling shared by both UIs: gui/Doors/mouse.py."""

import asyncio

from data.doors_sprite_data import dungeon_lobbies
from gui.Doors import drawing, hover, mouse
from gui.Doors.bosses import AGAHNIM, AGAHNIM_ROOM, BOSS_ROOMS
from gui.Doors.checks import DROPS, checks
from gui.Doors.kill_rooms import KILL_ROOMS
from gui.Doors.logic import BEAT_AGAHNIM
from gui.Doors.mouse import Hit
from gui.Doors.rooms import SUPERTILES, Node
from gui.Doors.tracker import YES
from support import grow, hold, new_tracker, next_link, open_doors, positions


def a_map(dungeon="Turtle_Rock", picks=(), answers=()):
    tracker = new_tracker(answers=answers, picks=picks)
    return tracker.maps[dungeon]


def click(dungeon, hit):
    asyncio.run(dungeon.mouse.left_click(hit))


def right_click(dungeon, hit, x=0.0, y=0.0):
    return asyncio.run(dungeon.mouse.right_click(hit, x, y))


def test_a_click_collects_a_check_and_a_right_click_takes_that_back():
    name = "Eastern Palace - Compass Chest"
    dungeon = a_map("Eastern_Palace")
    hit = Hit(node=Node(*checks[name]["tile"]), check=name)
    click(dungeon, hit)
    assert dungeon.tracker.progress.collected == {name}
    right_click(dungeon, hit)
    assert dungeon.tracker.progress.collected == set()


def test_a_click_on_a_boss_picks_it_and_a_right_click_takes_that_back():
    tile = next(iter(BOSS_ROOMS))
    dungeon = a_map(picks=["Arrghus", None])
    hit = Hit(node=Node(*tile), boss=tile)
    click(dungeon, hit)
    assert dungeon.model.bosses == {tile: "Arrghus"}
    # The second pick is None, as when the picker is closed: the boss stays set
    click(dungeon, hit)
    assert dungeon.model.bosses == {tile: "Arrghus"}
    right_click(dungeon, hit)
    assert dungeon.model.bosses == {}


def test_a_click_on_agahnim_in_his_room_marks_him_beaten_and_a_right_click_takes_that_back():
    dungeon = a_map("Castle_Tower")
    progress = dungeon.tracker.progress
    node = Node(*AGAHNIM_ROOM)
    (agahnim,) = dungeon.model.boss_spots(node)
    hit = Hit(node=node, boss=agahnim.tile)
    assert agahnim.boss == AGAHNIM and drawing.boss_picture_opacity(progress, agahnim) == 1 and hover.boss_text(progress, agahnim) == "Boss: Agahnim"
    click(dungeon, hit)
    # No boss is picked for his room. He is drawn as a collected check is
    assert BEAT_AGAHNIM in progress.items and dungeon.model.bosses == {} and dungeon.tracker.ui.offered == []
    assert drawing.boss_picture_opacity(progress, agahnim) == drawing.COLLECTED_OPACITY and hover.boss_text(progress, agahnim) == "Boss: Agahnim   (beaten)"
    right_click(dungeon, hit)
    assert BEAT_AGAHNIM not in progress.items


def test_an_enemys_kind_is_picked_by_a_right_click_only_in_a_seed_with_enemies_shuffled():
    room = KILL_ROOMS["PoD Mimics 1"]
    enemy = (room.room, room.enemies[0].number)
    dungeon = a_map("Palace_of_Darkness", picks=["Stalfos", mouse.CLEAR])
    hit = Hit(node=Node(*room.tile), enemy=enemy)
    kinds = dungeon.tracker.progress.enemy_kinds
    right_click(dungeon, hit)
    assert kinds == {} and dungeon.tracker.ui.offered == []

    dungeon.tracker.set_option("enemy_shuffle", True)
    right_click(dungeon, hit)
    assert kinds == {enemy: "Stalfos"}
    # An enemy that is no check has nothing for a click to collect
    click(dungeon, hit)
    assert kinds == {enemy: "Stalfos"} and dungeon.tracker.progress.collected == set()
    right_click(dungeon, hit)
    assert kinds == {}


def test_a_collected_enemy_that_a_kill_room_keeps_drawn_is_taken_back_by_a_right_click_on_the_same_square():
    room = KILL_ROOMS["PoD Mimics 1"]
    dungeon = a_map("Palace_of_Darkness")
    tracker, model = dungeon.tracker, dungeon.model
    model.add_tile(room.tile, has_been_lit=True)
    for option, value in (("enemy_drop_mode", "underworld"), ("enemy_shuffle", True), ("hide_cleared", True)):
        tracker.set_option(option, value)

    def squares():
        return {spot.sprite: (spot.name, spot.x, spot.y) for node in model.nodes() for spot in model.checks_drawn(node) if spot.sprite is not None}

    before = squares()
    sprite = (room.room, room.enemies[0].number)
    hit = Hit(node=Node(*room.tile), check=before[sprite][0], enemy=sprite)
    click(dungeon, hit)
    assert tracker.progress.collected == {hit.check} and squares() == before
    right_click(dungeon, hit)
    assert tracker.progress.collected == set() and tracker.ui.offered == []


def test_with_enemies_shuffled_a_right_click_on_an_enemys_square_picks_its_kind_until_it_is_collected():
    tile = KILL_ROOMS["PoD Mimics 1"].tile
    dungeon = a_map("Palace_of_Darkness", picks=["Stalfos", "Raven", mouse.CLEAR])
    tracker, model = dungeon.tracker, dungeon.model
    model.add_tile(tile, has_been_lit=True)
    tracker.set_option("enemy_drop_mode", "underworld")
    tracker.set_option("enemy_shuffle", True)
    hold(model, frozenset())

    def square():
        return next(spot for node in model.nodes() for spot in model.checks_drawn(node) if spot.name == drop.name)

    drop = next(drop for drop in DROPS[tile] if drop.kind == "enemy")
    hit = Hit(node=Node(*tile), check=drop.name, enemy=(drop.room, drop.slot))
    counted = len(tracker.drop_checks(tile))

    def look():
        return drawing.check_square(model, square())

    assert look().picture == drawing.SKULL_ICON

    # A kind that drops: the square has its picture, and is blocked until the player can kill it
    right_click(dungeon, hit)
    assert tracker.progress.enemy_kinds == {(drop.room, drop.slot): "Stalfos"}
    assert look().picture == drawing.Picture("enemy", "Stalfos")
    assert not model.is_cleared(square()) and len(tracker.drop_checks(tile)) == counted
    # One that drops nothing is no check: done with, not counted, and no click collects it
    right_click(dungeon, hit)
    assert model.is_cleared(square()) and len(tracker.drop_checks(tile)) == counted - 1
    click(dungeon, hit)
    assert tracker.progress.collected == set()
    # Clear is back to not known
    right_click(dungeon, hit)
    assert tracker.progress.enemy_kinds == {} and look().picture == drawing.SKULL_ICON

    # Once collected, a right click takes that back, as on any check
    click(dungeon, hit)
    right_click(dungeon, hit)
    assert tracker.progress.collected == set() and len(tracker.ui.offered) == 3


def test_dragging_an_entrances_marker_moves_the_entrances_node():
    dungeon = a_map("Hyrule_Castle")
    model = dungeon.model
    entrance, room = model.marker_node("Sewer Drop"), model.rooms.node("Sewer Drop")
    before = positions(model)
    press = dungeon.mouse.press(Hit(icon="Sewer Drop"), entrance)
    assert press.drag(40.0, 25.0)
    asyncio.run(press.release(clicked=False))
    assert entrance != room and model.pos[entrance] == [before[entrance][0] + 40.0, before[entrance][1] + 25.0]
    assert tuple(model.pos[room]) == before[room]
    # It is no supertile of the map, so it is not offered to be removed
    assert not dungeon.can_remove(entrance.tile)


def test_a_click_on_an_annotation_clicks_its_door_and_a_right_click_removes_it():
    dungeon = a_map(picks=["Bow"])
    model = dungeon.model
    door = next(door for tile in model.tiles for door in open_doors(model, tile))
    right_click(dungeon, Hit(door=door))
    assert dungeon.tracker.ui.offered == ["icon"] and model.special_doors[door] == "Bow"

    click(dungeon, Hit(icon=door))
    assert dungeon.selected_door == door
    # A click on the background cancels the link
    click(dungeon, Hit())
    assert dungeon.selected_door is None
    right_click(dungeon, Hit(icon=door))
    assert door not in model.special_doors


def test_a_click_on_an_entrances_icon_does_not_click_its_door():
    dungeon = a_map()
    door = next(door for tile in dungeon.model.tiles for door in open_doors(dungeon.model, tile))
    dungeon.annotate(door, next(iter(dungeon_lobbies[dungeon.model.tab_world])))
    assert door in dungeon.model.lobby_door_names()
    click(dungeon, Hit(icon=door))
    assert dungeon.selected_door is None


def test_a_click_on_a_drops_marker_says_the_player_can_use_it_and_a_right_click_takes_that_back():
    dungeon = a_map("Hyrule_Castle")
    hit = Hit(icon="Sewer Drop")
    click(dungeon, hit)
    assert not dungeon.model.assumed("Sewer Drop")
    right_click(dungeon, hit)
    assert dungeon.model.assumed("Sewer Drop")


def test_a_right_click_removes_a_link_the_player_made_and_does_nothing_to_another_line():
    dungeon = a_map()
    model = grow(dungeon.model, 5)
    made = next(edge for edge in model.edges() if edge.link is not None)
    other = next(edge for edge in model.edges() if edge.link is None)
    right_click(dungeon, Hit(edge=other))
    assert dungeon.tracker.ui.offered == [] and made.link in model.door_links
    right_click(dungeon, Hit(edge=made))
    assert made.link not in model.door_links


def test_a_rooms_menu_pins_it_and_asks_before_removing_it():
    dungeon = a_map(picks=[mouse.PIN, mouse.REMOVE], answers=[YES])
    model = dungeon.model
    model.add_link(*next_link(model))
    added = list(dungeon.tiles)[-1]
    node = next(node for node in model.nodes() if node.tile == added)
    right_click(dungeon, Hit(node=node))
    assert node in model.fixed
    assert dungeon.tracker.ui.offered == [(mouse.PIN, mouse.REMOVE)]
    right_click(dungeon, Hit(node=node))
    assert dungeon.tracker.ui.offered[-1] == (mouse.UNPIN, mouse.REMOVE)
    assert node.tile not in dungeon.tiles


def test_the_backgrounds_menu_adds_a_supertile_where_it_was_opened_and_leaves_the_view_to_the_ui():
    dungeon = a_map()
    tile = next(tile for tile in SUPERTILES if tile not in dungeon.unavailable_tiles())
    dungeon.tracker.ui.picks = [mouse.ADD, tile, mouse.FIT, mouse.RELAYOUT]
    assert right_click(dungeon, Hit(), 500.0, 400.0) is None
    assert tile in dungeon.tiles
    assert right_click(dungeon, Hit()) == mouse.FIT
    assert right_click(dungeon, Hit()) == mouse.RELAYOUT


def test_a_double_click_adds_a_supertile_beyond_a_door_or_where_the_background_was_clicked():
    dungeon = a_map()
    door = next(door for tile in dungeon.model.tiles for door in open_doors(dungeon.model, tile))
    places = []
    dungeon.add_tile = lambda tile, x, y: places.append((tile, x, y))
    dungeon.tracker.ui.picks = [(1, 1), (2, 2)]
    asyncio.run(dungeon.mouse.double_click(Hit(door=door), 0.0, 0.0))
    asyncio.run(dungeon.mouse.double_click(Hit(), 30.0, 40.0))
    assert places == [((1, 1), *dungeon.place_beyond(door)), ((2, 2), 30.0, 40.0)]


def test_dragging_moves_what_was_pressed_on_or_else_the_view():
    dungeon = a_map()
    model = grow(dungeon.model, 5)
    node = next(n for n in model.nodes() if len(model.blocks.of(n)) > 1)
    before = positions(model)

    press = dungeon.mouse.press(Hit(node=node), node)
    assert press.drag(10.0, 0.0)
    asyncio.run(press.release(clicked=True))
    assert model.pos[node][0] == before[node][0] + 10.0 and not model.held
    # A press on a link that is drawn over a room drags that room
    edge = next(edge for edge in model.edges() if edge.link is not None)
    assert dungeon.mouse.press(Hit(edge=edge), node).node == node
    # A press on the background drags no room: drag() returns False, and the UI pans the view
    assert not dungeon.mouse.press(Hit(), None).drag(10.0, 0.0)


def test_a_ctrl_click_pins_the_block_and_a_middle_click_keeps_a_room_expanded():
    dungeon = a_map()
    model = grow(dungeon.model, 5)
    node = next(n for n in model.nodes() if len(model.blocks.of(n)) > 1)
    dungeon.mouse.ctrl_click(Hit(node=node), node)
    assert model.fixed == set(model.blocks.of(node))
    dungeon.mouse.middle_click(Hit(node=node))
    assert node in model.kept_expanded
