"""Joining rooms into blocks, the save file, removing supertiles, and layout."""

import copy

from data.doors_data import dark_tiles, default_one_way_connections, dungeon_lobbies
from data.doors_sprite_data import REACHABLE
from gui.Doors import drawing, seed_map
from gui.Doors.bosses import BOSS_ROOMS
from gui.Doors.graph_model import THUMB
from gui.Doors.randomizer import doors_and_portals
from gui.Doors.rooms import DOORS, DROP_ENDS, DROPS_IN, INTERIOR_DOORS, MANUAL_DROPS, MIRROR_ROUTE, SPLIT, SUPERTILES, EdgeKind, Node, supertile
from support import VANILLA, a_rom, grow, joined_doors, new_model, next_link, open_doors, point_in, positions

# The settings of a seed that shuffles the drops into dungeons from outside
BOTH_SHUFFLED = {"drop_shuffle": True, "lobby_shuffle": True}

def stairs_pair(model):
    """An up stair and a down stair, in two lit, unsplit supertiles that are not on the map."""

    def stair(facing, avoid=None):
        return next(
            d
            for tile in sorted(SUPERTILES)
            if tile not in model.tiles and tile not in dark_tiles and tile != avoid and SPLIT.part_count(tile) == 1
            for d in supertile(tile).doors
            if DOORS[d].facing == facing and d not in INTERIOR_DOORS
        )

    up = stair("Up")
    return up, stair("Dn", avoid=DOORS[up].tile)


def test_nothing_is_drawn_on_a_part_that_stops_being_shown_when_the_player_turns_out_to_be_in_another():
    model = new_model("Hyrule_Castle")
    door = "Mire Neglected Room NE"
    tile = DOORS[door].tile
    # The part that contains Mire Warping Pool ES, a vanilla trap door
    guessed = Node(*tile, model.real_rooms.node("Mire Warping Pool ES").part)
    assert guessed != model.real_rooms.node(door)
    model.add_tile(tile, has_been_lit=True, player=point_in(model, tile, guessed.part))
    # The guessed part is on the map and has an icon: the model marks the vanilla trap door. The test asserts below that
    # this icon does not keep the part on the map once the player is known to be in another part
    assert guessed in model.pos and any(model.rooms.node(marked) == guessed for marked in model.special_doors)

    model.arrive(door)
    drawn = set(drawing.drawn_nodes(model))
    assert guessed not in drawn
    assert all(icon.node in drawn for icon in drawing.door_icons(model))
    assert all({line.node_a, line.node_b} <= drawn for line in drawing.lines(model))


def test_rooms_linked_through_facing_doorways_are_joined():
    model = new_model()
    door, other = next_link(model)
    model.add_link(door, other)
    (link,) = model.door_links
    a, b = model.rooms.node(door), model.rooms.node(other)
    assert link in model.blocks.joined
    assert model.blocks.root[a] == model.blocks.root[b]
    # The two doorways meet, and each keeps its dot
    ax, ay = model.port(door)
    bx, by = model.port(other)
    assert abs(ax - bx) + abs(ay - by) < 40
    assert door in {dot.door for dot in model.door_dots(a)}


def test_stairs_link_rooms_without_joining_them():
    model = grow(new_model(), 4)
    up, down = stairs_pair(model)
    model.add_link(up, down)
    link = model.door_links[-1]
    assert link not in model.blocks.joined
    assert model.blocks.root[model.rooms.node(up)] != model.blocks.root[model.rooms.node(down)]


def test_removing_a_link_leaves_the_other_joins_alone():
    model = grow(new_model(), 6)
    before = joined_doors(model)
    removed = model.door_links[0]
    model.remove_link(removed)
    assert joined_doors(model) == [pair for pair in before if pair != (removed.door, removed.linked_door)]


def contested_map():
    """A map where two links want the same spot, and the one that got it is not the one the default order picks."""
    base = grow(new_model(), 8)
    loser = next(x for x in base.door_links if base.join_offset(x.door, x.linked_door) is not None and x not in base.blocks.joined)
    saved = base.save()
    saved["joined_links"].insert(0, base.door_links.index(loser))
    model = new_model()
    model.load(saved)
    assert (loser.door, loser.linked_door) in joined_doors(model)
    assert joined_doors(model) != joined_doors(base)
    return model


def decorated_map():
    """A contested map with a bit of everything else a save has to carry."""
    model = contested_map()
    model.add_link(*stairs_pair(model))
    model.set_pinned(model.rooms.node(model.door_links[3].door), True)
    spare = [d for tile in model.tiles for d in open_doors(model, tile)]
    model.annotate(spare[0], "Bow", [])
    # A boss as the seed's own map gives it, and the mark of a map that came from there
    model.reveal_bosses({(4, 10): "Mothula"})
    model.revealed = True
    model.auto_add_lobby(next(d for d in spare[1:] if DOORS[d].facing == "So"), dungeon_lobbies[model.tab_world][0])

    # Still contested: the default order would join different links
    by_default = new_model()
    by_default.load({**model.save(), "joined_links": []})
    assert joined_doors(by_default) != joined_doors(model)
    return model


def contents(model):
    """Everything a save has to carry, read from the model."""
    return {
        "links": [(link.door, link.linked_door) for link in model.door_links],
        "joined": joined_doors(model),
        "lobbies": [(lobby.door, lobby.lobby) for lobby in model.lobby_doors],
        "icons": model.special_doors,
        "bosses": model.bosses,
        "from the seed": (model.revealed, model.bosses_revealed),
        "pinned": model.fixed,
        "lit": {tile: state.has_been_lit for tile, state in model.tiles.items()},
        "positions": {node: (round(x, 1), round(y, 1)) for node, (x, y) in model.pos.items()},
    }


def test_a_save_loads_back_to_the_same_map():
    model = decorated_map()
    # A trap door the player has taken the mark off: loading does not mark it again
    assert model.special_doors["TR Boss SW"] == "Trap Door"
    model.remove_annotation("TR Boss SW")
    saved = model.save()
    again = new_model()
    again.load(copy.deepcopy(saved))
    assert contents(again) == contents(model)
    assert again.save() == saved


def test_files_from_before_join_was_called_join_still_load():
    model = decorated_map()
    older = model.save()
    older["stacked_links"] = older.pop("joined_links")
    again = new_model()
    again.load(older)
    assert contents(again) == contents(model)


def test_a_file_with_no_saved_joins_gets_them_from_its_positions():
    model = decorated_map()
    saved = model.save()
    del saved["joined_links"]
    again = new_model()
    again.load(saved)
    assert joined_doors(again) == joined_doors(model)


def test_a_file_naming_doors_this_version_does_not_know_still_loads():
    model = decorated_map()
    saved = model.save()
    saved["door_links"].append({"door": "No Such Door N", "linked_door": saved["door_links"][0]["door"]})
    saved["lobby_doors"].append({"door": "No Such Door S", "lobby": "Nowhere"})
    saved["special_doors"]["No Such Door E"] = "Bow"

    again = new_model()
    again.load(saved)
    again.relayout()
    assert joined_doors(again) == joined_doors(model)
    assert all("No Such Door" not in edge.a + edge.b for edge in again.edges())
    assert again.save()["door_links"] == saved["door_links"]


def test_an_icon_put_on_an_entrance_takes_its_place():
    model = new_model()
    door = next(d for tile in model.tiles for d in open_doors(model, tile) if DOORS[d].facing == "So")
    lobbies = list(dungeon_lobbies[model.tab_world])
    for icon, entrances in ((lobbies[0], [(door, lobbies[0])]), (lobbies[1], [(door, lobbies[1])]), ("Bow", [])):
        model.annotate(door, icon, lobbies)
        assert [(lobby.door, lobby.lobby) for lobby in model.lobby_doors if lobby.door == door] == entrances
        assert model.special_doors[door] == icon


def test_a_door_walked_in_by_is_made_the_entrance_the_seed_has_there():
    model = new_model("Desert_Palace", lobby_shuffle=True)
    east, west = "Desert East Lobby S", "Desert West S"
    lobbies = dungeon_lobbies[model.tab_world]
    # What the player put on the map before walking in: the east entrance on the wrong door, and a mark on the right one
    model.annotate(west, "Desert East", lobbies)
    model.annotate(east, REACHABLE, lobbies)

    assert model.auto_add_lobby(east, "Desert East")
    assert [(lobby.door, lobby.lobby) for lobby in model.lobby_doors] == [(east, "Desert East")]
    assert model.special_doors[east] == "Desert East" and west not in model.special_doors
    # Walking in by it again changes nothing, and a door that no entrance comes in by is not made one
    assert not model.auto_add_lobby(east, "Desert East")
    assert not model.auto_add_lobby(west, None)
    assert [lobby.door for lobby in model.lobby_doors] == [east]


def test_a_boss_room_shows_the_boss_picked_for_it():
    model = new_model("Eastern_Palace")
    tile = (8, 12)
    model.add_tile(tile, has_been_lit=True)
    (node,) = [n for n in model.nodes() if n.tile == tile and model.boss_spots(n)]
    for picked in (None, "Mothula", None):
        model.set_boss(tile, picked)
        (spot,) = model.boss_spots(node)
        assert spot.boss == picked


def test_removing_a_supertile_removes_everything_on_it():
    model = decorated_map()
    link = model.door_links[2]
    tile = DOORS[link.linked_door].tile
    node = model.rooms.node(link.linked_door)
    model.set_pinned(node, True)
    model.toggle_expanded(node)
    model.move_player(tile, 250, 250)
    model.move_player(tile, 250, 250)
    model.annotate(open_doors(model, tile)[0], "Bow", [])

    assert model.remove_tile(tile) is True
    doors = set(supertile(tile).doors)
    assert not [x for x in model.door_links if x.door in doors or x.linked_door in doors]
    assert not doors & set(model.special_doors)
    assert model.player is None
    for nodes in (model.pos, model.fixed, model.kept_expanded, model.visited, model.blocks.root, model.nodes()):
        assert not [n for n in nodes if n.tile == tile]
    # Still a working map
    model.relayout()
    model.save()

    start = next(iter(new_model().tiles))
    assert model.remove_tile(start) is False


def test_relayout_leaves_no_rooms_overlapping():
    model = grow(new_model(), 20)
    model.relayout()

    # Parts of one supertile may share picture area; any two supertiles may not, joined or not
    boxes = []
    for node, (x, y) in model.pos.items():
        for left, top, right, bottom in model.pieces(node):
            boxes.append((node.tile, x + left, y + top, x + right, y + bottom))
    for i, (tile, left, top, right, bottom) in enumerate(boxes):
        for other, l2, t2, r2, b2 in boxes[i + 1 :]:
            if other != tile:
                assert right <= l2 or r2 <= left or bottom <= t2 or b2 <= top, (tile, other)


def test_relayout_leaves_pinned_rooms_where_they_are():
    model = grow(new_model(), 20)
    pinned = model.rooms.node(model.door_links[4].linked_door)
    model.set_pinned(pinned, True)
    before = positions(model)
    held = model.blocks.of(pinned)
    model.relayout()

    def moved(node):
        (x, y), (was_x, was_y) = positions(model)[node], before[node]
        return abs(x - was_x) + abs(y - was_y) > 0.01

    assert not [node for node in held if moved(node)]
    assert [node for node in before if moved(node)]


def test_adding_a_room_does_not_move_the_rooms_already_there():
    model = grow(new_model(lobby_shuffle=True), 8)
    model.relayout()
    before = positions(model)

    # A room with no link yet, as the tracker adds it; then the link
    door, other = next_link(model)
    model.add_tile(DOORS[other].tile, has_been_lit=True)
    assert {node: positions(model)[node] for node in before} == before
    model.auto_add_door_link(door, other)
    moved = [node for node in before if positions(model)[node] != before[node]]
    assert moved == []


def test_a_hole_is_linked_only_to_where_a_hole_lands_and_nothing_else_is_linked_to_there():
    hole, landing = "Ice Bomb Drop Hole", "Ice Stalfos Hint Drop Entrance"
    stairs = ("Hera Lobby Key Stairs", "Hera Tile Room Up Stairs")
    shuffled = new_model("Ice_Palace", drop_shuffle=True)
    assert shuffled.can_link(hole, landing) and shuffled.can_link(*stairs)
    assert not shuffled.can_link(stairs[0], landing) and not shuffled.can_link(hole, stairs[1])
    # Auto-tracking makes no such link either
    assert shuffled.auto_add_door_link(stairs[1], landing) is False
    # With holes landing where the original game's do, a hole and its landing are not linked at all
    as_they_were = new_model("Ice_Palace")
    assert not as_they_were.can_link(hole, landing) and as_they_were.can_link(*stairs)


def test_where_a_drop_from_outside_lands_is_a_landing_like_any_other_when_drops_and_lobbies_are_shuffled():
    hole, landing = "Skull Final Drop Hole", "Skull Drop Entrance Left"
    # Last: the only seed that shuffles the drops from outside
    for seed in ({}, {"lobby_shuffle": True}, {"drop_shuffle": True}, BOTH_SHUFFLED):
        as_they_were = seed != BOTH_SHUFFLED
        model = new_model("Skull_Woods", **seed)
        model.add_tile(DOORS[landing].tile, has_been_lit=True)
        dots = {dot.door for dot in model.door_dots(model.rooms.node(landing))}
        # In the original game it is an entrance from the start, with a marker and no dot
        assert (landing in model.lobby_door_names()) is as_they_were
        assert (landing in dots) is not as_they_were
        assert model.can_link(hole, landing) is not as_they_were
    assert drawing.door_look(model, landing, selected=False).corners == drawing.LANDING_CORNERS
    # A hole of the dungeon that lands there leads on into its room
    model.annotate("Skull Final Drop WS", "Skull 3", dungeon_lobbies[model.tab_world])
    model.add_link(hole, landing)
    assert "Skull Left Drop" in model._routed


def test_the_rooms_drops_from_outside_land_in_stay_on_the_map_unless_those_drops_are_shuffled():
    drop_rooms = {DOORS[door].tile for door in DROPS_IN}
    for tab in ("Skull_Woods", "Hyrule_Castle"):
        as_they_were, shuffled = new_model(tab, drop_shuffle=True), new_model(tab, **BOTH_SHUFFLED)
        mine = drop_rooms & set(as_they_were.tiles)
        assert mine and not as_they_were.remove_tile(min(mine))
        assert not drop_rooms & set(shuffled.tiles)
        # Added by the player, one comes off again
        shuffled.add_tile(min(mine), has_been_lit=True)
        assert shuffled.remove_tile(min(mine))


def test_a_drop_from_outside_is_put_on_any_landing_when_drops_and_lobbies_are_shuffled():
    drop, landing = "Skull Drop Entrance Right", "Skull Boss Drop Entrance"
    model = new_model("Skull_Woods", **BOTH_SHUFFLED)
    assert model.takes_drop(landing) and not model.takes_drop("Skull 3 Lobby SW")
    assert not new_model("Skull_Woods", drop_shuffle=True).takes_drop(landing)
    model.annotate(landing, drop, dungeon_lobbies[model.tab_world])
    assert [(lobby.door, lobby.lobby) for lobby in model.lobby_doors] == [(landing, drop)]
    # Its marker is a triangle, and the landing keeps its dot
    marker = next(icon for icon in drawing.door_icons(model) if icon.door == landing)
    assert len(marker.corners) == 3
    assert landing in {dot.door for dot in model.door_dots(model.rooms.node(landing))}
    # It is a way in
    assert "Skull Boss" in model._routed


def test_an_entrance_is_a_node_that_is_moved_and_saved_as_a_room_is():
    walked_in = "Skull 3 Lobby SW"
    model = new_model("Skull_Woods", lobby_shuffle=True)
    model.annotate(walked_in, next(lobby for lobby in dungeon_lobbies[model.tab_world] if lobby not in DROPS_IN), dungeon_lobbies[model.tab_world])
    entrances = model.entrance_nodes()
    # The four drops from outside, which are on the map from the start, and the entrance that is walked in by. Each is
    # off the room of its door, has the entrance's marker on it, and has a line to the door
    assert len(entrances) == 5 and set(entrances) <= set(model.nodes()) and set(entrances) <= set(model.pos)
    markers = {icon.door: icon.node for icon in drawing.door_icons(model)}
    lines = {(model.rooms.node(edge.a), edge.b): edge.kind for edge in model.edges()}
    for node, entrance in entrances.items():
        room = model.rooms.node(entrance.door)
        x, y = model.pos[node][0] - model.pos[room][0], model.pos[node][1] - model.pos[room][1]
        assert not any(left <= x <= right and top <= y <= bottom for left, top, right, bottom in model.pieces(room))
        assert markers[entrance.door] == node
        assert lines[node, entrance.door] is (EdgeKind.ENTRANCE if entrance.door == walked_in else EdgeKind.DROP)

    def moved(other, nodes):
        """The nodes that are not where the first model has them, to within what a file rounds a position to."""
        return [n for n in nodes if max(abs(a - b) for a, b in zip(model.pos[n], other.pos[n])) > 0.1]

    model.drag(min(entrances), 300.0, 40.0)
    model.drop()
    saved = model.save()
    loaded = new_model("Skull_Woods", lobby_shuffle=True)
    loaded.load(copy.deepcopy(saved))
    assert set(loaded.pos) == set(model.pos) and not moved(loaded, model.pos)
    # A file from before these nodes has no place for them: the rooms stay where the file has them
    older = new_model("Skull_Woods", lobby_shuffle=True)
    older.load({key: value for key, value in copy.deepcopy(saved).items() if key != "entrance_layout"})
    assert set(entrances) <= set(older.pos) and not moved(older, set(model.pos) - set(entrances))


def test_shuffling_the_drops_from_outside_takes_off_the_ones_nothing_was_tracked_at_and_not_puts_them_back():
    marked, linked, untouched = "Skull Drop Entrance Left", "Skull Drop Entrance Right", "Skull Drop Entrance Back"
    model = new_model("Skull_Woods", lobby_shuffle=True)
    model.annotate(marked, REACHABLE, [])
    # Between the rooms of the first two
    model.add_link("Skull Pinball WS", "Skull Compass Room ES")
    start = set(model.tiles)

    model.settings["drop_shuffle"] = True
    model.drops_in_shuffle_changed()
    model.update()
    assert DOORS[untouched].tile not in model.tiles and {DOORS[marked].tile, DOORS[linked].tile} <= set(model.tiles)
    # No drop is an entrance until it is put on a landing. The place the player marked as one they can get to stays
    assert [(lobby.door, lobby.lobby) for lobby in model.lobby_doors if lobby.door in DROPS_IN] == [(marked, REACHABLE)]
    # The mark taken off, and a drop put on another landing by the player
    model.remove_annotation(marked)
    model.annotate("Skull Boss Drop Entrance", marked, dungeon_lobbies[model.tab_world])

    model.settings["lobby_shuffle"] = False
    model.drops_in_shuffle_changed()
    model.update()
    # The lobbies are on the map as well, now that they are not shuffled
    assert set(model.tiles) == start | {DOORS[door].tile for door in model.original_lobbies()}
    drops = {lobby.door: lobby.lobby for lobby in model.lobby_doors if lobby.lobby in DROPS_IN}
    assert drops == {door: door for door in model.drops_in()}


def test_each_entrance_is_on_its_own_door_unless_the_lobbies_are_shuffled():
    own = {
        "Desert Main Lobby S": "Desert South",
        "Desert East Lobby S": "Desert East",
        "Desert West S": "Desert West",
        "Desert Back Lobby S": "Desert Back",
    }
    model = new_model("Desert_Palace")

    def entrances():
        return {lobby.door: lobby.lobby for lobby in model.lobby_doors}

    def set_lobby_shuffle(shuffled):
        model.settings["lobby_shuffle"] = shuffled
        model.lobby_shuffle_changed()
        model.update()

    assert entrances() == own and {DOORS[door].tile for door in own} <= set(model.tiles)
    # The lobbies are always there
    assert not model.remove_tile(DOORS["Desert West S"].tile)
    model.remove_annotation("Desert West S")
    assert entrances() == own

    # Shuffled: only the entrance of the lobby the player has been in stays
    model.arrive("Desert West S")
    set_lobby_shuffle(True)
    assert entrances() == {"Desert West S": "Desert West"}
    assert {DOORS[door].tile for door in own} & set(model.tiles) == {DOORS["Desert West S"].tile}
    # Not shuffled again: an entrance the player put on another's door is taken off, and each is on its own door
    model.annotate("Desert East Lobby S", "Desert South", dungeon_lobbies[model.tab_world])
    set_lobby_shuffle(False)
    assert entrances() == own

    # The sanctuary's room goes with the castle's other lobbies: the mirror route the map has on it is not something
    # the player tracked there
    castle = new_model("Hyrule_Castle")
    assert DOORS["Sanctuary S"].tile in castle.tiles
    castle.settings["lobby_shuffle"] = True
    castle.lobby_shuffle_changed()
    castle.update()
    assert DOORS["Sanctuary S"].tile not in castle.tiles

    # In a seed that shuffles the drops as well, no room of the castle is fixed, and its map is left empty. An empty
    # map can still be settled, as the window does on a timer
    castle = new_model("Hyrule_Castle", drop_shuffle=True)
    castle.settings["lobby_shuffle"] = True
    castle.drops_in_shuffle_changed()
    castle.lobby_shuffle_changed()
    castle.update()
    assert not castle.tiles
    castle.settle(3)
    # Also after the last room, which had an entrance, is removed
    castle.add_tile(DOORS["Sanctuary S"].tile, has_been_lit=True)
    castle.annotate("Sanctuary S", "Sanctuary", dungeon_lobbies[castle.tab_world])
    assert castle.remove_tile(DOORS["Sanctuary S"].tile)
    castle.settle(3)


def test_a_room_that_nothing_links_to_the_map_is_put_near_the_middle_of_the_view():
    model = new_model("Hyrule_Castle", lobby_shuffle=True)
    before = positions(model)
    # The view is on a place well off the one room on the map
    model.view_centre = (2000.0, -900.0)
    model.settings["lobby_shuffle"] = False
    model.lobby_shuffle_changed()
    model.update()

    lobbies = {model.rooms.node(door) for door in model.original_lobbies()}
    assert len(lobbies) == 4 and not lobbies & set(before)
    for lobby in lobbies:
        x, y = model.pos[lobby]
        assert abs(x - model.view_centre[0]) < 3 * THUMB and abs(y - model.view_centre[1]) < 3 * THUMB
    # The room that was there has not moved
    assert {node: positions(model)[node] for node in before} == before


def test_a_drop_the_player_put_on_a_landing_is_still_there_when_the_seeds_map_is_shown():
    drop, landing = "Skull Drop Entrance Right", "Skull Boss Drop Entrance"
    seed = seed_map.decode(a_rom(VANILLA, default_one_way_connections))
    model = new_model("Skull_Woods", **BOTH_SHUFFLED)
    model.annotate(landing, drop, dungeon_lobbies[model.tab_world])
    model.show_seed(seed.links(decoupled=False), {name: door for name, door in seed.entrances.items() if name in dungeon_lobbies[model.tab_world]})
    assert (landing, drop) in [(lobby.door, lobby.lobby) for lobby in model.lobby_doors]
    assert DOORS[landing].tile in model.tiles and "Skull Boss" in model._routed
    # It can still be taken off
    model.remove_annotation(landing)
    assert landing not in model.lobby_door_names()


def test_the_seeds_map_has_the_mirror_route_linked_to_the_entrance_its_rom_names():
    # A seed that has the sanctuary's room in Desert Palace: the palace's back entrance comes in by its south door
    rom = a_rom(VANILLA, default_one_way_connections, moved={"Desert Back": "Sanctuary S"}, sanctuary_start="Desert Back")
    seed = seed_map.decode(rom)
    model = new_model("Desert_Palace", lobby_shuffle=True)
    entrances = {name: door for name, door in seed.entrances.items() if name in dungeon_lobbies[model.tab_world]}
    model.show_seed(seed.links(decoupled=False), entrances, None, seed.falls, seed.drops, seed.sanctuary_start_entrance)
    assert [link.linked_door for link in model.door_links if link.door == MIRROR_ROUTE] == ["Sanctuary S"]
    # Nothing leads back to the sanctuary's room by the link
    assert MIRROR_ROUTE not in model.link_map().values()


def test_where_a_seed_lands_its_falls_is_read_back_from_its_rom_and_shown_on_its_map():
    in_place = seed_map.decode(a_rom(VANILLA, default_one_way_connections))
    assert in_place.falls == MANUAL_DROPS and in_place.drops == {drop: drop for drop in DROPS_IN}
    # A hole and a drop from outside, each landing where the other does in the original game
    fall, drop = ("Skull Final Drop Hole", "Skull Drop Entrance Right"), ("Skull Drop Entrance Right", "Skull Boss Drop Entrance")
    seed = seed_map.decode(a_rom(VANILLA, default_one_way_connections, falls=dict([fall]), drops=dict([drop])))
    assert seed.falls == MANUAL_DROPS | dict([fall]) and seed.drops == in_place.drops | dict([drop])

    model = new_model("Skull_Woods", **BOTH_SHUFFLED)
    entrances = {name: door for name, door in seed.entrances.items() if name in dungeon_lobbies[model.tab_world]}
    # A drop the player put on a landing goes where the seed has it
    model.annotate("Skull Boss Drop Entrance", "Skull Drop Entrance Left", dungeon_lobbies[model.tab_world])
    model.show_seed(seed.links(decoupled=False), entrances, None, seed.falls, seed.drops)
    assert {lobby.lobby: lobby.door for lobby in model.lobby_doors if lobby.lobby in DROPS_IN} == {name: name for name in model.drops_in()} | dict([drop])
    assert fall in [(link.door, link.linked_door) for link in model.door_links]
    # A drop the seed has on its own landing is kept through a save
    saved = new_model("Skull_Woods", **BOTH_SHUFFLED)
    saved.load(model.save())
    assert set(saved.lobby_doors) == set(model.lobby_doors)
    # A seed that does not shuffle the holes has them land where the original game's do, whatever its ROM has
    as_they_were = new_model("Skull_Woods")
    as_they_were.show_seed(seed.links(decoupled=False), entrances, None, seed.falls, seed.drops)
    assert not [link for link in as_they_were.door_links if link.door in MANUAL_DROPS]
    assert {lobby.lobby: lobby.door for lobby in as_they_were.lobby_doors if lobby.lobby in DROPS_IN} == {name: name for name in as_they_were.drops_in()}


def test_a_hole_keeps_the_room_it_lands_in_on_the_map_only_when_drops_are_not_shuffled():
    hole, landing = "Ice Bomb Drop Hole", "Ice Stalfos Hint Drop Entrance"
    below = DOORS[landing].tile
    for as_they_were in (True, False):
        model = new_model("Ice_Palace", drop_shuffle=not as_they_were)
        model.add_tile(DOORS[hole].tile, has_been_lit=True)
        assert (below in model.tiles) is as_they_were
        # Added by the player and then removed, it comes back only where the hole is known to land in it
        model.add_tile(below, has_been_lit=True)
        model.remove_tile(below)
        assert (below in model.tiles) is as_they_were


def test_shuffling_the_holes_takes_off_the_rooms_only_holes_led_to_and_not_puts_them_back():
    model = new_model("Tower_of_Hera")
    fifth, fourth, third = (DOORS[door].tile for door in ("Hera 5F Drop Entrance", "Hera 4F Drop Entrance", "Hera Startile Wide Drop Entrance"))
    start = set(model.tiles)
    assert {fifth, fourth, third} <= start
    model.annotate("Hera 4F Down Stairs", "Bow", dungeon_lobbies[model.tab_world])

    model.settings["drop_shuffle"] = True
    model.drop_shuffle_changed()
    model.update()
    # The room with a mark in it stays
    assert fourth in model.tiles and not {fifth, third} & set(model.tiles)

    model.settings["drop_shuffle"] = False
    model.drop_shuffle_changed()
    model.update()
    assert set(model.tiles) == start


def test_a_fall_links_the_hole_to_where_it_landed_when_drops_are_shuffled():
    attic, below = DOORS["Swamp Attic Left Pit"].tile, DOORS["Swamp West Ledge Drop Entrance"].tile
    # Down the attic's left pit, landing where its right pit does in the original game
    fall = (attic, 140, 140, below, 340, 140)
    link = ("Swamp Attic Left Pit", "Swamp Barrier Ledge Drop Entrance")
    shuffled = new_model("Swamp_Palace", drop_shuffle=True)
    assert shuffled.fell(*fall) == link[1]
    assert [(made.door, made.linked_door) for made in shuffled.door_links] == [link]
    # The same fall again links nothing more
    assert shuffled.fell(*fall) is None
    # The other pit landing in the same place takes the landing from the first
    assert shuffled.fell(attic, 350, 140, below, 340, 140) == link[1]
    assert [(made.door, made.linked_door) for made in shuffled.door_links] == [("Swamp Attic Right Pit", link[1])]
    # That pit landing somewhere else next is linked to there instead
    assert shuffled.fell(attic, 350, 140, below, 140, 140) == "Swamp West Ledge Drop Entrance"
    assert [(made.door, made.linked_door) for made in shuffled.door_links] == [("Swamp Attic Right Pit", "Swamp West Ledge Drop Entrance")]
    # With holes landing where the original game's do, a fall links nothing
    as_they_were = new_model("Swamp_Palace")
    assert as_they_were.fell(*fall) is None and as_they_were.door_links == []


def test_a_hole_that_is_a_door_only_for_shuffled_drops_is_a_line_between_its_rooms_otherwise():
    # The top floor of Hera: two holes down to the floor below, and one to the fairies
    star, normal, chain = "Hera 5F Star Hole", "Hera 5F Normal Holes", "Hera 5F Pothole Chain"
    fairies_landing = "Hera Fairies Drop Entrance"
    top, below, fairies = DOORS[star].tile, DOORS["Hera 4F Drop Entrance"].tile, DOORS[fairies_landing].tile

    def dots(model, tile):
        return {dot.door for dot in model.door_dots(Node(*tile))}

    def falls(model):
        return [(edge.a, edge.b) for edge in model.edges() if edge.kind is EdgeKind.HOLE and edge.a in (star, normal, chain)]

    as_they_were = new_model("Tower_of_Hera")
    as_they_were.add_tile(top, has_been_lit=True)
    assert not dots(as_they_were, top) & {star, normal, chain} and not dots(as_they_were, below) & DROP_ENDS
    # The floor below has doors of its own, so the fall brings it onto the map. The fairies' room has none
    assert below in as_they_were.tiles and fairies not in as_they_were.tiles
    # One line for the floor below, though two holes fall to it
    assert falls(as_they_were) == [(star, MANUAL_DROPS[star])]
    as_they_were.add_tile(fairies, has_been_lit=True)
    assert falls(as_they_were) == [(star, MANUAL_DROPS[star]), (chain, fairies_landing)] and dots(as_they_were, fairies) == set()

    shuffled = new_model("Tower_of_Hera", drop_shuffle=True)
    shuffled.add_tile(top, has_been_lit=True)
    assert {star, normal, chain} <= dots(shuffled, top) and falls(shuffled) == [] and below not in shuffled.tiles
    # The holes that fall to the floor below in the original game, landing with the fairies in this seed
    shuffled.add_link(normal, fairies_landing)
    assert fairies in shuffled.tiles and dots(shuffled, fairies) == {fairies_landing}


def test_the_big_chest_rooms_landing_is_beside_the_chest_when_drops_are_shuffled():
    landing = "Ice Big Chest View Drop Entrance"
    places = {}
    for as_they_were in (True, False):
        model = new_model("Ice_Palace", drop_shuffle=not as_they_were)
        model.add_tile(DOORS[landing].tile, has_been_lit=True)
        places[as_they_were] = model.port_offset(landing)
    # On the ledge, where the original game's fall lands
    assert places[True] == ((DOORS[landing].x - 0.5) * THUMB, (DOORS[landing].y - 0.5) * THUMB)
    # Under the chest, which is at (64, 336) of the supertile
    assert places[False] == ((72 / 512 - 0.5) * THUMB, (384 / 512 - 0.5) * THUMB)


def test_a_hole_is_drawn_as_a_triangle_pointing_down_and_where_one_lands_as_one_pointing_up():
    model = new_model("Ice_Palace")
    hole, landing, other_door = "Ice Bomb Drop Hole", "Ice Stalfos Hint Drop Entrance", "Ice Stalfos Hint SE"
    for selected in (False, True):
        # The corner that is alone on its side of the middle is the point. y grows downwards
        points = [[y for _x, y in drawing.door_look(model, door, selected).corners if (y > 0) is below] for door, below in ((hole, True), (landing, False))]
        assert [len(point) for point in points] == [1, 1]
        # Any other door is a circle, which has no corners
        assert drawing.door_look(model, other_door, selected).corners == ()


def test_the_marker_of_a_drop_from_outside_is_a_triangle_pointing_down():
    for tab, landing, other_entrance in (("Skull_Woods", "Skull Drop Entrance Left", "Skull 1"), ("Hyrule_Castle", "Sewer Drop", "Hyrule Castle South")):
        seed = seed_map.decode(a_rom(VANILLA, default_one_way_connections))
        model = new_model(tab)
        model.show_seed(seed.links(decoupled=False), {name: door for name, door in seed.entrances.items() if name in dungeon_lobbies[model.tab_world]})
        corners = {icon.lobby: icon.corners for icon in drawing.door_icons(model)}
        # The corner that is alone below the middle is the point. y grows downwards
        assert len(corners[landing]) == 3
        assert len([y for _x, y in corners[landing] if y > 0]) == 1
        # Any other entrance's marker is a square, which is given no corners
        assert corners[other_entrance] == ()


def test_an_annotation_on_a_hole_or_on_where_one_lands_is_the_doors_triangle():
    hole, landing, other_door = "Ice Bomb Drop Hole", "Ice Stalfos Hint Drop Entrance", "Ice Bomb Drop SE"
    model = new_model("Ice_Palace", drop_shuffle=True)
    for door in (hole, landing, other_door):
        if DOORS[door].tile not in model.tiles:
            model.add_tile(DOORS[door].tile, has_been_lit=True)
        model.annotate(door, "Bow", dungeon_lobbies[model.tab_world])
    corners = {icon.door: icon.corners for icon in drawing.door_icons(model)}
    # The corner that is alone on its side of the middle is the point. y grows downwards
    assert len(corners[hole]) == 3 and len([y for _x, y in corners[hole] if y > 0]) == 1
    assert len(corners[landing]) == 3 and len([y for _x, y in corners[landing] if y < 0]) == 1
    # As wide as the square of an annotation on any other door, which is given no corners
    assert round(max(x for x, _y in corners[hole]) - min(x for x, _y in corners[hole]), 6) == 18
    assert corners[other_door] == ()


def test_a_pit_that_is_two_holes_is_drawn_as_one_fall():
    # The Freezors pit: a hole that is a door, and one off the ledge that lands in the same room
    drop, hole = "Ice Freezors Hole", "Ice Freezors Ledge Hole"
    model = new_model("Ice_Palace")
    model.add_tile(DOORS[drop].tile, has_been_lit=True)
    model.update()
    assert {drop, hole} & {edge.a for edge in model.edges()} == {drop}
    # The door's hole tracked as landing somewhere else: its drop is not drawn, so the other hole is
    model.add_link(drop, "Ice Stalfos Hint Drop Entrance")
    model.update()
    assert hole in {edge.a for edge in model.edges()}


def test_no_room_is_laid_out_on_an_entrance_or_its_name():
    # Skull Woods as in the original game: the room south of the first lobby would join on under its entrance
    seed = seed_map.decode(a_rom(VANILLA, default_one_way_connections))
    model = new_model("Skull_Woods")
    model.show_seed(seed.links(decoupled=False), {name: door for name, door in seed.entrances.items() if name in dungeon_lobbies[model.tab_world]})
    assert model.entrance_nodes()
    for node in model.entrance_nodes():
        x, y = model.pos[node]
        for left, top, right, bottom in model.layout_boxes(node):
            for other in model.nodes():
                ox, oy = model.pos[other]
                on_it = [p for p in model.pieces(other) if x + left < ox + p[2] and ox + p[0] < x + right and y + top < oy + p[3] and oy + p[1] < y + bottom]
                assert other == node or not on_it, (node, other)


def test_a_seeds_links_and_entrances_are_read_back_from_its_rom():
    # Two of the original game's links, a west door to an east one and an east to a west, joined the other way
    (a, b), (c, d) = VANILLA[0], VANILLA[1]
    pairs = [(a, c), (b, d), *VANILLA[2:]]
    # Three entrances moved: to a room's right door, to a left one, and to a middle one
    moved = {"Eastern": "Eastern Hint Tile Blocked Path SE", "Skull 1": "Skull Star Pits SW", "Skull 3": "Eastern Darkness S"}
    # Three boss rooms given other bosses: Eastern's, the Ice Palace's and Misery Mire's
    seed = seed_map.decode(a_rom(pairs, default_one_way_connections, moved, bosses={0xC8: "Mothula", 0xDE: "Vitreous", 0x90: "Kholdstare"}))
    assert seed.leads == {**dict(pairs), **{y: x for x, y in pairs}, **dict(default_one_way_connections)}
    assert seed.entrances == {portal.name: portal.door.name for portal in doors_and_portals()[1]} | moved
    assert [seed.bosses[tile] for tile in ((8, 12), (14, 13), (0, 9))] == ["Mothula", "Vitreous", "Kholdstare"]
    # The rest have their own, as Ganon's Tower's three do
    assert [seed.bosses[tile] for tile in ((12, 1), (12, 6), (13, 4))] == ["Armos Knights", "Lanmolas", "Moldorm"]
    assert set(seed.bosses) == set(BOSS_ROOMS)
    # Each pair once, and the ways into rooms with no way back
    assert len(seed.links(decoupled=False)) == len(pairs) + len(default_one_way_connections)


def test_the_cheat_gives_each_tab_its_own_dungeon_as_the_seed_made_it():
    seed = seed_map.decode(a_rom(VANILLA, default_one_way_connections))
    for tab in sorted({record.dungeon for record in SUPERTILES.values() if record.dungeon}):
        # Rooms only fallen into are the dungeon's too, whatever the option says of where holes land
        model = new_model(tab, drop_shuffle=True)
        model.add_tile(DOORS["Hera Lobby S"].tile, has_been_lit=True)  # what was on the map goes
        mine = {name: door for name, door in seed.entrances.items() if name in dungeon_lobbies[model.tab_world]}
        model.show_seed(seed.links(decoupled=False), mine)
        model.reveal_bosses(seed.bosses)
        # With the doors as in the original game, that is the dungeon's own rooms, all lit, each boss room with its boss
        assert set(model.tiles) == {tile for tile, record in SUPERTILES.items() if record.dungeon == tab}, tab
        assert set(model.bosses) == set(model.tiles) & set(BOSS_ROOMS), tab
        assert not model.bosses_to_reveal()
        assert not any(model.is_hidden_dark(tile) for tile in model.tiles)
        assert set(mine.values()) <= {lobby.door for lobby in model.lobby_doors}
