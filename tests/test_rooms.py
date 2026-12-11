"""The static room data built in gui/Doors/rooms.py."""

import ast

from data.doors_data import door_coordinates
from gui.Doors.randomizer import syntax
from gui.Doors.rooms import DOORS, HOLE_BOXES, HOLE_QUARTERS, MANUAL_DROPS, ROOM_LINKS, ROOM_PORTS, SPLIT, SUPERTILES, WARP_SPOTS, WHOLE, find_hole
from gui.Doors.rules import called

from ALttPDoorRandomizer import Doors  # noqa: E402  after gui.Doors.randomizer, which makes it importable

# The kinds of door the randomizer makes that are walked through, which the tracker draws
WALKED = {"Nrml", "Intr", "Sprl", "StrS", "Lddr", "Open"}


def test_the_doors_placed_by_hand_are_the_randomizers():
    kinds = {}
    for node in ast.walk(syntax(Doors.create_doors)):
        if isinstance(node, ast.Call) and called(node) == "create_door" and len(node.args) == 3:
            kind = node.args[2]
            assert isinstance(kind, ast.Name)
            kinds[ast.literal_eval(node.args[1])] = kind.id
    placed = {entry["name"] for entries in door_coordinates.values() for entry in entries}
    # A door the randomizer renames or adds has no place until data/doors_data.py gives it one
    assert {name for name, kind in kinds.items() if kind in WALKED} <= placed
    # The places for doors the randomizer lacks are the tracker's own, where a drop lands
    assert all("Drop Entrance" in name or name == "Sewer Drop" for name in placed - set(kinds))


def test_every_door_is_in_exactly_one_part_of_its_supertile():
    for tile, record in SUPERTILES.items():
        in_parts = [name for part in record.parts for name in part]
        assert sorted(in_parts) == sorted(record.doors), tile
        for index, part in enumerate(record.parts):
            for name in part:
                assert DOORS[name].tile == tile and DOORS[name].part == index, name


def test_warps_and_holes_run_between_two_supertiles():
    # A warp inside one supertile joins its parts instead of being drawn
    for link in ROOM_LINKS:
        start, end = ROOM_PORTS[link.a], ROOM_PORTS[link.b]
        assert start.tile != end.tile, link
        assert link.a not in DOORS and link.b not in DOORS, link
        for view in (SPLIT, WHOLE):
            assert view.node(link.a).tile == start.tile and view.node(link.b).tile == end.tile


def test_the_hole_fallen_down_is_told_by_the_quarter_or_box_the_player_is_in():
    top_of_hera = DOORS["Hera 5F Normal Holes"].tile
    # In the box of the fenced holes, in the star hole's, and in neither: next to the fenced holes' door
    assert find_hole(top_of_hera, 170, 90) == "Hera 5F Pothole Chain"
    assert find_hole(top_of_hera, 250, 140) == "Hera 5F Star Hole"
    assert find_hole(top_of_hera, 170, 95) == "Hera 5F Normal Holes"
    # The quarters of the third floor's supertile, the top two having the same hole
    third_floor = DOORS["Hera Startile Wide Holes"].tile
    holes = [find_hole(third_floor, x, y) for y in (100, 400) for x in (100, 400)]
    assert holes == ["Hera Startile Wide Holes", "Hera Startile Wide Holes", "Hera Startile Corner Holes Landing", "Hera Beetles Holes Landing"]
    # Outside every box of the pit room, the nearest hole
    assert find_hole(DOORS["PoD Pit Room Bomb Hole"].tile, 130, 202) == "PoD Pit Room Bomb Hole"
    # A supertile the ROM does not divide has the nearest hole too
    assert find_hole(DOORS["Ice Bomb Drop Hole"].tile, 0, 0) == "Ice Bomb Drop Hole"


def test_the_quarters_and_boxes_name_the_hole_doors_of_their_supertiles():
    named = {tile: {hole for hole in quarters if hole} for tile, quarters in HOLE_QUARTERS.items()}
    named |= {tile: {box.hole for box in boxes} for tile, boxes in HOLE_BOXES.items()}
    for tile, holes in named.items():
        # Each of these supertiles has several holes that are doors, and the ROM tells apart every one of them
        assert holes == {hole for hole in MANUAL_DROPS if DOORS[hole].tile == tile} and len(holes) > 1, tile


def test_every_known_spot_is_of_a_warp_or_hole_that_is_drawn():
    assert set(WARP_SPOTS) <= set(ROOM_PORTS)
