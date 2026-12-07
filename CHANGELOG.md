# Changelog

## 0.0.6
- Stolen emblems now show in the game (they showed the X): learned from an emblem made in the game's editor —
  the slots start at 5,380,840 (756 bytes earlier), the team gets flag 0x200000 in the u32 at 1456 of its names
  record, and the slot's in-use byte (after the 51 slots) is set. Slots marked in use by the game are not reused.

## 0.0.5
- Stolen kits: the collar (strip x 605-629) takes FL's collar colour instead of a per-channel median of the shirt
  (it came out skin-coloured on striped shirts); the captain armband is painted only where the game samples it
  (it left yellow lines on the shoulders); kit colours by most common colour.

## 0.0.4
- **Stealer** tab (was Squads): "Steal from" chooses SP Football Life 2027 (found by itself), another game folder or
  FL Mod Studio's tables; big **STEAL SQUAD** button.
- The Stealer also steals the **emblem** (FL emblem -> edited emblem of the EDIT.bin, 128x128) and the **kits**
  (FL kits converted to PES 2013 kit.png and installed in kitserver GDB\uni\OTPE\<team>, pa/pb/ga/gb, map.txt by team
  id; font.png/numbers.png/config.txt taken from a kit already in the GDB). Backups of map.txt and replaced folders.

## 0.0.3
- Kit map checked in the game with the UV test kit: torso/shorts wrap and sides, sleeves (x along the arm,
  right sleeve y 0-184, left y 184-372, shoulder at x~1024 and wrist at x=629 with long sleeves), back centre, both socks, and the **captain armband** box (x 0-85, y 0-100).
- UV test kit v2: armband boxes in orange/yellow.

## 0.0.2
- Kits tab: PES 2013 kit texture layout (`kit13.REGIONS`, measured on the game's Barcelona 2012-13 home kit) and a
  **UV test kit** (labelled checker per region) to calibrate the 3D mapping in the game.

## 0.0.1
- First version: PES 6 Stealer + PES 6: OTPE merged for PES 2013 PC.
- Squads tab: Football Life squads into the PES 2013 EDIT.bin (formation-aware XI, kept players keep face/hair/boots,
  new players on free agents' records, abilities/cards/positions converted, set-piece takers and captain, optional
  team rename, GDB faces map.txt lines of reused ids commented out).
- Nationality numbers learned from the EDIT.bin itself.
- Kits and Faces tabs: roadmap.
