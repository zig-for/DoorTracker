# To do

- Add/delete region/room
- Door selector still really sucks from a usability. Need to chat about it.
- A button to hide unreachable checks/doors
- Show MM/HC/etc above the dungeons' entrances on the overworld
- Style the white background better
- Consider telling apart an entrance with something inside that can't be got to right now from one with things to do right away
- Insanity entrance shuffle: track where the door out of each interior leads, and have the logic and the cave lines go by it
- View: show out of logic
- Handle inverted mode
- Hand tracking with entrance shuffle and lobby shuffle: which entrance of a dungeon the player came out of is not known, only the dungeon ("Desert", not "Desert West")
- The dungeon walk (`GraphModel._walk`) and the overworld search (`overworld_reach.reached`) are the same search written twice. Share it, or at least track bunny in the dungeon walk's state as the overworld's does, in place of a separate bunny pass
