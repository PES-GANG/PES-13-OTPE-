# AGENTS.md — guide for AI agents and new maintainers

PES 13: OTPE = PES 6 Stealer + PES 6: OTPE, for PES 2013 PC. Python 3, PySide6, numpy, Pillow.

## Layout
| Path | What |
|---|---|
| `pes13otpe/editbin.py` | PES 2013 EDIT.bin: encryption (numpy LCG, CRC16/CRC32), players (228 B), team names, squads, tactics (formation roles, takers). |
| `pes13otpe/steal.py` | FL team -> PES 2013 team: plan (XI for the formation, numbers, matching), records for new players, conversion, apply. `Nations` learns the nationality numbers. |
| `pes13otpe/assets.py` | Stealer assets: FL emblem -> EDIT.bin edited emblem; FL kit (PES 2021 layout) -> PES 2013 kit.png (mapping in `T`) and install in GDB\\uni. |
| `pes13otpe/afs.py` | .img (AFS) entries, containers (byte-exact rebuild), WE00 textures, afs2fs roots/files; emblem packs (dt04 #77, dt0f #2739). |
| `pes13otpe/gamefiles.py` | Without kitserver: emblem/kits straight into img\\dt04.img / dt0c.img (CRI ADXF sector-safe in-place or sequential rebuild; OTPE-backups + restore). |
| `pes13otpe/teamio.py` | Export a Football Life team directly in PES 2013 Editor AIo's `.pes13team` zip format (`names.bin`, `squad.bin`, `players/<i>.bin`, `tactics.bin`, `emblem.bin`, `uni/`). |
| `pes13otpe/kit13.py` | PES 2013 kit texture: regions of the 1024×512 kit.png, UV test kit, 8-bit conversion. |
| `pes13otpe/gdb13.py` | Kitserver 13 `GDB/faces/map.txt` (comment lines by player id). |
| `pes13otpe/fl.py`, `fledit.py`, `cpk.py`, `ftex.py`, `flkits.py` | Football Life readers, copied from PES 6 Stealer (`flkits.py` = its `kits.py` without the PES 6 parts). Keep them in sync with the Stealer. |
| `pes13otpe/gui.py` | Window: Squads tab (working), Kits and Faces tabs (roadmap). |
| `tools/selftest.py` | Tests without game files (crypt vs reference, synthetic EDIT.bin, full steal, save/load). |

## Rules
- **Formats live in [pes-2013-conocimietnos](https://github.com/javierchileno33/pes-2013-conocimietnos)**: every
  new finding goes there (Spanish docs) in the same turn the code starts using it.
- Never write the EDIT.bin until the user presses Save; the first save keeps `EDIT.bin.bak-<date>`. Never rewrite `.img` files, except through `gamefiles.py` when the user says the game has no kitserver (always with its OTPE-backups).
- GDB `map.txt`: comment lines out, never delete; keep encoding/BOM; backup `map.txt.bak-<stamp>`.
- Never copy ids between records: player and team ids stay where they are (kitserver uses them).
- UI strings and docs of this repo in English. The maintainer writes in Spanish: answer him in Spanish. He does
  not want his desktop driven: give him step-by-step instructions.
- No game files (EDIT.bin, .img, .cpk, textures) in the repository.
- Every release adds 0.0.1 to `__version__` (`pes13otpe/__init__.py`) and gets a `CHANGELOG.md` section; pushing
  to `main` builds the exe. Start from the latest `main` (other agents push too) and push right after each delivery.
- Run `python tools/selftest.py` after any change.

## Open items
1. Check in the game: card mapping (doc 06 names are not confirmed), DEF/ATK awareness 1-3 thresholds, empty
   squad slot number (written as 0), national teams = ids 1..99 (`editbin.NATIONAL_MAX_ID`).
2. Kits: check stolen kits in the game (PES 2021 side of `assets.T` comes from PES 6 Stealer and was not checked there either); kit maker; numbers/font from FL's _back/_name textures.
3. Faces; FL option file players; whole league; `.pes13team` export.
