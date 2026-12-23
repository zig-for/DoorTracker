"""Auto-tracking: polls game memory through SNI and reports rooms, links and lobbies to the UI."""

import argparse
import asyncio
import math
import time
from collections.abc import Container, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import grpc.aio

import sni.sni_pb2 as sni_pb2
import sni.sni_pb2_grpc as sni
from data.doors_data import dark_tiles, door_coordinates, doors_data
from gui.Doors import link_sprite, seed_map, seed_settings
from gui.Doors.checks import quarter_of
from gui.Doors.logic import DUNGEON_NUMBERS, ITEMS_AT, ITEMS_LENGTH
from gui.Doors.overworld import CHECK_TABLES, FIRST_DARK_WORLD_AREA, shuffle_settings_of
from gui.Doors.overworld import TAB as OVERWORLD_TAB
from gui.Doors.rooms import DOORS, MIRROR_ROUTE, tile_of

# After gui.Doors.logic, which makes the randomizer importable
from ALttPDoorRandomizer.MultiClient import ITEM_SRAM_SIZE, POT_ITEMS_SRAM_START, SAVEDATA_START, SPRITE_ITEMS_SRAM_START  # noqa: E402

# The "dungeon" byte, as it is read, -> the tracker's name for the dungeon
dungeon_ids = {f"{number:02x}": tab for number, tab in DUNGEON_NUMBERS.items()}

mem_addresses = {
    "race": (0x180213, 0x1),
    "seed_hash": (0x180215, 0x5),  # the code shown on the file select screen; differs per seed
    "gamemode": (0xF50010, 0x1),
    "submodule": (0xF50011, 0x1),
    "indoors": (0xF5001B, 0x1),
    "link_y": (0xF50020, 0x2),
    "link_x": (0xF50022, 0x2),
    "falling": (0xF5005B, 0x1),
    "overworld_area": (0xF5008A, 0x1),  # the number of the overworld area the player is in, or was last in
    "mirror": (0xF50095, 0x1),
    "room": (0xF500A0, 0x2),  # the number of the room the player is in, or was last in. Caves and houses have rooms too
    "transitioning": (0xF500B0, 0x1),
    "layer": (0xF500EE, 0x1),
    "dead": (0xF5010A, 0x1),
    "entrance": (0xF5010E, 0x1),  # the number of the entrance last come in by, which a hole fallen down sets too
    "dungeon": (0xF5040C, 0x1),
    "lampcone": (0xF50458, 0x1),
    "torches": (0xF5045A, 0x1),
    "dungeon_room": (0xF5048E, 0x1),
}


# Read less often than the rest, as it is 1.9 KB together: the flags that mark checks as collected (two bytes
# per room in each table, and one word for the dungeon prizes) and the player's items
check_addresses = {
    "room": (SAVEDATA_START, 0x250),
    "pot": (POT_ITEMS_SRAM_START, ITEM_SRAM_SIZE),  # the randomizer's table of pots emptied
    "enemy": (SPRITE_ITEMS_SRAM_START, ITEM_SRAM_SIZE),  # and of enemy drops taken
    "prize": (SAVEDATA_START + 0x472, 0x2),
    **{table: (SAVEDATA_START + offset, length) for table, (offset, length) in CHECK_TABLES.items()},  # the overworld's checks
    "items": (SAVEDATA_START + ITEMS_AT, ITEMS_LENGTH),
    "dungeon": mem_addresses["dungeon"],  # which dungeon's keys the game is counting apart
}
READINGS_PER_CHECK_READ = 10

# The "entrance" byte, as it is read, -> the drop into a dungeon from outside that it is the entrance of, by its name
# in rooms.DROPS_IN. A hole on the overworld gives the entrance it leads to, wherever a seed has put that hole and
# wherever in the dungeon the seed lands it (drop_portals in the randomizer's source/dungeon/DropPortals.py)
DROP_ENTRANCES = {f"{number:02x}": drop for drop, (number, _landing) in seed_map.DROP_LANDINGS.items()}

# The game's modes, as its main routine numbers them, that have a file loaded. In the others the save data is not
# this game's: the title, the file select and its screens and a file being loaded (0x00 to 0x05), and the game
# playing itself (0x14). 0x0C and 0x0D are not used, and a byte past 0x1B is not this game running
FILE_MODES = set(range(0x06, 0x1C)) - {0x0C, 0x0D, 0x14}
# The modes before a file is loaded, with the game playing itself, which it does when left at its title. The ROM is
# the game's in them as in any other, so the seed is told and its settings can be loaded
TITLE_MODES = {*range(0x00, 0x06), 0x14}
# In TITLE_MODES the mode's byte does not tell the game from whatever else the device runs: see game_is_running.
# GAME_START: the first instructions the game runs after a reset, which the randomizer leaves as they are
GAME_START = bytes.fromhex("789c00429c0c429c0b429c40219c4121")
GAME_START_READ = {"start": (0x000000, len(GAME_START))}
# The files an FXPak or an SD2SNES gives as running while its own menu is up. The last game's ROM is still read
# from it then, with its seed hash
MENU_FILES = ("/sd2snes/menu.bin", "/sd2snes/m3nu.bin")
TITLE_CHECK_SECONDS = 1.0
# The player walking about: in a dungeon or on the overworld, or either being loaded
WALKING_MODES = range(0x06, 0x0B)
OVERWORLD_MODE = 0x09  # the player is on the overworld. Its special areas, which are on neither world's map, are 0x0B
# The modes for dying and for save and quit. After either, the player can be indoors without having used an entrance
RESPAWN_MODES = {0x12, 0x17}
# The modes the game goes into when the fight in a boss's room is won. Each ends with the player outside, having
# passed no door: the two for a boss's prize (0x13 from the Eastern, Desert and Hera boss rooms, 0x16 from the
# others), the warp after Agahnim's first fight (0x15) and Ganon leaving after his second (0x18)
BOSS_EXIT_MODES = {0x13, 0x15, 0x16, 0x18}
# A warp by the mirror inside a dungeon, as read from the game. It starts in the dungeon mode (0x07), in its submodule
# for the mirror, with the player still where they used it. The game then loads the dungeon again, in the mode it
# loads a file in (0x05), with the "mirror" reading at this value until the player has been put at the entrance
MIRROR_SUBMODULE = (0x07, "19")
MIRROR_RELOAD = (0x05, "f7")
SANCTUARY_TILE = DOORS[MIRROR_ROUTE].tile  # the supertile of the sanctuary's room
# The dungeon mode's submodules for the stairs inside a room, up and down, as read. The game counts through them
# as it does through a door, but no door is passed
IN_ROOM_STAIRS = {"08", "10"}


def build_multi_request(add_space, mem_mapping, addresses=mem_addresses):
    requests = {}
    for name, (address, size) in addresses.items():
        request = sni_pb2.ReadMemoryRequest()
        request.requestAddressSpace = add_space
        request.requestMemoryMapping = mem_mapping
        request.requestAddress = address
        request.size = size
        requests[name] = request
    return requests


async def game_is_running(mem_stub, info_stub, uri: str, add_space, mem_mapping) -> bool:
    """Whether the device is running the game, for when no file is loaded: its ROM starts as the game's does, and
    the device does not say its own menu is up. A device that SNI cannot ask what file it runs has no such menu."""
    if (await read_rom(mem_stub, uri, add_space, mem_mapping, GAME_START_READ))["start"] != GAME_START:
        return False
    try:
        reply = await info_stub.FetchFields(sni_pb2.FieldsRequest(uri=uri, fields=[sni_pb2.Field.RomFileName]))
    except grpc.aio.AioRpcError as error:
        if error.code() != grpc.StatusCode.UNIMPLEMENTED:
            raise
        return True
    return not (reply.values and reply.values[0].lower() in MENU_FILES)


async def read_rom(stub, uri: str, add_space, mem_mapping, reads: Mapping[str, tuple[int, int]]) -> dict[str, bytes]:
    """Read stretches of the ROM, each by name -> (address, length). A long one is read in pieces no longer than the
    checks' tables, a few to a request, as that much is known to go through."""
    piece, at_once = check_addresses["room"][1], 4
    out = {}
    for name, (address, size) in reads.items():
        pieces = [(address + offset, min(piece, size - offset)) for offset in range(0, size, piece)]
        data = b""
        for first in range(0, len(pieces), at_once):
            requests = build_multi_request(add_space, mem_mapping, dict(enumerate(pieces[first : first + at_once])))
            reply = await stub.MultiRead(sni_pb2.MultiReadMemoryRequest(uri=uri, requests=list(requests.values())))
            data += b"".join(bytes(response.data) for response in reply.responses)
        if len(data) != size:
            raise OSError(f"SNI read {len(data)} of {size} bytes of the ROM at {address:#x}")
        out[name] = data
    return out


async def read_seed(stub, uri: str, add_space, mem_mapping, reads: Mapping[str, tuple[int, int]]) -> dict[str, bytes]:
    """Read seed_map.READS or seed_map.DROP_CHECK_READS, and what seed_map.next_reads says to read after them: where
    some of it is kept is itself read from the ROM."""
    memory: dict[str, bytes] = {}
    while reads:
        memory |= await read_rom(stub, uri, add_space, mem_mapping, reads)
        reads = seed_map.next_reads(memory)
    return memory


def des_data(mem_request_names, mem_data):
    data = {mem_request_names[n]: x.data.hex() for n, x in enumerate(mem_data.responses)}
    return data


def position_of(data: Mapping[str, str]) -> tuple[tuple[int, int], int, int]:
    """Where the player is, from the link_x and link_y of a reading: (supertile, x, y), with x and y in game pixels
    within the supertile."""
    column, row = int(data["link_x"][2:], 16), int(data["link_y"][2:], 16)
    x = (column % 2 * 255) + int(data["link_x"][:2], 16)
    y = (row % 2 * 255) + int(data["link_y"][:2], 16)
    return (column // 2, row // 2), x, y


def number_of(read: str) -> int:
    """The number that two bytes of a reading hold."""
    return int.from_bytes(bytes.fromhex(read), "little")


def outside_position_of(data: Mapping[str, str]) -> tuple[bool, int, int]:
    """Where the player is on the overworld, from a reading taken there: (in the dark world, x, y), with x and y in
    game pixels within the world."""
    return int(data["overworld_area"], 16) >= FIRST_DARK_WORLD_AREA, number_of(data["link_x"]), number_of(data["link_y"])


def find_closest_door(x, y, tile, layer, closest_distance=128):
    #  X and Y are none when dropping in a hole
    everything = door_coordinates.get(tile)
    if not everything:
        return None
    try:
        # Filter by layer
        doors = [door for door in everything if doors_data[door["name"]][2] == layer]
        if len(doors) == 0:
            print(f"No doors found for {tile} layer {layer}")
            doors = everything
    except KeyError:
        return None
    closest_door = None
    for door in doors:
        distance = math.sqrt((x - door["x"]) ** 2 + (y - door["y"]) ** 2)
        if distance < closest_distance:
            closest_distance = distance
            closest_door = door["name"]
    return closest_door


RETRY_SECONDS = 2


class TrackerMap(Protocol):
    """The part of gui/Doors/tracker.py's DungeonMap that auto-tracking uses."""

    @property
    def tiles(self) -> Container[tuple[int, int]]: ...

    def auto_add_tile(self, tile: tuple[int, int], was_lit: bool = False, player: tuple[float, float] | None = None) -> None: ...

    def auto_light_tile(self, tile: tuple[int, int]) -> None: ...

    def auto_draw_player(self, x: float, y: float, tile: tuple[int, int]) -> None: ...

    def clear_player(self) -> None: ...

    def auto_add_lobby(self, door: str | None, entrance: str | None) -> None: ...

    def auto_link_mirror_exit(self, door: str | None) -> None: ...

    def auto_dropped_in(self, tile: tuple[int, int], x: float, y: float, drop: str | None = None) -> None: ...

    def auto_fell(self, from_tile: tuple[int, int], from_x: float, from_y: float, tile: tuple[int, int], x: float, y: float) -> None: ...

    def auto_add_door_link(self, door: str | None, linked_door: str | None) -> None: ...


class TrackerOverworld(Protocol):
    """The part of gui/Doors/tracker.py's OverworldMap that auto-tracking uses."""

    def auto_move_player(self, in_dark_world: bool, x: int, y: int) -> None: ...

    def clear_player(self) -> None: ...

    def auto_entered(self, in_dark_world: bool, x: int, y: int, interior: int) -> None: ...

    def auto_came_out_of_dungeon(self, in_dark_world: bool, x: int, y: int, way_in: str) -> None: ...

    def auto_came_out_of_room(self, in_dark_world: bool, x: int, y: int, room: int) -> None: ...


class TrackerUI(Protocol):
    """The part of gui/Doors/tracker.py's Tracker that auto-tracking uses."""

    device: str | None  # the one last read from, which is picked again if SNI still lists it
    devices_wanted: bool  # set to request a new device listing, which is passed to set_devices
    connected: bool  # reading from a device through SNI
    lost: bool  # the last try to reach SNI or the device failed, and SNI has not answered since

    @property
    def seed_map_wanted(self) -> bool: ...  # if True, read the seed's layout from the ROM and call seed_map_read

    @property
    def maps(self) -> Mapping[str, TrackerMap]: ...  # dungeon name -> that dungeon's map

    @property
    def overworld(self) -> TrackerOverworld: ...

    def set_status(self, text: str) -> None: ...

    def set_devices(self, uris: list[str]) -> None: ...  # the device URIs SNI lists

    def race_rom_warning(self) -> None: ...

    # Told the game's seed at each reading, before anything read from that game: False to stop tracking
    async def seed_seen(self, seed_hash: str) -> bool: ...

    def checks_read(self, memory: Mapping[str, bytes]) -> None: ...  # by name in check_addresses

    def seed_map_read(self, seed: seed_map.SeedMap) -> None: ...

    seed_settings_wanted: bool  # if True, read the seed's settings from the ROM and call seed_settings_read

    def seed_settings_read(self, found: Mapping[str, Any]) -> None: ...  # what seed_map.settings_of gives

    def player_sprite_read(self, heads: list[bytes]) -> None: ...  # as link_sprite.decode gives them

    def drop_checks_read(self, game_checks: seed_map.DropChecks) -> None: ...  # what seed_map.drop_checks gives

    def room_entered(self, room: int, quarter: int) -> None: ...  # the room the player is in, and checks.quarter_of where

    def highlight_dungeon(self, name: str | None) -> None: ...

    def select_tab(self, name: str) -> None: ...


@dataclass
class Stay:
    """What the tracker remembers about the dungeon the player is in. Forgotten on leaving it."""

    eg_tile: tuple[int, int] | None = None  # supertile of the last reading; None until one is read
    current_tile: tuple[int, int] | None = None
    previous_tile: tuple[int, int] | None = None
    current_x: int | None = None  # position in the supertile
    current_y: int | None = None
    previous_x: int | None = None
    previous_y: int | None = None
    previous_layer: str | None = None
    previous_dungeon: str | None = None  # the dungeon this is, once read
    tab_changed: bool = False  # its tab has been brought to the front
    cycle_skipped: bool = False
    was_mirroring: bool = False
    # One of BOSS_EXIT_MODES was read. Nothing more is followed until the player is outside, and the door they
    # stood nearest is not made an entrance
    boss_just_killed: bool = False
    # True if the player may have been in the dungeon before this Stay was made: the door they came in by is then
    # unknown, so the first room read adds no entrance
    resumed: bool = False
    fell_in: bool = False  # the player came into the dungeon falling, down a drop
    # (supertile, x, y) of the last position read before the player fell down a hole inside the dungeon. None once
    # they have landed
    fell_from: tuple[tuple[int, int], int, int] | None = None


@dataclass
class Game:
    """What the tracker remembers about the game being read. Forgotten when another seed is loaded."""

    # resumed=True: when a game is first read, the player may already be in a dungeon. A reading outside a dungeon
    # replaces this with Stay(), whose first room does add an entrance
    stay: Stay = field(default_factory=lambda: Stay(resumed=True))
    seed_hash: str | None = None  # None until the game is first read
    seed: seed_map.SeedMap | None = None  # the seed's own map, read from the ROM the first time the window asks
    settings: dict[str, Any] | None = None  # the seed's settings, read from the ROM the first time the window asks
    heads: list[bytes] | None = None  # the player's head as the game's sprite has it, read from the ROM once
    drop_checks: seed_map.DropChecks | None = None  # which pots and enemies the seed made checks of, read from the ROM once
    # Door -> the dungeon entrance the seed has come in by it, as the randomizer names it. Read from the ROM once
    entrance_at: dict[str, str] | None = None
    # The dungeon entrance the mirror takes the player to from the sanctuary's room, read from the ROM with entrance_at.
    # None if the ROM names none. It goes on a map only once the player has used the mirror there
    sanctuary_start_entrance: str | None = None
    # What outside_position_of returned for the last reading taken on the overworld. None once the player is
    # indoors, and after a death or a save and quit
    outside: tuple[bool, int, int] | None = None
    # The dungeon entrance the player has just walked out by, as the randomizer names it, until where they are
    # outside is read. None at any other time
    came_out_by: str | None = None
    # The room of the last reading taken in a cave or a house, until where the player is outside is read. None at any
    # other time
    cave_room: int | None = None
    # These outlast leaving a dungeon
    was_transitioning: bool = False
    was_falling: bool = False
    was_dead: bool = False


async def sni_probe(ui: TrackerUI, args: argparse.Namespace, forced_autotrack: bool = False, device: str | None = None) -> None:
    """Run tracking, reconnecting on SNI/device errors."""
    last_error = None
    while True:
        channel = grpc.aio.insecure_channel(f"localhost:{args.port}")
        try:
            await _sni_session(ui, args, channel, forced_autotrack, device or ui.device)
            return  # race rom
        except (grpc.aio.AioRpcError, OSError) as error:
            details = (error.details() if isinstance(error, grpc.aio.AioRpcError) else None) or str(error)
            if details != last_error:
                print(f"Auto-tracking lost its connection: {details}")
                last_error = details
            ui.set_status(f"Reconnecting... ({details.split(chr(59))[0][:70]})")
            ui.lost = True
        finally:
            ui.connected = False
            await channel.close()
        await asyncio.sleep(RETRY_SECONDS)


async def _sni_session(ui: TrackerUI, args: argparse.Namespace, channel, forced_autotrack: bool, device: str | None) -> None:
    """Track over one connection. Returns to stop tracking; raises AioRpcError if the connection drops."""
    debug = args.debug
    stub = sni.DevicesStub(channel)
    while True:
        response = await stub.ListDevices(sni_pb2.DevicesRequest(kinds=""))
        ui.lost = False
        ui.devices_wanted = False
        uris = [found.uri for found in response.devices]
        if uris:
            break
        # The window is told of an empty list too: the device it last listed has gone
        ui.set_devices([])
        ui.set_status("Waiting for devices...")
        await asyncio.sleep(1)
    dev_uri = device if device is not None and device in uris else uris[0]
    ui.device = dev_uri
    ui.set_devices(uris)
    if debug:
        print("Found device: " + response.devices[0].uri)
    dev_addrspace = 0
    mem_stub = sni.DeviceMemoryStub(channel)
    mem_mapping = await mem_stub.MappingDetect(sni_pb2.DetectMemoryMappingRequest(uri=dev_uri))
    mem_mapping = mem_mapping.memoryMapping
    mem_request = build_multi_request(dev_addrspace, mem_mapping)
    mem_request_names = list(mem_request.keys())
    check_request = build_multi_request(dev_addrspace, mem_mapping, check_addresses)
    readings_to_check_read = 0
    ui.connected = True

    if not forced_autotrack:
        ui.set_status(f"Auto-tracking Enabled (Connected to {dev_uri})")
    else:
        ui.set_status(f"Auto-tracking Forced (!! Race Rom Detected !!) (Connected to {dev_uri})")

    game = Game()
    # The seed hash of the game that game_is_running found before a file was loaded, and when it can next be asked.
    # seed_checked is the hash read just before game_is_running found a game: it becomes seed_at_title once the
    # next reading shows it again
    seed_at_title, seed_checked, title_check_due = None, None, 0.0
    old_data = {k: None for k in mem_request_names}

    # Main loop for data collection
    while True:
        try:
            stay = game.stay
            if ui.devices_wanted:
                ui.devices_wanted = False
                response = await stub.ListDevices(sni_pb2.DevicesRequest(kinds=""))
                ui.set_devices([found.uri for found in response.devices])
            mem_req = sni_pb2.MultiReadMemoryRequest(uri=dev_uri, requests=list(mem_request.values()))
            mem_data = await mem_stub.MultiRead(mem_req)
            data = des_data(mem_request_names, mem_data)
            data_diff = {k: v for k, v in data.items() if v != old_data[k]}
            old_data = data
            if len(data_diff) != 0 and args.debug:
                print(data_diff)

            mode = int(data["gamemode"], 16)
            if mode not in FILE_MODES or mode in RESPAWN_MODES:
                game.outside = None
                game.came_out_by = None
                game.cave_room = None
            if (mode, data["submodule"]) == MIRROR_SUBMODULE or (mode, data["mirror"]) == MIRROR_RELOAD:
                # Nothing else is taken from a reading in the middle of the warp: where the player is in it is not
                # where they will be
                stay.was_mirroring = True
                await asyncio.sleep(0.1)
                continue
            file_loaded = mode in FILE_MODES
            if not file_loaded and data["seed_hash"] != seed_at_title:
                if data["seed_hash"] == seed_checked:
                    # Read again since game_is_running found a game. A game started from the cart's menu while that
                    # was asked would show another hash here
                    seed_at_title = seed_checked
                else:
                    seed_checked = None
                    # Asked once for a game, and until then no more often than every TITLE_CHECK_SECONDS
                    if mode in TITLE_MODES and time.monotonic() >= title_check_due:
                        title_check_due = time.monotonic() + TITLE_CHECK_SECONDS
                        if await game_is_running(mem_stub, sni.DeviceInfoStub(channel), dev_uri, dev_addrspace, mem_mapping):
                            seed_checked = data["seed_hash"]
                    await asyncio.sleep(0.1)
                    continue

            if data["seed_hash"] != game.seed_hash:
                if game.seed_hash is not None:
                    # Another game was loaded and the connection stayed up. What is remembered is the old game's:
                    # acting on it would link its last door to this game's first room
                    game = Game()
                    stay = game.stay
                game.seed_hash = data["seed_hash"]
            # The rest of what this reading needs is read before the window is told any of it. The user can open
            # another map while a read is waited for: seed_seen settles which map this game's readings go on, and
            # nothing is waited for between it and the last of them
            race = data["race"] == "01" and not forced_autotrack
            checks = heads = None
            # Nothing more is read of a race seed
            if not race:
                if game.heads is None:
                    heads = game.heads = link_sprite.decode(await read_rom(mem_stub, dev_uri, dev_addrspace, mem_mapping, link_sprite.READS))
                if game.drop_checks is None:
                    game.drop_checks = seed_map.drop_checks(await read_seed(mem_stub, dev_uri, dev_addrspace, mem_mapping, seed_map.DROP_CHECK_READS))
                if game.entrance_at is None:
                    entrances_read = await read_rom(mem_stub, dev_uri, dev_addrspace, mem_mapping, seed_map.ENTRANCE_READS)
                    game.entrance_at = {door: name for name, door in seed_map.entrance_doors(entrances_read).items()}
                    game.sanctuary_start_entrance = seed_map.sanctuary_start_entrance(entrances_read)
                if file_loaded:
                    if readings_to_check_read == 0:
                        readings_to_check_read = READINGS_PER_CHECK_READ
                        reply = await mem_stub.MultiRead(sni_pb2.MultiReadMemoryRequest(uri=dev_uri, requests=list(check_request.values())))
                        checks = {name: bytes(response.data) for name, response in zip(check_request, reply.responses)}
                    readings_to_check_read -= 1
                if (ui.seed_map_wanted or ui.seed_settings_wanted) and game.seed is None:
                    game.seed = seed_map.decode(await read_seed(mem_stub, dev_uri, dev_addrspace, mem_mapping, seed_map.READS))
                if ui.seed_settings_wanted and game.settings is None and game.seed is not None:
                    settings_read = await read_rom(mem_stub, dev_uri, dev_addrspace, mem_mapping, seed_map.SETTING_READS)
                    game.settings = seed_map.settings_of(settings_read, game.drop_checks, game.seed)
                    # The entrances' settings go by the others, which say which entrances a type leaves alone
                    game.settings |= shuffle_settings_of(game.seed.outside_interiors, seed_settings.DEFAULTS | game.settings)

            # Before the race check, so a race seed gets its own map even though it is not tracked
            if not await ui.seed_seen(data["seed_hash"]):
                ui.set_status("Auto-tracking stopped: disconnected to leave the map as it is")
                break

            if race:
                ui.race_rom_warning()
                ui.set_status("Auto-tracking Disabled")
                break
            entrance_at = game.entrance_at or {}

            if heads is not None:
                ui.player_sprite_read(heads)
            # Given on every reading, not only when read: the map they are kept with can be replaced at any time
            if game.drop_checks is not None:
                ui.drop_checks_read(game.drop_checks)
            # Before the checks, which set what the save data shows of the settings
            if ui.seed_settings_wanted and game.settings is not None:
                ui.seed_settings_read(game.settings)
            if checks is not None:
                ui.checks_read(checks)
            # If the checks just read are what made it wanted, it is not read from the ROM until the next reading
            if ui.seed_map_wanted and game.seed is not None:
                ui.seed_map_read(game.seed)
            if not file_loaded:
                await asyncio.sleep(0.1)
                continue

            # The rest follows the player from room to room, which is only done while they walk about: not with
            # the menu or a text box up, nor while dying, warping or being handed a boss's prize
            if stay.boss_just_killed:
                if mode != 0x09:
                    await asyncio.sleep(0.1)
                    continue

            if mode not in WALKING_MODES:
                if mode in BOSS_EXIT_MODES:
                    stay.boss_just_killed = True
                await asyncio.sleep(0.1)
                continue

            # if args.darkpos:
            #     is_dark = False
            # else:
            is_dark = data["lampcone"] == "00" and data["torches"] == "00"

            if data["indoors"] == "00":
                # Only in this mode: while the overworld is loading (0x08), the position may still be the indoor one
                if mode == OVERWORLD_MODE:
                    game.outside = outside_position_of(data)
                    ui.overworld.auto_move_player(*game.outside)
                    if game.came_out_by is not None:
                        # The first reading of where the player is since they walked out of a dungeon
                        ui.overworld.auto_came_out_of_dungeon(*game.outside, game.came_out_by)
                        game.came_out_by = None
                    if game.cave_room is not None:
                        # And since they walked out of a cave or a house
                        ui.overworld.auto_came_out_of_room(*game.outside, game.cave_room)
                        game.cave_room = None
            else:
                # Declared for the type checker, which does not keep the attribute's type through this loop
                came_in_at: tuple[bool, int, int] | None = game.outside
                if came_in_at is not None:
                    # The first reading indoors. "entrance" is the number of the interior the player came in to
                    ui.overworld.auto_entered(*came_in_at, int(data["entrance"], 16))
                    game.outside = None
                ui.overworld.clear_player()
                _supertile, x_in_room, y_in_room = position_of(data)
                ui.room_entered(number_of(data["room"]), quarter_of(x_in_room, y_in_room))
                game.came_out_by = None
                game.cave_room = None if data["dungeon"] in dungeon_ids else number_of(data["room"])

            if data["dungeon"] not in dungeon_ids.keys() or data["indoors"] != "01":
                if stay.previous_dungeon in dungeon_ids and data["indoors"] == "00":
                    # Out of the dungeon by any way: a door, the mirror or a defeated boss
                    ui.select_tab(OVERWORLD_TAB)
                if (
                    stay.previous_dungeon in dungeon_ids
                    and data["indoors"] == "00"
                    and data["mirror"] != "0f"
                    and not stay.boss_just_killed
                ):
                    ui.highlight_dungeon(None)
                    # Just left a dungeon, add the last door as a lobby. Not if the player left before a
                    # position was read, as in a doorway: there is then no door to find
                    if stay.eg_tile is not None and stay.current_x is not None:
                        new_door = find_closest_door(stay.current_x, stay.current_y, stay.eg_tile, stay.previous_layer)
                        ui.maps[dungeon_ids[stay.previous_dungeon]].auto_add_lobby(new_door, entrance_at.get(new_door))
                        # Where they came out is read at the next reading taken on the overworld
                        game.came_out_by = entrance_at.get(new_door)
                game.stay = Stay()
                await asyncio.sleep(0.1)
                continue

            stay.previous_dungeon = data["dungeon"]
            ui.highlight_dungeon(dungeon_ids[data["dungeon"]])

            if not stay.tab_changed:
                stay.tab_changed = True
                ui.select_tab(dungeon_ids[data["dungeon"]])

            if data["transitioning"] != "00":
                if data["submodule"] not in IN_ROOM_STAIRS:
                    game.was_transitioning = True
                await asyncio.sleep(0.1)
                continue

            # Both dying and falling can change supertile with no real doors
            if data["dead"] == "01":
                stay.previous_tile = stay.current_tile = None
                stay.fell_from = None
                game.was_dead = True
                continue

            if data["falling"] != "00" and data["falling"] != "01":
                if stay.eg_tile is None and not stay.resumed:
                    # Falling before any room of this dungeon was read: from outside, not down a pit inside it.
                    # A stay the tracker joined part way through says nothing either way
                    stay.fell_in = True
                elif stay.eg_tile is not None and stay.current_x is not None and stay.current_y is not None:
                    if stay.fell_from is None:
                        stay.fell_from = (stay.eg_tile, stay.current_x, stay.current_y)
                    # Where the player is as they fall is what says which hole it is, so that is taken for as long
                    # as they are still in the room they fell from
                    falling_in, falling_x, falling_y = position_of(data)
                    if falling_in == stay.eg_tile == tile_of(int(data["dungeon_room"], 16)):
                        stay.fell_from = (falling_in, falling_x, falling_y)
                stay.previous_tile = stay.current_tile = None
                game.was_falling = True
                continue

            if not stay.cycle_skipped and (game.was_transitioning or game.was_falling or game.was_dead):
                stay.cycle_skipped = True
                continue

            stay.cycle_skipped = False

            # TODO: Check doors to see if they're entrances and add lobbies?

            eg_tile = stay.eg_tile = tile_of(int(data["dungeon_room"], 16))
            standing_in, current_x, current_y = position_of(data)

            if eg_tile != standing_in:
                print(f"Supertile mismatch: {eg_tile} != {standing_in[0]}, {standing_in[1]}")
                continue

            dp_content = ui.maps[dungeon_ids[data["dungeon"]]]

            stay.current_x, stay.current_y = current_x, current_y

            if eg_tile not in dp_content.tiles:
                dp_content.auto_add_tile(eg_tile, was_lit=not is_dark, player=(current_x, current_y))
            elif not is_dark:
                dp_content.auto_light_tile(eg_tile)

            if eg_tile not in dark_tiles or not is_dark:
                dp_content.auto_draw_player(current_x, current_y, eg_tile)
            else:
                dp_content.clear_player()

            if (stay.previous_tile != eg_tile and stay.previous_tile == None) or (
                stay.was_mirroring and data["mirror"] != "0f"
            ):
                # The room the player used the mirror in, if that is how they got here
                mirrored_from = stay.current_tile if stay.was_mirroring else None
                stay.previous_tile = eg_tile
                stay.current_tile = eg_tile
                if stay.fell_in:
                    stay.fell_in = False
                    dp_content.auto_dropped_in(eg_tile, current_x, current_y, DROP_ENTRANCES.get(data["entrance"]))
                if stay.fell_from is not None:
                    from_tile, from_x, from_y = stay.fell_from
                    stay.fell_from = None
                    # A pit that only hurts puts the player back in the same supertile. Nothing is linked for it: the
                    # supertiles with those pits have no holes. A seed can land a hole in the supertile it is in
                    dp_content.auto_fell(from_tile, from_x, from_y, eg_tile, current_x, current_y)
                if game.was_falling or game.was_dead or stay.resumed:
                    game.was_falling = False
                    game.was_dead = False
                    stay.resumed = False
                    continue
                # We just entered a new dungeon, or the mirror put us back at its entrance: add an entrance
                arrived_by_mirror, stay.was_mirroring = stay.was_mirroring, False
                if eg_tile == SANCTUARY_TILE and not arrived_by_mirror:
                    # A start in the sanctuary's room, which no door was come in by
                    continue
                new_door = find_closest_door(
                    current_x,
                    current_y,
                    eg_tile,
                    data["layer"],
                    closest_distance=32 if arrived_by_mirror else 128,
                )
                dp_content.auto_add_lobby(new_door, entrance_at.get(new_door))
                start_entrance = game.sanctuary_start_entrance
                if mirrored_from == SANCTUARY_TILE and start_entrance is not None and entrance_at.get(new_door) == start_entrance:
                    # The mirror took the player from the sanctuary's room to the entrance a start there comes in by
                    dp_content.auto_link_mirror_exit(new_door)

            elif (stay.previous_tile != eg_tile and stay.previous_tile != None) or game.was_transitioning:
                game.was_transitioning = False
                stay.previous_tile = stay.current_tile
                stay.current_tile = eg_tile

                new_door = find_closest_door(current_x, current_y, eg_tile, data["layer"])
                try:
                    old_door = find_closest_door(stay.previous_x, stay.previous_y, stay.previous_tile, stay.previous_layer)
                except TypeError:
                    # We likely fell in a hole to a dungeon, so we don't have a previous door
                    continue
                if old_door == new_door:
                    continue
                dp_content.auto_add_door_link(old_door, new_door)

            stay.previous_x = current_x
            stay.previous_y = current_y
            stay.previous_layer = data["layer"]

            await asyncio.sleep(0.1)
        except grpc.aio.AioRpcError:
            raise  # sni_probe reconnects
        # except Exception as e:
        #     print(e)
        #     await asyncio.sleep(1)
