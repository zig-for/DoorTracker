"""Generate data/enemies: a picture at game size of each kind of enemy that can be picked, from the pictures of
StripesOO7's ALttP PopTracker pack, https://github.com/StripesOO7/alttp-ap-poptracker-pack (as of its commit
5f57a21), which are Zelda Wiki's. The two kinds the pack has no picture of are from the tracker's picture of the
dungeons and from the game.

    uv run tools/make_enemies.py <the pack's images/Enemies folder> <the game's ROM, Japanese version 1.0>
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageOps  # noqa: E402

from gui.Doors.kill_rooms import KINDS_WITH_PICKER_ICON, PICKS, picker_picture  # noqa: E402
from tools.make_numbers import TILE  # noqa: E402
from tools.make_overworld import decode_tile, decompress_sheet, read_colours  # noqa: E402

# A kind an enemy can be picked as -> the pack's name for its picture
PICTURES = {
    "Raven": "Raven",
    "Vulture": "Vulture",
    "Octorok": "Octorok (one-way)",
    "Buzzblob": "Buzzblob",
    "Snapdragon": "Snapdragon",
    "Octoballoon": "Octoballoon",
    "Hinox": "Hinox",
    "Moblin": "Moblin",
    "MiniHelmasaur": "Mini Helmasaur",
    "Hoarder": "Bush Hoarder",
    "MiniMoldorm": "Mini Moldorm",
    "Poe": "Poe",
    "Sluggula": "Sluggula",
    "Ropa": "Ropa",
    "RedBari": "Red Bari",
    "BlueBari": "Blue Bari",
    "HardhatBeetle": "Hardhat Beetle",
    "Deadrock": "Deadrock",
    "Hoarder2": "Rock Hoarder",
    "BlueGuard": "Blue Sword Soldier",
    "GreenGuard": "Green Sword Soldier",
    "RedSpearGuard": "Red Spear Soldier",
    "BluesainBolt": "Assault Sword Soldier",
    "UsainBolt": "Green Spear Soldier",
    "BlueArcher": "Blue Archer",
    "GreenBushGuard": "Green Bush Archer",
    "RedJavelinGuard": "Red Javelin Soldier",
    "RedBushGuard": "Red Bush Javelin Soldier",
    "BombGuard": "Red Bomb Soldier",
    "GreenKnifeGuard": "Green Soldier Recruit",
    "Geldman": "Geldman",
    "Popo": "Popo",
    "ArmosStatue": "Armos",
    "FireballZora": "Fireball Zora",
    "Crab": "Crab",
    "Debirando": "Devalant (shooter)",
    "BallNChain": "Ball and Chain Trooper",
    "CannonTrooper": "Cannon Soldier",
    "CricketRat": "Rat",
    "Snake": "Rope",
    "Leever": "Leever",
    "FloatingSkull": "Floating Stalfos Head",
    "Hover": "Water Tektite",
    "GreenEyegoreMimic": "Green Eyegore",
    "RedEyegoreMimic": "Red Eyegore",
    "Kodongo": "Kodongo",
    "Gibdo": "Gibdo",
    "Terrorpin": "Terrorpin",
    "Blob": "Slime",
    "StalfosKnight": "Stalfos Knight",
    "Pengator": "Pengator",
    "Wizzrobe": "Wizzrobe",
    "Zoro": "Zoro",
    "Babasu": "Babasu",
    "BlueZazak": "Blue Zazak",
    "RedZazak": "Red Zazak",
    "Stalfos": "Stalfos",
    "GreenZirro": "Green Zirro",
    "BlueZirro": "Blue Zirro",
    "Pikit": "Pikit",
    "Gibo": "Gibo",
    "Pokey": "Hokku-Bokku",
    "Tektite": "Tektite",
    "Lynel": "Lynel",
    "Stal": "Stal",
    "GreenMimic": "Mimic",
    "RedMimic": "Mimic",
    "Cucco": "Cucco",
    "AntiFairy": "Anti-Fairy",
    "Toppo": "New folder/Toppo",
    "SparkCW": "Spark (clockwise)",
    "SparkCCW": "Spark (counter-clockwise)",
    "RollerVerticalUp": "Roller",
    "RollerVerticalDown": "Roller",
    "RollerHorizontalLeft": "Roller",
    "RollerHorizontalRight": "Roller",
    "Beamos": "Beamos",
    "DebirandoPit": "Devalant (non-shooter)",
    "Keese": "Keese",
    "BigSpike": "New folder/Giant Blade Trap",
    "FirebarCW": "Fire Bar (clockwise)",
    "FirebarCCW": "Fire Bar (counter-clockwise)",
    "Firesnake": "Fire Snake",
    "AntiFairyCircle": "Anti-Fairy Circle",
    "SpikeBlock": "Spike Trap",
    "Wallmaster": "Wallmaster",
    "Bumper": "Bumper",
    "Kyameron": "Kyameron",
    "Chainchomp": "Chain Chomp",
    "BunnyBeam": "Bunny Beam",
    "Faerie": "Fairy",
}
# The pack has one picture for the two Mimics, its left half red and its right green: which half each is
MIMIC_HALVES = {"RedMimic": "left", "GreenMimic": "right"}
# A kind the game draws from either of two sheets of graphics -> the pack's name for how it looks on the second.
# Its picture is the left half of the first look and the right half of this one
SECOND_LOOKS = {
    "Raven": "New folder/Kyune",
    "Octorok": "New folder/Slarok",
    "FireballZora": "New folder/Ku",
    "CricketRat": "New folder/Buzz",
    "Snake": "New folder/Stalrope",
}

# The pack has no picture of this kind. It is cut from the tracker's picture of the dungeons, which has the one
# that stands in room 0x40 of the original game: at tile 0x18, 0x15 of the room, 16 pixels by 24
STATUE = "Statue"
DUNGEONS = ROOT / "data" / "maps" / "egmap.png"
STATUE_BOX = (0x18 * 16, 4 * 512 + 0x15 * 16, 0x18 * 16 + 16, 4 * 512 + 0x15 * 16 + 24)
# Nor of this one, which is drawn from the game's own tiles. Which tiles, which colours and which way up are not read
# from the game's code: they are the tiles of the sheet it shares with the Buzzblob that have a sword's shape, and
# the colours that make it the Master Sword's
FAKE_SWORD = "FakeMasterSword"
SWORD_SHEET = 0xC4
SWORD_TILES = (0x32, 0x22)  # from the top down: the sheet has the sword with its hilt at the bottom
SPRITE_COLOURS = 0xDD218  # the colours of the light world's sprites
SWORD_COLOURS = 45  # where the sword's seven are among them
# The pack has one picture for the four Rollers, of the bar lying across. Each kind's is that turned to lie across
# the way it rolls, with an arrow that way on its middle, which is not the game's: how far each is turned from the
# one that rolls up, in degrees counterclockwise. That a kind rolls the way its name ends with is taken from the name
ROLLER_TURNS = {"RollerVerticalUp": 0, "RollerHorizontalLeft": 90, "RollerVerticalDown": 180, "RollerHorizontalRight": 270}
ARROW, ARROW_EDGE = (255, 255, 255, 255), (17, 17, 17, 255)


def roller_rolling_up(bar: Image.Image) -> Image.Image:
    """The picture of a Roller that rolls up: the bar, with an arrow on its middle."""
    picture = bar.copy()
    middle, tip, base = bar.width // 2, 2, bar.height - 4
    reach = base - tip
    ImageDraw.Draw(picture).polygon([(middle - 1, tip), (middle, tip), (middle + reach, base), (middle - 1 - reach, base)], ARROW, ARROW_EDGE)
    return picture


def roller_icon_rolling_up(bar: Image.Image) -> Image.Image:
    """A square picture of a Roller that rolls up, for the enemy picker: the bar's two ends joined, so that it is as
    short as the square is wide, with an arrow over it."""
    end = bar.height
    side = 2 * end
    picture = Image.new("RGBA", (side, side))
    picture.paste(bar.crop((0, 0, end, end)), (0, end))
    picture.paste(bar.crop((bar.width - end, 0, bar.width, end)), (end, end))
    tip, base = 1, end - 3
    reach = base - tip
    ImageDraw.Draw(picture).polygon([(end - 1, tip), (end, tip), (end + reach, base), (end - 1 - reach, base)], ARROW, ARROW_EDGE)
    return picture


def draw_fake_sword(rom: bytes) -> Image.Image:
    colours = [(0, 0, 0, 0), *((*colour, 255) for colour in read_colours(rom, SPRITE_COLOURS + SWORD_COLOURS * 2, 7))]
    sheet = decompress_sheet(rom, SWORD_SHEET)
    picture = Image.new("RGBA", (TILE, TILE * len(SWORD_TILES)))
    for place, tile in enumerate(SWORD_TILES):
        # Each tile upside down, as the whole sword is
        for y, row in enumerate(reversed(decode_tile(sheet, tile, 0))):
            for x, index in enumerate(row):
                picture.putpixel((x, place * TILE + y), colours[index])
    return picture


def game_size(picture: Image.Image) -> Image.Image:
    """A picture the pack has enlarged, each pixel a square of them, brought back to one pixel each. The squares
    need not start at the picture's corner: the pack's Fairy is a pixel to the right, with its last squares cut."""
    for times in range(min(picture.size), 1, -1):
        for left in range(times):
            for top in range(times):
                small = _one_pixel_per_square(picture, times, left, top)
                if small is not None:
                    return small
    return picture


def _one_pixel_per_square(picture: Image.Image, times: int, left: int, top: int) -> Image.Image | None:
    """A picture made of squares of one colour, `times` pixels a side, the first whole one at (left, top), as one
    pixel for each square. A square cut by the picture's edge counts by the part that is in the picture, and is left
    out if a whole row or column of them is clear. None if a square has more than one colour."""
    pixels = picture.load()
    assert pixels is not None
    columns = [(max(start, 0), min(start + times, picture.width)) for start in range(left - times if left else 0, picture.width, times)]
    rows = [(max(start, 0), min(start + times, picture.height)) for start in range(top - times if top else 0, picture.height, times)]
    small = Image.new("RGBA", (len(columns), len(rows)))
    for y, (from_y, to_y) in enumerate(rows):
        for x, (from_x, to_x) in enumerate(columns):
            colours = {pixels[at_x, at_y] for at_x in range(from_x, to_x) for at_y in range(from_y, to_y)}
            if len(colours) != 1:
                return None
            small.putpixel((x, y), colours.pop())
    # Only the squares at the edges are cut, so only those rows and columns can be left out
    box = small.getbbox() or (0, 0, *small.size)
    keep_left = box[0] if columns[0][1] - columns[0][0] < times else 0
    keep_top = box[1] if rows[0][1] - rows[0][0] < times else 0
    keep_right = box[2] if columns[-1][1] - columns[-1][0] < times else small.width
    keep_bottom = box[3] if rows[-1][1] - rows[-1][0] < times else small.height
    return small.crop((min(keep_left, 1), min(keep_top, 1), max(keep_right, small.width - 1), max(keep_bottom, small.height - 1)))


def whole(picture: Image.Image, half: str) -> Image.Image:
    """One half of a picture and its mirror image."""
    wide = picture.width // 2
    kept = picture.crop((0, 0, wide, picture.height) if half == "left" else (picture.width - wide, 0, picture.width, picture.height))
    made = Image.new("RGBA", (wide * 2, picture.height))
    made.paste(kept, (0 if half == "left" else wide, 0))
    made.paste(ImageOps.mirror(kept), (wide if half == "left" else 0, 0))
    return made


def main():
    pack = Path(sys.argv[1])

    def read(name: str) -> Image.Image:
        return game_size(Image.open(pack / f"{name}.png").convert("RGBA"))

    assert {*PICTURES, STATUE, FAKE_SWORD} == set(PICKS), {*PICTURES, STATUE, FAKE_SWORD} ^ set(PICKS)
    assert set(ROLLER_TURNS) == KINDS_WITH_PICKER_ICON
    (ROOT / "data" / "enemies" / "icons").mkdir(exist_ok=True)
    Image.MAX_IMAGE_PIXELS = None # the picture of the dungeons is larger than PIL reads without being told to
    with Image.open(DUNGEONS) as dungeons:
        dungeons.crop(STATUE_BOX).convert("RGBA").save(ROOT / "data" / "enemies" / f"{STATUE}.png")
    draw_fake_sword(Path(sys.argv[2]).read_bytes()).save(ROOT / "data" / "enemies" / f"{FAKE_SWORD}.png")
    for kind, name in PICTURES.items():
        picture = read(name)
        if kind in MIMIC_HALVES:
            picture = whole(picture, MIMIC_HALVES[kind])
        if kind in SECOND_LOOKS:
            second = read(SECOND_LOOKS[kind])
            assert second.size == picture.size, kind
            middle = picture.width // 2
            picture.paste(second.crop((middle, 0, second.width, second.height)), (middle, 0))
        if kind in ROLLER_TURNS:
            roller_icon_rolling_up(picture).rotate(ROLLER_TURNS[kind]).save(ROOT / "data" / "enemies" / f"{picker_picture(kind)}.png")
            picture = roller_rolling_up(picture).rotate(ROLLER_TURNS[kind], expand=True)
        picture.save(ROOT / "data" / "enemies" / f"{kind}.png")


if __name__ == "__main__":
    main()
