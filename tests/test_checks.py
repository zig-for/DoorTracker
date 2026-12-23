"""Checks drawn on the cards."""

import asyncio
import itertools
from types import SimpleNamespace

from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from data.doors_data import regions_to_doors
from data.doors_sprite_data import REACHABLE
from gui.Doors.checks import CAVE_DROPS, DROPS, checks
from gui.Doors.graph_model import CHECKS_BY_TILE
from gui.Doors.room_map import CHECK_SIZE, CheckState, DoorState
from gui.Doors import drawing, seed_settings
from gui.Doors.mouse import Hit
from gui.Doors.logic import HEARTS, ITEMS_AT, ITEMS_LENGTH, ORANGE, READABLE, holds, items_held, with_hearts
from gui.Doors.rooms import DOORS, MIRROR_ROUTE, MIRROR_ROUTE_ENTRANCE, SPLIT, SUPERTILES, Node, tile_of
from gui.Doors.rules import check_regions, check_rules, passage_rules, seeded_rules
from gui.Doors.style import BLOCKED, CHECK_COLLECTED, DOOR_OPEN
from support import At, hold, model_leading_to, new_model

# After the tracker's own modules, which make the randomizer importable
from ALttPDoorRandomizer import MultiClient, PotShuffle  # noqa: E402
from ALttPDoorRandomizer.BaseClasses import PotFlags, PotItem  # noqa: E402


def test_every_check_is_drawn_on_exactly_one_part_of_its_supertile():
    model = new_model()
    for tile, names in CHECKS_BY_TILE.items():
        drawn = [spot.name for part in range(SPLIT.part_count(tile)) for spot in model.check_spots(Node(*tile, part)) if spot.name is not None]
        with_a_key = [drop.name for drop in DROPS.get(tile, ()) if drop.key is not None]
        assert sorted(drawn) == sorted([*names, *with_a_key]), tile


def test_a_check_is_drawn_on_the_part_its_region_is_in():
    model = new_model()
    for name, check in checks.items():
        doors = [door for door in regions_to_doors.get(check_regions[name], ()) if door in DOORS and DOORS[door].tile == check.tile]
        if doors:
            assert name in [spot.name for spot in model.check_spots(SPLIT.node(doors[0]))], name


def test_a_passage_that_takes_a_lever_opens_once_the_lever_can_be_reached():
    # The chests are down a ladder that is under water until the swamp is drained
    name = "Swamp Palace - Flooded Room - Left"
    model = new_model("Swamp_Palace")
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.add_lobby_door("Swamp Flooded Room Up Stairs", "Swamp_Palace")
    model.update()
    hold(model, frozenset({"Flippers", "Hookshot", "Hammer"}))
    assert model.check_state(name) is CheckState.BLOCKED
    # A way to the part of the room with the lever
    model.add_lobby_door("Swamp Drain Right Up Stairs", "Swamp_Palace")
    model.update()
    assert model.check_state(name) is CheckState.OPEN


def test_items_are_read_from_the_save_data():
    save = bytearray(ITEMS_LENGTH)
    # Hammer, mitts, a swordless seed's sword byte, the red shield, red boomerang, something in the second bottle,
    # bombs, five hearts, and the big keys of Thieves' Town and Turtle Rock
    equipment = {0x34B: 1, 0x354: 2, 0x359: 0xFF, 0x35A: 2, 0x38C: 0x40, 0x35D: 3, 0x370: 10, 0x36C: 0x28, 0x366: 0x18}
    for address, value in equipment.items():
        save[address - ITEMS_AT] = value
    held = {"Hammer", "Power Glove", "Titans Mitts", "Blue Shield", "Red Shield", "Red Boomerang", "Bottle", "Bombs"}
    assert items_held(bytes(save)) == held | {"Big Key (Thieves Town)", "Big Key (Turtle Rock)"} | set(HEARTS[:5])
    # The sword byte is one of the seed's settings. Zelda still to deliver is a standard seed
    assert seed_settings.read(bytes(save)) == {"swordless": True, "mode": "standard"}
    # The game's progress, at what it is once Zelda is in the sanctuary: the mode can no longer be told
    save[0x3C5 - ITEMS_AT] = 2
    assert "Zelda Delivered" in items_held(bytes(save))
    assert seed_settings.read(bytes(save)) == {"swordless": True}
    # The green pendant, the first crystal, a flute that works, and the progress once Agahnim is beaten
    for address, value in {0x374: 0x04, 0x37A: 0x02, 0x38C: 0x01, 0x3C5: 3}.items():
        save[address - ITEMS_AT] = value
    assert {"Green Pendant", "Crystal 1", "Ocarina", "Ocarina (Activated)", "Beat Agahnim 1"} <= items_held(bytes(save))
    assert "Red Pendant" not in items_held(bytes(save))


def test_a_check_is_blocked_until_the_item_its_rule_names_is_held():
    name = "Thieves' Town - Big Chest"
    model = model_leading_to(name, "Thieves_Town")
    hold(model, frozenset({"Big Key (Thieves Town)"}))
    assert model.check_state(name) is CheckState.BLOCKED
    hold(model, frozenset({"Big Key (Thieves Town)", "Hammer"}))
    assert model.check_state(name) is CheckState.OPEN


def test_a_check_can_take_a_number_of_hearts():
    # The chest is across spikes: four hearts to walk them, or something that keeps the player from harm
    name = "Misery Mire - Spike Chest"
    model = model_leading_to(name, "Misery_Mire")
    hold(model, with_hearts(frozenset(), 3))
    assert model.check_state(name) is CheckState.BLOCKED
    hold(model, with_hearts(frozenset(), 4))
    assert model.check_state(name) is CheckState.OPEN
    hold(model, frozenset({"Cape"}))
    assert model.check_state(name) is CheckState.OPEN


def test_a_big_chest_takes_the_big_key_of_the_tab_it_is_on():
    name = "Eastern Palace - Big Chest"
    for tab, key in (("Eastern_Palace", "Big Key (Eastern Palace)"), ("Hyrule_Castle", "Big Key (Escape)")):
        model = model_leading_to(name, tab)
        hold(model, frozenset({"Big Key (Desert Palace)"}))
        assert model.check_state(name) is CheckState.BLOCKED, tab
        hold(model, frozenset({key}))
        assert model.check_state(name) is CheckState.OPEN, tab


def test_a_check_past_a_door_marked_as_a_big_key_door_is_blocked_until_the_big_key_is_held():
    # The chest is down the stairs from the lobby
    name = "Tower of Hera - Big Key Chest"
    model = new_model("Tower_of_Hera")
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.add_lobby_door("Hera Lobby S", "Tower_of_Hera")
    model.add_link("Hera Lobby Key Stairs", "Hera Tile Room Up Stairs")
    without = frozenset(READABLE - {"Big Key (Tower of Hera)"})
    hold(model, without)
    assert model.check_state(name) is CheckState.OPEN
    model.annotate("Hera Lobby Key Stairs", "Big Key Door", [])
    assert model.check_state(name) is CheckState.BLOCKED
    hold(model, without | {"Big Key (Tower of Hera)"})
    assert model.check_state(name) is CheckState.OPEN
    # The mark is for its own side of the door
    hold(model, without)
    model.remove_annotation("Hera Lobby Key Stairs")
    model.annotate("Hera Tile Room Up Stairs", "Big Key Door", [])
    assert model.check_state(name) is CheckState.OPEN


def test_the_switch_rooms_door_takes_the_cane_or_the_block_dropped_from_above():
    door = "Ice Switch Room SE"
    model = new_model("Ice_Palace")
    for name in (door, "Ice Crystal Right ES", "Ice Refill WS"):
        model.add_tile(DOORS[name].tile, has_been_lit=True)
    model.add_lobby_door("Ice Switch Room ES", "Ice_Palace")
    model.update()
    hold(model, frozenset())
    assert model.door_state(door) is DoorState.BLOCKED
    hold(model, frozenset({"Cane of Somaria"}))
    assert model.door_state(door) is DoorState.OPEN
    # A way to the room the block is pushed down from, which is behind its blue barrier, and on to a crystal switch
    # with something to hit it
    hold(model, frozenset({"Hookshot"}))
    model.add_lobby_door("Ice Crystal Right ES", "Ice_Palace_2")
    model.update()
    assert model.door_state(door) is DoorState.BLOCKED
    model.add_link("Ice Crystal Left WS", "Ice Refill WS")
    assert model.door_state(door) is DoorState.OPEN


def test_a_hole_that_is_not_a_door_colours_the_dot_of_its_groups_door():
    # The crystal room's pit is fallen into from the room's right side, past a blue barrier, or from the corner the
    # block is pushed in from. Its dot is the second one's
    pit = "Ice Crystal Block Hole"
    model = new_model("Ice_Palace", drop_shuffle=True)
    for name in (pit, "Ice Refill WS"):
        model.add_tile(DOORS[name].tile, has_been_lit=True)
    model.add_lobby_door("Ice Crystal Right ES", "Ice_Palace")
    model.update()
    hold(model, frozenset({"Hookshot"}))
    assert model.door_state(pit) is DoorState.BLOCKED
    # A way from the right side to a crystal switch and back. The block's corner is still not reached
    model.add_link("Ice Backwards Room Down Stairs", "Ice Refill WS")
    assert model.door_state(pit) is DoorState.OPEN and "Ice Crystal Block" not in model._reachable


def test_the_sanctuarys_north_door_is_only_come_in_by():
    link = ("Sanctuary N", "Sewers Pull Switch S")
    # From the sanctuary: no way out north, linked or not
    model = new_model("Hyrule_Castle")
    for door in link:
        model.add_tile(DOORS[door].tile, has_been_lit=True)
    model.add_lobby_door("Sanctuary S", "Sanctuary")
    model.update()
    hold(model, frozenset(READABLE))
    assert model.door_state("Sanctuary N") is DoorState.BLOCKED
    model.add_link(*link)
    assert model.door_state("Sewers Pull Switch Down Stairs") is DoorState.BLOCKED
    # From the sewers: into the sanctuary. In a seed that shuffles the lobbies, so that the sanctuary's own door is
    # not an entrance from the start
    model = new_model("Hyrule_Castle", lobby_shuffle=True)
    for door in link:
        model.add_tile(DOORS[door].tile, has_been_lit=True)
    model.add_lobby_door("Sewers Pull Switch Down Stairs", "Sanctuary")
    model.add_link(*link)
    hold(model, frozenset(READABLE))
    assert model.door_state("Sanctuary S") is DoorState.OPEN


def test_a_door_marked_as_a_trap_door_takes_what_the_randomizer_has_for_it_as_one():
    door = "Ice Switch Room ES"
    model = new_model("Ice_Palace")
    model.add_tile(DOORS[door].tile, has_been_lit=True)
    model.add_lobby_door("Ice Switch Room SE", "Ice_Palace")
    model.update()
    hold(model, frozenset())
    assert model.door_state(door) is DoorState.OPEN
    model.annotate(door, "Trap Door", [])
    assert model.door_state(door) is DoorState.BLOCKED
    hold(model, frozenset({"Cane of Somaria"}))
    assert model.door_state(door) is DoorState.OPEN


def test_a_door_marked_as_a_trap_door_is_no_way_out_unless_it_is_one_in_the_randomizer():
    model = new_model("Eastern_Palace")
    model.add_tile(DOORS["Eastern Cannonball N"].tile, has_been_lit=True)
    model.add_lobby_door("Eastern Cannonball S", "Eastern_Palace")
    model.update()
    hold(model, frozenset(READABLE))
    model.annotate("Eastern Cannonball N", "Trap Door", [])
    assert model.door_state("Eastern Cannonball N") is DoorState.BLOCKED
    # One of the original game's trap doors, which opens
    model = new_model("Eastern_Palace")
    model.add_tile(DOORS["Eastern Lobby Bridge N"].tile, has_been_lit=True)
    model.add_lobby_door("Eastern Lobby Bridge S", "Eastern_Palace")
    model.update()
    hold(model, frozenset(READABLE))
    model.annotate("Eastern Lobby Bridge N", "Trap Door", [])
    assert model.door_state("Eastern Lobby Bridge N") is DoorState.OPEN


def test_a_room_comes_onto_the_map_with_the_trap_doors_the_seeds_settings_keep():
    boss_room, other, never_removed = "TR Boss SW", "TR Dodgers SE", "Mire Warping Pool ES"

    def trap_doors(**settings):
        # Turtle Rock's boss room is on its map from the start
        model = new_model("Turtle_Rock", **settings)
        model.add_tile(DOORS[other].tile)
        model.add_tile(DOORS[never_removed].tile)
        return {door for door, icon in model.special_doors.items() if icon == "Trap Door"}

    assert trap_doors() == {boss_room, other, never_removed}
    assert trap_doors(trap_door_mode="boss") == {other, never_removed}
    assert trap_doors(trap_door_mode="oneway") == {never_removed}
    # With shuffle on, the seed chooses where the other trap doors go
    assert trap_doors(trap_door_shuffle=True) == {boss_room, never_removed}


def test_a_door_marked_as_a_bomb_or_dash_door_takes_what_opens_one():
    door = "Eastern Cannonball N"
    model = new_model("Eastern_Palace")
    model.add_tile(DOORS[door].tile, has_been_lit=True)
    model.add_lobby_door("Eastern Cannonball S", "Eastern_Palace")
    model.update()
    for mark, opened_by in (("Bomb Door", [{"Bombs"}]), ("Dash Door", [{"Bombs"}, {"Pegasus Boots"}])):
        model.annotate(door, mark, [])
        hold(model, frozenset())
        assert model.door_state(door) is DoorState.BLOCKED, mark
        for items in opened_by:
            hold(model, frozenset(items))
            assert model.door_state(door) is DoorState.OPEN, (mark, items)


def test_a_bomb_or_dash_mark_is_for_its_own_side_of_the_door():
    # A seed can make one side a bomb door and leave the other as it was
    marked, other, past = "Eastern Cannonball N", "Eastern Darkness S", "Eastern Cannonball S"
    model = new_model("Eastern_Palace")
    for door in (marked, other):
        model.add_tile(DOORS[door].tile, has_been_lit=True)
    model.add_lobby_door("Eastern Darkness NE", "Eastern_Palace")
    model.add_link(marked, other)
    model.annotate(marked, "Bomb Door", [])
    hold(model, frozenset())
    assert model.door_state(past) is DoorState.OPEN


def test_a_door_another_region_can_go_out_by_is_come_in_by_to_its_own_region():
    # Ice Palace's push block room: its east door is a way out of the bottom arm, and comes in to the right one,
    # which does not lead to the left arm or the stairs past it
    model = new_model("Ice_Palace")
    model.add_tile(DOORS["Ice Cross Bottom SE"].tile, has_been_lit=True)
    model.add_lobby_door("Ice Cross Right ES", "Ice_Palace")
    hold(model, frozenset())
    assert model.door_state("Ice Cross Bottom SE") is DoorState.OPEN
    assert model.door_state("Ice Floor Switch Up Stairs") is DoorState.UNROUTED
    # and from the left arm, come in to by those stairs, the south door is a way out and the east one is not
    model = new_model("Ice_Palace")
    model.add_tile(DOORS["Ice Cross Bottom SE"].tile, has_been_lit=True)
    model.add_lobby_door("Ice Floor Switch Up Stairs", "Ice_Palace")
    hold(model, frozenset())
    assert model.door_state("Ice Cross Bottom SE") is DoorState.OPEN
    assert model.door_state("Ice Cross Right ES") is DoorState.UNROUTED


def test_a_bomb_mark_on_a_controller_door_applies_to_its_dependent_passage_and_a_trap_mark_does_not():
    # Mire Falling Bridge Primary Path exits through Mire Falling Bridge WS, from the region entered by the W door
    model = new_model("Misery_Mire")
    model.add_tile(DOORS["Mire Falling Bridge WS"].tile, has_been_lit=True)
    model.add_lobby_door("Mire Falling Bridge W", "Misery_Mire")
    hold(model, frozenset())
    assert model.door_state("Mire Lone Shooter WS") is DoorState.OPEN
    model.annotate("Mire Falling Bridge WS", "Bomb Door", [])
    assert model.door_state("Mire Lone Shooter WS") is DoorState.BLOCKED
    hold(model, frozenset({"Bombs"}))
    assert model.door_state("Mire Lone Shooter WS") is DoorState.OPEN
    hold(model, frozenset())
    model.annotate("Mire Falling Bridge WS", "Trap Door", [])
    assert model.door_state("Mire Lone Shooter WS") is DoorState.OPEN


def test_the_way_past_ganons_towers_middle_boss_takes_the_cape_when_it_is_trinexx():
    # The supertile's rooms are in a row, joined by doors inside it: GT Quad Pot SW leads to the boss, and past the
    # boss is the room this door is in. GT Quad Pot SW is an original trap door, so the seed's settings remove those
    past = "GT Beam Dash ES"
    model = new_model("Ganons_Tower", trap_door_mode="oneway")
    model.add_tile(DOORS[past].tile, has_been_lit=True)
    model.add_lobby_door("GT Quad Pot Up Stairs", "Ganons_Tower")
    model.update()
    without = frozenset(READABLE - {"Cape"})
    hold(model, without)
    assert model.door_state(past) is DoorState.OPEN
    model.set_boss(DOORS[past].tile, "Armos Knights")
    assert model.door_state(past) is DoorState.OPEN
    model.set_boss(DOORS[past].tile, "Trinexx")
    assert model.door_state(past) is DoorState.BLOCKED
    hold(model, without | {"Cape"})
    assert model.door_state(past) is DoorState.OPEN


def test_a_swordless_seed_takes_its_own_rules():
    usual = seed_settings.facts(seed_settings.DEFAULTS)
    swordless = seed_settings.facts(seed_settings.DEFAULTS | {"swordless": True})
    assert not holds(passage_rules["Tower Altar NW"], usual)
    assert not holds(check_rules["Ice Palace - Freezor Chest"], usual | {"Bombos"})
    assert holds(passage_rules["Tower Altar NW"], swordless)
    assert holds(check_rules["Ice Palace - Freezor Chest"], swordless | {"Bombos"})
    # Its rule for a door the seed has made a trap door is in place of the usual one too
    assert holds(seeded_rules["Ice Lobby SE"]["trapped", "Ice Lobby SE"], swordless | {"Bombos"})
    assert not holds(seeded_rules["Ice Lobby SE"]["trapped", "Ice Lobby SE"], usual | {"Bombos"})


def test_the_seeds_settings_reach_a_model_as_what_its_rules_ask_for():
    # The freezor chest's room, entered by its own door: Bombos melts the freezor in a swordless seed alone
    name = "Ice Palace - Freezor Chest"
    model = model_leading_to(name, "Ice_Palace")
    hold(model, frozenset({"Bombos"}))
    assert model.check_state(name) is CheckState.BLOCKED
    model.settings["swordless"] = True
    model.update()
    assert model.check_state(name) is CheckState.OPEN
    # What is held is still only what the player holds
    assert model.progress.items == {"Bombos"}


def test_the_chests_past_the_gap_in_the_dms_room_take_the_hookshot():
    # Without glitches: the randomizer has a bomb jump for the others
    rule = check_rules["Ganons Tower - DMs Room - Top Left"]
    assert not holds(rule, frozenset(READABLE - {"Hookshot"})) and holds(rule, frozenset({"Hookshot"}))


def test_the_pits_in_skull_woods_take_the_star_tile_stepped_on():
    # The randomizer keeps the rule under a name before it sets it
    from_the_ledge, from_the_floor = passage_rules["Skull 2 West Lobby Ledge Pits"], passage_rules["Skull 2 West Lobby Pits"]
    assert holds(from_the_ledge, frozenset({"Hidden Pits"}))
    assert not holds(from_the_ledge, frozenset({"Pegasus Boots"}))
    assert holds(from_the_floor, frozenset({"Hidden Pits"}))
    assert holds(from_the_floor, frozenset({"Pegasus Boots"}))
    assert not holds(from_the_floor, frozenset())


def test_the_chests_in_the_two_cells_take_the_big_key():
    cells = (
        ("Thieves' Town - Blind's Cell", "Thieves_Town", "Thieves Blind's Cell WS", "Big Key (Thieves Town)"),
        ("Hyrule Castle - Zelda's Chest", "Hyrule_Castle", "Hyrule Dungeon Cellblock Up Stairs", "Big Key (Escape)"),
    )
    for name, tab, way_in, key in cells:
        model = new_model(tab)
        model.add_tile(checks[name].tile, has_been_lit=True)
        model.add_lobby_door(way_in, tab)
        model.update()
        assert model.check_state(name) is CheckState.BLOCKED, name
        hold(model, frozenset({key}))
        assert model.check_state(name) is CheckState.OPEN, name


def test_the_throne_rooms_tapestry_is_closed_in_a_standard_seed_until_zelda_can_be_fetched():
    behind = "Hyrule Castle Throne Room N"
    model = new_model("Hyrule_Castle")
    model.add_tile(DOORS[behind].tile, has_been_lit=True)
    model.add_lobby_door("Hyrule Castle Throne Room South Stairs", "Hyrule_Castle")
    model.update()
    # In a seed that is not standard Zelda counts as delivered
    assert model.door_state(behind) is DoorState.OPEN
    # A standard seed, before she is
    model.settings["mode"] = "standard"
    model.update()
    assert model.door_state(behind) is DoorState.BLOCKED
    # A way to her cell, and then the big key that opens it
    model.add_tile(checks["Hyrule Castle - Zelda's Chest"].tile, has_been_lit=True)
    model.add_lobby_door("Hyrule Dungeon Cellblock Up Stairs", "Hyrule_Castle")
    model.update()
    assert model.door_state(behind) is DoorState.BLOCKED
    hold(model, frozenset({"Big Key (Escape)"}))
    assert model.door_state(behind) is DoorState.OPEN


def test_an_unlinked_door_is_unrouted_until_the_map_leads_to_it_and_blocked_until_the_player_can_go_out_by_it():
    # Every way out of the hub is by the cane's platform
    door = "TR Hub NE"
    model = new_model("Turtle_Rock")
    model.add_tile(DOORS[door].tile, has_been_lit=True)
    model.update()
    # Nothing leads to the room yet
    assert model.door_state(door) is DoorState.UNROUTED
    model.add_lobby_door("TR Hub SW", "Turtle_Rock")
    model.update()
    assert model.door_state(door) is DoorState.BLOCKED
    hold(model, frozenset({"Cane of Somaria"}))
    assert model.door_state(door) is DoorState.OPEN


def test_a_door_on_screen_changes_colour_when_the_items_held_do(window, app):
    door = "TR Hub NE"
    window.select_tab("Turtle_Rock")
    page = window.pages["Turtle_Rock"]
    page.model.add_tile(DOORS[door].tile, has_been_lit=True)
    # Marked as a place the player can get to: getting to one of Turtle Rock's entrances takes a lot more
    page.model.add_lobby_door("TR Hub SW", REACHABLE)
    page.model.update()
    page.rebuild()
    page.fit_view()
    app.processEvents()

    def colour():
        middle = page.view.mapFromScene(QPointF(*page.model.port(door)))
        return page.view.grab().toImage().pixelColor(middle).name()

    assert colour() == BLOCKED
    window.tracker.set_held(frozenset({"Cane of Somaria"}), {})
    assert colour() == DOOR_OPEN


def test_a_check_past_a_passage_is_blocked_until_the_item_for_the_passage_is_held():
    # The chest is across the moat from the lobby
    name = "Swamp Palace - Entrance"
    model = new_model("Swamp_Palace")
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.add_lobby_door("Swamp Lobby S", "Swamp_Palace")
    model.update()
    # The sword is for the enemies by the chest, which it takes killing
    hold(model, frozenset({"Fighter Sword"}))
    assert model.check_state(name) is CheckState.BLOCKED
    hold(model, frozenset({"Fighter Sword", "Flippers"}))
    assert model.check_state(name) is CheckState.BLOCKED
    # The moat has water once the dam's lever is pulled. That is all it takes: the randomizer also asks for the
    # mirror where the water would be gone again by the time the player walked in, which the game's own mark says
    hold(model, frozenset({"Fighter Sword", "Flippers", "Open Floodgate"}))
    assert model.check_state(name) is CheckState.OPEN


def test_a_check_the_map_does_not_lead_to_is_unrouted():
    name = "Ganons Tower - Validation Chest"
    model = new_model("Ganons_Tower")
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.update()
    # A room being on the map is no way to it
    assert model.check_state(name) is CheckState.UNROUTED
    # Nor is this door, the way out of the chest's room: the chest is only reached across the gap from Moldorm
    model.add_lobby_door("GT Validation WS", "Ganons_Tower")
    model.update()
    assert model.check_state(name) is CheckState.UNROUTED


def test_a_door_marked_as_somewhere_the_player_can_get_to_is_a_way_in():
    name = "Swamp Palace - Entrance"
    # In a seed that shuffles the lobbies, so that the palace's own way in is not on the map from the start
    model = new_model("Swamp_Palace", lobby_shuffle=True)
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.update()
    # For the enemies by the chest, which it takes killing
    hold(model, frozenset({"Fighter Sword"}))
    assert model.check_state(name) is CheckState.UNROUTED
    model.annotate(next(door for door in regions_to_doors[check_regions[name]] if door in DOORS), REACHABLE, [])
    assert model.check_state(name) is CheckState.OPEN


def test_a_boss_rooms_drops_take_beating_the_boss_picked_for_it():
    name = "Eastern Palace - Boss"
    tile = checks[name].tile
    model = new_model("Eastern_Palace")
    model.add_tile(tile, has_been_lit=True)
    model.add_lobby_door(next(door for door in regions_to_doors["Eastern Boss"] if door in DOORS), "Eastern")
    model.update()
    hold(model, frozenset())
    # A boss not picked counts as beaten
    assert model.check_state(name) is CheckState.OPEN and model.can_beat_boss(tile)
    model.set_boss(tile, "Moldorm")
    assert model.check_state(name) is CheckState.BLOCKED and not model.can_beat_boss(tile)
    hold(model, frozenset({"Hammer"}))
    assert model.check_state(name) is CheckState.OPEN and model.can_beat_boss(tile)


def test_blind_in_thieves_town_is_only_there_once_the_maiden_is_unmasked():
    name = "Thieves' Town - Boss"
    tile = checks[name].tile
    model = new_model("Thieves_Town")
    model.add_tile(tile, has_been_lit=True)
    model.add_lobby_door(next(door for door in regions_to_doors["Thieves Boss"] if door in DOORS), "Thieves Town")
    model.update()
    # A weapon that beats him, and no way to have unmasked the maiden: that is done elsewhere in the dungeon
    hold(model, frozenset({"Hammer"}))
    model.set_boss(tile, "Blind")
    assert model.check_state(name) is CheckState.BLOCKED
    # Any other boss is just fought
    model.set_boss(tile, "Moldorm")
    assert model.check_state(name) is CheckState.OPEN

    # Unmasking her takes reaching her in the cell, past its big key door, and the light let in by bombing the
    # attic's floor. The attic need not be on this map: a seed can put it in another dungeon, so the light is held
    # once the floor is bombed
    model.set_boss(tile, "Blind")
    cell = next(door for door in regions_to_doors["Thieves Blind's Cell"] if door in DOORS)
    model.add_tile(DOORS[cell].tile, has_been_lit=True)
    model.add_lobby_door(cell, "Thieves Town 2")
    model.update()
    with_the_key = frozenset({"Hammer", "Big Key (Thieves Town)"})
    hold(model, with_the_key)
    assert model.check_state(name) is CheckState.BLOCKED
    hold(model, with_the_key | {"Shining Light"})
    assert model.check_state(name) is CheckState.OPEN
    hold(model, frozenset({"Hammer", "Shining Light"}))
    assert model.check_state(name) is CheckState.BLOCKED
    # Being able to reach the attic with bombs is not having bombed its floor
    attic = next(door for door in regions_to_doors["Thieves Attic Window"] if door in DOORS)
    model.add_tile(DOORS[attic].tile, has_been_lit=True)
    model.add_lobby_door(attic, "Thieves Town 3")
    model.update()
    hold(model, with_the_key | {"Bombs"})
    assert model.check_state(name) is CheckState.BLOCKED


def test_without_bosses_shuffled_a_boss_room_has_its_own_boss_until_another_is_picked():
    name = "Thieves' Town - Boss"
    tile = checks[name].tile
    model = new_model("Thieves_Town", boss_shuffle=False)
    model.add_tile(tile, has_been_lit=True)
    model.add_lobby_door(next(door for door in regions_to_doors["Thieves Boss"] if door in DOORS), "Thieves Town")
    model.update()
    hold(model, frozenset({"Hammer"}))
    # Blind, who is only there once the maiden is unmasked
    assert model.boss_of(tile) == "Blind" and model.check_state(name) is CheckState.BLOCKED
    model.set_boss(tile, "Moldorm")
    assert model.boss_of(tile) == "Moldorm" and model.check_state(name) is CheckState.OPEN
    # With bosses shuffled the room's boss is not known until it is picked
    model.set_boss(tile, None)
    model.settings["boss_shuffle"] = True
    model.update()
    assert model.boss_of(tile) is None and model.check_state(name) is CheckState.OPEN


def test_each_value_of_pottery_makes_checks_of_the_pots_the_randomizer_says():
    def named(wanted):
        """The randomizer's pots in the tracker's rooms that are wanted, by its name for each as a check."""
        return {
            f"{pot.room} {'Large Block' if pot.flags & PotFlags.Block else f'Pot #{place + 1}'}"
            for room, in_room in PotShuffle.vanilla_pots.items()
            if tile_of(room) in SUPERTILES
            for place, pot in enumerate(in_room)
            if wanted(pot)
        }

    def plain(pot):
        return pot.item not in (PotItem.Key, PotItem.Hole, PotItem.Switch)

    # Not the pots and enemies with a key, which are checks whatever the settings
    pots = [drop for drops in DROPS.values() for drop in drops if drop.kind == "pot" and drop.key is None]
    by_value = {value: {pot.name for pot in pots if value in pot.modes} for value, _label in seed_settings.POTTERY}
    # None of these makes a check of a dungeon pot without a key, and the tracker has no caves
    assert by_value["none"] == by_value["keys"] == by_value["cave"] == by_value["cavekeys"] == set()
    assert by_value["dungeon"] == by_value["lottery"] == named(plain)
    # Reduced and Clustered pick some of those for each seed, and every pot in a cave
    assert by_value["reduced"] == named(plain)
    in_caves = [pot for pots in CAVE_DROPS.values() for pot in pots if pot.kind == "pot"]
    assert all({"reduced", "lottery", "cave"} <= pot.modes and "dungeon" not in pot.modes for pot in in_caves)
    # Nonempty: the pots that hold something in the original game
    assert by_value["nonempty"] == named(lambda pot: plain(pot) and pot.item != PotItem.Nothing)
    # A pot over a switch is a check only with pots shuffled as well: no value of Pottery alone makes it one
    assert {pot.name for pot in pots if not pot.modes} == named(lambda pot: pot.item == PotItem.Switch)
    assert {enemy.modes for drops in DROPS.values() for enemy in drops if enemy.kind == "enemy" and enemy.key is None} == {frozenset({"underworld"})}


def test_each_pots_and_enemys_bit_is_the_one_the_randomizers_client_reads():
    MultiClient.init_lookups(SimpleNamespace())
    theirs = {"pot": MultiClient.location_table_pot_items, "enemy": MultiClient.location_table_sprite_items}
    for drops in DROPS.values():
        for drop in drops:
            assert theirs[drop.kind][drop.name] == (2 * drop.room, drop.mask), drop.name


def test_a_check_the_map_does_not_lead_to_that_takes_an_item_not_held_is_both():
    name = "Thieves' Town - Big Chest"
    model = new_model("Thieves_Town")
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.update()
    hold(model, frozenset())
    assert model.check_state(name) is CheckState.UNROUTED_BLOCKED


def check_numbers(model):
    """A map's counts of checks: (collected, in logic, out of logic)."""
    counts = model.check_counts()
    return counts.collected, counts.in_logic, counts.out_of_logic


def test_a_dungeons_counts_have_each_check_as_collected_in_logic_or_out_of_logic():
    # The big chest's room, and the lobby that every map of Thieves' Town starts with, which has one chest
    big_chest = "Thieves' Town - Big Chest"
    model = model_leading_to(big_chest, "Thieves_Town")
    assert check_numbers(model) == (0, 1, 1)
    for_the_big_chest = frozenset({"Big Key (Thieves Town)", "Hammer"})
    hold(model, for_the_big_chest)
    assert check_numbers(model) == (0, 2, 0)
    model.progress.collected.add(big_chest)
    assert check_numbers(model) == (1, 1, 0)
    # A collected check is counted as collected whether or not the player could collect it now
    hold(model, frozenset())
    assert check_numbers(model) == (1, 1, 0)


def test_a_pot_the_seed_makes_a_check_has_a_square_in_its_room_that_a_click_collects(tracker):
    tile = (12, 8)
    pots = {drop.name for drop in DROPS[tile] if drop.kind == "pot" and drop.modes}
    dungeon = tracker.maps[SUPERTILES[tile].dungeon]
    model = dungeon.model
    model.add_tile(tile, has_been_lit=True)

    def spots():
        return {spot.name: (node, spot) for node in model.nodes() for spot in model.checks_drawn(node)}

    assert pots and not pots & spots().keys()
    tracker.set_option("pottery_mode", "dungeon")
    assert pots <= spots().keys()
    name = min(pots)
    node, spot = spots()[name]
    assert drawing.check_square(model, spot).picture == drawing.POT_ICON
    assert any(left <= spot.x <= right and top <= spot.y <= bottom for left, top, right, bottom in model.pieces(node))
    asyncio.run(dungeon.mouse.left_click(Hit(node=node, square=spot)))
    assert name in tracker.progress.collected and drawing.check_square(model, spot).fill == CHECK_COLLECTED.fill


def test_a_dungeons_counts_have_the_pots_and_enemies_that_are_checks():
    model = model_leading_to("Thieves' Town - Big Chest", "Thieves_Town")
    without_drops = check_numbers(model)
    model.settings.update(pottery_mode="lottery", enemy_drop_mode="underworld")
    # Not the ones with a key, which are checks whatever the settings
    drops_on_the_map = [drop for tile in model.tiles for drop in DROPS.get(tile, ()) if drop.key is None and model.drops.is_check(drop)]
    assert drops_on_the_map
    with_drops = check_numbers(model)
    assert sum(with_drops) == sum(without_drops) + len(drops_on_the_map)
    # One the player can walk to is in logic, and is counted as collected once it is
    in_the_room = next(drop for drop in drops_on_the_map if drop.region == "Thieves Conveyor Bridge")
    model.progress.collected.add(in_the_room.name)
    collected, in_logic, out_of_logic = with_drops
    assert check_numbers(model) == (collected + 1, in_logic - 1, out_of_logic)


def test_a_check_the_map_does_not_lead_to_is_not_counted():
    name = "Ganons Tower - Validation Chest"
    model = new_model("Ganons_Tower")
    model.update()
    without_the_room = check_numbers(model)
    # The chest's room, with nothing leading to it
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.update()
    assert check_numbers(model) == without_the_room
    # Nor does an entrance on the way out of the room lead across the gap to the chest
    model.add_lobby_door("GT Validation WS", "Ganons_Tower")
    model.update()
    assert check_numbers(model) == without_the_room
    model.progress.collected.add(name)
    assert check_numbers(model) == without_the_room


def test_a_dungeons_counts_have_the_unlinked_doors_the_player_can_go_out_by():
    # Every way out of the hub is by the cane's platform
    model = new_model("Turtle_Rock")
    model.add_tile(DOORS["TR Hub NE"].tile, has_been_lit=True)
    model.add_lobby_door("TR Hub SW", "Turtle_Rock")
    model.update()
    without_the_cane = model.check_counts().open_doors
    hold(model, frozenset({"Cane of Somaria"}))
    ways_out_of_the_hub = {"TR Hub SE", "TR Hub ES", "TR Hub EN", "TR Hub NW", "TR Hub NE"}
    assert all(model.door_state(door) is DoorState.OPEN for door in ways_out_of_the_hub)
    assert model.check_counts().open_doors >= without_the_cane + len(ways_out_of_the_hub)


def test_a_fall_is_not_a_way_back_up():
    # The chest is in the room with the hole; the entrance is in the room the hole lands in
    name = "Ice Palace - Freezor Chest"
    for fall in (("Ice Freezors Hole", "Ice Big Chest View Drop Entrance"), ("Ice Big Chest View Drop Entrance", "Ice Freezors Hole")):
        model = new_model("Ice_Palace")
        model.add_tile(checks[name].tile, has_been_lit=True)
        model.add_lobby_door("Ice Big Chest View ES", "Ice_Palace")
        hold(model, frozenset({"Fire Rod"}))  # to melt the freezor
        # A fall the tracker saw is kept as a link, either way round
        model.add_link(*fall)
        assert model.check_state(name) is CheckState.UNROUTED, fall


def test_a_shuffled_fall_into_the_big_chests_room_lands_beside_the_chest():
    # The landing's door is on the ledge that looks onto the chest, where the original game's fall lands: there is
    # no way down from it to the chest
    name = "Ice Palace - Big Chest"
    model = new_model("Ice_Palace", drop_shuffle=True)
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.add_lobby_door("Ice Freezors Up Ladder", "Ice_Palace")
    hold(model, frozenset(READABLE))
    assert model.check_state(name) is CheckState.UNROUTED
    model.add_link("Ice Freezors Hole", "Ice Big Chest View Drop Entrance")
    assert model.check_state(name) is CheckState.OPEN


def test_a_hole_that_is_not_a_door_lands_where_the_door_of_its_group_is_linked_to():
    # The holes of Hera's fourth floor are not a door. A seed that shuffles drops lands them where it lands the holes
    # beside the big chest, which are one
    name = "Tower of Hera - Big Chest"
    model = new_model("Tower_of_Hera", drop_shuffle=True)
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.add_lobby_door("Hera 4F Down Stairs", "Tower_of_Hera")
    # The only other way to the chest from this floor takes the hookshot
    hold(model, frozenset(READABLE - {"Hookshot"}))
    assert model.check_state(name) is CheckState.BLOCKED
    model.add_link("Hera Big Chest Landing Holes", "Hera Big Chest Landing Drop Entrance")
    assert model.check_state(name) is CheckState.OPEN


def test_a_hole_leads_where_it_did_only_when_drops_are_not_shuffled():
    # The chest is where the pit room's freefall lands in the original game
    name = "Palace of Darkness - Stalfos Basement"
    for as_they_were, state in ((True, CheckState.OPEN), (False, CheckState.UNROUTED)):
        model = new_model("Palace_of_Darkness", drop_shuffle=not as_they_were)
        model.add_tile(checks[name].tile, has_been_lit=True)
        model.add_lobby_door("PoD Pit Room NE", "Palace_of_Darkness")
        model.update()
        assert model.check_state(name) is state, as_they_were


def test_a_crystal_barrier_is_passed_once_its_switch_can_be_hit():
    # The chest is past pegs that are up when a dungeon is entered; the switch is in the same room
    name = "Tower of Hera - Map Chest"
    model = new_model("Tower_of_Hera")
    model.add_tile(checks[name].tile, has_been_lit=True)
    model.add_lobby_door("Hera Lobby S", "Tower_of_Hera")
    model.update()
    hold(model, frozenset())
    assert model.check_state(name) is CheckState.BLOCKED
    hold(model, frozenset({"Fighter Sword"}))
    assert model.check_state(name) is CheckState.OPEN


def test_how_the_crystal_barriers_are_left_is_carried_into_the_next_room():
    # The way to the chest in the basement is past pegs whose switch is in the lobby above
    name = "Tower of Hera - Big Key Chest"
    alone = new_model("Tower_of_Hera")
    alone.add_tile(checks[name].tile, has_been_lit=True)
    alone.add_lobby_door("Hera Tile Room Up Stairs", "Tower_of_Hera")
    alone.update()
    hold(alone, frozenset(READABLE))
    assert alone.check_state(name) is CheckState.BLOCKED

    below_the_lobby = new_model("Tower_of_Hera")
    below_the_lobby.add_tile(checks[name].tile, has_been_lit=True)
    below_the_lobby.add_lobby_door("Hera Lobby S", "Tower_of_Hera")
    below_the_lobby.add_link("Hera Lobby Key Stairs", "Hera Tile Room Up Stairs")
    hold(below_the_lobby, frozenset(READABLE))
    assert below_the_lobby.check_state(name) is CheckState.OPEN


def test_a_rule_can_ask_for_a_region_reached_or_for_something_not_done():
    # The dry way through the trench is there until it is filled, or with a way to hit the crystal switch
    dry = passage_rules["Swamp Trench 2 Pots Dry"]
    assert holds(dry, frozenset())
    assert not holds(dry, frozenset({"Trench 2 Filled"}))
    # The chain chomps' chest is hit from below, which takes having got to the room above it
    chomps = check_rules["Turtle Rock - Chain Chomps"]
    assert not holds(chomps, frozenset({"Bombs"}), {})
    assert holds(chomps, frozenset({"Bombs"}), {"TR Chain Chomps Top": ORANGE})


def test_a_drop_or_the_mirror_route_is_no_way_in_until_the_player_can_get_to_it_outside_or_marks_it():
    # The secret room's chests, in the room the sewer drop lands in, with no other way to it on the map
    name = "Sewers - Secret Room - Left"
    model = new_model("Hyrule_Castle")
    assert model.assumed("Sewer Drop")
    assert model.check_state(name) is CheckState.UNROUTED

    model.set_reached_outside({"Sewer Drop": True}, frozenset())
    assert not model.assumed("Sewer Drop") and model.check_state(name) is CheckState.OPEN
    model.set_reached_outside({"Sewer Drop": False}, frozenset())
    assert model.check_state(name) is CheckState.UNROUTED
    # A player who can only get to it as a bunny lands in the room, and opens no chest there
    model.set_reached_outside({"Sewer Drop": True}, frozenset(), frozenset({"Sewer Drop"}))
    assert model.check_state(name) is CheckState.BLOCKED
    assert model.bunny_ways_out_reached == {"Sewer Drop"} and "Sewer Drop" not in model.ways_out_reached
    model.set_reached_outside({"Sewer Drop": False}, frozenset())

    # Marked as a place the player can get to, which is kept with the map
    model.annotate("Sewer Drop", REACHABLE, [])
    assert not model.assumed("Sewer Drop") and model.check_state(name) is CheckState.OPEN
    reloaded = new_model("Hyrule_Castle")
    reloaded.load(model.save())
    assert reloaded.check_state(name) is CheckState.OPEN
    # With the mark taken off, the drop is the entrance there again
    model.remove_annotation("Sewer Drop")
    assert ("Sewer Drop", "Sewer Drop") in [(entrance.door, entrance.lobby) for entrance in model.lobby_doors]
    assert model.assumed("Sewer Drop") and model.check_state(name) is CheckState.UNROUTED

    # The mirror route, once the sanctuary is on the map, goes by the overworld's map alone. A mark on it, which a
    # file of an older version can have, is taken off
    model.add_tile(DOORS[MIRROR_ROUTE].tile)
    assert model.assumed(MIRROR_ROUTE)
    model.annotate(MIRROR_ROUTE, REACHABLE, [])
    assert (MIRROR_ROUTE, MIRROR_ROUTE_ENTRANCE) in [(entrance.door, entrance.lobby) for entrance in model.lobby_doors]
    assert model.assumed(MIRROR_ROUTE)
    model.set_reached_outside({MIRROR_ROUTE_ENTRANCE: True}, frozenset())
    assert not model.assumed(MIRROR_ROUTE)


def test_clicking_a_drops_marker_says_the_player_can_use_it(window, app):
    window.select_tab("Hyrule_Castle")
    page = window.pages["Hyrule_Castle"]
    page.fit_view()
    app.processEvents()
    model = page.model
    # The marker is on the drop's own node
    (icon,) = [icon for icon in drawing.door_icons(model) if icon.door == "Sewer Drop"]
    x, y = model.pos[icon.node]
    marker = page.view.mapFromScene(QPointF(x + icon.x, y + icon.y))
    assert page.hit_at(At(marker)).icon == "Sewer Drop"

    # A click says it can be used, a right click takes that back; a second click changes nothing
    viewport = page.view.viewport()
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=marker)
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=marker)
    assert not model.assumed("Sewer Drop")
    QTest.mouseClick(viewport, Qt.MouseButton.RightButton, pos=marker)
    assert model.assumed("Sewer Drop")


def test_where_two_squares_overlap_the_mouse_is_on_the_one_drawn_on_top(window, app):
    window.tracker.set_option("enemy_drop_mode", "underworld")
    window.select_tab("Hyrule_Castle")
    page = window.pages["Hyrule_Castle"]
    page.rebuild()
    page.fit_view()
    app.processEvents()
    model = page.model
    node, under, over = next(
        (node, under, over)
        for node in model.nodes()
        for under, over in itertools.combinations(model.checks_drawn(node), 2)
        if abs(under.x - over.x) < CHECK_SIZE / 2 and abs(under.y - over.y) < CHECK_SIZE / 2
    )
    x, y = model.pos[node]
    # The later of the two is drawn second. Its centre is inside the other's square too
    assert page.hit_at(At(page.view.mapFromScene(QPointF(x + over.x, y + over.y)))).square == over


def test_a_check_is_named_on_hover_and_collected_by_clicking(window, app):
    name = "Eastern Palace - Compass Chest"
    tile = checks[name].tile
    window.select_tab("Eastern_Palace")
    page = window.pages["Eastern_Palace"]
    page.model.add_tile(tile, has_been_lit=True)
    page.rebuild()
    page.fit_view()
    app.processEvents()
    node = next(n for n in page.model.nodes() if any(spot.name == name for spot in page.model.check_spots(n)))
    spot = next(spot for spot in page.model.check_spots(node) if spot.name == name)
    x, y = page.model.pos[node]
    on_it = page.view.mapFromScene(QPointF(x + spot.x, y + spot.y))
    viewport = page.view.viewport()

    page.set_hover(page.hit_at(At(on_it)))
    assert page.status.text() == name
    # A click collects it, a right click takes that back; a second click changes nothing
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=on_it)
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=on_it)
    assert window.tracker.progress.collected == {name}
    page.set_hover(page.hit_at(At(on_it)))
    assert page.status.text() == f"{name}   (collected)"
    QTest.mouseClick(viewport, Qt.MouseButton.RightButton, pos=on_it)
    assert window.tracker.progress.collected == set()
    # With Hide Cleared Icons on it has no square once collected, and with Checks off it has none at all
    window.tracker.set_option("hide_cleared", True)
    assert page.hit_at(At(on_it)).square.name == name
    window.tracker.set_collected(name, True)
    assert page.hit_at(At(on_it)).square is None
    window.tracker.set_option("hide_cleared", False)
    assert page.hit_at(At(on_it)).square.name == name
    window.tracker.set_option("show_checks", False)
    assert page.hit_at(At(on_it)).square is None
