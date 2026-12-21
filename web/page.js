// Draws the map and handles mouse input. page.py supplies what to draw, and handles the clicks.

const canvas = $("map"), context = canvas.getContext("2d");
let ui; // page.py's Page
let tracker; // ui.tracker
let dungeon; // the DungeonMap shown
let contents; // the result of page.py's contents()
let settings = {}; // a copy of tracker.settings
let scene = { rooms: [], icons: [], links: [] };
let positions = { rooms: [], player: null, pushes: [], links: [] };
const cameras = {}; // dungeon name -> {x, y, zoom}. (x, y) is the centre of the view, in world coordinates
let shown = null; // name of the dungeon shown. null while the overworld's map or the Caves tab is shown
// "overworld" or "caves" while that tab is shown: what page.py's methods for the tab begin with. null while a dungeon
// is shown. Each of the two is drawn to fit the canvas, and has no camera
let fittedTab = null;
let sceneStale = false, positionsStale = false, heldStale = true, hoverStale = false, frameAsked = false;
let optionsToSet = {}; // settings changed in the panels since the last frame
let frameTimes = [], drawMs = 0;
let mouse = null; // [x, y] of the mouse in CSS pixels from the canvas's top left corner. null when it is not over the canvas
let hover = { text: "" }; // the result of hitAt(mouse)
let focusedRoom = null; // index of the room last hovered: see updateHover. Links that do not touch it are faded
// The button held down on the canvas, or null: {pointer, button, at, moved}. pointer is its pointerId. at is the
// [clientX, clientY] the next drag step is measured from. moved is true once the press has become a drag
let press = null;
let menuAt = [0, 0]; // clientX and clientY of the last pointerup. showMenu opens the context menu there

// ---------------------------------------------------------------- called by page.py

globalThis.page = {
  mapChanged() { sceneStale = true; redraw(); },
  mapReplaced(name, savedCamera) {
    const camera = JSON.parse(savedCamera);
    if (camera) cameras[name] = { x: camera[0], y: camera[1], zoom: camera[2] };
    else delete cameras[name]; // frame() fits a map that has no camera
    if (name === shown) page.mapChanged();
  },
  roomsMoved() { positionsStale = true; redraw(); },
  cameraMoved(name, x, y, zoom) {
    cameras[name] = { x, y, zoom };
    if (name === shown) redraw();
  },
  overworldChanged() { if (fittedTab) redraw(); },
  heldChanged() { heldStale = true; page.mapChanged(); },
  ask(title, text, answers, isWarning) { return askQuestion(title, text, JSON.parse(answers), { isHtml: isWarning, isWarning }); },
  warn(title, text) { askQuestion(title, text, ["OK"]); },
  // The pickers and the menu return a promise of the value picked, or of null if nothing was picked
  pickBoss() { return pickPicture("Boss", [{ groups: [inRows(contents.bosses, 5)] }], 72); },
  pickEnemy() { return pickPicture("Enemy", [{ groups: [inRows(contents.enemies, 10)] }], 48); },
  // The ways in take at most half of the last row, which leaves the rest of it for Cancel
  pickIcon(waysIn) { return pickPicture("Annotate door", [{ groups: [contents.icons, JSON.parse(waysIn)] }], 40, { cancelInLastRow: true }); },
  // The last row of icons is not full either
  pickEntranceIcon(clear) { return pickPicture("Annotate entrance", [{ groups: [contents.icons] }], 40, { cancelInLastRow: true, clear }); },
  async pickTile(name, unavailableTiles) {
    const unavailable = new Set(JSON.parse(unavailableTiles).map(String));
    const pages = contents.tilePages.map(({ title, groups }) => ({
      title,
      groups: groups.map((group) => group.map((choice) => ({ ...choice, taken: unavailable.has(String(choice.value)) }))),
    }));
    const first = Math.max(0, contents.tilePages.findIndex((page) => page.dungeon === name));
    const tile = await pickPicture("Add supertile", pages, 100, { first, pixels: false });
    return tile && JSON.stringify(tile);
  },
  // groups: the ways into dungeons, the kinds, and then a {heading, choices} for each group of choices that have a
  // picture. pictureSide: of the square that such a picture is fitted in. clear: what the Clear button gives
  pickInterior(entrance, groups, pictureSide, clear) {
    const [dungeons, kinds, ...pictured] = JSON.parse(groups);
    // A pictured choice has the picture, its padding and its border
    const pictureButton = pictureSide + 6;
    const pictureGroups = pictured.map((group) => ({ ...group, columnWidth: pictureButton, rowHeight: pictureButton, wrap: true }));
    const page = { groups: [dungeons, { choices: kinds, columnWidth: 110, rowHeight: 26 }, ...pictureGroups] };
    return pickPicture(`${entrance} leads to`, [page], 40, { pixels: false, clear });
  },
  showMenu(entries, pictures) { return showContextMenu(...menuAt, JSON.parse(entries), JSON.parse(pictures)); },
  highlightDungeon(name) { for (const tab of $("tabs").children) tab.classList.toggle("player", tab.dataset.name === name); },
  selectDungeon(name) { showTab(name); },
  showAutosave(on) { $("autosave").ariaChecked = String(on); },
  showOption(name, value, enabled) {
    settings[name] = JSON.parse(value);
    if (controls[name]) {
      controls[name].show(settings[name]);
      controls[name].input.disabled = !enabled;
    }
    optionShown(name);
  },
  showTracking(on, colour, status) {
    controls.tracking.show(on);
    controls.device.input.disabled = !on || !controls.device.input.options[0].value;
    controls.refresh_devices.input.disabled = !on;
    $("light").style.background = colour;
    $("status").textContent = status;
  },
  showDevices(uris, current) {
    const devices = JSON.parse(uris), list = controls.device.input;
    list.replaceChildren(...(devices.length ? devices.map((uri) => new Option(uri, uri)) : [new Option("No Devices", "")]));
    list.value = devices.length ? current : "";
    list.disabled = !devices.length;
  },
};

// Applies a setting change on the page. If the setting also changes the map, the tracker calls mapChanged or roomsMoved
function optionShown(name) {
  $("fps").hidden = !settings.show_fps;
  showItemsOpen(settings.show_items);
  if (name === "show_checks") sceneStale = true;
  else if (name === "show_repulsion") positionsStale = true;
  else if (name === "mode") heldStale = true; // the mode decides which slots are shown
  redraw();
}

// Runs work with the wait cursor shown. Used for layouts, which can block the page for a few seconds
function showWaitCursor(work) {
  document.documentElement.classList.add("waiting");
  // Delayed, so that the browser draws the cursor before work blocks it
  setTimeout(() => {
    try {
      work();
    } finally {
      document.documentElement.classList.remove("waiting");
    }
  }, 50);
}

// ---------------------------------------------------------------- drawing

const pictures = new Map();
function picture(url) {
  if (!pictures.has(url)) {
    const image = new Image();
    image.onload = redraw;
    image.src = url.split("/").map(encodeURIComponent).join("/");
    pictures.set(url, image);
  }
  const image = pictures.get(url);
  return image.complete && image.naturalWidth ? image : null;
}

function redraw() {
  if (!frameAsked) {
    frameAsked = true;
    requestAnimationFrame(frame);
  }
}

function refresh() {
  if (sceneStale) {
    scene = JSON.parse(ui.scene());
    sceneStale = false;
    positionsStale = hoverStale = true;
    // hover and focusedRoom hold indexes into the old scene, so reset them. frame() computes them again
    hover = { text: "" };
    focusedRoom = null;
  }
  if (positionsStale) {
    positions = JSON.parse(ui.positions());
    positionsStale = false;
    for (const [number, link] of scene.links.entries()) Object.assign(link, linkPath(positions.links[number]));
  }
}

function frame() {
  frameAsked = false;
  if (!shown && !fittedTab) return;
  // A slider can fire several times per frame, and each set_option lays the map out again. Only apply the last value
  const changes = Object.entries(optionsToSet);
  optionsToSet = {};
  for (const [name, value] of changes) tracker.set_option(name, value);
  if (heldStale) {
    heldStale = false;
    showHeld(JSON.parse(ui.held()));
  }
  if (fittedTab) return fittedTab === "caves" ? drawCaves() : drawOverworld();
  if (settings.simulate) {
    dungeon.model.settle(3);
    positionsStale = true;
  }
  refresh();
  if (!cameras[shown]) fit();
  if (hoverStale && !press) updateHover();
  const began = performance.now();
  draw();
  drawMs = performance.now() - began;
  frameTimes.push(began);
  if (settings.simulate) redraw();
}

setInterval(() => {
  frameTimes = frameTimes.filter((time) => time > performance.now() - 1000);
  if (settings.show_fps) $("fps").textContent = `${frameTimes.length} fps  ${drawMs.toFixed(1)} ms`;
}, 250);

function moveCamera(x, y, zoom) {
  cameras[shown] = { x, y, zoom };
  dungeon.move_camera(x, y, zoom); // the DungeonMap saves the camera with the map
  redraw();
}

// Fits the shown dungeon's map to the canvas. Does nothing while the overworld's map is shown, which is always fitted
function fit() {
  if (!shown) return;
  moveCamera(...JSON.parse(ui.fit(canvas.clientWidth, canvas.clientHeight)));
}

// Builds a Path2D from a drawing.py Curve
function linkPath({ start, controls, end, arrow }) {
  const path = new Path2D();
  path.moveTo(...start);
  if (controls.length === 2) path.bezierCurveTo(...controls[0], ...controls[1], ...end);
  else if (controls.length === 1) path.quadraticCurveTo(...controls[0], ...end);
  else path.lineTo(...end);
  return { path, arrow };
}

// Truncates text to fit width, measured in the context's current font
function shorten(value, width) {
  if (context.measureText(value).width <= width) return value;
  while (value && context.measureText(`${value}…`).width > width) value = value.slice(0, -1);
  return `${value}…`;
}

function drawText(value, x, y, size, colour, align = "left", edge = 0) {
  context.font = `bold ${size}px system-ui, sans-serif`;
  context.textAlign = align;
  context.textBaseline = "middle";
  if (edge) {
    context.lineWidth = edge;
    context.strokeStyle = "black";
    context.strokeText(value, x, y);
  }
  context.fillStyle = colour;
  context.fillText(value, x, y);
}

const hatch = (() => {
  const tile = element("canvas", { width: 8, height: 8 }), lines = tile.getContext("2d");
  lines.strokeStyle = "#ffffff6e";
  lines.beginPath();
  for (const x of [-8, 0, 8]) {
    lines.moveTo(x, 8);
    lines.lineTo(x + 8, 0);
  }
  lines.stroke();
  return context.createPattern(tile, "repeat");
})();

// Draws the repulsion shapes: see ReachItem in gui/qt/graph_page.py
function drawPushes(zoom) {
  context.lineWidth = 1 / zoom;
  for (const { circle, boxes, reach, contact, fixed } of positions.pushes) {
    const fill = fixed ? hatch : "#ffffff1c";
    if (circle) {
      const [x, y, radius] = circle;
      for (const [size, dash, colour] of [[radius + reach / 2, 4, "#ffffffc8"], [radius, 1.5, "#ffffff6e"]]) {
        context.beginPath();
        context.arc(x, y, size, 0, 2 * Math.PI);
        if (size !== radius) {
          context.fillStyle = fill;
          context.fill();
        }
        context.setLineDash([dash / zoom, dash / zoom]);
        context.strokeStyle = colour;
        context.stroke();
      }
      context.setLineDash([]);
    }
    const grown = boxes.map(([left, top, right, bottom]) => [left - contact / 2, top - contact / 2, right - left + contact, bottom - top + contact, contact / 2]);
    if (!circle) {
      const whole = new Path2D();
      for (const box of grown) whole.roundRect(...box);
      context.fillStyle = fill;
      context.fill(whole);
    }
    // Stroke the outline of the boxes' union: each box's outline, clipped to exclude the other boxes
    context.strokeStyle = "#ffc85ae6";
    grown.forEach((box, at) => {
      context.save();
      grown.forEach((other, place) => {
        if (place === at) return;
        const outside = new Path2D();
        outside.rect(-1e6, -1e6, 2e6, 2e6);
        outside.roundRect(...other);
        context.clip(outside, "evenodd");
      });
      context.beginPath();
      context.roundRect(...box);
      context.stroke();
      context.restore();
    });
  }
}

// A pushpin on a white disc, 20 across: see _paint_pin in gui/qt/graph_page.py
function drawPin(left, top) {
  const disc = (x, y, radius, fill, edge) => {
    context.beginPath();
    context.arc(left + x, top + y, radius, 0, 2 * Math.PI);
    context.fillStyle = fill;
    context.fill();
    if (!edge) return;
    context.lineWidth = 1;
    context.strokeStyle = edge;
    context.stroke();
  };
  disc(10, 10, 10, "#ffffffeb", "#222");
  context.lineWidth = 1.6;
  context.lineCap = "round";
  context.beginPath();
  context.moveTo(left + 9.2, top + 10.8);
  context.lineTo(left + 4, top + 16);
  context.stroke();
  context.lineCap = "butt";
  disc(12, 8, 4.8, "#e53935", "#7a1512");
  disc(11.8, 6.2, 1.4, "#ff8a80");
}

function drawRooms(readable) {
  // scale converts world units to pixels of a room's picture, which is scene.supertile pixels wide and drawn scene.thumb wide
  const half = scene.thumb / 2, scale = scene.supertile / scene.thumb;
  scene.rooms.forEach((room, number) => {
    const [cx, cy] = positions.rooms[number];
    // A plain room is the node of an entrance: a box in the pale colour, with no picture and no title
    const image = room.compact || room.hidden || room.plain ? null : picture(room.picture);
    const outline = new Path2D();
    for (const [left, top, right, bottom] of room.pieces) {
      const wide = right - left, tall = bottom - top;
      if (image) context.drawImage(image, (left + half) * scale, (top + half) * scale, wide * scale, tall * scale, cx + left, cy + top, wide, tall);
      else {
        context.fillStyle = room.compact || room.plain ? room.pale : room.hidden ? "#000" : "#444";
        context.fillRect(cx + left, cy + top, wide, tall);
      }
      outline.rect(cx + left, cy + top, wide, tall);
    }
    // An entrance's node shows the surroundings of its door outside. doorOutside is a world and a square of that
    // world's own picture, which is at the game's full size
    const world = room.doorOutside ? picture(scene.worldPictures[room.doorOutside[0]]) : null;
    if (world) {
      const [left, top, right, bottom] = room.pieces[0];
      const [, sourceLeft, sourceTop, sourceSide] = room.doorOutside;
      // Enlarged, it is drawn with hard edges: smoothed it blurs. Shrunk, it is smoothed with the browser's best
      // filter: the default one skips pixels when it shrinks a picture to under half its size
      context.imageSmoothingEnabled = (right - left) * cameras[shown].zoom * devicePixelRatio <= sourceSide;
      context.imageSmoothingQuality = "high";
      context.drawImage(world, sourceLeft, sourceTop, sourceSide, sourceSide, cx + left, cy + top, right - left, bottom - top);
      context.imageSmoothingEnabled = true;
      context.imageSmoothingQuality = "low";
    }
    const hasPlayer = positions.player && positions.player[2] === number;
    if (room.keptExpanded) {
      context.lineWidth = 6;
      context.strokeStyle = "#18c418";
      context.stroke(outline);
    }
    context.lineWidth = hasPlayer ? 4 : 2;
    context.strokeStyle = hasPlayer ? "#e60000" : room.colour;
    context.stroke(outline);
    if (room.hidden) drawText("?", cx, cy, 40, "#555", "center");
    if (room.pinned) drawPin(cx + room.pieces[0][2] - 23, cy + room.pieces[0][1] + 3);
  });
  if (!readable || !settings.labels) return;
  scene.rooms.forEach((room, number) => {
    const [cx, cy] = positions.rooms[number], [left, top, right] = room.pieces[0];
    context.font = "bold 11px system-ui, sans-serif";
    if (room.plain) return;
    if (room.compact) return drawText(shorten(room.title, right - left - 6), cx, cy, 11, "#111", "center");
    context.globalAlpha = 0.6;
    context.fillStyle = room.colour;
    context.fillRect(cx + left, cy + top, context.measureText(room.title).width + 7, 15);
    drawText(room.title, cx + left + 3, cy + top + 8, 11, "white");
    context.globalAlpha = 1;
  });
}

function drawLinks() {
  const isStrong = (link) => focusedRoom !== null && !link.interior && (link.a === focusedRoom || link.b === focusedRoom);
  // The links that touch the focused room are drawn last, so that they are on top of the others
  for (const link of [...scene.links.filter((link) => !isStrong(link)), ...scene.links.filter(isStrong)]) {
    const { path, arrow } = link, strong = isStrong(link);
    const colour = focusedRoom === null || link.interior || strong ? link.colour : scene.fadedLink;
    context.lineWidth = link.interior ? 1.5 : strong ? 4 : 3;
    context.strokeStyle = colour;
    context.setLineDash(link.dashed ? [7, 5] : []);
    context.stroke(path);
    if (arrow) {
      const [[x, y], [fromX, fromY]] = arrow, angle = Math.atan2(y - fromY, x - fromX);
      context.beginPath();
      context.moveTo(x, y);
      for (const side of [-0.4, 0.4]) context.lineTo(x - 16 * Math.cos(angle + side), y - 16 * Math.sin(angle + side));
      context.fillStyle = colour;
      context.fill();
    }
  }
  context.setLineDash([]);
}

// A dashed line from the first door of a link in progress to the mouse
function drawLinking() {
  if (!scene.linking || !mouse) return;
  const [cx, cy] = positions.rooms[scene.linking.room], [dx, dy] = scene.linking.from;
  context.lineWidth = 2;
  context.strokeStyle = scene.linkingColour;
  context.setLineDash([8, 4]);
  context.beginPath();
  context.moveTo(cx + dx, cy + dy);
  context.lineTo(...worldPoint(mouse));
  context.stroke();
  context.setLineDash([]);
}

function drawSquare(x, y, size, fill, edge, width) {
  context.fillStyle = fill;
  context.strokeStyle = edge;
  context.lineWidth = width;
  context.fillRect(x - size / 2, y - size / 2, size, size);
  context.strokeRect(x - size / 2, y - size / 2, size, size);
}

// Fills the polygon whose corners are given relative to (x, y), at a share of its size. Leaves its path current
function fillPolygon(corners, x, y, share, fill) {
  context.beginPath();
  for (const [cornerX, cornerY] of corners) context.lineTo(x + cornerX * share, y + cornerY * share);
  context.closePath();
  context.fillStyle = fill;
  context.fill();
}

// Whether the point (x, y) is in a polygon that has no dents, with both given relative to the same point
function inPolygon(corners, x, y) {
  const sides = corners.map(([ax, ay], number) => {
    const [bx, by] = corners[(number + 1) % corners.length];
    return (bx - ax) * (y - ay) - (by - ay) * (x - ax);
  });
  return sides.every((side) => side >= 0) || sides.every((side) => side <= 0);
}

// Draws the plate of a boss or of a kill room enemy, centred on (x, y)
function drawPlate(plate, x, y) {
  drawSquare(x, y, plate.size, plate.fill, plate.edge, 1);
  const image = plate.picture && picture(plate.picture);
  if (image) {
    const scale = (plate.size - 1.5) / Math.max(image.naturalWidth, image.naturalHeight);
    const wide = image.naturalWidth * scale, tall = image.naturalHeight * scale;
    context.globalAlpha = plate.pictureOpacity ?? 1;
    context.drawImage(image, x - wide / 2, y - tall / 2, wide, tall);
    context.globalAlpha = 1;
  }
  // "?" for an unset boss goes on the skull's corner. For an unset enemy it is drawn instead of a picture
  if (plate.unpicked) drawText("?", x + plate.size / 2 - 3, y - plate.size / 2 + 3.5, 7, "white", "center", 1.5);
  else if (plate.picture === null) drawText("?", x, y + 0.5, 7, "#111", "center");
}

function drawDoorsAndChecks() {
  context.imageSmoothingEnabled = false;
  scene.rooms.forEach((room, number) => {
    const [cx, cy] = positions.rooms[number];
    for (const check of room.checks) {
      drawSquare(cx + check.x, cy + check.y, scene.checkSize, check.fill, check.edge, 1.5);
      const image = check.picture && picture(check.picture);
      if (image) {
        const tall = check.pictureHeight, wide = tall * image.naturalWidth / image.naturalHeight;
        context.globalAlpha = check.pictureOpacity;
        context.drawImage(image, cx + check.x - wide / 2, cy + check.y - tall / 2, wide, tall);
        context.globalAlpha = 1;
      }
    }
    for (const plate of room.plates) drawPlate(plate, cx + plate.x, cy + plate.y);
    for (const door of room.doors) {
      const underMouse = door.name === hover.door;
      drawDot(cx + door.x, cy + door.y, door, underMouse ? scene.doorRadius + 2 : door.radius, underMouse ? 2.5 : door.outline);
    }
  });
}

// Draws a door's dot, or an entrance's marker on the overworld, centred on (x, y) and in the dot's colours
// Makes the outline of a dot the context's path
function traceDot(x, y, corners, radius) {
  context.beginPath();
  // A hole and where one lands have corners, given for a radius of 1. Any other dot is a circle
  if (corners.length) {
    for (const [cornerX, cornerY] of corners) context.lineTo(x + cornerX * radius, y + cornerY * radius);
    context.closePath();
  } else {
    context.arc(x, y, radius, 0, 2 * Math.PI);
  }
}

function drawDot(x, y, { fill, edge, corners }, radius, outline) {
  traceDot(x, y, corners, radius);
  context.fillStyle = fill;
  context.strokeStyle = edge;
  context.lineWidth = outline;
  context.fill();
  context.stroke();
}

function drawIcons(readable) {
  for (const icon of scene.icons) {
    const [cx, cy] = positions.rooms[icon.room], x = cx + icon.x, y = cy + icon.y;
    if (icon.markerHidden) {
      // An entrance whose node shows its door outside: only its name is drawn
    } else if (icon.corners.length && icon.lobby) {
      // A drop from outside: a triangle, with a smaller black one in it in place of a picture
      fillPolygon(icon.corners, x, y, 1, icon.assumed ? "black" : "white");
      context.strokeStyle = "#111";
      context.lineWidth = 2;
      context.stroke();
      if (icon.assumed) drawText("?", x, y - 1, 10, "white", "center");
      else fillPolygon(icon.corners, x, y, 0.65, "black");
    } else if (icon.corners.length) {
      // An annotation on a hole or on where one lands: the part of its picture that is in the door's triangle
      fillPolygon(icon.corners, x, y, 1, "white");
      context.strokeStyle = "white";
      context.lineWidth = 1;
      context.stroke();
      const image = icon.picture ? picture(icon.picture) : null;
      // The picture is centred between the triangle's flat side and its point
      const heights = icon.corners.map(([, cornerY]) => cornerY), middle = (Math.min(...heights) + Math.max(...heights)) / 2;
      context.save();
      context.clip();
      if (image) context.drawImage(image, x - 8, y + middle - 8, 16, 16);
      else drawText("?", x, y + middle, 15, "#111", "center");
      context.restore();
    } else {
      drawSquare(x, y, icon.lobby ? 20 : 18, icon.assumed ? "black" : "white", icon.lobby ? "#111" : "white", icon.lobby ? 2 : 1);
      const image = icon.assumed || !icon.picture ? null : picture(icon.picture);
      if (image) {
        if (icon.greyed) context.filter = "grayscale(1)";
        context.drawImage(image, x - 8, y - 8, 16, 16);
        context.filter = "none";
      } else drawText("?", x, y, 15, icon.assumed ? "white" : "#111", "center");
    }
    if (icon.lobby && readable) drawText(icon.lobby.replaceAll("_", " "), x, y + 23, 10, "white", "center", 3);
  }
  const size = scene.countSize;
  scene.rooms.forEach((room, number) => {
    const [cx, cy] = positions.rooms[number];
    for (const count of room.counts) {
      const image = picture(count.picture);
      if (image) context.drawImage(image, cx + count.x, cy + count.y, size, size);
      drawText(count.count, cx + count.x + size + 1, cy + count.y + size / 2, size, "white", "left", 1.2);
    }
  });
  context.imageSmoothingEnabled = true;
}

const playerHeads = {};
// encoded: 16x16 RGBA pixels, in base64
function playerHead(encoded) {
  if (!playerHeads[encoded]) {
    const pixels = Uint8ClampedArray.from(atob(encoded), (byte) => byte.charCodeAt(0));
    playerHeads[encoded] = element("canvas", { width: 16, height: 16 });
    playerHeads[encoded].getContext("2d").putImageData(new ImageData(pixels, 16), 0, 0);
  }
  return playerHeads[encoded];
}

// Draws the player's head sprite at [x, y], or a cross if there is no head to draw. Draws nothing if player is null.
// head: as playerHead takes it
function drawPlayer(player, head) {
  if (!player) return;
  const [x, y] = player;
  if (head) {
    context.imageSmoothingEnabled = false;
    context.drawImage(playerHead(head), x - 8, y - 8, 16, 16);
    context.imageSmoothingEnabled = true;
    return;
  }
  context.lineWidth = 3;
  context.strokeStyle = "#e60000";
  context.beginPath();
  context.moveTo(x - 6, y - 6);
  context.lineTo(x + 6, y + 6);
  context.moveTo(x + 6, y - 6);
  context.lineTo(x - 6, y + 6);
  context.stroke();
}

// Gives the canvas as many pixels as it covers on the screen, and fills it with one colour
function clearCanvas(background) {
  const wide = Math.round(canvas.clientWidth * devicePixelRatio), tall = Math.round(canvas.clientHeight * devicePixelRatio);
  if (canvas.width !== wide || canvas.height !== tall) {
    canvas.width = wide;
    canvas.height = tall;
  }
  context.setTransform(1, 0, 0, 1, 0, 0);
  context.fillStyle = background;
  context.fillRect(0, 0, canvas.width, canvas.height);
}

function draw() {
  const ratio = devicePixelRatio, width = canvas.clientWidth, height = canvas.clientHeight;
  const { x, y, zoom } = cameras[shown];
  clearCanvas(scene.background);
  context.setTransform(zoom * ratio, 0, 0, zoom * ratio, (width / 2 - x * zoom) * ratio, (height / 2 - y * zoom) * ratio);
  context.lineJoin = "round";
  const readable = zoom * 11 >= 5;
  drawPushes(zoom);
  drawRooms(readable);
  drawLinks();
  drawDoorsAndChecks();
  drawIcons(readable);
  drawPlayer(positions.player, scene.playerHead);
  drawLinking();
}

// ---------------------------------------------------------------- the overworld's map
// page.py's overworld_ methods supply what to draw and handle the clicks. Each takes overworldView(), as the map is
// drawn to fit the part of the canvas that no panel covers

// The fields of overworld.View (gui/Doors/overworld.py) in order: the canvas's size, the size of the settings panels'
// tabs over its top right corner, and the size of the items panel over its bottom right corner
function overworldView() {
  const panelTabs = [...$("panel-tabs").children], items = $("items");
  const tabsWidth = panelTabs.reduce((width, tab) => width + tab.offsetWidth, 0);
  return [canvas.clientWidth, canvas.clientHeight, tabsWidth, $("panel-tabs").offsetHeight, items.offsetWidth, items.offsetHeight];
}

// The picture of the overworld: a canvas with the picture of each world side by side, the light world on the left.
// They are put in one picture so that no line shows where they meet when it is drawn scaled. It is half the size of
// the worlds' pictures: the whole map is not drawn larger than that, and a canvas of their full size is larger than
// some browsers allow. worldPictures: the URL of each world's picture, which differ in an inverted seed. null until
// those have loaded
const OVERWORLD_REDUCTION = 2;
const bothWorldsByPictures = new Map(); // the URLs, joined -> the canvas made of them
function overworldPicture(worldPictures) {
  const made = bothWorldsByPictures.get(worldPictures.join());
  if (made) return made;
  const worlds = worldPictures.map((url) => picture(url));
  if (!worlds.every(Boolean)) return null;
  const bothWorlds = document.createElement("canvas");
  bothWorlds.width = worlds.reduce((width, world) => width + world.naturalWidth / OVERWORLD_REDUCTION, 0);
  bothWorlds.height = worlds[0].naturalHeight / OVERWORLD_REDUCTION;
  const reduced = bothWorlds.getContext("2d");
  reduced.imageSmoothingQuality = "high";
  let left = 0;
  for (const world of worlds) {
    const width = world.naturalWidth / OVERWORLD_REDUCTION;
    reduced.drawImage(world, left, 0, width, bothWorlds.height);
    left += width;
  }
  bothWorldsByPictures.set(worldPictures.join(), bothWorlds);
  return bothWorlds;
}

const overworldTiles = new WeakMap(); // overworldPicture's canvas -> a tile's place in it, joined -> the tile's canvas

// Draws overworld.fills_past_picture's fills (gui/Doors/overworld.py): the picture repeated where the canvas shows
// more than the picture. image: overworldPicture's, and [left, top, width]: where it is drawn, in picture pixels
function drawPastOverworldPicture(image, [left, top, width], fills) {
  const imagePixelsPerPicturePixel = image.width / width;
  const tiles = overworldTiles.get(image) ?? overworldTiles.set(image, new Map()).get(image);
  for (const { tile: placeOfTile, filled } of fills) {
    const [tileLeft, tileTop, tileWidth, tileHeight] = placeOfTile;
    let tile = tiles.get(placeOfTile.join());
    if (!tile) {
      tile = document.createElement("canvas");
      tile.width = tileWidth * imagePixelsPerPicturePixel;
      tile.height = tileHeight * imagePixelsPerPicturePixel;
      const inImage = [tileLeft - left, tileTop - top].map((length) => length * imagePixelsPerPicturePixel);
      tile.getContext("2d").drawImage(image, ...inImage, tile.width, tile.height, 0, 0, tile.width, tile.height);
      tiles.set(placeOfTile.join(), tile);
    }
    const pattern = context.createPattern(tile, "repeat");
    pattern.setTransform(new DOMMatrix().translate(tileLeft, tileTop).scale(1 / imagePixelsPerPicturePixel));
    context.fillStyle = pattern;
    context.fillRect(...filled);
  }
}

let mapTextFontAsked = false; // whether the font of the overworld's text has been asked for

// A picture on the overworld, on its circle if it has one
function drawMapIcon(icon) {
  if (icon.disc) drawDot(icon.x, icon.y, icon.disc, icon.disc.radius, icon.disc.outline);
  const item = picture(icon.picture);
  if (!item) return;
  // As large as fits in the square with the picture's own proportions
  const scale = icon.side / Math.max(item.width, item.height);
  context.drawImage(item, icon.x - item.width * scale / 2, icon.y - item.height * scale / 2, item.width * scale, item.height * scale);
}

// A line of text on the overworld, with an outline, centred on its x with its baseline on its y
function drawMapText(text) {
  context.textAlign = "center";
  context.textBaseline = "alphabetic";
  context.lineJoin = "round";
  context.lineWidth = 2;
  context.font = `bold ${text.height}px "${text.font}", monospace`;
  // The font's file is fetched when it is first asked for. Until it has come the text is in the browser's own
  // monospace font
  if (!mapTextFontAsked) {
    mapTextFontAsked = true;
    document.fonts.load(context.font).then(redraw);
  }
  context.strokeStyle = text.edge;
  context.fillStyle = text.colour;
  context.strokeText(text.text, text.x, text.y);
  context.fillText(text.text, text.x, text.y);
  context.textAlign = "start";
  context.lineJoin = "miter";
}

function drawOverworld() {
  const view = JSON.parse(ui.overworld_scene(...overworldView()));
  clearCanvas(view.background);
  // Everything is drawn in picture pixels, scaled to the fit
  const { scale, left, top } = view.fit, ratio = devicePixelRatio;
  context.setTransform(scale * ratio, 0, 0, scale * ratio, left * ratio, top * ratio);
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = "high"; // the picture has more pixels than a small window shows
  const image = overworldPicture(view.worldPictures);
  if (image) {
    // Before the picture, as each fill goes a little under it
    drawPastOverworldPicture(image, view.pictureWithBorder, view.fillsPastPicture);
    context.drawImage(image, ...view.pictureWithBorder);
  }
  const drawLineGroup = (group) => {
    // The group's lines in the colour of their edge, wider, and then all of them in their own colour on top: lines
    // that meet have no edge between them. Their chevrons are drawn over them
    context.lineCap = context.lineJoin = "round";
    for (const isEdge of [true, false]) {
      for (const line of group) {
        context.strokeStyle = isEdge ? line.edge : line.colour;
        context.lineWidth = isEdge ? line.edge_width : line.width;
        context.beginPath();
        context.moveTo(line.x, line.y);
        context.bezierCurveTo(line.control_x, line.control_y, line.other_control_x, line.other_control_y, line.other_x, line.other_y);
        context.stroke();
      }
    }
    for (const line of group) {
      context.strokeStyle = line.chevron_colour;
      context.lineWidth = line.chevron_width;
      context.beginPath();
      for (const [backCorner, point, otherBackCorner] of line.chevrons) {
        context.moveTo(...backCorner);
        context.lineTo(...point);
        context.lineTo(...otherBackCorner);
      }
      context.stroke();
    }
    context.lineCap = "butt";
    context.lineJoin = "miter";
  };
  // What the mouse is over is drawn after all the others, on top of them: the lines of the cave or dungeon that the
  // entrance under the mouse leads into, and then that entrance's marker
  for (const isUnderMouse of [false, true]) {
    const drawnNow = (drawn) => drawn.is_under_mouse === isUnderMouse;
    view.caveLineGroups.filter((group) => group[0].is_under_mouse === isUnderMouse).forEach(drawLineGroup);
    for (const check of view.checks.filter(drawnNow)) drawSquare(check.x, check.y, check.side, check.fill, check.edge, check.outline);
    for (const dot of view.dots.filter(drawnNow)) {
      // What a marker holds is drawn with it, so that a marker over it covers both
      drawDot(dot.x, dot.y, dot, dot.radius, dot.outline);
      dot.texts.forEach(drawMapText);
      if (!dot.icon) continue;
      // The icon is cut to the dot's shape, and the dot's outline is drawn again over it
      context.save();
      traceDot(dot.x, dot.y, dot.corners, dot.radius);
      context.clip();
      drawMapIcon(dot.icon);
      context.restore();
      traceDot(dot.x, dot.y, dot.corners, dot.radius);
      context.strokeStyle = dot.edge;
      context.lineWidth = dot.outline;
      context.stroke();
    }
    view.icons.filter(drawnNow).forEach(drawMapIcon);
  }
  view.counts.forEach(drawMapText);
  drawPlayer(view.player, view.playerHead);
  // What the entrance under the mouse leads to, on top of everything else
  const preview = view.interiorPreview;
  if (preview) {
    context.fillStyle = preview.fill;
    context.strokeStyle = preview.edge;
    context.lineWidth = preview.outline;
    context.fillRect(preview.left, preview.top, preview.width, preview.height);
    context.strokeRect(preview.left, preview.top, preview.width, preview.height);
    const room = preview.picture && picture(preview.picture);
    if (room) context.drawImage(room, preview.picture_left, preview.picture_top, preview.picture_width, preview.picture_height);
    [...preview.name_lines, ...preview.counts].forEach(drawMapText);
    preview.count_pictures.forEach(drawMapIcon);
  }
  $("hover").textContent = view.status;
}

// ---------------------------------------------------------------- the Caves tab
// page.py's caves_ methods supply what to draw, in CSS pixels, and handle the clicks. Each takes overworldView()

function drawCaves() {
  const view = JSON.parse(ui.caves_scene(...overworldView()));
  clearCanvas(view.background);
  context.setTransform(devicePixelRatio, 0, 0, devicePixelRatio, 0, 0);
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = "high";
  for (const box of view.boxes) {
    context.beginPath();
    context.roundRect(box.x, box.y, box.width, box.height, box.radius);
    context.fillStyle = box.fill;
    context.fill();
    context.strokeStyle = box.edge;
    context.lineWidth = box.outline;
    context.stroke();
  }
  for (const room of view.rooms) {
    const supertile = picture(room.picture);
    if (supertile) context.drawImage(supertile, ...room.part, room.x, room.y, room.width, room.height);
  }
  view.names.forEach(drawMapText);
  context.imageSmoothingEnabled = false;
  for (const check of view.checks) {
    drawSquare(check.x, check.y, check.side, check.fill, check.edge, check.outline);
    // Only a pot's or an enemy's square has a picture
    const image = check.picture && picture(check.picture);
    if (!image) continue;
    const tall = check.picture_height, wide = tall * image.naturalWidth / image.naturalHeight;
    context.globalAlpha = check.picture_opacity;
    context.drawImage(image, check.x - wide / 2, check.y - tall / 2, wide, tall);
    context.globalAlpha = 1;
  }
  for (const door of view.doors) drawDot(door.x, door.y, door.look, door.look.radius, door.look.outline);
  // Where the door under the mouse is on the overworld, on top of everything else. surroundings is a world and a
  // square of that world's own picture
  const preview = view.outsidePreview;
  if (preview) {
    context.fillStyle = preview.fill;
    context.strokeStyle = preview.edge;
    context.lineWidth = preview.outline;
    context.fillRect(preview.left, preview.top, preview.width, preview.height);
    context.strokeRect(preview.left, preview.top, preview.width, preview.height);
    const [worldNumber, sourceLeft, sourceTop, sourceSide] = preview.surroundings;
    const world = picture(view.worldPictures[worldNumber]);
    context.imageSmoothingEnabled = true;
    if (world) context.drawImage(world, sourceLeft, sourceTop, sourceSide, sourceSide, preview.picture_left, preview.picture_top, preview.picture_side, preview.picture_side);
    drawMapText(preview.name);
  }
  $("hover").textContent = view.status;
}

// ---------------------------------------------------------------- the mouse on the overworld's map and the Caves tab

// event: the pointer's, or null when the mouse has left the canvas
function fittedTabMouseMoved(event) {
  const moved = ui[`${fittedTab}_mouse_moved`], left = ui[`${fittedTab}_mouse_left`];
  const changed = event ? moved(event.offsetX, event.offsetY, ...overworldView()) : left();
  if (changed) redraw();
}

// The button that went down on one of the two and has not come up yet, as its MouseEvent.button. null if none
let fittedTabButtonDown = null;

async function fittedTabButtonReleased(event) {
  const clicked = fittedTabButtonDown === event.button;
  fittedTabButtonDown = null;
  if (!clicked) return;
  menuAt = [event.clientX, event.clientY];
  await ui[`${fittedTab}_click`](event.button, event.offsetX, event.offsetY, ...overworldView());
}

// ---------------------------------------------------------------- mouse

// Converts a point in CSS pixels from the canvas's top left corner to world coordinates
function worldPoint([left, top]) {
  const { x, y, zoom } = cameras[shown];
  return [(left - canvas.clientWidth / 2) / zoom + x, (top - canvas.clientHeight / 2) / zoom + y];
}

// The topmost thing at a canvas point: {text, room, and at most one of icon, door, plate, check and link}.
// icon and plate are objects from the scene. door and check are names. room and link are indexes into scene.rooms and
// scene.links. A hit on a count has tip, the text of its tooltip, and none of the five
function hitAt(point) {
  const [x, y] = worldPoint(point), { zoom } = cameras[shown];
  const icon = scene.icons.findLast((icon) => {
    const [cx, cy] = positions.rooms[icon.room];
    const fromIconX = x - cx - icon.x, fromIconY = y - cy - icon.y;
    if (icon.corners.length) return inPolygon(icon.corners, fromIconX, fromIconY);
    return Math.abs(fromIconX) < 11 && Math.abs(fromIconY) < 11;
  });
  if (icon) return { icon, room: icon.room, text: icon.text };

  // Doors and checks have a minimum hit radius in screen pixels, so they can be clicked when zoomed out
  let nearest = Infinity, doorHit = null;
  scene.rooms.forEach(({ doors }, number) => {
    const [cx, cy] = positions.rooms[number];
    for (const door of doors) {
      const distance = Math.hypot(cx + door.x - x, cy + door.y - y);
      if (distance < nearest && distance <= Math.max(door.radius, 6 / zoom) + 1) {
        nearest = distance;
        doorHit = { door: door.name, room: number, text: door.text };
      }
    }
  });
  if (doorHit) return doorHit;
  for (let number = scene.rooms.length - 1; number >= 0; number--) {
    const [cx, cy] = positions.rooms[number], { checks, plates, counts } = scene.rooms[number];
    const within = (thing, reach) => Math.abs(cx + thing.x - x) <= reach && Math.abs(cy + thing.y - y) <= reach;
    const plate = plates.find((plate) => within(plate, plate.size / 2));
    if (plate) return { plate, room: number, text: plate.text };
    const check = checks.find((check) => within(check, Math.max(scene.checkSize / 2, 5 / zoom)));
    if (check) return { check: check.name, room: number, text: check.text };
    const count = counts.find(({ x: left, y: top }) => x >= cx + left && x <= cx + left + scene.countSize * 3 && y >= cy + top && y <= cy + top + scene.countSize);
    if (count) return { room: number, text: count.text, tip: count.text };
  }

  const roomNumber = scene.rooms.findLastIndex(({ pieces }, number) => {
    const [cx, cy] = positions.rooms[number];
    return pieces.some(([left, top, right, bottom]) => x >= cx + left && x <= cx + right && y >= cy + top && y <= cy + bottom);
  });
  const room = roomNumber < 0 ? undefined : roomNumber;
  // The paths and the point are both in world coordinates, so test with the identity transform
  context.save();
  context.setTransform(1, 0, 0, 1, 0, 0);
  context.setLineDash([]);
  context.lineWidth = 9;
  const link = scene.links.findLastIndex((link) => context.isPointInStroke(link.path, x, y));
  context.restore();
  if (link >= 0) return { link, room, text: scene.links[link].text };
  return room === undefined ? { text: "" } : { room, text: scene.rooms[room].text };
}

// Serialises a hitAt result for page.py's Page._hit
const found = (hit) => JSON.stringify({
  icon: hit.icon?.door, door: hit.door, link: hit.link, boss: hit.plate?.boss, enemy: hit.plate?.enemy, check: hit.check, room: hit.room,
});

function updateHover() {
  hoverStale = false;
  hover = mouse ? hitAt(mouse) : { text: "" };
  // Hovering a link keeps the current focus, so the focus does not change as the mouse follows the link across rooms
  if (hover.link === undefined) focusedRoom = hover.room ?? null;
  $("hover").textContent = scene.linking ? `${scene.linking.text}   ${hover.text}` : hover.text;
  canvas.title = hover.tip ?? "";
}

function mouseMoved(point) {
  mouse = point;
  refresh();
  const before = [hover.door, focusedRoom];
  updateHover();
  if (scene.linking || before[0] !== hover.door || before[1] !== focusedRoom) redraw();
}

const ready = () => cameras[shown];

// gui/Doors/mouse.py decides what a click does. It is passed the hit computed at pointerdown, not at pointerup

canvas.onpointerdown = (event) => {
  if (fittedTab) fittedTabButtonDown = event.button;
  if (!ready() || press) return;
  if (event.button === 1) event.preventDefault(); // prevent middle-click autoscroll
  mouseMoved([event.offsetX, event.offsetY]);
  if (event.button === 0 && event.ctrlKey) return ui.ctrl_click(found(hover));
  canvas.setPointerCapture(event.pointerId);
  ui.press(found(hover));
  press = { pointer: event.pointerId, button: event.button, at: [event.clientX, event.clientY], moved: false };
};
// Only the pointer that started the press is tracked, so a second finger is ignored. A mouse's buttons share one pointer
const pressedBy = (event) => press?.pointer === event.pointerId;
canvas.onpointermove = (event) => {
  if (fittedTab) return fittedTabMouseMoved(event);
  if (!ready()) return;
  if (!press) return mouseMoved([event.offsetX, event.offsetY]);
  if (!pressedBy(event)) return;
  mouse = [event.offsetX, event.offsetY];
  const dx = event.clientX - press.at[0], dy = event.clientY - press.at[1], camera = cameras[shown];
  if (press.button !== 0 || (!press.moved && Math.hypot(dx, dy) < 4)) return;
  press.moved = true;
  press.at = [event.clientX, event.clientY];
  if (!ui.drag(dx / camera.zoom, dy / camera.zoom)) moveCamera(camera.x - dx / camera.zoom, camera.y - dy / camera.zoom, camera.zoom);
};
// With two buttons down, pointerup only fires when the last one is released. That ends the press, whichever button it is
canvas.onpointerup = async (event) => {
  if (fittedTab) return fittedTabButtonReleased(event);
  if (!pressedBy(event)) return;
  const clicked = !press.moved && event.button === press.button ? event.button : null;
  press = null;
  menuAt = [event.clientX, event.clientY];
  const picked = await ui.release(clicked, ...worldPoint([event.offsetX, event.offsetY]));
  if (picked === "Fit to window") fit();
  else if (picked === "Re-layout") relayout();
};
canvas.onpointercancel = async (event) => {
  if (!pressedBy(event)) return;
  press = null;
  await ui.release(null, 0, 0);
};
canvas.onpointerleave = () => {
  if (fittedTab) fittedTabMouseMoved(null);
  else if (ready() && !press) mouseMoved(null);
};
canvas.onwheel = (event) => {
  event.preventDefault();
  if (!ready()) return;
  // Zoom about the point under the mouse
  const camera = cameras[shown], [x, y] = worldPoint([event.offsetX, event.offsetY]);
  const [least, most] = contents.zoom;
  const zoom = Math.min(Math.max(camera.zoom * Math.exp(-event.deltaY / 600), least), most), scale = camera.zoom / zoom;
  moveCamera(x + (camera.x - x) * scale, y + (camera.y - y) * scale, zoom);
};
canvas.ondblclick = async (event) => {
  if (!ready()) return;
  mouseMoved([event.offsetX, event.offsetY]);
  await ui.double_click(found(hover), ...worldPoint(mouse));
};
new ResizeObserver(redraw).observe(canvas);

// ---------------------------------------------------------------- menus

// name: a dungeon's, the overworld's tab or the Caves tab
function showTab(name) {
  fittedTab = name === contents.overworld.tab ? "overworld" : name === contents.caves.tab ? "caves" : null;
  fittedTabButtonDown = null;
  shown = fittedTab ? null : name;
  dungeon = fittedTab ? null : tracker.maps.get(name);
  tracker.show(name);
  for (const tab of $("tabs").children) tab.classList.toggle("on", tab.dataset.name === name);
  // Clear the previous tab's hover text and tooltip. Drawing the new tab sets them again
  $("hover").textContent = canvas.title = "";
  page.mapChanged();
}

function openFile() {
  if (tracker) $("file").click();
}
$("file").onchange = async (event) => {
  const [file] = event.target.files;
  if (file) await tracker.open_text(await file.text(), file.name);
  event.target.value = ""; // reset, so that picking the same file again fires onchange
};
function saveFile() {
  if (!tracker) return;
  const link = element("a", { href: URL.createObjectURL(new Blob([tracker.tracker_file()])), download: "tracker.yaml" });
  link.click();
  URL.revokeObjectURL(link.href);
}

$("new").onclick = () => tracker?.new_map();
$("open").onclick = openFile;
$("save").onclick = saveFile;
$("autosave").onclick = () => tracker?.set_autosave($("autosave").ariaChecked !== "true");
addEventListener("keydown", (event) => {
  if (document.querySelector("dialog[open]")) return;
  // No Ctrl+N: browsers reserve it
  const shortcut = event.ctrlKey && !event.shiftKey && !event.altKey && { o: openFile, s: saveFile }[event.key.toLowerCase()];
  if (shortcut) {
    event.preventDefault();
    shortcut();
  } else if (event.key === "Escape") {
    dungeon?.cancel_link();
  }
});
addEventListener("pagehide", () => tracker?.save_now());

function relayout() {
  if (!shown) return; // the overworld's map has no layout
  const map = dungeon;
  showWaitCursor(() => map.relayout());
}

function setOption(name, value) {
  if (contents.slowOptions.includes(name)) return showWaitCursor(() => tracker.set_option(name, value));
  optionsToSet[name] = value;
  redraw();
}

const actions = {
  fit,
  relayout,
  tracking: (on) => tracker.set_tracking(on),
  device: (uri) => tracker.pick_device(uri),
};
// The Tracking panel's buttons call Tracker.press
const trackingButtons = () => Object.fromEntries(contents.trackingButtons.map((name) => [name, () => tracker.press(name)]));

function unpack(python, zip) {
  python.FS.writeFile("/tmp/python.zip", new Uint8Array(zip));
  python.runPython("import shutil; shutil.unpack_archive('/tmp/python.zip', '/home/pyodide')");
}

// Returns a snapshot of Python's memory, taken after importing preload.py. Making one takes most of the startup time, so
// it is cached in Cache Storage for the next visit. It is made again when the hash of python.zip, Pyodide's URL (which
// contains its version) or the user agent changes. Returns null if Cache Storage is unavailable: making a snapshot on
// every visit would be slower than starting without one.
async function pythonMemory(zip) {
  let cache, madeFrom;
  try {
    cache = await caches.open("DoorTracker");
    const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", zip)).join(".");
    madeFrom = `${hash} ${$("pyodide").src} ${navigator.userAgent}`;
    const kept = await cache.match("python-memory");
    if (kept?.headers.get("Made-From") === madeFrom) {
      const memory = new Uint8Array(await kept.arrayBuffer());
      // Pyodide does not validate a snapshot, and can hang on a truncated one
      if (memory.length === Number(kept.headers.get("Size"))) return memory;
    }
  } catch (error) {
    console.warn(error);
    return null;
  }
  const python = await loadPyodide({ _makeSnapshot: true });
  unpack(python, zip);
  python.runPython("import preload");
  const memory = python.makeMemorySnapshot();
  cache.put("python-memory", new Response(memory, { headers: { "Made-From": madeFrom, Size: memory.length } })).catch(console.warn);
  return memory;
}

// Loads Pyodide from a snapshot. Pyodide 314 does not grow the WebAssembly memory to fit the snapshot, so a snapshot
// larger than the initial memory fails to load. createPyodideModule grows the memory first to work around that
async function loadMemory(memory) {
  async function createPyodideModule(options) {
    const { default: create } = await import($("pyodide").src.replace("pyodide.js", "pyodide.asm.mjs"));
    const module = await create(options);
    module._malloc(memory.length); // grows the memory. Never freed: the snapshot overwrites the whole heap
    return module;
  }
  return loadPyodide({ _loadSnapshot: memory, createPyodideModule });
}

// Starts Python and returns the imported page module
async function importPage() {
  const zip = await (await fetch(`python.zip?${build}`)).arrayBuffer();
  try {
    const memory = await pythonMemory(zip);
    if (memory) {
      // A new Pyodide is loaded even if the snapshot was just made: the instance that made it cannot run the page
      const python = await loadMemory(memory);
      unpack(python, zip); // the snapshot does not include the file system
      return python.pyimport("page");
    }
  } catch (error) {
    console.warn("Starting without the saved memory:", error);
    await globalThis.caches?.delete("DoorTracker").catch(console.warn);
  }
  const python = await loadPyodide();
  unpack(python, zip);
  python.pyimport("preload");
  return python.pyimport("page");
}

// This page's build ID: see build.py. Empty in an index.html from before build IDs existed, which outOfDate reloads
const build = document.querySelector("meta[name=build]")?.content ?? "";

// Whether a newer build has been deployed. The browser can serve a cached index.html for 10 minutes after a deploy, while
// the files it has not cached come from the new build. The caller reloads to get the new index.html. Returns true at most
// once per build, so a page that is still old after the reload starts anyway
async function outOfDate() {
  try {
    const latest = (await (await fetch("build.txt", { cache: "no-store" })).text()).trim();
    if (latest === build || sessionStorage.getItem("reloaded for") === latest) return false;
    sessionStorage.setItem("reloaded for", latest);
    return true;
  } catch (error) {
    console.warn(error);
    return false;
  }
}

async function start() {
  const began = performance.now();
  const imported = importPage();
  if (await outOfDate()) {
    imported.catch(() => {}); // abandoned: the page is about to reload
    return location.reload();
  }
  ui = (await imported).Page();
  tracker = ui.tracker;
  contents = JSON.parse(ui.contents());
  settings = contents.settings;
  buildPanels(contents.panels, settings, setOption, { ...actions, ...trackingButtons() });
  buildItems(contents.items, {
    clickSlot: (number, step) => ui.click_slot(number, step),
    clickHearts: (step) => tracker.click_hearts(step),
    clickSmallKeys: (name, step) => tracker.click_small_keys(name, step),
    clickBigKey: (name, step) => tracker.click_big_key(name, step),
    toggle: () => tracker.set_option("show_items", !settings.show_items),
  });
  $("help").append(...Object.entries(contents.about).map(([title, html]) => {
    const item = element("button", { textContent: title, onclick: () => askQuestion(title, html, ["OK"], { isHtml: true }) });
    item.setAttribute("role", "menuitem");
    return item;
  }));
  const tabNames = [contents.overworld.tab, contents.caves.tab, ...contents.dungeons];
  $("tabs").append(...tabNames.map((name) => {
    const tab = element("button", { textContent: name.replaceAll("_", " "), onclick: () => showTab(name) });
    tab.dataset.name = name;
    return tab;
  }));
  showTab(tabNames.includes(settings.tab) ? settings.tab : tabNames[0]);
  ui.start();
  optionShown();
  console.log(`Started in ${Math.round(performance.now() - began)} ms`);
}

start().catch((error) => {
  console.error(error);
  $("status").textContent = `Failed to start: ${error.message.trim().split("\n").at(-1)}`;
});
