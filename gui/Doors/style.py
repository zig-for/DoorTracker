"""Colours and sizes used to draw the map."""

import colorsys
from dataclasses import dataclass

from gui.Doors.room_map import CheckState, DoorState

DOOR_RADIUS = 5.5  # radius of a door's dot in world units, before it is multiplied by DoorStyle.scale
HOT_DOT_RADIUS, HOT_DOT_OUTLINE = DOOR_RADIUS + 2, 2.5  # of a dot while the mouse is over it, whatever its style


def text_width(text: str, letter_height: float) -> float:
    """About how wide a line of text is drawn, for sizing a box around it before a UI has drawn it."""
    return len(text) * letter_height * 0.62

DUNGEON_COLOURS = {
    "Hyrule_Castle": "#566573",
    "Eastern_Palace": "#2e8b57",
    "Desert_Palace": "#b9892b",
    "Tower_of_Hera": "#b4532a",
    "Castle_Tower": "#8e5bb5",
    "Palace_of_Darkness": "#5b3f96",
    "Swamp_Palace": "#2878b5",
    "Skull_Woods": "#6b8e23",
    "Thieves_Town": "#8b5a2b",
    "Ice_Palace": "#3aa6c9",
    "Misery_Mire": "#8f8f2a",
    "Turtle_Rock": "#c0392b",
    "Ganons_Tower": "#2c2c34",
}
UNKNOWN_DUNGEON_COLOUR = "#666666"

BACKGROUND = "#eef0f3"
DOOR_OPEN = "#1fd655"
BLOCKED = "#e0262c"  # red: marks a door or check the player's items cannot reach, and a boss or enemy they cannot beat
DOOR_LINKED = "#9aa0a6"
DOOR_INTERIOR = "#1b2a8a"
DOOR_SELECTED = "#ff9800"
PLAYER = "#e60000"
EDGE_FADED = "#c9cdd4"
WARP_COLOUR = "#7b4fc4"
DROP_COLOUR = "#4a4f57"
ENTRANCE_COLOUR = "#111"  # line colour from an entrance's node to its door
JOINED_COLOUR = "white"  # line colour of a joined link
INTERIOR_COLOUR = "#222"  # line colour of a connection inside a supertile
# The marker of an overworld entrance found to lead to a dungeon, a cave with another entrance or a check not collected
ENTRANCE_WITH_SOMETHING_INSIDE = "#2979ff"
INTERIOR_PREVIEW_FILL, INTERIOR_PREVIEW_EDGE = "#1c1c1c", "white"  # the box of what the entrance under the mouse leads to
FRAME_FILL, FRAME_EDGE = "#282020", "#6b5a5a"  # a room_map.Frame. The fill is the colour around most caves' rooms in their pictures
CAVE_LINE_EDGE = "white"  # along each side of the line between two entrances of a cave, on the overworld's picture
CAVE_CHEVRON = "white"  # the chevrons along such a line that can only be walked one way
OUTLINE = "#111"  # outline colour of door dots, checks and plates


@dataclass(frozen=True)
class DoorStyle:
    fill: str
    scale: float  # the dot's radius is DOOR_RADIUS * scale
    outline: float  # outline width
    edge: str = OUTLINE  # outline colour


DOOR_STYLES = {
    DoorState.OPEN: DoorStyle(DOOR_OPEN, 1.0, 1.5),
    DoorState.BLOCKED: DoorStyle(BLOCKED, 1.0, 1.5),
    # Dark fill with a thick green outline, so the dot looks like a ring. CheckState.UNROUTED uses the same colours
    DoorState.UNROUTED: DoorStyle(OUTLINE, 1.0, 2, DOOR_OPEN),
    DoorState.LINKED: DoorStyle(DOOR_LINKED, 0.7, 1),
    DoorState.INTERIOR: DoorStyle(DOOR_INTERIOR, 0.7, 1),
}


@dataclass(frozen=True)
class CheckStyle:
    fill: str
    outline: str


# Uncollected checks. A collected check uses CHECK_COLLECTED
CHECK_STYLES = {
    CheckState.OPEN: CheckStyle(DOOR_OPEN, OUTLINE),
    CheckState.BLOCKED: CheckStyle(BLOCKED, OUTLINE),
    # The map has no route to the check yet. Dark fill with a coloured outline, so the square looks hollow
    CheckState.UNROUTED: CheckStyle(OUTLINE, DOOR_OPEN),
    CheckState.UNROUTED_BLOCKED: CheckStyle(OUTLINE, BLOCKED),
}
CHECK_COLLECTED = CheckStyle(DOOR_LINKED, OUTLINE)

# Fills of a boss's plate and of the square of a kill room's enemy. PLATE is light because two enemy pictures are nearly black.
# PLATE_BLOCKED: the player's items cannot beat the boss or enemy. PLATE_NA: an enemy set to N/A
PLATE = "#e4e7ec"
PLATE_BLOCKED = "#f2a3a6"
PLATE_NA = DOOR_LINKED


def dungeon_colour(dungeon: str | None) -> str:
    """Colour for the supertiles of a dungeon; grey when the dungeon is not known."""
    return DUNGEON_COLOURS.get(dungeon, UNKNOWN_DUNGEON_COLOUR) if dungeon else UNKNOWN_DUNGEON_COLOUR


def lighten(colour: str, amount: float) -> str:
    """Blend a #rrggbb colour towards white. amount 0 returns the colour unchanged, and 1 returns white."""
    r, g, b = (int(c + (255 - c) * amount) for c in bytes.fromhex(colour[1:]))
    return f"#{r:02x}{g:02x}{b:02x}"


def link_colours(n: int) -> list[str]:
    """n distinct hues, dark enough to read on the light background."""
    colours = []
    for i in range(n):
        # Step the hue by the golden angle (137.5°), so that consecutive colours are far apart
        hue = round((i * 137.508) % 360)
        r, g, b = (round(c * 255) for c in colorsys.hls_to_rgb(hue / 360, (38 + (i % 3) * 6) / 100, 0.78))
        colours.append(f"#{r:02x}{g:02x}{b:02x}")
    return colours


