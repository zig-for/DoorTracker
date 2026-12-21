"""Build the web page into web/dist: a zip of the Python it runs, and the pictures as separate files.

uv run web/build.py            build
uv run web/build.py --serve    build, then serve it on http://localhost:8000
"""

import compileall
import functools
import hashlib
import http.server
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from py_compile import PycInvalidationMode

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
DIST = WEB / "dist"
PORT = 8000
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402

# The modules page.py imports. build_python ships every project file found in sys.modules
import gui.Doors.choices  # noqa: E402, F401
import gui.Doors.hover  # noqa: E402, F401
import gui.Doors.mouse  # noqa: E402, F401
import gui.Doors.tracker  # noqa: E402, F401
import gui.Doors.view  # noqa: E402, F401
from data.doors_sprite_data import CHICKEN, POT, all_icons  # noqa: E402
from gui.Doors import bosses, caves, items, kill_rooms, overworld, pictures  # noqa: E402
from gui.Doors.rooms import SUPERTILES, has_dead_rooms  # noqa: E402
from gui.Doors.choices import INTERIOR_PICTURE_SIDE  # noqa: E402
from pictures import boss_path, entrance_icon_path, icon_path, interior_path, item_path, number_path, room_path, world_paths  # noqa: E402


def build_python() -> None:
    imported = {Path(module.__file__).resolve() for module in list(sys.modules.values()) if getattr(module, "__file__", None)}
    files = {file for file in imported if file.suffix == ".py" and file.is_relative_to(ROOT) and not file.is_relative_to(ROOT / ".venv")}
    # web/pictures.py is copied below. gui/Doors/pictures.py is only used at build time
    files -= {WEB / "build.py", WEB / "pictures.py", ROOT / "gui/Doors/pictures.py"}
    files |= set((ROOT / "ALttPDoorRandomizer/source/enemizer").glob("*.yaml"))
    # The page's Python reads each enemy picture's height from its file: kill_rooms.picture_height
    files |= set(kill_rooms.PICTURES.glob("*.png"))
    with tempfile.TemporaryDirectory() as folder:
        for file in files:
            copy = Path(folder) / file.relative_to(ROOT)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(file, copy)
        for name in ("page.py", "preload.py", "grpc_web.py", "pictures.py"):
            shutil.copy(WEB / name, folder)
        # Install pyproject.toml's web dependency group, at the versions in uv.lock
        packages = subprocess.run(["uv", "export", "--quiet", "--color", "never", "--only-group", "web"], cwd=ROOT, check=True, stdout=subprocess.PIPE).stdout
        subprocess.run(["uv", "pip", "install", "--quiet", "--target", folder, "--requirements", "-"], input=packages, check=True)
        # Native extensions are built for this machine and cannot load in the browser. The packages work without them
        for file in [*Path(folder).rglob("*.pyd"), *Path(folder).rglob("*.so")]:
            file.unlink()
        # Precompile, so that the browser does not have to. With CHECKED_HASH, Python validates a .pyc against a hash
        # of its source. The default check compares the source's mtime, which is not preserved when the zip is unpacked
        compileall.compile_dir(folder, quiet=1, stripdir=folder, invalidation_mode=PycInvalidationMode.CHECKED_HASH)
        shutil.make_archive(str(DIST / "python"), "zip", folder)


def build_pictures() -> None:
    """Write every picture from gui/Doors/pictures.py to the path that web/pictures.py gives it."""
    (DIST / "rooms").mkdir()
    with Image.open(ROOT / "data/maps/egmap.png") as whole:
        for tile in SUPERTILES:
            pictures.room(whole, tile).save(DIST / room_path(tile), lossless=True)
            if has_dead_rooms(tile):
                pictures.room(whole, tile, trimmed=True).save(DIST / room_path(tile, trimmed=True), lossless=True)
        for cave_room in caves.ROOMS:
            pictures.room(whole, cave_room.tile).save(DIST / room_path(cave_room.tile), lossless=True)
        (DIST / "interiors").mkdir()
        for name in pictures.INTERIOR_ROOMS:
            # Twice the size it is shown at, for a screen with two device pixels to a CSS pixel
            pictures.interior(whole, name, INTERIOR_PICTURE_SIDE * 2).save(DIST / interior_path(name), lossless=True)
    (DIST / "icons").mkdir()
    for name in {*all_icons, *items.ITEMS, CHICKEN, POT}:
        icon = pictures.icon(name)
        if icon is not None:
            icon.save(DIST / icon_path(name))
    (DIST / "entrance_icons").mkdir()
    for name in overworld.ENTRANCE_ICONS:
        pictures.entrance_icon(name).save(DIST / entrance_icon_path(name))
    (DIST / "items").mkdir()
    slots = [slot for slot, _place in items.PLACES]
    names = {items.PICTURE_NAMES.get(item, item) for slot in slots for item in slot.items}
    names |= {name for slot in slots for name in (slot.start, slot.empty) if name}
    names |= {items.SMALL_KEY_PICTURE, items.BIG_KEY_PICTURE, items.HEART_PICTURE, items.UNKNOWN_MEDALLION_PICTURE}
    for name in names | set(items.COUNT_PICTURES):
        pictures.item(name).save(DIST / item_path(name))
    (DIST / "numbers").mkdir()
    for number in range(10):
        shutil.copy(items.number_file(number), DIST / number_path(number))
    shutil.copy(ROOT / "data/attic/LICENSE", DIST / "items" / "attic-LICENSE.txt")
    (DIST / "bosses").mkdir()
    for name in bosses.BOSSES:
        pictures.boss(name).save(DIST / boss_path(name))
    shutil.copytree(kill_rooms.PICTURES, DIST / "enemies")
    (DIST / "fonts").mkdir()
    shutil.copy(overworld.DUNGEON_COUNT_FONT_FILE, DIST / "fonts")
    shutil.copy(overworld.DUNGEON_COUNT_FONT_FILE.with_name("LICENSE"), DIST / "fonts" / "DejaVu-LICENSE.txt")
    (DIST / "overworld").mkdir()
    for inverted in (False, True):
        for file, path in zip(pictures.world_picture_files(inverted), world_paths(inverted), strict=True):
            shutil.copy(file, DIST / path)


def build_id() -> str:
    """A hash of the built files. GitHub Pages lets browsers cache each file for 10 minutes. index.html adds this hash
    to the URLs it loads, so that a cached file from another build is not used. build.txt also contains it, so that
    page.js can tell whether index.html itself is from an older build."""
    digest = hashlib.sha256()
    for file in sorted(DIST.rglob("*")):
        if file.is_file():
            digest.update(file.relative_to(DIST).as_posix().encode())
            digest.update(file.read_bytes())
    return digest.hexdigest()[:12]


def main() -> None:
    shutil.rmtree(DIST, ignore_errors=True)
    DIST.mkdir()
    build_python()
    build_pictures()
    for name in ("page.css", "menus.js", "items.js", "page.js"):
        shutil.copy(WEB / name, DIST / name)
    build = build_id()
    html = (WEB / "index.html").read_text(encoding="utf-8")
    html = html.replace("{{pyodide}}", PYPROJECT["tool"]["doortracker"]["pyodide"]).replace("{{build}}", build)
    (DIST / "index.html").write_text(html, encoding="utf-8")
    (DIST / "build.txt").write_text(build, encoding="utf-8")
    shutil.copy(ROOT / "data/JankerTracker.ico", DIST / "favicon.ico")
    print(f"{DIST}: {sum(file.stat().st_size for file in DIST.rglob('*') if file.is_file()) / 1e6:.1f} MB", flush=True)
    if "--serve" in sys.argv:
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=DIST)
        print(f"http://localhost:{PORT}", flush=True)
        http.server.ThreadingHTTPServer(("127.0.0.1", PORT), handler).serve_forever()


if __name__ == "__main__":
    main()
