"""The tracker's settings, and the contents of the Seed, View and Tracking panels. Both UIs build their panels from PANELS."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import yaml

from gui.Doors import seed_settings
from gui.Doors.checks import Drop
from gui.Doors.entrance_shuffle import OLD_SHUFFLED_TYPE, TYPES, VANILLA
from gui.Doors.layout import REPEL_RANGE
from gui.Doors.seed_settings import CRYSTAL_COUNTS, ENEMY_DROPS, ITEM_FUNCTIONALITY, MEDALLION_CHOICES, MODES, POTTERY, TRAP_DOOR_MODES


@dataclass(frozen=True)
class Option:
    """The control for one setting: a dropdown if it has choices, a slider if it has slider, otherwise a checkbox."""

    name: str  # key in the settings dict
    label: str
    tip: str = ""
    choices: tuple[tuple[str, str], ...] = ()  # (value, label) pairs
    # (min position, max position, steps per unit). The slider's position is the setting's value * steps per unit
    slider: tuple[int, int, int] | None = None


@dataclass(frozen=True)
class Buttons:
    """A row of buttons, each (name, label)."""

    buttons: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Dropdown:
    name: str
    label: str
    refresh: str = ""  # if set, the dropdown gets a refresh button, which calls Tracker.press(refresh)


@dataclass(frozen=True)
class TickBox:
    name: str
    label: str


Row = Option | Buttons | Dropdown | TickBox


REPULSION = (("rooms", "Rooms"), ("circles", "Circles"))
# When the overworld's map draws the lines between the entrances of a cave (overworld.cave_lines)
CAVE_LINES_ALWAYS, CAVE_LINES_ON_HOVER, CAVE_LINES_NEVER = "always", "hover", "never"
CAVE_LINES = ((CAVE_LINES_ALWAYS, "Always"), (CAVE_LINES_ON_HOVER, "Hover"), (CAVE_LINES_NEVER, "Never"))
SHOW_REPULSION_TIP = (
    "Draw what pushes blocks apart. Two blocks push when the same kind of outline overlaps.\n"
    "Solid: the push between rooms, which reaches as far as the Spacing slider says.\n"
    "Dashed: the circles of Circles repulsion. They carry the slider's reach, and the rooms only push at close range.\n"
    "Hatched: a pinned block, which pushes but is not moved."
)
# panel name -> the panel's columns. A column is a list of sections, each (heading, rows)
PANELS: dict[str, list[list[tuple[str, list[Row]]]]] = {
    "Seed": [
        [
            (
                "",
                [
                    Option("mode", "Mode", "A standard seed's rules for the escape hold until Zelda is delivered", choices=MODES),
                    Option("swordless", "Swordless"),
                    Option("item_functionality", "Item Functionality", choices=ITEM_FUNCTIONALITY),
                    Option("boss_shuffle", "Boss Shuffle", "Off: each boss room has its own boss"),
                    Option("entrance_shuffle", "Entrance Shuffle", "Vanilla: every overworld entrance leads to its original interior", choices=TYPES),
                    Option("shuffle_links_house", "Shuffle Link's House", "Off: Entrance Shuffle leaves the house the player starts in behind its own entrance"),
                    Option("crystals_gt", "Ganon's Tower Crystals", choices=CRYSTAL_COUNTS),
                    Option("open_pyramid", "Open Pyramid", "Off: the pyramid's hole opens once Agahnim is beaten in Ganon's Tower"),
                    Option("decoupled_doors", "Decoupled Doors"),
                    Option("lobby_shuffle", "Lobby Shuffle", "With Drop Shuffle: a drop into a dungeon from outside can land at any landing in it"),
                    Option("drop_shuffle", "Drop Shuffle"),
                    Option("trap_door_shuffle", "Trap Door Shuffle", "The seed puts trap doors on other doors than the original game's"),
                    Option("trap_door_mode", "Trap Door Removal", choices=TRAP_DOOR_MODES),
                    Option("enemy_shuffle", "Enemy Shuffle", "Each kill room shows its enemies. The kind of each enemy is picked on its square"),
                    Option("pottery_mode", "Pottery", "Each room and each cave counts down its pots that are checks", choices=POTTERY),
                    Option("enemy_drop_mode", "Enemy Drops", "Each room and each cave counts down its enemies' drops that are checks", choices=ENEMY_DROPS),
                ],
            )
        ]
    ],
    "View": [
        [
            (
                "Show",
                [
                    Option("show_all_doors", "All Doors"),
                    Option("show_checks", "Checks"),
                    Option("hide_cleared", "Hide Cleared Icons", "Every map leaves out collected checks. The overworld leaves out found entrances with nothing left inside, and the Caves tab caves with nothing left"),
                    Option("cave_lines", "Connector Lines", "Hover: only those of the cave that the entrance under the mouse leads into", choices=CAVE_LINES),
                    Option("exit_preview", "Exit Preview", "Each entrance on a dungeon's map shows the surroundings of its door outside"),
                    Option("labels", "Labels"),
                    Option("show_fps", "FPS"),
                    Option("show_repulsion", "Repulsion", SHOW_REPULSION_TIP),
                ],
            ),
            (
                "Rooms",
                [
                    Option("trim_rooms", "Trim Rooms"),
                    Option("split_rooms", "Split Partitioned Rooms"),
                    Option("hide_single_route_tiles", "Hide Single Route Tiles"),
                ],
            ),
        ],
        [
            (
                "Layout",
                [
                    Option("auto_join", "Join fitting rooms"),
                    Option("simulate", "Simulate"),
                    Option("follow_player", "Follow player"),
                    Option("spacing", "Spacing", slider=(10, 200, 1)),
                    Option("dead_end_pull", "Dead-end pull", slider=(10, 40, 10)),
                    Option("repulsion", "Repulsion", "Circles: each block repels as one circle around all its rooms", choices=REPULSION),
                    Buttons((("fit", "Fit"), ("relayout", "Re-layout"))),
                ],
            )
        ],
    ],
    "Tracking": [
        [
            (
                "",
                [
                    TickBox("tracking", "Auto-tracking"),
                    Buttons((("reconnect", "Reconnect to SNI"),)),
                    Dropdown("device", "Device", refresh="refresh_devices"),
                    Option("track_entrances", "Autotrack Entrances", "With Entrance Shuffle: an entrance is recorded when the player goes in or comes out by it"),
                    Option("map_reveals", "Map Reveals Rooms", "Once a dungeon's map is held, its tab gets its rooms, links and entrances from the game"),
                    Option("compass_reveals", "Compass Reveals Bosses", "Once a dungeon's compass is held, each boss room on its tab shows its boss"),
                    Buttons((("reveal_all", "Cheat: Reveal All"),)),
                ],
            ),
            (
                "Autosave",
                [
                    Option("autosaves_kept", "Seeds kept", "How many seeds' maps are autosaved. Past this, the oldest are deleted", slider=(1, 100, 1)),
                ],
            ),
        ]
    ],
}
# Names of the Tracking panel's buttons, including refresh buttons. Tracker.press handles each one
TRACKING_BUTTONS = [
    name
    for _heading, rows in PANELS["Tracking"][0]
    for row in rows
    for name in ([name for name, _label in row.buttons] if isinstance(row, Buttons) else [row.refresh] if isinstance(row, Dropdown) and row.refresh else [])
]
OPTIONS = {
    row.name: row for columns in PANELS.values() for column in columns for _heading, rows in column for row in rows if isinstance(row, Option)
}
# setting -> its (value, label) pairs, for each setting that is one of several strings. The medallions have no control
# in a panel: they are picked on the overworld's map
CHOICES = {name: option.choices for name, option in OPTIONS.items() if option.choices}
CHOICES |= dict.fromkeys(("mire_medallion", "turtle_rock_medallion"), MEDALLION_CHOICES)
# setting -> the GraphModel attribute it sets
MODEL_OPTIONS = {
    "show_all_doors": "show_all_doors",
    "auto_join": "auto_join",
    "repulsion": "repulsion",
    "spacing": "spacing",
    "dead_end_pull": "leaf_pull",
}
# kind of drop -> the setting that decides which drops of that kind are checks
COUNTED = {"pot": "pottery_mode", "enemy": "enemy_drop_mode"}


def is_drop_check(settings: Mapping[str, Any], drop: Drop) -> bool:
    """Whether the Pottery or Enemy Drops setting makes a check of a pot or an enemy. With Enemy Shuffle on, every
    enemy that the shuffle can make a check is one: which of them the seed made checks is only in a game's table."""
    return settings[COUNTED[drop.kind]] in drop.modes and (settings["enemy_shuffle"] or not drop.only_with_enemies_shuffled)


# Every setting in the settings file, with its default. Other keys in the file are ignored
DEFAULT_SETTINGS: dict[str, Any] = {
    "autosave": True,
    "autosaves_kept": 20.0,  # slider settings are floats
    "tab": None,  # dungeon of the selected tab
    "window": None,  # QWidget.saveGeometry(), as hex
    "show_items": True,  # whether the items panel is open
    # The View panel
    "show_all_doors": False,
    "show_checks": True,
    "hide_cleared": False,
    "cave_lines": CAVE_LINES_ALWAYS,
    "exit_preview": True,
    "labels": True,
    "show_fps": False,
    "trim_rooms": True,
    "split_rooms": True,
    "hide_single_route_tiles": False,
    "auto_join": True,
    "simulate": False,
    "follow_player": False,
    "spacing": float(REPEL_RANGE),
    "dead_end_pull": 2.5,
    "repulsion": "rooms",
    "show_repulsion": False,
    # The Seed panel's settings. A tracker file saves them too, and loading a tracker file overwrites them
    **seed_settings.DEFAULTS,
    # The Tracking panel
    "tracking": True,  # the Auto-tracking checkbox. Tracker.connected says whether a game is connected
    "device": None,  # the device the user last picked
    "track_entrances": True,
    "map_reveals": False,
    "compass_reveals": False,
}

# Colours of the Tracking tab's indicator: tracking off, connection lost, waiting for a device, reading a device
LIGHT_OFF, LIGHT_LOST, LIGHT_WAITING, LIGHT_READING = "#8c8c96", "#d04848", "#e0c040", "#40c060"
AI_DISCLOSURE = "<p>This tracker was written with Claude. Sorry about that.</p>"
CREDITS = (
    "<p>Based on Muffins' Jank (Auto)Door Tracker.</p>"
    "<p>Logic from aerinon's <a href='https://github.com/aerinon/ALttPDoorRandomizer'>ALttP Door Randomizer</a> "
    "(<a href='https://github.com/aurabot24/ALttPDoorRandomizer'>aurabot24's fork</a>).</p>"
    "<p>Auto-tracking is through <a href='https://github.com/alttpo/sni'>SNI</a>.</p>"
    "<p>Enemy pictures from <a href='https://zeldawiki.wiki'>Zelda Wiki</a>, by way of StripesOO7's "
    "<a href='https://github.com/StripesOO7/alttp-ap-poptracker-pack'>ALttP PopTracker pack</a>.</p>"
    "<p>Attic pictures from codemann8's "
    "<a href='https://github.com/codemann8/alttpr_codetracker_codemann8'>CodeTracker</a>.</p>"
    "<p>The pictures from The Legend of Zelda: A Link to the Past are copyright Nintendo.</p>"
)


def in_range(option: Option, value: float) -> float:
    """Clamp a slider setting to the slider's range and round it to a step."""
    assert option.slider is not None
    low, high, steps = option.slider
    return min(max(round(value * steps), low), high) / steps


# Setting -> the values it had in files from older versions, each with its value now
OLD_VALUES: dict[str, dict[Any, Any]] = {"entrance_shuffle": {False: VANILLA, True: OLD_SHUFFLED_TYPE}}


def from_old_value(name: str, value: Any) -> Any:
    """A setting's value from a file, as the value it has now if it is one from an older version."""
    old_values = OLD_VALUES.get(name, {})
    return next((new for old, new in old_values.items() if value is old), value)


def right_kind(name: str, value: Any) -> bool:
    """Whether a value from the settings file is valid for a setting."""
    default = DEFAULT_SETTINGS[name]
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, str):
        return value in dict(CHOICES[name])
    if isinstance(default, float):
        # isfinite rejects .nan and .inf, which yaml parses as floats
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    # The settings that default to None (tab, window, device) hold a string once they are set
    return value is None or isinstance(value, str)


def parse_settings(text: str) -> dict[str, Any]:
    """Parse the text of a settings file. Keys that are not settings are dropped. Raises if the text is not YAML, is
    not a mapping, or has a value of the wrong type for its setting."""
    saved = yaml.safe_load(text)
    if not isinstance(saved, dict):
        raise ValueError("not a list of settings")
    settings = {}
    for name, value in saved.items():
        if name not in DEFAULT_SETTINGS:
            continue
        value = from_old_value(name, value)
        if not right_kind(name, value):
            raise ValueError(f"{name}: {value!r}")
        settings[name] = value
    return settings
