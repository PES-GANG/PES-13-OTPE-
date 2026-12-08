# PES 13: OTPE (Off The Pitch Editor)

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/javierchileno33)

Off-the-pitch editor for **Pro Evolution Soccer 2013 (PC)**. It brings together two PES 6 tools by the same
author, made compatible with PES 2013:
- **[PES 6 Stealer](https://github.com/javierchileno33/PES-6-Stealer)**: squads (and later kits) from SP Football
  Life 2026/2027 (PES 2021 based).
- **[PES 6: OTPE](https://github.com/javierchileno33/PES-6-EDITOR-OFF-THE-FIELD-EDITOR)**: kit studio and
  other off-the-pitch assets.

## Features (0.0.21)
### Stealer tab — Football Life → EDIT.bin (squad, emblem, kits)
1. **Open...** your `EDIT.bin` (`Documents\KONAMI\Pro Evolution Soccer 2013\save`, or the patch's folder, e.g. `PesJP`).
2. **Steal from**: *SP Football Life 2027* (its folder is found by itself), another game folder, or FL Mod Studio's
   unpacked tables (`common\etc\pesdb`; emblems and kits still need the game folder).
3. The **PES 2013 folder** (the game folder). When you steal, the program asks whether the game uses kitserver 13.
   Without kitserver, emblem and kits go straight into `img\dt04.img` / `img\dt0c.img` (backups in `OTPE-backups`,
   *Restore game files...* puts them back). With kitserver: stolen kits go to `GDB\uni\OTPE\<team>` (`pa`, `pb`, `ga`, `gb`) and
   `uni\map.txt` points the team id to them; old face/hair lines of reused player ids are commented out (backups made).
4. Choose the FL team on the left and the PES 2013 team on the right (same name is selected by itself), check the
   plan, choose *Steal the emblem* / *Steal the kits*, press **STEAL SQUAD**: it saves by itself (the first save keeps `EDIT.bin.bak-<date>`).

What it does:
- The starting eleven is chosen for the PES 2013 team's own formation (formation copy 1 of the tactics record).
- Players already in the EDIT.bin are kept (matched by name, age, nationality, position, number...): they keep
  their **id, face, hair and boots**, and leave their old club (national teams are not touched).
- New players take the records of free agents (in no squad): copies of a squad player first, then the weakest.
- Abilities (26), cards (P/S), positions, foot, side, weak foot, form, injury, age, height, weight and
  nationality are converted from PES 2021 values (approximate). Set-piece takers and captain are set in the XI.
- **Emblem**: FL's emblem becomes an edited emblem of the EDIT.bin (one of its 50 slots of 128×128).
- **Kits**: FL's home/away/goalkeeper kits are converted to the PES 2013 kit layout confirmed in the game (doc 18) and
  installed with kitserver 13 (it needs a kit already in the GDB to copy `font.png`, `numbers.png` and `config.txt`).
- PES 2013's nationality list is not documented, so it is **learned from the EDIT.bin** (national team squads and
  players with the same name in both games).

**PES 2013 league** (in that window): choose the league to replace and the clubs are placed on its teams; you can
rename it and give it a logo (from Football Life or a PNG, through kitserver).

**Steal whole league** (button under the Football Life list): pick an FL league and which PES 2013 team each club
replaces; only sure name matches are filled in. Players claimed by one club of the league are not taken or reused by
another. The EDIT.bin is saved at the end; a team that fails is left as it was.

### Copa Libertadores and the updated game (0.0.12)
- The Libertadores teams are listed after the EDIT.bin teams (*[Lib 2012]*, *[Lib 2013]* with Data Pack 6.0).
  Choose the PES 2013 folder at the top to see them. Their data is in the game's `.img` files; it is saved right after stealing.
- Without kitserver nothing in an `.img` moves or grows: emblems and kits are fitted into their current space.
- A team renamed in the Libertadores also changes its name copies in the EDIT.bin (that is what the game shows).
  *Restore game files...* restores the `.img` files, not the EDIT.bin (use its `.bak-<date>` copy).

### Kits tab — kit maker for kitserver 13
1. Choose the PES 2013 folder, the team (or its id) and the kit (home, away, goalkeepers).
2. *Load from kitserver (GDB)*, *Load from the game files (.img)*, *New plain kit* or *Import PNG*; **Open in Blender** (Blender 4/5) to paint it on a
   3D player and press *Save to OTPE*.
3. Choose the font and colours of the name and numbers, their sizes and positions.
4. **Install in kitserver** and restart the game.

The window shows the whole kit in 3D (drag to turn). The 3D shape and the name/number placement are approximations of the game's; *Save UV test kit* is still there to check where
each texture spot lands.

### Roadmap
- **Faces**: PES 2013 face/hair `.bin` for kitserver `fserv`.
- FL's option file (`EDIT00000000`, edited players), `.pes13team` export for PES-13-EDITOR.

## Run from source
```powershell
pip install -r requirements.txt
python run_otpe13.py
```
Checks (no game files needed): `python tools/selftest.py`.

## Releases
Every push to `main` builds `PES13.OTPE.<version>.exe` on Windows when that version has no release yet
(`.github/workflows/release.yml`). Each version adds 0.0.1.

## Credits and licence
- GPL v3 (the Football Life readers and the squad logic come from PES 6 Stealer, GPL v3).
- FL's player record and tables were learned from **FL Mod Studio** (Matozanato and the FL Mod Studio team).
- PES 2013 save encryption and EDIT.bin layout: see pes-2013-conocimietnos (learned with the PES 2013 Ultimate
  Editor's help and checked against the data).
- An AI (Claude, by Anthropic) wrote it together with javierchileno33.
