"""Edit the border of the overworld's pictures by hand, in a browser. The border starts as tools/make_overworld.py makes
it, and is saved to that tool's BORDER_FILE, which the tool then draws the pictures from.

    uv run tools/edit_overworld_border.py <the game's ROM, Japanese version 1.0>

and open the address that it prints. The page is tools/edit_overworld_border.html.
"""

import io
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools import make_overworld as tool  # noqa: E402

PORT = 8765
PAGE = Path(__file__).with_suffix(".html")
WORLDS = dict(zip(tool.WORLD_NAMES, (0, tool.DARK_WORLD)))


class Editor:
    """The blocks of both worlds, as they are being edited."""

    def __init__(self, rom: bytes):
        self.rom = rom
        self.parents = tool.find_parents(rom)
        self.in_worlds = {}
        has_generated_border = False
        for name, world in WORLDS.items():
            print(f"Reading the {name}'s border")
            self.in_worlds[world], misfits = tool.read_world_with_border(rom, world, {}, self.parents)
            has_generated_border |= misfits is not None
        if has_generated_border:
            self.save()
        self.border_places = {world: set(tool.find_border_places(world)) for world in WORLDS.values()}
        # What draw_places keeps of the tiles it has read, for each world
        self.sheets = {world: {} for world in WORLDS.values()}
        self.drawn_blocks = {world: {} for world in WORLDS.values()}

    def save(self) -> None:
        tool.save_borders(self.in_worlds)

    def find_bounds(self, world: int) -> tuple[range, range]:
        """The rows and the columns of a world's map and border."""
        top, left = min(self.in_worlds[world])
        bottom, right = max(self.in_worlds[world])
        return range(top, bottom + 1), range(left, right + 1)

    def draw(self, world: int, rows: range, columns: range) -> bytes:
        """The picture of a rectangle of a world, as a PNG file."""
        picture = tool.draw_places(
            self.rom, world, self.in_worlds[world], rows, columns, self.parents, self.sheets[world], self.drawn_blocks[world]
        )
        file = io.BytesIO()
        picture.save(file, "PNG")
        return file.getvalue()

    def paint(self, world: int, changes: list[list[int]]) -> tuple[range, range]:
        """Set the blocks of places of a world's border. changes has [row, column, block] for each. Returns the rows
        and the columns of the rectangle that the changed places are in."""
        places = {(row, column): block for row, column, block in changes}
        self.in_worlds[world].update(places)
        rows, columns = ([place[axis] for place in places] for axis in (0, 1))
        return range(min(rows), max(rows) + 1), range(min(columns), max(columns) + 1)


class Handler(BaseHTTPRequestHandler):
    editor: Editor

    def reply(self, content_type: str, body: bytes, headers: dict[str, str] | None = None) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        kind, _, name = self.path.strip("/").partition("/")
        if not kind:
            self.reply("text/html; charset=utf-8", PAGE.read_bytes())
        elif kind == "picture" and name in WORLDS:
            rows, columns = self.editor.find_bounds(WORLDS[name])
            self.reply("image/png", self.editor.draw(WORLDS[name], rows, columns))
        elif kind == "blocks" and name in WORLDS:
            world = WORLDS[name]
            rows, columns = self.editor.find_bounds(world)
            blocks = [[self.editor.in_worlds[world][row, column] for column in columns] for row in rows]
            body = {"top": rows.start, "left": columns.start, "side": tool.WORLD_BLOCKS, "blockSide": tool.BLOCK_SIDE, "blocks": blocks}
            self.reply("application/json", json.dumps(body).encode())
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        kind, _, name = self.path.strip("/").partition("/")
        body = self.rfile.read(int(self.headers["Content-Length"] or 0))
        if kind == "paint" and name in WORLDS:
            world = WORLDS[name]
            changes = [change for change in json.loads(body) if tuple(change[:2]) in self.editor.border_places[world]]
            if not changes:
                self.send_error(400, "No place of the border")
                return
            rows, columns = self.editor.paint(world, changes)
            all_rows, all_columns = self.editor.find_bounds(world)
            place_in_picture = {
                "X-Left": str((columns.start - all_columns.start) * tool.BLOCK_SIDE),
                "X-Top": str((rows.start - all_rows.start) * tool.BLOCK_SIDE),
            }
            self.reply("image/png", self.editor.draw(world, rows, columns), place_in_picture)
        elif kind == "save":
            self.editor.save()
            self.reply("text/plain", b"saved")
        else:
            self.send_error(404)

    def log_message(self, format: str, *args) -> None:
        pass


def main() -> None:
    rom = Path(sys.argv[1]).read_bytes()
    rom = rom[len(rom) % 0x8000 :]  # a ROM file can start with a 512 byte header
    Handler.editor = Editor(rom)
    print(f"Open http://localhost:{PORT}")
    HTTPServer(("localhost", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
