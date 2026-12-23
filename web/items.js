// The items panel, over the bottom right corner of the map. Its contents come from gui/Doors/items.py, as on the desktop.

const itemCells = { slots: [], hearts: null, crystalGoals: {}, smallKeys: {}, bigKeys: {} };
const shownSlots = []; // the JSON of each slot as last shown

function buildItems({ places, heartsPlace, crystalGoals, crystalGoalPicture, dungeons }, { clickSlot, clickHearts, clickCrystalGoal, clickSmallKeys, clickBigKey, toggle }) {
  // The click handlers take a step as their last argument: 1 for a click, -1 for a right click
  const cell = (clicked, properties = {}) => element("button", { onclick: () => clicked(1), oncontextmenu: () => clicked(-1), ...properties });
  const inGrid = (made, [row, column]) => {
    made.className = "cell";
    made.style.gridArea = `${row + 1} / ${column + 1}`;
    return made;
  };
  // A picture with a number written on it, which showHeld sets, and a label along its top
  const numbered = (clicked, place, picture, label = "") => {
    const made = inGrid(cell(clicked), place);
    made.append(element("img", { src: encodeURI(picture), alt: "" }), element("span", { className: "label", textContent: label }), element("span", { className: "number" }));
    return made;
  };
  itemCells.slots = places.map((place, number) => inGrid(cell((step) => clickSlot(number, step)), place));
  itemCells.hearts = numbered(clickHearts, heartsPlace, "items/Heart Container.png");
  for (const [goal, { place, label }] of Object.entries(crystalGoals)) {
    itemCells.crystalGoals[goal] = numbered((step) => clickCrystalGoal(goal, step), place, crystalGoalPicture, label);
  }
  const keys = Object.entries(dungeons).map(([dungeon, short]) => {
    const title = dungeon.replaceAll("_", " ");
    itemCells.smallKeys[dungeon] = cell((step) => clickSmallKeys(dungeon, step), { title });
    itemCells.bigKeys[dungeon] = cell((step) => clickBigKey(dungeon, step), { title });
    itemCells.bigKeys[dungeon].append(element("img", { src: "items/Big%20Key.png", alt: `${title} big key` }));
    return element("div", {}, element("span", { textContent: short, title }), itemCells.smallKeys[dungeon], itemCells.bigKeys[dungeon]);
  });
  $("items-body").append(
    element("div", { className: "item-grid" }, ...itemCells.slots, itemCells.hearts, ...Object.values(itemCells.crystalGoals)),
    element("div", { className: "keys" }, ...keys),
  );
  $("items-tab").onclick = toggle;
  $("items").hidden = false;
}

function showItemsOpen(isOpen) {
  $("items-body").hidden = !isOpen;
  $("items-tab").ariaExpanded = String(isOpen);
}

// held: the result of page.py's held()
function showHeld(held) {
  const picture = (path) => element("img", { src: encodeURI(path), alt: "" });
  held.slots.forEach((slot, number) => {
    // Skip unchanged slots: replacing the img elements would load the pictures again
    if (JSON.stringify(slot) === shownSlots[number]) return;
    shownSlots[number] = JSON.stringify(slot);
    const { pictures, smooth, lit, countPicture, tip, hidden } = slot, cell = itemCells.slots[number];
    cell.replaceChildren(...pictures.map(picture), ...(countPicture ? [Object.assign(picture(countPicture), { className: "count" })] : []));
    cell.classList.toggle("two", pictures.length === 2);
    cell.classList.toggle("smooth", smooth);
    cell.classList.toggle("unlit", !lit);
    cell.title = cell.ariaLabel = tip;
    cell.hidden = hidden;
  });
  const showNumbered = (cell, number, tip) => {
    cell.lastChild.textContent = number;
    cell.title = cell.ariaLabel = tip;
  };
  showNumbered(itemCells.hearts, held.hearts, `${held.hearts} hearts`);
  for (const [goal, [number, tip]] of Object.entries(held.crystalGoals)) showNumbered(itemCells.crystalGoals[goal], number, tip);
  for (const [dungeon, count] of Object.entries(held.smallKeys)) {
    itemCells.smallKeys[dungeon].textContent = count;
    itemCells.smallKeys[dungeon].classList.toggle("none", !count);
  }
  for (const [dungeon, isHeld] of Object.entries(held.bigKeys)) itemCells.bigKeys[dungeon].classList.toggle("unlit", !isHeld);
}
