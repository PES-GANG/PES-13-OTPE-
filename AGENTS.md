# AGENTS.md — guide for AI agents and new maintainers

PES 13: OTPE = PES 6 Stealer + PES 6: OTPE, for PES 2013 PC. Python 3, PySide6, numpy, Pillow.

## Layout
| Path | What |
|---|---|
| `pes13otpe/editbin.py` | PES 2013 EDIT.bin: encryption (numpy LCG, CRC16/CRC32), players (228 B), team names, squads, tactics (formation roles, takers). |
| `pes13otpe/steal.py` | FL team -> PES 2013 team: plan (XI for the formation, numbers, matching), records for new players, conversion, apply. `Nations` learns the nationality numbers. |
| `pes13otpe/pesleague.py` | PES 2013 leagues: teams (EDIT.bin u16 table at 5336492), names (196-byte records at 5331394), logos (dt04.img #45-#73, #71 = WE League). Emblem items are `_f` for unlicensed teams, `_r` for the rest. |
| `pes13otpe/league.py`, `league_dialog.py` | League stealer: team matching, players claimed per club, window. `gui.Main.steal_one` is shared with the single-team steal. |
| `pes13otpe/assets.py` | Stealer assets: FL emblem -> EDIT.bin edited emblem; FL kit (PES 2021 layout) -> PES 2013 kit.png (mapping in `T`) and install in GDB\\uni. |
| `pes13otpe/afs.py` | .img (AFS) entries, containers (byte-exact rebuild), WE00 textures, afs2fs roots/files; emblem packs (dt04 #77, dt0f #2739). |
| `pes13otpe/gamefiles.py` | Without kitserver: emblem/kits in place in dt04 / dt0c / dt0f (never rebuilt; OTPE-backups + restore). |
| `pes13otpe/libertadores.py` | Copa Libertadores databases (`dt04.img` or Data Pack 6.0 `dt0f.img`) with EditBin's methods; saved after stealing. |
| `pes13otpe/teamio.py` | Export a Football Life team directly in PES 2013 Editor AIo's `.pes13team` zip format (`names.bin`, `squad.bin`, `players/<i>.bin`, `tactics.bin`, `emblem.bin`, `uni/`). |
| `pes13otpe/kit13.py` | PES 2013 kit texture: regions of the 1024×512 kit.png, UV test kit, 8-bit conversion. |
| `pes13otpe/kitmaker.py` | Kit maker logic: `numbers.png` / `font.png` layouts (measured on the GDB's Arsenal kit), `config.txt`, install in GDB\\uni, back preview. |
| `pes13otpe/kitphoto.py` | Local photo-to-PES-2013 kit generator (background removal, torso/sleeve/collar UV projection, sponsor-free back synthesis, Football Kit Archive URL helper, and batch folder installer). |
| `pes13otpe/kits_tab.py` | Kits tab (Qt). |
| `pes13otpe/kitmesh.py`, `kit3d.py` | The 3D shape of the kit (shared with Blender) and its numpy renderer for the preview. |
| `pes13otpe/blender_studio.py`, `blender_addon.py` | Blender launcher and the script run inside Blender (3D kit on the `kit13` layout; sleeve and sock orientation are assumed). |
| `pes13otpe/gdb13.py` | Kitserver 13 `GDB/faces/map.txt` (read, comment out, install/update by player id). |
| `pes13otpe/faces13.py`, `faces_tab.py` | PES 2013 face/hair `.bin` (`KTMDL` + `WE00` DDS) reader, 3D preview, full naming across `EDIT.bin` + `dt0f`/`dt04`, and Faces tab. |
| `pes13otpe/facemaker13.py`, `facemaker_dialog.py` | Photo-to-PES-2013 Face Generator (adapted from AKralani/pes-2021-ai-face-generator): 19-pt wireframe mask, 3D projection UV baker, YCbCr skin matching, 3D sculpt, DXT1 DDS encoder, `WESYS` repacker, and GDB installer. |
| `pes13otpe/daily_sources.py`, `daily_updater.py`, `daily_tab.py` | Daily Updater tab (ported from PES-GANG/pes6-daily-updater): FotMob primary + Transfermarkt secondary live squad/lineup scraper, AI JSON prompt/import, tactical pitch & OVR dry-run preview, balanced bench, and PES 2013 `EDIT.bin`/Libertadores updater. |
| `pes13otpe/commentary13.py`, `commentary_tab.py` | Commentary & Callnames tab: `dt0f.img #3003..#3032` parser (117-root commentator event tree + player/team callnames), pure-Python CRI ADX ↔ WAV codec & Windows playback, non-destructive `afs2fs` clip replacement, and `EDIT.bin` offset 112 callname assigner. |
| `pes13otpe/fl.py`, `fledit.py`, `cpk.py`, `ftex.py`, `flkits.py` | Football Life readers, copied from PES 6 Stealer (`flkits.py` = its `kits.py` without the PES 6 parts). Keep them in sync with the Stealer. |
| `pes13otpe/gui.py` | Window: Squads tab, Kits tab, Faces tab (roadmap). |
| `tools/selftest.py` | Tests without game files (crypt vs reference, synthetic EDIT.bin, full steal, save/load). |

## Rules
- **Formats live in [pes-2013-conocimietnos](https://github.com/javierchileno33/pes-2013-conocimietnos)**: every
  new finding goes there (Spanish docs) in the same turn the code starts using it.
- STEAL SQUAD saves by itself (the maintainer asked for it); nothing else writes the EDIT.bin without Save; the first save keeps `EDIT.bin.bak-<date>`. Write into `.img` files only through `gamefiles.py`, when the game has no kitserver: entries never move, no file changes size, emblem packs are never rebuilt (always with OTPE-backups).
- GDB `map.txt`: comment lines out, never delete; keep encoding/BOM; backup `map.txt.bak-<stamp>`.
- Never copy ids between records: player and team ids stay where they are (kitserver uses them).
- UI strings and docs of this repo in English. The maintainer writes in Spanish: answer him in Spanish. He does
  not want his desktop driven: give him step-by-step instructions.
- No game files (EDIT.bin, .img, .cpk, textures) in the repository.
- Every release adds 0.0.1 to `__version__` (`pes13otpe/__init__.py`) and gets a `CHANGELOG.md` section; pushing
  to `main` builds the exe. Start from the latest `main` (other agents push too) and push right after each delivery.
- Run `python tools/selftest.py` after any change.

## Open items
0. Check in the game: a squad stolen into a Libertadores team (0.0.12, tested only on copies of the files).
1. Check in the game: card mapping (doc 06 names are not confirmed), DEF/ATK awareness 1-3 thresholds, empty
   squad slot number (written as 0), national teams = ids 1..99 (`editbin.NATIONAL_MAX_ID`).
2. Kits: check stolen kits in the game (PES 2021 side of `assets.T` comes from PES 6 Stealer and was not checked there either); check the kit maker's numbers/letters and the Blender model in the game; numbers/font from FL's _back/_name textures.
2b. Upload doc "kit maker layouts" (docs/kit-maker.md) to pes-2013-conocimietnos.
3. Faces; FL option file players; whole league; `.pes13team` export.
