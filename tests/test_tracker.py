"""The tracking loop in sni_tracker.py, run against a fake SNI that plays back memory readings."""

import argparse
import asyncio
import functools
from types import SimpleNamespace

import grpc
import yaml
from PySide6.QtCore import QPointF

import sni_tracker
from data.doors_data import dark_tiles, default_one_way_connections, door_coordinates, doors_data
from data.doors_sprite_data import REACHABLE
from data.doors_sprite_data import dungeon_lobbies as sprite_lobbies
from gui.Doors import link_sprite, seed_map, seed_settings
from gui.Doors.kill_rooms import KILL_ROOMS_BY_SPRITE, PICKS, pick_for
from gui.Doors.checks import CAVE_DROPS, DROPS, DROPS_BY_NAME, QUADRANTS_SEEN
from gui.Doors.graph_model import THUMB
from gui.Doors.logic import BITS, COMPASSES, DUNGEON_NUMBERS, ITEMS_AT, MAPS, NO_SWORDS, PROGRESS_AT, STARTING_ITEMS, SWORD
from gui.Doors.overworld import ENTRANCES, INTERIOR_NAMES
from gui.Doors.overworld import TAB as OVERWORLD_TAB
from gui.Doors.randomizer import doors_and_portals
from gui.Doors.rooms import DOORS, DROPS_IN, INTERIOR_DOORS, LOBBY_DOORS, MIRROR_ROUTE, SUPERTILES
from gui.Doors.tracker import DISCONNECT, NEW_MAP, OK
from support import VANILLA, Image, a_rom, new_tracker, read_of, rom_reads

# After the tracker's own modules, which make the randomizer importable
from ALttPDoorRandomizer.source.dungeon.EnemyList import SpriteType  # noqa: E402
from ALttPDoorRandomizer.source.rom.DataTables import get_uw_enemy_table  # noqa: E402

DUNGEON, TAB = "0c", "Palace_of_Darkness"
DARK_ROOM = (10, 11)


def door_facing(facing, avoid=None):
    """(supertile, door table entry) of a lit Palace of Darkness door facing this way, on layer 00."""
    for tile, entries in sorted(door_coordinates.items()):
        if tile in dark_tiles or tile == avoid:
            continue
        for entry in entries:
            name = entry["name"]
            if name.startswith("PoD") and name not in INTERIOR_DOORS and doors_data[name][1:3] == (facing, "00"):
                return tile, entry
    raise AssertionError(f"no {facing} door")


def reading(
    tile, x, y, lamp=True, transitioning=False, on_stairs=False, layer="00", indoors=True, seed="0102030405", falling=False, dungeon=DUNGEON, entrance="00", room=None
):
    """What the tracker reads from memory with the player at pixel (x, y) of a supertile.

    transitioning: passing through a door. on_stairs: going down the stairs inside a room.
    entrance: the number of the entrance the player came in by.
    room: the number of the room the player is in, if it is not the supertile's.
    """

    def coordinate(supertile, pixel):
        half = 1 if pixel > 255 else 0
        return f"{pixel - half * 255:02x}{supertile * 2 + half:02x}"

    return {
        "race": "00",
        "seed_hash": seed,
        "gamemode": "07",
        "submodule": "10" if on_stairs else "02" if transitioning else "00",
        "indoors": "01" if indoors else "00",
        "link_y": coordinate(tile[1], y),
        "link_x": coordinate(tile[0], x),
        "falling": "02" if falling else "00",
        "overworld_area": "00",
        "mirror": "00",
        "room": (tile[1] * 16 + tile[0] if room is None else room).to_bytes(2, "little").hex(),
        "transitioning": "01" if transitioning or on_stairs else "00",
        "layer": layer,
        "dead": "00",
        "entrance": entrance,
        "dungeon": dungeon,
        "lampcone": "01" if lamp else "00",
        "torches": "00",
        "dungeon_room": f"{tile[1] * 16 + tile[0]:02x}",
    }


@functools.cache
def rom_with_entrance_at(door=None):
    """What is read of a ROM whose Palace of Darkness entrance comes in by this door. With no door, every entrance
    comes in by its own."""
    return a_rom([], moved={"Palace of Darkness": door} if door else None)


class Reply:
    def __init__(self, **fields):
        self.__dict__.update(fields)


class PlaybackOver(grpc.aio.AioRpcError):
    def __init__(self):
        pass


class NotSupported(grpc.aio.AioRpcError):
    """What SNI answers for a call the device's driver does not have."""

    def __init__(self):
        pass

    def code(self):
        return grpc.StatusCode.UNIMPLEMENTED


def play(
    tracker,
    monkeypatch,
    steps,
    collected=(),
    equipment=None,
    rom=None,
    during_check_read=None,
    sprite=None,
    drop_checks=(),
    outside_first=True,
    before_reading=None,
    settings=None,
    running_file="/games/seed.sfc",
):
    """Run the real tracking loop on the readings. Returns the map's state before each labelled reading, and at the end.

    steps: a list of (label or None, reading). A reading is what reading() returns.
    outside_first: add a first reading with the player outside the dungeon, so that the first room counts as entered.
        Without it the session starts with the player already inside.
    collected: (table, room, mask) flags set in the game's tables of collected checks.
    drop_checks: (table, room, mask) flags set in the ROM's tables of the pots and enemies that are checks.
    equipment: {save data address: byte} for the items held.
    rom: the ROM's data for the seed's layout, from support.a_rom. With none, every entrance comes in by its own door.
    sprite: the ROM's player sprite data, keyed as in link_sprite.READS. Missing keys read as zeros.
    settings: the ROM's bytes for the seed's settings, by name in seed_map.SETTING_READS. The rest are zeros.
    running_file: the file the device says it is running. None for a device that SNI cannot ask.
    during_check_read: called while the tracker awaits its read of the collected checks.
    before_reading: called while the tracker awaits each reading of the player's position.
    """
    model = tracker.maps[TAB].model
    seen = {}
    in_seed_rom = rom_with_entrance_at() if rom is None else rom
    if outside_first:
        steps = [(None, steps[0][1] | {"indoors": "00"}), *steps]
    tables = {name: bytearray(size) for name, (_, size) in sni_tracker.check_addresses.items()}
    for table, room, mask in collected:
        word = int.from_bytes(tables[table][room * 2 : room * 2 + 2], "little") | mask
        tables[table][room * 2 : room * 2 + 2] = word.to_bytes(2, "little")
    for address, value in (equipment or {}).items():
        tables["items"][address - ITEMS_AT] = value
    # The ROM, as far as it is read: each stretch of in_seed_rom where it was read from, and the tables of the pots
    # and enemies that are checks
    rom_image = bytearray(0x200000)
    rom_image[: len(sni_tracker.GAME_START)] = sni_tracker.GAME_START
    stretches_read = [
        *rom_reads(in_seed_rom).values(),
        *seed_map.DROP_CHECK_READS.values(),
        *seed_map.SETTING_READS.values(),
        *sni_tracker.GAME_START_READ.values(),
    ]
    for name, (address, size) in rom_reads(in_seed_rom).items():
        rom_image[address : address + size] = in_seed_rom[name]
    for name, value in (settings or {}).items():
        address = seed_map.SETTING_READS[name][0]
        rom_image[address : address + len(value)] = value
    for table, room, mask in drop_checks:
        at = seed_map.DROP_CHECK_READS[table][0] + room * 2
        rom_image[at : at + 2] = (int.from_bytes(rom_image[at : at + 2], "little") | mask).to_bytes(2, "little")

    def state():
        return {
            "player": model.player and model.player.node.tile,
            "links": [(link.door, link.linked_door) for link in model.door_links],
            "entrances": [lobby.door for lobby in model.lobby_doors],
            "dark room lit": DARK_ROOM in model.tiles and model.tiles[DARK_ROOM].has_been_lit,
            "dark room hidden": model.is_hidden_dark(DARK_ROOM),
        }

    class Devices:
        def __init__(self, channel):
            pass

        async def ListDevices(self, request):
            return Reply(devices=[Reply(uri="fake://snes")])

    class Memory:
        def __init__(self, channel):
            self.served = 0

        async def MappingDetect(self, request):
            return Reply(memoryMapping=0)

        async def MultiRead(self, request):
            if request.requests[0].requestAddress == sni_tracker.check_addresses["room"][0]:
                if during_check_read is not None:
                    during_check_read()
                return Reply(responses=[Reply(data=bytes(tables[name])) for name in sni_tracker.check_addresses])
            for name, (address, size) in link_sprite.READS.items():
                if request.requests[0].requestAddress == address:
                    return Reply(responses=[Reply(data=(sprite or {}).get(name, bytes(size)))])
            if any(address <= request.requests[0].requestAddress < address + size for address, size in stretches_read):
                return Reply(responses=[Reply(data=bytes(rom_image[piece.requestAddress :][: piece.size])) for piece in request.requests])
            if before_reading is not None:
                before_reading()
            if self.served == len(steps):
                seen["end"] = state()
                raise PlaybackOver()
            label, values = steps[self.served]
            if label is not None:
                seen[label] = state()
            self.served += 1
            return Reply(responses=[Reply(data=bytes.fromhex(values[name])) for name in sni_tracker.mem_addresses])

    class Info:
        def __init__(self, channel):
            pass

        async def FetchFields(self, request):
            if running_file is None:
                raise NotSupported()
            return Reply(values=[running_file])

    monkeypatch.setattr(sni_tracker.sni, "DevicesStub", Devices)
    monkeypatch.setattr(sni_tracker.sni, "DeviceMemoryStub", Memory)
    monkeypatch.setattr(sni_tracker.sni, "DeviceInfoStub", Info)

    async def session():
        try:
            await sni_tracker._sni_session(tracker, argparse.Namespace(debug=False), None, False, None)
        except PlaybackOver:
            pass

    asyncio.run(asyncio.wait_for(session(), 30))
    return seen


def test_walking_through_a_door_and_into_a_dark_room(window, app, monkeypatch):
    tracker = window.tracker
    first, north_door = door_facing("No")
    second, south_door = door_facing("So", avoid=first)
    at_first = (first, north_door["x"], north_door["y"])
    at_second = (second, south_door["x"], south_door["y"])
    in_dark = (DARK_ROOM, 250, 250)

    seen = play(
        tracker,
        monkeypatch,
        [
            ("start", reading(*at_first)),
            ("in the first room", reading(*at_first)),
            ("through the door", reading(*at_first, transitioning=True)),
            ("arriving", reading(*at_second)),
            ("arrived", reading(*at_second)),
            ("standing there", reading(*at_second)),
            ("leaving", reading(*at_second, transitioning=True)),
            ("entering the dark", reading(*in_dark, lamp=False)),
            ("in the dark", reading(*in_dark, lamp=False)),
            ("still in the dark", reading(*in_dark, lamp=False)),
            ("lamp lit", reading(*in_dark)),
            ("looking around", reading(*in_dark)),
        ],
        before_reading=app.processEvents,
    )

    link = (north_door["name"], south_door["name"])
    assert seen["through the door"]["player"] == first
    assert link not in seen["through the door"]["links"]
    assert seen["leaving"]["player"] == second
    assert link in seen["leaving"]["links"]
    # Dark with no lamp: on the map but hidden, and the player is not drawn
    assert seen["lamp lit"] == {**seen["lamp lit"], "player": None, "dark room lit": False, "dark room hidden": True}
    assert seen["end"] == {**seen["end"], "player": DARK_ROOM, "dark room lit": True, "dark room hidden": False}
    # The window switched to the dungeon's tab and drew the tracked rooms
    page = window.pages[TAB]
    assert window.current_page() is page and page._player.isVisible()
    assert set(page._rooms) == set(page.model.nodes()) and len(page._links) == len(page.model.edges())


def test_the_stairs_inside_a_room_are_not_a_door_passed(tracker, monkeypatch):
    eastern = next(number for number, tab in sni_tracker.dungeon_ids.items() if tab == "Eastern_Palace")
    room = (9, 11)
    (door,) = [entry for entry in door_coordinates[room] if entry["name"] == "Eastern Cannonball N"]
    at_door = (room, door["x"], door["y"])
    # By the foot of the stairs down from that door, where the nearest door is one of the room's ledge
    below = (room, 352, 132)
    assert sni_tracker.find_closest_door(*below[1:], room, "01") == "Eastern Cannonball Ledge Key Door EN"

    play(
        tracker,
        monkeypatch,
        [
            ("start", reading(*at_door, dungeon=eastern)),
            ("in the room", reading(*at_door, dungeon=eastern)),
            ("on the stairs", reading(*below, on_stairs=True, dungeon=eastern)),
            ("off them", reading(*below, layer="01", dungeon=eastern)),
            ("standing there", reading(*below, layer="01", dungeon=eastern)),
        ],
    )

    model = tracker.maps["Eastern_Palace"].model
    assert model.player.node == model.real_rooms.node("Eastern Cannonball N")


def test_no_entrance_is_added_when_tracking_starts_with_the_player_in_a_dungeon(tracker, monkeypatch):
    tracker.set_option("lobby_shuffle", True)  # no entrance is on the map until it is walked in by
    tile, doors = supertile_with_doors_facing("So")
    here = reading(tile, doors["So"]["x"], doors["So"]["y"])
    rom = rom_with_entrance_at(doors["So"]["name"])
    # Read outside first, then at the door: the door is added as an entrance
    seen = play(tracker, monkeypatch, [("one", here), ("two", here)], rom=rom)
    assert seen["end"]["entrances"] == [doors["So"]["name"]]
    tracker._clear_map()
    tracker.set_option("lobby_shuffle", True)
    # The session's first reading is at the door: the door the player came in by is unknown
    seen = play(tracker, monkeypatch, [("one", here), ("two", here)], rom=rom, outside_first=False)
    assert seen["end"]["entrances"] == [] and seen["end"]["player"] == tile


def test_a_failed_try_is_a_lost_connection_until_sni_answers(tracker, monkeypatch):
    lost = []  # whether the connection was lost, at the start of each try

    class Channel:
        async def close(self):
            pass

    async def session(ui, *rest):
        lost.append(ui.lost)
        if len(lost) == 1:
            raise OSError("no SNI")

    with monkeypatch.context() as patched:
        patched.setattr(sni_tracker.grpc.aio, "insecure_channel", lambda address: Channel())
        patched.setattr(sni_tracker, "_sni_session", session)
        patched.setattr(sni_tracker, "RETRY_SECONDS", 0)
        asyncio.run(sni_tracker.sni_probe(tracker, argparse.Namespace(port=0, debug=False)))
    assert lost == [False, True] and tracker.lost

    # A session's first answer from SNI ends it
    tile, door = door_facing("No")
    play(tracker, monkeypatch, [("reading", reading(tile, door["x"], door["y"]))])
    assert not tracker.lost


def test_a_device_that_has_gone_is_no_longer_listed(tracker, monkeypatch):
    tracker.set_devices(["fake://snes"])
    asked = []

    class Devices:
        def __init__(self, channel):
            pass

        async def ListDevices(self, request):
            asked.append(request)
            if len(asked) > 1:
                raise PlaybackOver()
            return Reply(devices=[])

    async def at_once(seconds):
        pass

    async def session():
        try:
            await sni_tracker._sni_session(tracker, argparse.Namespace(debug=False), None, False, None)
        except PlaybackOver:
            pass

    with monkeypatch.context() as patched:
        patched.setattr(sni_tracker.sni, "DevicesStub", Devices)
        patched.setattr(sni_tracker.asyncio, "sleep", at_once)
        asyncio.run(session())
    assert tracker.devices == []


def test_the_devices_are_listed_again_when_they_are_wanted(tracker, monkeypatch):
    told = []
    monkeypatch.setattr(tracker, "set_devices", lambda uris: told.append((uris, tracker.device)))
    tile, door = door_facing("No")

    def want():
        tracker.devices_wanted = True

    play(tracker, monkeypatch, [(f"reading {k}", reading(tile, door["x"], door["y"])) for k in range(3)], during_check_read=want)
    # Once when the session began, and once more for the asking
    assert told == [(["fake://snes"], "fake://snes")] * 2 and not tracker.devices_wanted


def test_tracking_stops_when_the_user_picks_to_disconnect(tracker, monkeypatch):
    tracker.seed_hash, tracker.ui.answers = "eeeeeeeeee", [DISCONNECT]
    tile, door = door_facing("No")
    steps = [(f"reading {k}", reading(tile, door["x"], door["y"])) for k in range(3)]
    seen = play(tracker, monkeypatch, steps, outside_first=False)

    # It stopped at the first reading, before putting the player on the map
    assert list(seen) == ["reading 0"]
    assert tracker.maps[TAB].model.player is None
    assert "disconnected" in tracker.status


def test_checks_the_game_has_flagged_are_collected(tracker, monkeypatch):
    tile, door = door_facing("No")
    in_game = reading(tile, door["x"], door["y"])
    flagged = {
        "Eastern Palace - Compass Chest": ("room", 0xA8, 0x10),
        "Eastern Palace - Boss": ("room", 0xC8, 0x800),
        "Eastern Palace - Prize": ("prize", 0, 0x2000),
        # A key under a pot and one dropped by an enemy are flagged in the randomizer's own tables
        "Eastern Palace - Dark Square Pot Key": ("pot", 0xBA, 0x8000 >> 4),
        "Eastern Palace - Dark Eyegore Key Drop": ("enemy", 0x99, 0x8000 >> 3),
        # or, as a fallback, by the room's "key taken" bit
        "Hyrule Castle - Key Rat Key Drop": ("room", 0x21, 0x400),
        # A pot emptied and an enemy's drop taken are collected too, under the names the randomizer gives them
        "Eastern Dark Pots Pot #6": ("pot", 0xBA, 0x8000 >> 5),
        "Eastern Darkness Enemy #3": ("enemy", 0x99, 0x8000 >> 2),
        # The overworld's checks. The game flags them in bytes of its save data, read here as words: bit 0x40 of
        # the byte of overworld area 0x2A, and of area 0x81, which is the high byte of its word
        "Flute Spot": ("overworld", 0x2A // 2, 0x40),
        "Zora's Ledge": ("overworld", 0x81 // 2, 0x40 << 8),
        "Mushroom": ("npc", 0, 0x1000),
        # Bit 0x01 of save data byte 0x3C9, which is the high byte of the second word read from 0x3C6
        "Hobo": ("misc", 1, 0x01 << 8),
        # A chest in a cave is flagged in its room's word, like a dungeon's
        "Blind's Hideout - Top": ("room", 0x11D, 0x10),
    }
    # A chest's neighbour bit belongs to no check, and marks nothing
    noise = [("room", 0xA8, 0x8000)]

    play(tracker, monkeypatch, [("one", in_game), ("two", in_game)], collected=list(flagged.values()) + noise)
    assert tracker.progress.collected == set(flagged)


def test_the_items_the_game_holds_are_read(tracker, monkeypatch):
    tile, door = door_facing("No")
    in_game = reading(tile, door["x"], door["y"])
    assert tracker.progress.items == STARTING_ITEMS

    # The hammer, and the mitts, which also lift what the glove lifts
    play(tracker, monkeypatch, [("one", in_game), ("two", in_game)], equipment={0x34B: 1, 0x354: 2})
    assert tracker.progress.items == {"Hammer", "Power Glove", "Titans Mitts"}
    # What the game shows of the seed's settings is not held: it sets them. Zelda still to deliver is a standard
    # seed
    assert (tracker.settings["mode"], tracker.settings["swordless"]) == ("standard", False)
    # and a sword byte of no swords a swordless one
    play(tracker, monkeypatch, [("one", in_game), ("two", in_game)], equipment={0x34B: 1, 0x354: 2, 0x359: 0xFF})
    assert tracker.settings["swordless"]


def test_the_floodgate_is_open_while_the_game_has_water_in_the_swamps_first_room(tracker, monkeypatch):
    tile, door = door_facing("No")
    steps = [("one", reading(tile, door["x"], door["y"])), ("two", reading(tile, door["x"], door["y"]))]
    model = tracker.maps[TAB].model
    play(tracker, monkeypatch, steps, collected=[("room", 0x28, 0x100)])
    assert "Open Floodgate" in model.progress.items
    play(tracker, monkeypatch, steps)
    assert "Open Floodgate" not in model.progress.items


def test_the_light_shines_once_the_game_marks_the_attics_floor_as_bombed(tracker, monkeypatch):
    tile, door = door_facing("No")
    steps = [("one", reading(tile, door["x"], door["y"])), ("two", reading(tile, door["x"], door["y"]))]
    # The attic is room 0x65, in whichever dungeon the seed has put it
    play(tracker, monkeypatch, steps, collected=[("room", 0x65, 0x100)])
    assert "Shining Light" in tracker.progress.items
    play(tracker, monkeypatch, steps)
    assert "Shining Light" not in tracker.progress.items


def test_items_are_read_with_the_menu_up_and_not_with_no_file_loaded(tracker, monkeypatch):
    tile, door = door_facing("No")
    # The game's mode for the file select, a byte that is no mode of the game's, and its mode for its menu and
    # text boxes
    for mode, read in (("01", False), ("55", False), ("0e", True)):
        paused = reading(tile, door["x"], door["y"]) | {"gamemode": mode}
        play(tracker, monkeypatch, [("one", paused), ("two", paused)], equipment={0x34B: 1})
        model = tracker.maps[TAB].model
        assert ("Hammer" in model.progress.items) is read, mode
        # The player is not followed in either
        assert model.player is None, mode


def test_the_player_is_drawn_with_the_head_of_the_games_own_sprite(window, app, monkeypatch):
    tracker = window.tracker
    tile, door = door_facing("No")
    here = reading(tile, door["x"], door["y"])
    told = []
    tell = tracker.player_sprite_read
    monkeypatch.setattr(tracker, "player_sprite_read", lambda heads: (told.append(heads), tell(heads)))

    # No game read, and then one whose sprite has nothing for a head: a cross
    assert window.player_head() is None
    play(tracker, monkeypatch, [("one", here), ("two", here), ("three", here)])
    assert window.player_head() is None
    # It is read once for a game
    assert len(told) == 1

    # A head of two pixels. Top left, in colour 1: the first bit of the first row's first bit plane, in the first
    # tile. Bottom right, in colour 8: the last bit of the last row's fourth bit plane, in the fourth tile
    top, bottom = bytearray(0x40), bytearray(0x40)
    top[0] = 0x80
    bottom[0x20 + 2 * 7 + 17] = 0x01
    # Colour 1 is red in the green mail, green in the blue, blue in the red. Colour 8 is white in the green mail
    palettes = bytearray(90)
    palettes[0:2], palettes[30:32], palettes[60:62] = b"\x1f\x00", b"\xe0\x03", b"\x00\x7c"
    palettes[14:16] = b"\xff\x7f"
    sprite = {"head top": bytes(top), "head bottom": bytes(bottom), "palettes": bytes(palettes)}
    play(tracker, monkeypatch, [("one", here), ("two", here)], sprite=sprite)

    def pixel(x, y):
        return window.player_head().toImage().pixelColor(x, y).getRgb()

    assert (pixel(0, 0), pixel(15, 15), pixel(1, 0)) == ((248, 0, 0, 255), (248, 248, 248, 255), (0, 0, 0, 0))
    # On the map it is around where the player is, a map unit to each of its pixels: this is its top left one
    page = window.pages[TAB]
    page.fit_view()
    app.processEvents()
    player = page.model.player
    x, y = page.model.pos[player.node]
    top_left = QPointF(x + (player.x / 512 - 0.5) * THUMB - 7.5, y + (player.y / 512 - 0.5) * THUMB - 7.5)
    assert page.view.grab().toImage().pixelColor(page.view.mapFromScene(top_left)).getRgb() == (248, 0, 0, 255)
    tracker.set_held(frozenset({"Blue Mail"}), {})
    assert pixel(0, 0) == (0, 248, 0, 255)
    tracker.set_held(frozenset({"Blue Mail", "Red Mail"}), {})
    assert pixel(0, 0) == (0, 0, 248, 255)


def test_falling_in_by_a_hole_makes_it_an_entrance_where_the_player_lands_when_drops_and_lobbies_are_shuffled(tracker, monkeypatch):
    tracker.set_option("drop_shuffle", True)
    tracker.set_option("lobby_shuffle", True)
    skull = tracker.maps["Skull_Woods"].model
    # Down the hole that the original game lands in the pinball room, landing where the hole to its left does
    hole, landing = "Skull Drop Entrance Right", "Skull Drop Entrance Left"
    skull_woods = next(f"{number:02x}" for number, tab in DUNGEON_NUMBERS.items() if tab == "Skull_Woods")
    at = dict(tile=DOORS[landing].tile, x=round(DOORS[landing].x * 512), y=round(DOORS[landing].y * 512), dungeon=skull_woods, entrance="78")
    steps = [("falling", reading(**at, falling=True))] + [(f"landed {k}", reading(**at)) for k in range(3)]

    play(tracker, monkeypatch, steps)
    assert [(lobby.door, lobby.lobby) for lobby in skull.lobby_doors] == [(landing, hole)]


def test_the_icon_picker_offers_a_dungeons_drops_on_a_landing_when_drops_and_lobbies_are_shuffled(tracker):
    skull, landing = tracker.maps["Skull_Woods"], "Skull Boss Drop Entrance"
    tracker.set_option("drop_shuffle", True)
    assert not set(skull.ways_in(landing)) & DROPS_IN
    tracker.set_option("lobby_shuffle", True)
    offered = skull.ways_in(landing)
    assert {name for name in offered if name in DROPS_IN} == set(skull.model.drops_in())
    # Each choice has a column of its own
    assert len(set(offered.values())) == len(offered)
    assert not set(skull.ways_in("Skull 3 Lobby SW")) & DROPS_IN
    # The entrances that are walked in by are offered on a door that can be one, which no landing is
    walked_in_by = set(sprite_lobbies[skull.model.tab_world])
    assert walked_in_by <= set(skull.ways_in("Skull 3 Lobby SW")) and not walked_in_by & set(offered)
    assert REACHABLE in offered
    # Each is on such a door in the original game
    assert {portal.door.name for portal in doors_and_portals()[1]} <= LOBBY_DOORS
    # One that is on the map is not offered again
    skull.annotate(landing, "Skull Drop Entrance Top")
    assert "Skull Drop Entrance Top" in skull.entrances_taken()


def test_falling_down_a_hole_links_it_to_where_the_player_lands_when_drops_are_shuffled(tracker, monkeypatch):
    tracker.set_option("drop_shuffle", True)
    # Beside the pit room's bomb hole, then landed where its freefall does in the original game
    above, below = dict(tile=(10, 3), x=130, y=202), dict(tile=(10, 0), x=385, y=226)
    steps = [("above", reading(**above)), ("above still", reading(**above)), ("falling", reading(**above, falling=True))]
    steps += [(f"landed {k}", reading(**below)) for k in range(3)]

    seen = play(tracker, monkeypatch, steps)
    assert seen["falling"]["links"] == []
    assert seen["end"]["links"] == [("PoD Pit Room Bomb Hole", "PoD Stalfos Basement Drop Entrance")]
    assert seen["end"]["player"] == (10, 0)


def test_a_fall_that_lands_in_the_supertile_it_started_in_is_linked_too(tracker, monkeypatch):
    tracker.set_option("drop_shuffle", True)
    # Hera's fifth floor: down its star hole, landing where the boss room's holes do in the original game
    above, below = dict(tile=(7, 1), x=256, y=148), dict(tile=(7, 1), x=328, y=148)
    steps = [("above", reading(**above)), ("above still", reading(**above)), ("falling", reading(**above, falling=True))]
    steps += [(f"landed {k}", reading(**below)) for k in range(3)]

    seen = play(tracker, monkeypatch, steps)
    assert seen["end"]["links"] == [("Hera 5F Star Hole", "Hera 5F Drop Entrance")]


def test_the_hole_fallen_down_goes_by_where_the_player_is_read_as_they_fall(tracker, monkeypatch):
    tracker.set_option("drop_shuffle", True)
    # Last read standing beside the pit room's bomb hole, then read falling down the hole off the big key's landing
    beside, falling, below = dict(tile=(10, 3), x=130, y=202), dict(tile=(10, 3), x=300, y=120), dict(tile=(10, 0), x=385, y=226)
    steps = [("beside", reading(**beside)), ("falling", reading(**falling, falling=True)), ("falling below", reading(**below, falling=True))]
    steps += [(f"landed {k}", reading(**below)) for k in range(3)]

    seen = play(tracker, monkeypatch, steps)
    assert seen["end"]["links"] == [("PoD Big Key Landing Hole", "PoD Stalfos Basement Drop Entrance")]


def test_leaving_a_dungeon_before_a_position_is_read_adds_no_entrance(tracker, monkeypatch):
    tracker.set_option("lobby_shuffle", True)  # no entrance is on the map until it is walked in by
    tile, doors = supertile_with_doors_facing("So")
    at_door = (tile, doors["So"]["x"], doors["So"]["y"])
    inside, outside = reading(*at_door), reading(*at_door, indoors=False)
    # Back in, and out again while still in the doorway: no position is read on this visit
    in_the_doorway = reading(*at_door, transitioning=True)

    seen = play(
        tracker,
        monkeypatch,
        [("in", inside), ("in still", inside), ("out", outside), ("back in", in_the_doorway), ("out again", outside), ("outside", outside)],
        rom=rom_with_entrance_at(doors["So"]["name"]),
    )
    assert seen["end"]["entrances"] == seen["back in"]["entrances"] == [doors["So"]["name"]]


def test_loading_another_seed_mid_dungeon_adds_nothing_from_the_old_game(tracker, monkeypatch):
    # The connection survives a change of ROM, so the tracker still remembers the old game's room
    tracker.ui.answers = [NEW_MAP]
    first, north_door = door_facing("No")
    second, south_door = door_facing("So", avoid=first)
    old_game = reading(first, north_door["x"], north_door["y"], seed="aaaaaaaaaa")
    new_game = reading(second, south_door["x"], south_door["y"], seed="bbbbbbbbbb")

    # The new game's door is one an entrance comes in by, so it would be made one if the player were taken to have
    # just walked in
    rom = rom_with_entrance_at(south_door["name"])
    seen = play(tracker, monkeypatch, [(f"old {k}", old_game) for k in range(3)] + [(f"new {k}", new_game) for k in range(3)], rom=rom)
    assert tracker.seed_hash == "bbbbbbbbbb"
    # The new map has the entrances any new map has
    assert (seen["end"]["links"], seen["end"]["entrances"]) == ([], [lobby.door for lobby in new_tracker().maps[TAB].model.lobby_doors])


def test_a_map_opened_while_the_tracker_waits_for_a_read_gets_nothing_from_that_reading(tracker, monkeypatch):
    # The user opens another seed's map during the first reading, then says to leave it as it is
    tracker.ui.answers = [DISCONNECT]
    tile, door = door_facing("No")
    in_game = reading(tile, door["x"], door["y"])
    emptied = DROPS[(12, 8)][0]

    play(
        tracker,
        monkeypatch,
        [("one", in_game), ("two", in_game)],
        collected=[(emptied.kind, emptied.room, emptied.mask)],
        equipment={0x34B: 1},
        during_check_read=lambda: tracker.load_data({"seed_hash": "eeeeeeeeee"}),
    )
    assert tracker.seed_hash == "eeeeeeeeee"
    model = tracker.maps[TAB].model
    assert tile not in model.tiles and model.player is None and tracker.progress.collected == set() and model.progress.items == STARTING_ITEMS


def supertile_with_doors_facing(*facings):
    """(supertile, door table entry by facing) of a lit Palace of Darkness supertile with a door facing each way."""
    for tile, entries in sorted(door_coordinates.items()):
        doors = {}
        for entry in entries:
            name = entry["name"]
            if name.startswith("PoD") and name not in INTERIOR_DOORS and doors_data[name][2] == "00":
                doors.setdefault(doors_data[name][1], entry)
        if tile not in dark_tiles and all(facing in doors for facing in facings):
            return tile, doors
    raise AssertionError(f"no supertile with doors facing {facings}")


def test_leaving_a_dungeon_makes_the_door_left_by_an_entrance(tracker, monkeypatch):
    # Come in by a north door, which is not an entrance, and leave by a south door
    tile, doors = supertile_with_doors_facing("No", "So")
    at_north = (tile, doors["No"]["x"], doors["No"]["y"])
    at_south = (tile, doors["So"]["x"], doors["So"]["y"])

    seen = play(
        tracker,
        monkeypatch,
        [
            ("came in", reading(*at_north)),
            ("walked across", reading(*at_south)),
            ("at the south door", reading(*at_south)),
            ("outside", reading(*at_south, indoors=False)),
            ("still outside", reading(*at_south, indoors=False)),
        ],
        rom=rom_with_entrance_at(doors["So"]["name"]),
    )

    assert doors["So"]["name"] not in seen["outside"]["entrances"]
    assert doors["So"]["name"] in seen["end"]["entrances"]
    assert tracker.shown == OVERWORLD_TAB


def test_a_door_walked_in_by_is_named_as_the_entrance_the_rom_has_there(tracker, monkeypatch):
    tracker.set_option("lobby_shuffle", True)  # no entrance is on the map until it is walked in by
    desert = next(number for number, tab in sni_tracker.dungeon_ids.items() if tab == "Desert_Palace")
    east_door, west_door = "Desert East Lobby S", "Desert West S"
    (entry,) = [entry for entry in door_coordinates[DOORS[east_door].tile] if entry["name"] == east_door]
    at_door = reading(DOORS[east_door].tile, entry["x"], entry["y"], layer=doors_data[east_door][2], dungeon=desert)
    model = tracker.maps["Desert_Palace"].model

    # In the original game the east entrance comes in by this door
    play(tracker, monkeypatch, [("one", at_door), ("two", at_door)])
    assert [(lobby.door, lobby.lobby) for lobby in model.lobby_doors] == [(east_door, "Desert East")]
    # A seed that has the west entrance come in by it
    tracker._clear_map()
    tracker.set_option("lobby_shuffle", True)
    play(tracker, monkeypatch, [("one", at_door), ("two", at_door)], rom=a_rom([], moved={"Desert West": east_door, "Desert East": west_door}))
    assert [(lobby.door, lobby.lobby) for lobby in model.lobby_doors] == [(east_door, "Desert West")]

    # A door that no entrance comes in by is not made one
    tile, doors = supertile_with_doors_facing("So")
    here = reading(tile, doors["So"]["x"], doors["So"]["y"])
    seen = play(tracker, monkeypatch, [("one", here), ("two", here)])
    assert seen["end"]["entrances"] == []


def test_mirroring_out_of_the_sanctuarys_room_links_the_mirror_route_to_the_entrance_the_rom_names(tracker, monkeypatch):
    tracker.set_option("lobby_shuffle", True)
    desert = next(number for number, tab in sni_tracker.dungeon_ids.items() if tab == "Desert_Palace")
    model = tracker.maps["Desert_Palace"].model
    west_door = "Desert West S"
    (entry,) = [entry for entry in door_coordinates[DOORS[west_door].tile] if entry["name"] == west_door]
    in_sanctuary = reading(DOORS[MIRROR_ROUTE].tile, 256, 300, dungeon=desert)
    at_west_door = reading(DOORS[west_door].tile, entry["x"], entry["y"], layer=doors_data[west_door][2], dungeon=desert)

    def warp_to(arrived_at):
        """What the game reads through a warp by the mirror from the sanctuary's room, as it was read from one."""
        return [
            (None, in_sanctuary | {"submodule": "19", "mirror": "97"}),
            (None, in_sanctuary | {"gamemode": "05", "mirror": "f7"}),
            (None, arrived_at | {"gamemode": "05", "mirror": "07"}),
            (None, arrived_at | {"submodule": "0f", "transitioning": "01", "mirror": "07"}),
        ]

    # The player starts in the sanctuary's room, which the seed has in Desert Palace, and is next at the west entrance
    walked = [(None, in_sanctuary), (None, in_sanctuary), (None, at_west_door), (None, at_west_door)]
    mirrored = [*walked[:2], *warp_to(at_west_door), *walked[2:]]

    def mirror_links():
        return [link.linked_door for link in model.door_links if link.door == MIRROR_ROUTE]

    # Without the mirror, they got there some other way
    play(tracker, monkeypatch, walked, rom=a_rom([], sanctuary_start="Desert West"), outside_first=False)
    assert mirror_links() == []
    tracker._clear_map()
    tracker.set_option("lobby_shuffle", True)
    play(tracker, monkeypatch, mirrored, rom=a_rom([], sanctuary_start="Desert West"), outside_first=False)
    assert mirror_links() == [west_door]
    assert (west_door, "Desert West") in [(lobby.door, lobby.lobby) for lobby in model.lobby_doors]

    # A seed with that entrance on the south door of the sanctuary's room: the mirror moves the player within the room
    tracker._clear_map()
    tracker.set_option("lobby_shuffle", True)
    south_door = "Sanctuary S"
    (entry,) = [entry for entry in door_coordinates[DOORS[south_door].tile] if entry["name"] == south_door]
    at_south_door = reading(DOORS[south_door].tile, entry["x"], entry["y"], layer=doors_data[south_door][2], dungeon=desert)
    steps = [(None, in_sanctuary), (None, in_sanctuary), *warp_to(at_south_door), (None, at_south_door), (None, at_south_door)]
    play(tracker, monkeypatch, steps, rom=a_rom([], moved={"Desert West": south_door}, sanctuary_start="Desert West"), outside_first=False)
    assert mirror_links() == [south_door]


def test_winning_a_boss_fight_adds_no_entrance(tracker, monkeypatch):
    tracker.set_option("lobby_shuffle", True)  # no entrance is on the map until it is walked in by
    # When the fight in a boss's room is won the game puts the player outside. They passed no door, so the door they
    # stood nearest is not an entrance
    tile, doors = supertile_with_doors_facing("So")
    at_door = reading(tile, doors["So"]["x"], doors["So"]["y"])
    in_room = [(None, at_door)] * 3
    fight_won = [(None, at_door | {"gamemode": "13"})] * 2
    outside = [(None, at_door | {"gamemode": "09", "indoors": "00"})] * 2

    rom = rom_with_entrance_at(doors["So"]["name"])
    # Tracking starts with the player in the room, so the door is not already known as the way in
    seen = play(tracker, monkeypatch, in_room + fight_won + outside, rom=rom, outside_first=False)
    assert seen["end"]["entrances"] == []
    # The same readings without the fight won are the player walking out by the door
    seen = play(tracker, monkeypatch, in_room + outside, rom=rom, outside_first=False)
    assert seen["end"]["entrances"] == [doors["So"]["name"]]


def test_the_cheat_reads_the_seeds_map_out_of_the_rom(tracker, monkeypatch):
    tile, door = door_facing("No")
    here = (tile, door["x"], door["y"])
    # As the menu leaves it once the tracker is connected
    tracker.cheat_wanted = True
    play(tracker, monkeypatch, [("in a room", reading(*here)), ("still there", reading(*here))], rom=a_rom(VANILLA, default_one_way_connections))

    assert not tracker.seed_map_wanted and not tracker.cheat_wanted
    assert tracker.maps["Eastern_Palace"].model.bosses == {(8, 12): "Armos Knights"}
    # The ROM has the doors as in the original game: a tab the player has not been in has its dungeon's rooms
    assert set(tracker.maps["Eastern_Palace"].model.tiles) == {tile for tile, record in SUPERTILES.items() if record.dungeon == "Eastern_Palace"}
    assert ("Eastern Cannonball S", "Eastern Lobby Bridge N") in [(link.door, link.linked_door) for link in tracker.maps["Eastern_Palace"].model.door_links]


def test_the_seeds_settings_are_loaded_from_the_rom(tracker, monkeypatch):
    tile, door = door_facing("No")
    steps = [("in a room", reading(tile, door["x"], door["y"]))] * 2
    in_rom = {
        "inverted": b"\x01",
        "swordless": b"\x01",
        "item_functionality": b"\x02",
        "bosses_shuffled": b"\x01",
        "enemies_drop": b"\x01",
        "enemies_drop_underworld": b"\x01",
        "pots_in_dungeons": b"\x01",
        "pots_beyond_keys": b"\x40",
        "pyramid": b"\x20",
        "doors_shuffled": b"\x02",
    }
    nonempty_pots = [("pot", pot.room, pot.mask) for pot in DROPS_BY_NAME.values() if pot.kind == "pot" and "nonempty" in pot.modes]
    # An inverted seed has the two towers behind each other's entrances. This one has two dungeons swapped as well
    outside = {"Ganons Tower": "Agahnims Tower", "Eastern Palace": "Tower of Hera"}
    outside |= {interior: entrance for entrance, interior in outside.items()}
    # A game as that seed starts it: no sword to find, and Zelda not waiting in her cell
    game = dict(
        rom=a_rom(VANILLA, default_one_way_connections, moved={"Desert West": "Desert East Lobby S", "Desert East": "Desert West S"}, outside=outside),
        settings=in_rom,
        drop_checks=nonempty_pots,
        equipment={SWORD: NO_SWORDS, PROGRESS_AT: 2},
    )
    loaded = {
        "mode": "inverted",
        "swordless": True,
        "item_functionality": "hard",
        "boss_shuffle": True,
        "enemy_drop_mode": "underworld",
        "pottery_mode": "nonempty",
        "open_pyramid": True,
        "lobby_shuffle": True,
        "entrance_shuffle": "dungeonssimple",
    }

    # Not unless it is asked for
    play(tracker, monkeypatch, steps, **game)
    assert {name: tracker.settings[name] for name in seed_settings.DEFAULTS} == seed_settings.DEFAULTS | {"swordless": True}

    # The button asks for it once
    tracker.seed_settings_wanted = True
    play(tracker, monkeypatch, steps, **game)
    assert {name: tracker.settings[name] for name in seed_settings.DEFAULTS} == seed_settings.DEFAULTS | loaded
    assert not tracker.seed_settings_wanted

    # With the setting, they are loaded from each game that is connected to
    tracker.set_option("auto_load_seed_settings", True)
    tracker.set_option("open_pyramid", False)
    tracker.connected = False
    play(tracker, monkeypatch, steps, **game)
    assert tracker.settings["open_pyramid"]
    # And again for a new map of the game
    tracker._clear_map()
    assert tracker.seed_settings_wanted

    # They are loaded at the game's title, before a file is. Not while the device says its own menu is up, when
    # it still has the last game's ROM. A device that cannot be asked what it runs has no such menu
    at_title = [(None, steps[0][1] | {"gamemode": "01"})] * 2
    for running_file, is_loaded in (("/sd2snes/m3nu.bin", False), ("/games/seed.sfc", True), (None, True)):
        tracker.connected = False
        tracker._clear_map()
        tracker.seed_settings_wanted = True
        play(tracker, monkeypatch, at_title, outside_first=False, **game, running_file=running_file)
        assert (tracker.game_seed is not None) == is_loaded
        assert ({name: tracker.settings[name] for name in seed_settings.DEFAULTS} == seed_settings.DEFAULTS | loaded) == is_loaded
    tracker.seed_settings_wanted = False

    # Reduced and Clustered make checks of every pot in a cave and of some of the dungeons'
    in_caves = [("pot", pot.room, pot.mask) for pots in CAVE_DROPS.values() for pot in pots if pot.kind == "pot"]
    some_in_dungeons = [("pot", pot.room, pot.mask) for pots in DROPS.values() for pot in pots[:1] if pot.kind == "pot"]
    tracker.connected = False
    play(tracker, monkeypatch, steps, **game | {"drop_checks": in_caves + some_in_dungeons})
    assert tracker.settings["pottery_mode"] == "reduced"
    # Cave+Keys with the pots shuffled has none in the ROM's table
    tracker.connected = False
    play(tracker, monkeypatch, steps, **game | {"drop_checks": []})
    assert tracker.settings["pottery_mode"] == "cavekeys"


def test_the_cheat_reads_the_kind_of_every_enemy_that_enemy_shuffle_changes(tracker, monkeypatch):
    tile, door = door_facing("No")
    here = (tile, door["x"], door["y"])
    # An enemy of a kill room, of a kind the player can pick. The ROM has the original game's enemies
    place, own_kind = next((place, kind) for place in KILL_ROOMS_BY_SPRITE if (kind := tracker.drops.kind_at(*place)) in PICKS)
    tracker.set_option("enemy_shuffle", True)
    assert tracker.drops.kind_at(*place) is None
    tracker.cheat_wanted = True
    play(tracker, monkeypatch, [("in a room", reading(*here)), ("still there", reading(*here))], rom=a_rom(VANILLA, default_one_way_connections))
    assert tracker.drops.kind_at(*place) == own_kind


def test_the_cheat_reads_what_every_entrance_outside_leads_to_and_the_medallions(tracker, monkeypatch):
    tracker.set_option("entrance_shuffle", "crossed")
    tile, door = door_facing("No")
    here = (tile, door["x"], door["y"])
    tracker.cheat_wanted = True
    # A seed that swapped two houses, and two holes with the doors of their caves
    swapped = {"Kakariko Shop": "Blinds Hideout", "Kakariko Well Drop": "Bat Cave Drop", "Kakariko Well Cave": "Bat Cave Cave"}
    swapped |= {interior: entrance for entrance, interior in swapped.items()}
    rom = a_rom(VANILLA, default_one_way_connections, outside=swapped, medallions=("Quake", "Bombos"))
    play(tracker, monkeypatch, [("in a room", reading(*here)), ("still there", reading(*here))], rom=rom)

    model = tracker.overworld.model
    assert model.medallions == {"Misery Mire": "Quake", "Turtle Rock": "Bombos"}
    # The game is a standard seed's, which does not shuffle the way from the player's house to the castle
    assert set(model.found) == {entrance for entrance in ENTRANCES if model.is_shuffled(entrance)} and not model.is_shuffled("Links House")
    assert all(model.leads_to(entrance) == INTERIOR_NAMES[ENTRANCES[swapped.get(entrance, entrance)].own_interior] for entrance in ENTRANCES)


def test_a_race_seed_gets_its_own_map_and_nothing_more_is_read_of_it(tracker, monkeypatch):
    def read():
        raise AssertionError("read past the first reading")

    async def read_rom(*args):
        read()

    monkeypatch.setattr(tracker, "race_rom_warning", lambda: None)
    monkeypatch.setattr(sni_tracker, "read_rom", read_rom)
    tracker.cheat_wanted = True  # set before the race ROM was detected
    tile, door = door_facing("No")
    race = {**reading(tile, door["x"], door["y"]), "race": "01"}

    play(tracker, monkeypatch, [("one", race), ("two", race)], during_check_read=read)
    assert tracker.seed_hash == race["seed_hash"]
    assert tile not in tracker.maps[TAB].model.tiles


def test_the_race_rom_warning_is_not_shown_again_while_it_is_up():
    tracker = new_tracker(answers=[OK])

    async def warn_twice():
        tracker.race_rom_warning()
        tracker.race_rom_warning()
        await tracker._race_question

    asyncio.run(warn_twice())
    assert tracker.ui.asked == ["Warning - Race Rom Detected"]


def drops_left(tracker, tile):
    """The pots and enemies of a supertile that the seed makes checks of and that are not collected. Not one with
    a key, which is a check in every seed."""
    return [drop for drop in DROPS[tile] if drop.key is None and tracker.drops.has_item(drop) and drop.name not in tracker.progress.collected]


def test_a_rooms_pots_are_counted_down_as_they_are_emptied(window, monkeypatch):
    tracker = window.tracker
    tile, door = door_facing("No")
    here = (tile, door["x"], door["y"])
    room = (12, 8)
    # Not its pot over a switch, which no value of Pottery makes a check
    pots = [drop for drop in DROPS[room] if drop.kind == "pot" and drop.modes]
    # With no game read, the pots that are checks go by the Seed panel's Pottery. The enemies are not counted: that
    # takes Enemy Drops
    assert drops_left(tracker,room) == []
    tracker.set_option("pottery_mode", "dungeon")
    assert drops_left(tracker,room) == pots
    # The game's own table says which pots the seed made checks of: here two of the room's, as Reduced can
    chosen = [pots[0], pots[2]]
    play(
        tracker,
        monkeypatch,
        [("in a room", reading(*here)), ("still there", reading(*here))],
        collected=[("pot", pots[0].room, pots[0].mask)],
        drop_checks=[("pot", pot.room, pot.mask) for pot in chosen],
    )
    # Not before the player has been in the room: until then they cannot know which
    assert drops_left(tracker,room) == pots[1:]
    # Nor of a pot in a quarter of the room they have not been in
    tracker.room_entered(pots[0].room, pots[0].quarter)
    in_that_quarter = [pot for pot in pots if pot.quarter == pots[0].quarter]
    assert drops_left(tracker,room) == [pot for pot in pots[1:] if pot in chosen or pot not in in_that_quarter]
    tracker.room_entered(pots[0].room, QUADRANTS_SEEN)
    assert drops_left(tracker,room) == [pots[2]]
    # Pottery is not what the counts go by now, and cannot be set
    assert not window.panels.controls["pottery_mode"].isEnabled()
    # A pot emptied is collected like any check, so it is kept with the map and gone with it
    assert pots[0].name in tracker.tracker_data()["collected"]
    read_from_game = tracker.drops.game_checks
    tracker._clear_map()
    # What the player has seen is gone with the map too, until the game's next reading gives it again. So is Pottery
    assert drops_left(tracker,room) == []
    tracker.set_option("pottery_mode", "dungeon")
    assert drops_left(tracker,room) == pots
    tracker.drop_checks_read(read_from_game)
    tracker.room_entered(pots[0].room, QUADRANTS_SEEN)
    assert drops_left(tracker,room) == chosen
    # What they have seen is kept with the map once the game is no longer read: saved in its file, and loaded from
    # it. The file has that alone, not the game's tables
    tracker.connected = False
    assert drops_left(tracker,room) == chosen and window.panels.controls["pottery_mode"].isEnabled()
    saved = tracker.tracker_file()
    assert yaml.safe_load(saved)["drops_seen"] == {drop.name: drop in chosen for drop in DROPS[room] if drop.key is None}
    tracker._clear_map()
    tracker.set_option("pottery_mode", "dungeon")
    # A map with nothing seen goes by Pottery again
    assert drops_left(tracker,room) == pots
    tracker.load_data(yaml.safe_load(saved))
    assert drops_left(tracker,room) == chosen
    # So does one whose Pottery is set by hand
    tracker.set_option("pottery_mode", "dungeon")
    assert drops_left(tracker,room) == pots


def test_a_pot_over_a_switch_is_counted_only_when_the_games_table_has_it(tracker):
    # No value of Pottery makes it a check: that takes pots being shuffled as well
    tile, switch = next((tile, drop) for tile, drops in DROPS.items() for drop in drops if drop.kind == "pot" and not drop.modes and drop.key is None)
    tracker.set_option("pottery_mode", "lottery")
    assert switch not in drops_left(tracker,tile)
    tables = {name: bytearray(size) for name, (_, size) in seed_map.DROP_CHECK_READS.items()}
    tables["pot"][switch.room * 2 : switch.room * 2 + 2] = switch.mask.to_bytes(2, "little")
    tracker.drop_checks_read(seed_map.drop_checks(tables))
    tracker.room_entered(switch.room, QUADRANTS_SEEN)
    assert drops_left(tracker,tile) == [switch]


def test_an_enemy_that_only_enemy_shuffle_can_make_drop_is_a_check_with_enemies_shuffled(tracker):
    # A keese drops nothing, and enemy shuffle can put an enemy that does where it is
    tile, keese = next((tile, drop) for tile, drops in DROPS.items() for drop in drops if drop.only_with_enemies_shuffled)
    tracker.set_option("enemy_drop_mode", "underworld")
    assert keese not in drops_left(tracker,tile)
    tracker.set_option("enemy_shuffle", True)
    assert keese in drops_left(tracker,tile)
    # Once a game is read and the player has been in the room, its table says, as of any other
    tracker.drop_checks_read(seed_map.drop_checks({name: bytes(size) for name, (_, size) in seed_map.DROP_CHECK_READS.items()}))
    tracker.room_entered(keese.room, QUADRANTS_SEEN)
    assert keese not in drops_left(tracker,tile)
    # It keeps its square, as a check that is done with
    assert tracker.drops.has_square(keese) and tracker.drops.is_cleared(keese.name)


def test_a_check_where_a_keese_was_sets_enemy_shuffle(tracker):
    # A keese drops nothing: the game has a check at its place only in a seed that shuffled its enemies
    tile, keese = next((tile, drop) for tile, drops in DROPS.items() for drop in drops if drop.only_with_enemies_shuffled)
    tables = {name: bytearray(size) for name, (_, size) in seed_map.DROP_CHECK_READS.items()}
    tables["enemy"][keese.room * 2 : keese.room * 2 + 2] = keese.mask.to_bytes(2, "little")
    tracker.drop_checks_read(seed_map.drop_checks(tables))
    assert not tracker.settings["enemy_shuffle"]
    tracker.room_entered(keese.room, QUADRANTS_SEEN)
    assert tracker.settings["enemy_shuffle"]
    # Its kind is for the player to pick, and it is a check to collect until they pick one that drops nothing
    assert keese in drops_left(tracker, tile) and tracker.drops.kind_of(keese) is None


def drop_checks_read_of(table):
    """What the tracker reads, of seed_map.DROP_CHECK_READS, of a ROM that the randomizer wrote a table of the rooms'
    sprites to."""
    rom = Image()
    # As a_rom writes the table of rooms, which says where it is
    table.write_sprite_data_to_rom(rom, {"ow_sprites": [0x09D72E, 0], "uw_sprites": [0x09D92E, None, 0x09D62E, seed_map.SPRITE_TABLE_AT]})
    return read_of(rom.data, seed_map.DROP_CHECK_READS)


def test_an_enemy_after_a_sprite_the_seed_took_out_has_the_bit_one_place_earlier(tracker):
    # Boss shuffle takes the maiden, the first sprite, out of Blind's room where it puts Blind elsewhere
    table = get_uw_enemy_table()
    room = 0x45
    enemy = next(drop for drop in DROPS[(room % 16, room // 16)] if drop.kind == "enemy" and drop.key is None)
    del table.room_map[room][0]
    tracker.drop_checks_read(seed_map.drop_checks(drop_checks_read_of(table)))
    assert tracker.drops.mask(enemy) == enemy.mask << 1


def test_an_enemy_after_one_the_seed_made_a_wallmaster_has_the_bit_one_place_earlier(tracker):
    # A room with two enemies that are checks, to make a wallmaster of the first
    tile, (first, second) = next(
        (tile, enemies[:2]) for tile, drops in DROPS.items() if len(enemies := [drop for drop in drops if drop.kind == "enemy" and drop.modes and not drop.only_with_enemies_shuffled]) > 1
    )
    table = get_uw_enemy_table()
    wallmaster = table.room_map[first.room][first.slot]
    wallmaster.kind, wallmaster.sub_type = 0x09, SpriteType.Overlord
    # The second holds another player's item, which is three more bytes in the list
    table.room_map[second.room][second.slot].location = SimpleNamespace(item=SimpleNamespace(code=0x5A, mw_player=1))
    # Enemy shuffle looks up every room, which gives a list of sprites to each room that has none
    for room in range(seed_map.ROOMS):
        table.room_map[room]
    read = drop_checks_read_of(table)
    # The randomizer set the second one's bit in the table of the enemies that are checks: where the first one's was
    assert int.from_bytes(read["enemy"][first.room * 2 : first.room * 2 + 2], "little") == first.mask
    tracker.drop_checks_read(seed_map.drop_checks(read))
    tracker.room_entered(first.room, QUADRANTS_SEEN)
    assert not tracker.drops.is_check(first) and tracker.drops.is_check(second)
    # Reveal All has the first as a wallmaster
    assert pick_for(seed_map.enemy_kinds(seed_map.sprite_lists(read) or {}).get(first.sprite)) == "Wallmaster"
    collected ={name: bytearray(size) for name, (_, size) in sni_tracker.check_addresses.items()}
    collected["enemy"][first.room * 2 : first.room * 2 + 2] = first.mask.to_bytes(2, "little")
    tracker.checks_read(collected)
    assert second.name in tracker.progress.collected and first.name not in tracker.progress.collected


def test_a_compass_alone_puts_the_seeds_boss_in_a_boss_room_already_on_the_map(tracker, monkeypatch):
    tracker.set_option("compass_reveals", True)
    tile, door = door_facing("No")
    here = (tile, door["x"], door["y"])
    eastern = tracker.maps["Eastern_Palace"].model
    boss_room = (8, 12)
    eastern.add_tile(boss_room, has_been_lit=True)
    eastern.set_boss(boss_room, "Mothula")  # the player's guess, and wrong
    mapped = set(eastern.tiles)
    compasses_at, compass = BITS[COMPASSES["Eastern_Palace"]]
    given, give = [], tracker.seed_map_read
    monkeypatch.setattr(tracker, "seed_map_read", lambda seed: given.append(seed) or give(seed))
    # Long enough for what is held to be read three times
    steps = [(f"reading {k}", reading(*here)) for k in range(25)]
    play(tracker, monkeypatch, steps, equipment={compasses_at: compass}, rom=a_rom(VANILLA, default_one_way_connections))

    assert eastern.bosses == {boss_room: "Armos Knights"}
    # The rooms are as the player mapped them: that takes the map
    assert set(eastern.tiles) == mapped and not eastern.revealed
    # The seed's map was handed over once: the room has had its boss
    assert len(given) == 1 and not tracker.seed_map_wanted
    # A boss room that comes onto the map later has not: here one of Ganon's Tower's, as a seed can join them
    eastern.add_tile((12, 1), has_been_lit=True)
    assert tracker.seed_map_wanted
    # Not with the box unticked
    tracker.set_option("compass_reveals", False)
    assert not tracker.seed_map_wanted


def test_a_dungeons_map_reveals_its_rooms_and_its_compass_its_boss(tracker, monkeypatch):
    def rooms_of(dungeon):
        return {tile for tile, record in SUPERTILES.items() if record.dungeon == dungeon}

    tracker.set_option("map_reveals", True)
    tracker.set_option("compass_reveals", True)
    tile, door = door_facing("No")
    here = (tile, door["x"], door["y"])
    # The player holds Eastern Palace's map and compass, and Desert Palace's map alone
    (maps_at, eastern_map), (also_maps_at, desert_map) = BITS[MAPS["Eastern_Palace"]], BITS[MAPS["Desert_Palace"]]
    compasses_at, eastern_compass = BITS[COMPASSES["Eastern_Palace"]]
    assert maps_at == also_maps_at
    held = {maps_at: eastern_map | desert_map, compasses_at: eastern_compass}
    # A map clicked by hand reveals nothing, as at the game's title, where what the game holds has not been read
    tracker.set_held(tracker.progress.items | {MAPS["Tower_of_Hera"]}, tracker.progress.small_keys)
    at_title = [(None, reading(*here) | {"gamemode": "01"})] * 3
    play(tracker, monkeypatch, at_title, outside_first=False, rom=a_rom(VANILLA, default_one_way_connections))
    assert tracker.game_seed is not None and not tracker.maps["Tower_of_Hera"].model.revealed
    tracker.connected = False
    play(tracker, monkeypatch, [("in a room", reading(*here)), ("still there", reading(*here))], equipment=held, rom=a_rom(VANILLA, default_one_way_connections))

    eastern, desert, hera = (tracker.maps[name].model for name in ("Eastern_Palace", "Desert_Palace", "Tower_of_Hera"))
    assert set(eastern.tiles) == rooms_of("Eastern_Palace") and eastern.bosses == {(8, 12): "Armos Knights"}
    # A map alone does not say which boss is where
    assert set(desert.tiles) == rooms_of("Desert_Palace") and desert.bosses == {}
    # And a dungeon with neither is as the player has mapped it
    assert set(hera.tiles) < rooms_of("Tower_of_Hera") and not hera.revealed
