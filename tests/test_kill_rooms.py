"""Kill rooms: the rooms whose ways out, or whose chest, take killing the enemies in them."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QToolButton

from data.doors_sprite_data import REACHABLE, dungeon_lobbies
from gui.Doors import drawing, kill_rooms, seed_settings
from gui.Doors.checks import DROPS, SHUFFLED_ENEMIES
from gui.Doors.choices import CLEAR
from gui.Doors.graph_model import THUMB, CheckState, DoorState
from gui.Doors.kill_rooms import KILL_ROOMS, KILL_ROOMS_BY_SPRITE, NA, PICKS, ROOMS_BY_TILE, clearing
from gui.Doors.kill_rooms import EnemySprite
from gui.Doors.logic import SWORDLESS, Progress, holds
from gui.Doors.room_map import ENEMY_DROP
from gui.Doors.rules import boss_rules
from gui.qt.pickers import EnemyPicker
from support import At, hold, model_leading_to, new_model, new_tracker

# In the original game: a red mimic, which dies only to arrows, and two green ones
ROOM = "PoD Mimics 1"
RED = KILL_ROOMS[ROOM].enemies[0].number


def mimic_room(way_in, **flags):
    """A map of the room's supertile, with a way in at one of the room's doors."""
    model = new_model("Palace_of_Darkness", **flags)
    model.add_tile(KILL_ROOMS[ROOM].tile, has_been_lit=True)
    model.annotate(way_in, REACHABLE, [])
    return model


def pick_kind(model, room, number, kind):
    """Make this the kind picked for one of a kill room's enemies."""
    model.progress.enemy_kinds[(KILL_ROOMS[room].room, number)] = kind
    model.held_changed()


def test_an_enemy_can_be_picked_as_anything_enemy_shuffle_can_place():
    assert {"Stalfos", "Beamos", "DebirandoPit", "Wallmaster"} <= set(PICKS)
    assert {file.stem for file in kill_rooms.PICTURES.glob("*.png")} == set(PICKS)


def test_a_kind_that_need_not_be_killed_leaves_a_kill_room_as_it_is():
    assert clearing("GT Tile Room", ("Terrorpin", "Beamos"), False) == clearing("GT Tile Room", ("Terrorpin", NA), False)
    assert clearing("GT Tile Room", ("AntiFairy", "DebirandoPit"), False) is True


def test_a_kind_left_out_as_the_twin_of_another_takes_the_same_to_kill():
    room = "Ice Jelly Key"  # three enemies
    for twin, kind in kill_rooms.TWINS.items():
        assert clearing(room, (twin,) * 3, False) == clearing(room, (kind,) * 3, False)


def test_killing_a_rooms_enemies_takes_what_the_randomizer_says_it_does():
    def original(room):
        return new_model("Ganons_Tower").kill_rule(room)

    assert original(ROOM) == "Bow"
    # A Terrorpin has to be flipped with the hammer, and a Stalfos Knight bombed
    assert original("PoD Turtle Party") == "Hammer"
    assert original("Ice Stalfos Hint") == "Bombs"
    # Nothing in the tile room has to be killed: a seed with enemies shuffled can put something there that does
    assert original("GT Tile Room") is True
    assert clearing("GT Tile Room", ("Terrorpin", NA), False) == "Hammer"


def test_an_enemy_with_less_health_in_one_world_is_taken_as_having_the_less():
    # A dungeon's rooms are in whichever world the seed joins them to. Five Ravens take five bombs in the light
    # world and ten in the dark, where a room's are eight at the most
    assert holds(clearing("Desert Four Statues", ("Raven",) * 5, False), frozenset({"Bombs"}))


def test_a_kill_rooms_door_that_is_a_way_in_to_the_dungeon_takes_no_killing():
    model = new_model("Ganons_Tower")
    way = "GT DMs Room SW"
    model.add_tile(KILL_ROOMS["GT DMs Room"].tile, has_been_lit=True)
    hold(model, frozenset())
    assert model.door_state(way) is DoorState.BLOCKED
    lobbies = dungeon_lobbies[model.tab_world]
    model.annotate(way, next(iter(lobbies)), lobbies)
    assert model.door_state(way) is DoorState.LINKED


def kill_room_squares(model, room=None):
    """The squares drawn of the kill rooms' enemies, or of one room's, in the order they are drawn."""
    spots = [spot for node in model.nodes() for spot in model.checks_drawn(node) if spot.sprite in KILL_ROOMS_BY_SPRITE]
    return [spot for spot in spots if room is None or KILL_ROOMS_BY_SPRITE[spot.sprite] == room]


def test_an_enemy_has_one_square_where_it_stands_whether_or_not_it_is_a_check():
    def places(enemy_drop_mode):
        model = new_model("Ganons_Tower", enemy_shuffle=True, enemy_drop_mode=enemy_drop_mode)
        for tile in ROOMS_BY_TILE:
            model.add_tile(tile, has_been_lit=True)
        spots = kill_room_squares(model)
        assert len({spot.sprite for spot in spots}) == len(spots)
        return {spot.sprite: (spot.x, spot.y) for spot in spots}

    assert places("none") == places("underworld")
    red = KILL_ROOMS[ROOM].enemies[0]
    assert places("none")[(KILL_ROOMS[ROOM].room, RED)] == ((red.x / 512 - 0.5) * THUMB, (red.y / 512 - 0.5) * THUMB)


def test_the_square_of_a_key_is_that_of_the_enemy_that_drops_it():
    room = "Hyrule Dungeon Armory Boomerang"
    model = new_model("Hyrule_Castle", enemy_shuffle=True)
    model.add_tile(KILL_ROOMS[room].tile, has_been_lit=True)
    (spot,) = kill_room_squares(model, room)
    key = drawing.check_square(model, spot).picture
    assert spot.name == "Hyrule Castle - Boomerang Guard Key Drop" and key == drawing.CHECK_PICTURES["enemy"]
    # Once its kind is picked it has the enemy's picture
    pick_kind(model, room, spot.sprite[1], "Stalfos")
    (spot,) = kill_room_squares(model, room)
    assert drawing.check_square(model, spot).picture == drawing.Picture("enemy", "Stalfos")


def test_with_the_checks_not_shown_an_enemys_square_is_its_kill_rooms_alone():
    room = "Hyrule Dungeon Armory Boomerang"
    model = new_model("Hyrule_Castle", enemy_shuffle=True, show_checks=False)
    model.add_tile(KILL_ROOMS[room].tile, has_been_lit=True)
    (spot,) = kill_room_squares(model, room)
    assert spot.name is None and drawing.check_square(model, spot).picture == drawing.SKULL_ICON


def test_an_enemy_that_enemy_shuffle_leaves_alone_is_of_its_kind_in_the_original_game():
    settings = seed_settings.DEFAULTS | {"enemy_shuffle": True}
    enemies = [drop for drops in DROPS.values() for drop in drops if drop.kind == "enemy"]
    left_alone = next(drop for drop in enemies if (drop.room, drop.slot) not in SHUFFLED_ENEMIES)
    changed = next(drop for drop in enemies if (drop.room, drop.slot) in SHUFFLED_ENEMIES)
    assert kill_rooms.kind_of(left_alone, settings, Progress()) in EnemySprite.__members__
    assert kill_rooms.kind_of(changed, settings, Progress()) is None


def test_a_dungeons_counts_have_an_enemy_the_items_do_not_kill_as_one_that_cannot_be_collected():
    model = mimic_room("PoD Mimics 1 SW")
    drop = next(drop for drop in DROPS[KILL_ROOMS[ROOM].tile] if drop.kind == "enemy" and drop.slot == RED)

    def counts():
        found = model.check_counts(lambda tile: [drop] if tile == KILL_ROOMS[ROOM].tile else [])
        return found.in_logic, found.out_of_logic

    hold(model, frozenset({"Fighter Sword"}))
    without_the_bow = counts()
    hold(model, frozenset({"Bow"}))
    assert counts() == (without_the_bow[0] + 1, without_the_bow[1] - 1)


def test_a_way_of_killing_that_takes_more_magic_than_one_bar_takes_enough_magic():
    # Five Pengators: ten shots of the fire rod, where a bar is eight
    rule = clearing("Ice Pengator Trap", ("Pengator",) * 5, False)
    assert not holds(rule, frozenset({"Fire Rod"}))
    assert holds(rule, frozenset({"Fire Rod", "Bottle"}))
    assert holds(rule, frozenset({"Fire Rod", "Magic Upgrade (1/2)"}))
    # Four take eight
    assert holds(clearing("Ice Pengator Trap", ("Pengator",) * 4 + (NA,), False), frozenset({"Fire Rod"}))


def test_a_boss_that_takes_more_magic_than_one_bar_takes_enough_magic():
    # With the fire rod alone: twenty shots of it
    usual, _on_ice = boss_rules["Kholdstare"]
    assert not holds(usual, frozenset({"Fire Rod", "Bottle"}))
    assert holds(usual, frozenset({"Fire Rod", "Bottle", "2 Bottles"}))
    assert holds(usual, frozenset({"Fire Rod", "Magic Upgrade (1/2)", "Magic Upgrade (1/4)"}))


def test_bombos_melts_kholdstares_shell_with_a_sword_or_in_a_swordless_seed():
    for rule in boss_rules["Kholdstare"]:
        assert not holds(rule, frozenset({"Bombos", "Hammer"}))
        assert holds(rule, frozenset({"Bombos", "Hammer", "Fighter Sword", "Master Sword"}))
    usual, _on_ice = boss_rules["Kholdstare"]
    assert holds(usual, frozenset({"Bombos", "Hammer", SWORDLESS}))


def test_item_functionality_reaches_the_bosses_and_the_kill_rooms():
    def facts(functionality):
        return seed_settings.facts(seed_settings.DEFAULTS | {"item_functionality": functionality})

    # Blind on ice: the Cane of Byrna is protection in a normal seed alone
    _usual, on_ice = boss_rules["Blind"]
    held = frozenset({"Cane of Somaria", "Cane of Byrna"})
    assert [holds(on_ice, held | facts(each)) for each in ("normal", "hard", "expert")] == [True, False, False]
    # A Hinox takes more of the Cane of Byrna's magic than one bar holds: a bottle is good for a whole bar more,
    # for half of one, or for a quarter
    rule = clearing("Hyrule Dungeon Armory Main", ("Hinox",), False)
    held = frozenset({"Cane of Byrna", "Bottle"})
    assert [holds(rule, held | facts(each)) for each in ("normal", "hard", "expert")] == [True, False, False]
    assert [holds(rule, held | {"2 Bottles"} | facts(each)) for each in ("normal", "hard", "expert")] == [True, True, False]


def test_a_kill_rooms_way_out_takes_killing_the_enemies_it_has():
    model = mimic_room("PoD Mimics 1 SW")
    way = "PoD Mimics 1 NW"
    hold(model, frozenset({"Fighter Sword"}))
    assert model.door_state(way) is DoorState.BLOCKED
    hold(model, frozenset({"Bow"}))
    assert model.door_state(way) is DoorState.OPEN


def test_without_enemies_shuffled_an_enemys_square_is_of_its_kind_in_the_original_game():
    model = mimic_room("PoD Mimics 1 SW")
    drop = next(drop for drop in DROPS[KILL_ROOMS[ROOM].tile] if drop.kind == "enemy" and drop.slot == RED)
    assert drawing.check_square(model, model.drop_spot(drop, 0.0, 0.0)).picture == drawing.Picture("enemy", "RedMimic")
    hold(model, frozenset({"Fighter Sword"}))
    assert model.check_state(drop.name) is CheckState.BLOCKED
    hold(model, frozenset({"Bow"}))
    assert model.check_state(drop.name) is CheckState.OPEN


def test_with_enemies_shuffled_a_kill_room_takes_killing_the_enemies_picked_for_it():
    model = mimic_room("PoD Mimics 1 SW", enemy_shuffle=True)
    way = "PoD Mimics 1 NW"
    hold(model, frozenset({"Fighter Sword"}))
    # Nothing is known of its enemies yet
    assert model.door_state(way) is DoorState.OPEN
    pick_kind(model, ROOM, RED, "RedMimic")
    assert model.door_state(way) is DoorState.BLOCKED
    pick_kind(model, ROOM, RED, "Stalfos")
    assert model.door_state(way) is DoorState.OPEN
    # What was picked is for a seed with enemies shuffled
    model.settings["enemy_shuffle"] = False
    model.update()
    assert model.door_state(way) is DoorState.BLOCKED


def test_only_the_enemies_the_items_do_not_kill_are_marked():
    model = new_model("Castle_Tower", enemy_shuffle=True)
    room = "Tower Gold Knights"
    first, second = (enemy.number for enemy in KILL_ROOMS[room].enemies)

    def unkilled():
        number = KILL_ROOMS[room].room
        return {slot for slot in (first, second) if model.is_unkilled(model.enemy_spot(None, 0.0, 0.0, ENEMY_DROP, (number, slot)))}

    hold(model, frozenset({"Fighter Sword", "Ice Rod"}))
    pick_kind(model, room, first, "RedMimic")
    pick_kind(model, room, second, "Stalfos")
    assert unkilled() == {first}
    # Each of these dies to what is held, but the randomizer's rule for the two together asks for more
    pick_kind(model, room, first, "Raven")
    pick_kind(model, room, second, "Buzzblob")
    assert unkilled() == {first, second}
    hold(model, frozenset({"Bow"}))
    assert unkilled() == set()


def test_a_kill_rooms_door_inside_its_supertile_is_drawn_as_blocked_while_its_enemies_cannot_be_killed():
    model = new_model("Eastern_Palace")
    model.add_tile(KILL_ROOMS["Eastern Single Eyegore"].tile, has_been_lit=True)
    way = "Eastern Single Eyegore NE"
    hold(model, frozenset({"Fighter Sword"}))
    assert model.door_state(way) is DoorState.BLOCKED
    hold(model, frozenset({"Bow"}))
    assert model.door_state(way) is DoorState.INTERIOR


def test_a_door_a_seed_can_make_a_trap_door_takes_killing_them_once_marked_as_one():
    way = "Eastern Single Eyegore ES"
    model = new_model("Eastern_Palace")
    model.add_tile(KILL_ROOMS["Eastern Single Eyegore"].tile, has_been_lit=True)
    model.annotate("Eastern Single Eyegore NE", REACHABLE, [])
    hold(model, frozenset())
    assert model.door_state(way) is DoorState.OPEN
    model.annotate(way, "Trap Door", [])
    assert model.door_state(way) is DoorState.BLOCKED


def test_a_kill_rooms_chest_takes_killing_its_enemies():
    name = "Castle Tower - Room 03"
    model = model_leading_to(name, "Castle_Tower")
    hold(model, frozenset())
    assert model.check_state(name) is CheckState.BLOCKED
    hold(model, frozenset({"Fighter Sword"}))
    assert model.check_state(name) is CheckState.OPEN


def test_the_kinds_picked_are_saved_and_an_older_files_are_loaded():
    sprite = (KILL_ROOMS[ROOM].room, RED)
    tracker = new_tracker()
    tracker.set_enemy_kind(*sprite, "Stalfos")
    loaded = new_tracker()
    loaded.load_data(tracker.tracker_data())
    assert loaded.progress.enemy_kinds == {sprite: "Stalfos"}
    # An older file has them in each dungeon's entry, by kill room
    older = new_tracker().tracker_data()
    del older["enemy_kinds"]
    older["Palace_of_Darkness"]["enemies"] = {ROOM: {RED: "Raven"}}
    loaded.load_data(older)
    assert loaded.progress.enemy_kinds == {sprite: "Raven"}


def test_an_enemy_is_named_on_hover_and_its_kind_picked_by_clicking(window, app, monkeypatch):
    window.select_tab("Palace_of_Darkness")
    page = window.pages["Palace_of_Darkness"]
    page.model.add_tile(KILL_ROOMS[ROOM].tile, has_been_lit=True)
    window.tracker.set_option("enemy_shuffle", True)
    page.fit_view()
    app.processEvents()
    # A green one: the red one stands under a door's dot
    sprite = (KILL_ROOMS[ROOM].room, KILL_ROOMS[ROOM].enemies[1].number)
    node, spot = next((n, s) for n in page.model.nodes() for s in page.model.checks_drawn(n) if s.sprite == sprite)
    x, y = page.model.pos[node]
    on_it = page.view.mapFromScene(QPointF(x + spot.x, y + spot.y))
    viewport = page.view.viewport()

    page.set_hover(page.hit_at(At(on_it)))
    assert page.status.text() == f"{ROOM}: ?"
    async def pick_enemy():
        asked.append(True)
        return NA

    # A right click picks its kind
    asked = []
    monkeypatch.setattr(window, "pick_enemy", pick_enemy)
    QTest.mouseClick(viewport, Qt.MouseButton.RightButton, pos=on_it)
    kinds = window.tracker.progress.enemy_kinds
    assert kinds == {sprite: NA}
    page.set_hover(page.hit_at(At(on_it)))
    assert page.status.text() == f"{ROOM}: {NA}"

    # In any other seed the enemy there is the original game's, which no click changes
    window.tracker.set_option("enemy_shuffle", False)
    page.set_hover(page.hit_at(At(on_it)))
    assert page.status.text() == f"{ROOM}: GreenEyegoreMimic"
    asked.clear()
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=on_it)
    QTest.mouseClick(viewport, Qt.MouseButton.RightButton, pos=on_it)
    assert not asked and kinds == {sprite: NA}


def test_without_enemies_shuffled_the_original_enemies_that_cannot_be_killed_are_drawn():
    model = new_model("Palace_of_Darkness")
    model.add_tile(KILL_ROOMS[ROOM].tile, has_been_lit=True)

    def drawn():
        return [(spot.enemy, drawing.check_square(model, spot).picture) for spot in kill_room_squares(model, ROOM)]

    # The game draws the kind as a mimic in this room, and as an Eyegore in Eastern Palace
    red, green = (("RedEyegoreMimic", drawing.Picture("enemy", "RedMimic")), ("GreenEyegoreMimic", drawing.Picture("enemy", "GreenMimic")))
    hold(model, frozenset({"Fighter Sword"}))
    assert drawn() == [red]
    hold(model, frozenset())
    assert drawn() == [red, green, green]
    hold(model, frozenset({"Bow"}))
    assert drawn() == []


def test_the_enemies_on_screen_change_when_the_items_held_do(window, app):
    window.select_tab("Palace_of_Darkness")
    page = window.pages["Palace_of_Darkness"]
    page.model.add_tile(KILL_ROOMS[ROOM].tile, has_been_lit=True)
    page.rebuild()
    app.processEvents()
    node = next(n for n in page.model.nodes() if any(spot.sprite in KILL_ROOMS_BY_SPRITE for spot in page.model.checks_drawn(n)))

    def on_screen():
        return [drawing.check_square(page.model, spot).picture for spot in page._doors[node].checks if spot.sprite in KILL_ROOMS_BY_SPRITE]

    red, green = drawing.Picture("enemy", "RedMimic"), drawing.Picture("enemy", "GreenMimic")

    assert on_screen() == [red, green, green]
    window.tracker.set_held(frozenset({"Fighter Sword"}), {})
    assert on_screen() == [red]
    window.tracker.set_held(frozenset({"Fighter Sword", "Bow"}), {})
    assert on_screen() == []
    window.tracker.set_held(frozenset(), {})
    assert on_screen() == [red, green, green]


def test_the_enemy_picker_has_every_kind_na_and_clear(window):
    picker = EnemyPicker(window, window.assets)
    buttons = {button.objectName(): button for button in picker.findChildren(QToolButton)}
    assert set(buttons) == {*PICKS, NA, CLEAR}
    assert not [pick for pick in PICKS if buttons[pick].icon().isNull()]
    buttons["Stalfos"].click()
    assert picker.choice == "Stalfos"
