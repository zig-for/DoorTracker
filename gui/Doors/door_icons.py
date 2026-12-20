"""The icons a door of a dungeon's map or an entrance of the overworld's map can be marked with."""

from data.doors_sprite_data import CHICKEN

# The icon names in each row of the door icon picker. "Slash Door" is not offered: Fighter Sword marks a slash door.
# Nor is "Drop", which made a door an entrance fallen into: a drop from outside is one of ways_in's, by its name
ICON_ROWS = (
    ("Bomb Door", "Dash Door", "Trap Door", "Skull", "Checkmark", "Crossmark", "Peg Switch", "Blue Peg", "Orange Peg", CHICKEN),
    ("Bow", "Blue Boomerang", "Red Boomerang", "Hookshot", "Bombs", "Mushroom", "Magic Powder", "Fire Rod", "Ice Rod", "Lamp"),
    ("Bombos", "Ether", "Quake", "Hammer", "Shovel", "Ocarina", "Bug Catching Net", "Book of Mudora", "Bottle", "Magic Mirror"),
    ("Cane of Somaria", "Cane of Byrna", "Cape", "Pegasus Boots", "Power Glove", "Titans Mitts", "Flippers", "Moon Pearl", "Key Door", "Big Key Door"),
    ("Fighter Sword", "Master Sword", "Tempered Sword", "Golden Sword", "Blue Shield", "Red Shield", "Mirror Shield", "Green Mail", "Blue Mail", "Red Mail"),
    ("Magic Upgrade (1/2)", "Magic Upgrade (1/4)", "Mirror Scroll"),
)
