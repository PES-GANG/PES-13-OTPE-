# Changelog

## 0.0.50

- **Fixed: the Play button of the Commentary tab did not play anything.** `winsound` does not allow async playback
  from memory (it raises "Cannot play asynchronously from memory"), so the clip is now written to a temporary WAV
  that is deleted when the next clip starts or Stop is pressed.

## 0.0.49

- **Fixed: stolen kits of the Primera B (and any pack made with FL Mod Studio) came out as colour noise.** Those
  FTEX textures use pixel format 11, which is BC7 (1 byte per pixel, like DXT5, so the old size guess read it as
  DXT5). `ftex.py` now decodes BC7 through Pillow. Needs Pillow 10.2 or newer. Steal those teams' kits again.

## 0.0.48

- **Fixed: stolen squads could be lost while kits and emblems stayed.** Master League+ copies the EDIT.bin when it
  starts a match and puts that copy back when it closes. The OTPE now refuses to steal or save while that session is
  open, reads the EDIT.bin again if another program changed it, and asks before overwriting such a change.
- A failure in the league's name or logo no longer stops the squads from being saved.

## 0.0.47

- **New Commentary & Callnames tab (`commentary13.py`, `commentary_tab.py`)**:
  - Decodes all 3 PES 2013 commentary catalog tables from `dt0f.img` (`#3003..#3012` player callnames, `#3013..#3022` full 117-root commentator event & player/team special commentary tree, and `#3023..#3032` team callnames) across all installed `dt00_<lang>.img` audio archives.
  - Browse and search **92 match commentary event categories**, **14 player-specific commentator groups** (including dedicated goalkeeper lines), **11 team-specific commentator groups**, **2,636+ player callnames**, **321 team callnames**, and **all raw audio clips / free slots** (`unnamed_00001.adx..`).
  - Built-in pure-Python **CRI ADX ↔ WAV** decoder & encoder (no `ffmpeg` required): double-click or click **`Play`** for instant async audio preview, **`Export WAV...`** / **`Export ADX...`**, or **`Replace (WAV/ADX -> afs2fs)...`** to install custom commentary clips non-destructively into Kitserver `afs2fs`.
  - Built-in **`EDIT.bin` Player Callname assigner** (offset `112` `u32`, saved only when clicking Save).

## 0.0.46

- **Kits tab: local Photo-to-PES-2013 kit generator (`kitphoto.py`)**:
  - Added **`Football Kit Archive`** button (opens the selected club's search page in the browser), **`Paste photo (Ctrl+V)`** (converts a copied jersey image straight from the clipboard), **`From photo...`** (single image file), and **`Batch folder -> GDB...`** (matches an entire folder of club photos like `Cobreloa_home.png`, `Cobreloa_away.png`, `Cobreloa_gk.png` against `EDIT.bin` and installs `kit.png`, `numbers.png`, `font.png`, `config.txt`, and `map.txt` into `GDB\uni`).
  - Runs 100% locally (~0.5 s/kit, optional `rembg` GPU support if installed): adaptive background removal, torso/sleeve/collar segmentation, direct front UV projection (preserving real stripes, crest, and sponsors), automatic sponsor-free back synthesis, short/long sleeve rectification, and coordinated shorts/socks/collar/glyph colours.

## 0.0.45

- **Daily Updater: dedicated `Auto-link` and `Manual link...` button row** — separated the two linking buttons onto their own clear full-width row above `Copy AI Prompt` / `Import AI JSON...`, and persisted matched FotMob league names in `fotmob_links.json` so subsequent `Auto-link` runs keep league-aware disambiguation across sessions.

## 0.0.44

- **Daily Updater: fixed auto-linking & club list UI sync**:
  - Added a dedicated **`Auto-link`** button (next to `Link URL/ID...`) that auto-links checked/selected clubs in seconds (FotMob primary → Transfermarkt secondary) and updates each club's `[FotMob #...]` / `[TM #...]` badge **live in place** without jumping the scroll position or touching other rows.
  - Manual linking (`Link URL/ID...`) now updates **only that single row** in place (no full list reload, no scroll jump, no race condition with background workers).
  - Improved FotMob auto-matching: handles reversed suffixes (`CD Everton` → `Everton CD`), strips trailing city qualifiers (`San Luis de Quillota` → `San Luis`, `San Marcos de Arica` → `San Marcos`), uses sibling-club league context to avoid foreign homonyms (like English Everton or Scottish Rangers), and filters out Transfermarkt placeholder search rows (`-tm` / `---`).

## 0.0.43

- **Daily Updater: FotMob (primary) + Transfermarkt (secondary) with unified squad, lineup & ability pipeline**:
  - **FotMob is always queried first**; **Transfermarkt** is used automatically as secondary fallback when FotMob has no match, errors, or returns an incomplete squad (`< 11` players) — or when explicitly linked via **`Link FotMob / TM URL...`** (accepts FotMob URL/ID or Transfermarkt club URLs like `https://www.transfermarkt.com/.../verein/6536`).
  - Transfermarkt secondary scraper parses `/leistungsdaten/.../plus/1` (apps, goals, assists, cards, minutes), `/kader/.../plus/1` (real height, preferred foot, market value, official captain), and `/spielplandatum/.../plus/1` + recent match reports (cached 7 days) using the **exact same `Last XI` / `Avg 6 matches`, matchday bench (`subs`), and balanced 32-man squad pipeline** as FotMob.
  - Unified ability specialization for **both** FotMob and Transfermarkt: factors in goals, assists, height profile (tall physical/aerial vs compact agile), minutes/starts stamina, and captaincy leadership.

## 0.0.42

- **Daily Updater: balanced bench & reserve selection (slots 12–32)**:
  - Tracks real matchday bench appearances (`subs`) across the last 6 FotMob matches so actual matchday substitutes (including young forwards/wingers) are prioritized ahead of unused reserves.
  - Always puts the top backup GK in slot 12 (for the 7-man PES 2013 matchday bench) and caps total GKs in the 32-man squad at 3.
  - Distributes remaining youth/reserve slots round-robin across `DEF`, `MID`, and `FWD` favoring whichever line currently has the fewest players in the squad — preventing 4-GK / 4-CB / 0-FWD cutoffs when a FotMob squad has more than 32 players.

## 0.0.41

- **Daily Updater: realistic youth reserve ratings & playable role flags**:
  - Unrated, zero-value, zero-starts youth/reserve players now scale clearly below the club's first-team starter average (`-5` to `-7` key-level points depending on age 15–21, yielding ~56–60 OVR instead of 71–75 OVR) and GK ability scaling is aligned with outfield players.
  - When `Apply real formation, Starting XI & captain` is checked, the 1-bit playable position flag is also enabled for each Starting XI player's real tactical role (without modifying their 26 abilities when `update_stats` is off), preventing `-16` out-of-position OVR penalties for players who shifted position in real life.

## 0.0.40

- **Daily Updater: PES 2013 Overall Rating (OVR) preview for every player**:
  - Computes each player's PES 2013 positional OVR (`pes_overall()`, evaluated at their pitch role for the 11 starters and at their registered position for bench players, including out-of-position drops).
  - Shows **OVR** right above every starter's role badge on the **Tactical Pitch** (just like PES 2013, plus `XI Avg` in the top-right and colour highlighting for `>= 75` and `< 55`), on every row of the **Bench** list, and in a dedicated **`OVR`** column in the **Changes Table**.

## 0.0.39

- **Fixed Daily Updater stats estimation causing ~45 in-game OVR** (e.g., Joe Abrigo):
  - Fixed shifted ability indices in `_build_abilities()` (`17=Free kick`, `18=Swerve`, `19=Header`, `20=Jump`, `21=Teamwork`, `22=Technique`) so key positional stats like `Attack`, `Short pass`, and `Technique` are actually boosted for AMF/wingers/forwards.
  - Anchored `_estimate_ovr()` to the club's real PES 2013 key-ability level (top-8 abilities, floored at 74) and relative squad market value / FotMob `seasonRating` (now also harvested from `lastLineupStats.starters`), instead of raw 23-stat average (`eb.overall()`) or an absolute European €10M transfer-value curve that punished older/South American players.
  - Preserved existing playable position flags when `update_stats` is enabled on existing players.

## 0.0.38

- **Daily Updater: choose between `Last Starting XI (FotMob)` and `Average of last 6 matches (FotMob)`**:
  - New **Lineup** selector in Daily Updater (defaults to **Average of last 6 matches** to avoid single-match cup/league rotation with youth players).
  - Aggregates the last 6 finished FotMob matches (cached locally per match) to pick the most-used formation, most frequent captain, and the regular 11 starters slot-by-slot in their true positions.
  - Fixed FotMob numeric `positionId` decoding (`11..116`) and sorted bench players (slots 12–32) by recent starts, FotMob rating and transfer value so first-team regulars always appear ahead of unrated youth players.

## 0.0.37

- **Daily Updater: PES 2013-style Tactical Pitch preview in Dry Run** — shows the green striped pitch with all 11 starters plotted at their exact `(depth, across)` coordinates, colour-coded position badges (GK/DEF/MID/FWD), shirt numbers, captain armband `C`, formation label, bench/released list beside the pitch, and a club selector when previewing multiple clubs.

## 0.0.36

- **Fixed Daily Updater formations on the pitch**:
  - Corrected all PES 2013 formation role codes to match `doc 03` (`22=LMF`, `23=RMF`, `24/26/28=AMF`, left/center/right `CB`/`DMF`/`CMF`/`CF`).
  - Now writes all 10 `(depth, across)` pitch coordinates (`FORM_OFF + 4..24` across all 4 formation copies in `EDIT.bin`, and compact tactics in Libertadores) so players line up in their real formation instead of inheriting the previous formation's XY coordinates.

## 0.0.35

- **Daily Updater: clubs grouped and ordered by PES 2013 league** (with league headers and a league filter dropdown matching `EDIT.bin` leagues + Copa Libertadores, so you can select and update a whole league in one click).

## 0.0.34

- **New Daily Updater tab** (ported from [PES-GANG/pes6-daily-updater](https://github.com/PES-GANG/pes6-daily-updater) for PES 2013 `EDIT.bin` and Copa Libertadores databases):
  - **Live FotMob squads & lineups**: auto-matches PES 2013 clubs to FotMob (or link any club manually by FotMob URL/ID), fetches real-world squads, shirt numbers, ages, heights, nationalities, positions, ratings, captains, formations, and recent Starting XIs with a 12-hour local cache.
  - **AI Import fallback**: copy a ready-to-paste prompt for ChatGPT/Gemini/Claude (`Copy AI Prompt`) and import the JSON answer (`Import AI JSON...`, handling ` ```json ` fences and Spanish position codes) for smaller leagues.
  - **Dry-run preview & safe apply**: preview every kept player, transfer in, newly created player (using free-agent slots without touching national teams or other clubs), released player, formation, and Starting XI before applying to `EDIT.bin` (which writes only on Save with automatic `.bak` backup).

## 0.0.33

- **Face Maker: in-game mouth & eyelid pivot protection** — locks `KTMDL` vertices near rigged eye corners and lip seal during 3D shape fitting so PES 2013 in-game facial animations never pinch or pucker the mouth.
- **Face Maker: YCbCr chroma-spread skin transfer + crisp interior likeness** — matches both mean and chroma spread in YCbCr space to eliminate yellow eye rings and orange beard casts from warm indoor photos, keeps full interior opacity on brows/nose/cheeks/beard (feathering only the outer boundary), and adds gentle detail sharpening for waist-up portraits.

## 0.0.32

- **Face Maker: exact PES 2013 anatomical landmark heights** — calibrated mouth (`y = -0.014 m`), nose base (`+0.009 m`), eyebrows (`+0.068 m`), and forehead (`+0.105 m`) directly against real PES 2013 `KTMDL` heads so lips, moustache and brows align cleanly without shifting upward.
- **Face Maker: rounded forehead temples, symmetric brow warp, and white-balance skin matching** — expanded the 19-point contour polygon to include left/right forehead temples, enforced left/right vertical symmetry on eye/brow 3D shape warps, and upgraded `blend_skin` to multiplicative white-balance matching (default `65`) so warm indoor photos blend naturally into template heads.

## 0.0.31

- **Face Maker: 19-point draggable wireframe face mask** — replaces the 7 loose dots with a connected translucent wireframe mask over the portrait PNG (outer face contour, eyebrows, inner/outer eye corners, nose bridge/tip/base, upper/lower/corner lips, jaw and chin). Hover any dot to see its label without cluttering the face.
- **Whole-mask move & scale**: toggle **Move whole mask** (or `Shift+drag`) to drag the entire 19-point mask onto the face at once, and use **Mask - / Mask +** (or `Shift+wheel`) to scale it to match the head size before fine-tuning individual points.
- **Contour polygon masking**: projection now uses the exact 6-point outer contour polygon placed on the PNG so only pixels inside your face mask are baked onto the 3D head.

## 0.0.30

- **Face Maker: portrait zoom & pan** — mouse-wheel zoom (up to 10×), drag empty space to pan, auto-zoom to face on photo load, plus *Zoom to face* and *Reset zoom* buttons so even waist-up photos can be aligned with pixel precision.
- **Faces: faster 3D renderer (~8–12 FPS while dragging)** — cached pixel grids, vectorized triangle culling, and per-vertex Gouraud shading during interactive dragging/sculpting, with 2× anti-aliased studio quality on release.
- **Face Maker: live 3D Sculpt tab & seamless edge feathering** — new *3D Sculpt* tab with live sliders (*Face width*, *Face height / stretch*, *Jaw width*, *Nose size*, *Cheeks*) plus direct **Drag 3D head to sculpt (pull/stretch)** mode with *Undo* and *Reset sculpt* (works with or without a photo and saves directly into the PES 2013 `KTMDL` `.bin`). Added Gaussian UV alpha feathering to eliminate cheek/jaw seams.

## 0.0.29

- **Fixed dark polygon blotches in 3D head preview**: corrected triangle-strip alternating winding order when computing smooth normals for warped `KTMDL` meshes.
- **Fixed photo projection distortion on 3/4 and frontal portraits**: replaced the unconstrained 3D affine matrix with a rigid 3D weak-perspective camera (yaw/pitch/roll + uniform scale + damped 2D residual), added 3D + 2D face-oval masking and green/blue background rejection so jerseys and backgrounds never bleed onto the skin.
- **Fixed white Edit Mode hair in Face Maker**: `dt0d.img` grayscale Edit Mode hairs are now tinted with the player's actual RGB hair colour from `EDIT.bin`.

## 0.0.28

- Faces: removed the procedural stand-in eyes from the 3D head renderer.

## 0.0.27

- **Faces: Face Maker is now a dedicated tab inside Faces** (`Browse faces` | `Face Maker`).
- **Team & player picker in Face Maker**: choose any team from the active `EDIT.bin` and Copa Libertadores databases in the selected game folder, pick any player from its squad (showing `[GDB]`, `[Preset]` or `[Base]` face status), and their Player ID, Name, and current 3D head + hair template load automatically.

## 0.0.26

- **Faces: upgraded 3D studio renderer** — perspective camera, real KTMDL vertex normals, 3-point studio lighting (wrap diffuse + cool fill + rim + subtle specular), bilinear texture filtering, 2-pass smooth alpha-blended hair fringes, 2× supersampled anti-aliasing, and full 2-axis orbit (yaw/pitch) + scroll-wheel zoom + double-click reset.
- **Faces: 3D head shape fitting in Face Generator** — optional live **3D head shape fit** slider (0–100%) that warps the PES 2013 `KTMDL` near and far head meshes in place to match the photograph's proportions while protecting the neck socket and back of the scalp.
- **Faces: complete classification of unnamed game slots** — hides the 143 empty 2-item slots in `dt0d.img`, labels `dt0c.img #131` (build-face base), `dt0d.img #2546` (Edit Mode morph base), the 57 textured `dt0d.img` extra/NPC faces (`#2642`, `#2644–#2706`), and the unassigned/legacy Konami slots in `dt0c.img`.

## 0.0.25

- **Faces: all preset faces and hair are now named** (1,265+ across `EDIT.bin`, Data Pack 6.0 `dt0f.img`, and Copa Libertadores databases, up from 605). Fixed the high-nibble bitmask that previously excluded over half of the players, added `dt0f.img` faces (`#156`/`#157`) and `dt0d.img` Edit Mode hair pairing, plus a *Named faces/hairs only* filter.
- **Faces: PES 2013 Face Generator (from photo)** adapted from [AKralani/pes-2021-ai-face-generator](https://github.com/AKralani/pes-2021-ai-face-generator): project a portrait photo onto any PES 2013 template head (`KTMDL`), adjust skin-tone match, edge softness, brightness and warmth with live 3D preview, encode to native DXT1 DDS with mipmaps (`WE00` + `WESYS`), and save as `.bin` or install directly into Kitserver `GDB\faces` (`map.txt` backed up and updated).

## 0.0.24

- Faces: eyes with iris and pupil.
- Faces: the game's faces show their player's name (from the open EDIT.bin) and can be searched.

## 0.0.23

- Faces: the game's faces with a relief texture (4 parts) now open; the eyes are no longer covered.
- Faces: a game face brings its own hair, and hair from another source is no longer left on it.
- Faces: choose between the lists of faces and of hair.

## 0.0.22

- New Faces tab: 3D view of the faces and hair of kitserver (GDB\faces), of loose .bin files and of the game's own
  .img files (a scan lists them; which player owns each game face is not known yet).

## 0.0.21

- Removed the one-off *Fix stolen kits' numbers* button of 0.0.20: new stolen kits no longer need it.

## 0.0.20
- **Fixed: stolen kits had the Premier League badge in the numbers.** They were copied from kitserver's example kit
  (Arsenal). Each stolen kit now gets its own plain `numbers.png` and `font.png`, light or dark to suit the shirt.
- Kit maker: *Fix stolen kits' numbers* repairs the kits already stolen.

## 0.0.19
- **Fixed: emblems of unlicensed teams did not show in the game** (WE League, PES League, ...). Their emblem is
  `emblem_8080_<id>_f`; the OTPE added an `_r` one that the game never reads. Stealing the emblem again fixes it.
- **League stealer reads the PES 2013 leagues**: choose the one to replace (e.g. WE League) and every Football Life
  club gets one of its places; the league can be renamed.
- **League logo**: pick it from Football Life's competition logos or from a PNG (needs kitserver).

## 0.0.18
- *Load from kitserver (GDB)* no longer reads the game files by itself: when the team has nothing in the GDB it asks.
  The preview says where the shown kit comes from (kitserver folder, `.img` entry, PNG or new kit).

## 0.0.17
- **League stealer**: *Steal whole league...* in the Stealer tab steals every club of a Football Life league into the
  PES 2013 / Libertadores teams you choose (squads, names, emblems, kits), with a progress bar; the choices are
  remembered per league.

## 0.0.16
- **Fixed: kits of Libertadores teams did not load from the game files** (CD Palestino: "no kit of its own"). The
  empty entry the EDIT.bin has for the same team id was read instead of the Libertadores one.
- *Load from kitserver (GDB)* reads the game files when the team has no kit in the GDB.

## 0.0.15
- **Load from the game files (.img)**: the team's own home/away/goalkeeper kit is read from `dt0c.img` / `dt0f.img`
  (no kitserver GDB needed).
- **3D preview** of the whole kit (shirt, sleeves, collar, shorts, socks) with name and numbers; drag to turn it.

## 0.0.14
- **Kits tab: kit maker for kitserver 13.** Load a team's kit from the GDB or start a plain one, import/export the
  1024×512 PNG, and **Open in Blender**: a 3D player on the PES 2013 kit layout in Texture Paint; *Save to OTPE* sends
  the texture back.
- **Name and number maker**: any TrueType/OpenType font, fill and outline colours for the name and the back, front and
  shorts numbers (`font.png` 256×64, `numbers.png` 512×256, 8-bit); name curve, sizes and positions in `config.txt`.
- **Install in kitserver**: writes to the folder `map.txt` already gives the team (or `GDB\uni\OTPE\<team>_<id>`);
  replaced files are kept as `.bak-<date>`.

## 0.0.13
- **STEAL SQUAD saves by itself**: the EDIT.bin (first save keeps `EDIT.bin.bak-<date>`) and the Libertadores team are
  written right after stealing. *Save* stays to retry when saving fails (for example with the game open).

## 0.0.12
- **Copa Libertadores teams** are now in the PES 2013 team list (they are not in the EDIT.bin): *[Lib 2012]* and
  *[Lib 2013]* with Data Pack 6.0, *[Libertadores]* on 1.00. Squad, players, set-piece takers, name, emblem and kits
  can be stolen into them; **Save** writes them (kitserver, or inside the .img). New players take the records of the
  ones who leave.
- **Updated game (1.04 + Data Pack 6.0)**: `dt0f.img` is used (ProgramData download folder or `img`) for the
  Libertadores teams, the emblems (#2739) and the kit bases 256-383.
- **Emblems no longer rebuild the pack** (that stops the game from starting): only the bytes of the team's current
  emblem change, with fewer colours if needed. A team without an emblem in the game needs kitserver.
- **No `.img` is rebuilt or changes size any more**: kits that do not fit get fewer colours.
- Kitserver is offered by default only when it is attached to `pes2013.exe`.
- New dependency: `zopfli` (the Libertadores 2013 players entry has about 100 bytes of room with plain zlib).

## 0.0.11
- **Extract team (`.pes13team`)**: added an **Extract team (.pes13team)...** button in the Stealer tab that exports
  the selected Football Life team directly in PES 2013 Editor AIo's `.pes13team` format (`info.txt`, `names.bin`,
  `squad.bin`, `players/<i>.bin`, optional `tactics.bin`, `emblem.bin`, and converted `uni/` kits) so it can be
  imported into any `EDIT.bin` from PES 2013 Editor AIo (`Teams > Import team...`). Works with or without an `EDIT.bin`
  open.

## 0.0.10
- **Fixed crash on startup when editing `.img` files without kitserver**: PES 2013's CRI ADXF reader computes every AFS
  entry's offset by summing `ceil(size / 2048)` from entry 0 instead of reading the per-entry offsets. Writing a smaller
  entry size in `dt04.img #77` or `dt0c.img` kits shifted all following entries (crashing on `dt04.img #78`).
  `gamefiles.replace_entry` now keeps the slot's 2048-byte sector count (zero-padded) when the new entry fits in place,
  and rebuilds the `.img` sequentially when an entry grows past its slot.

## 0.0.9
- Before changing anything for the emblem/kits, the Stealer **asks whether the game uses kitserver 13**:
  - Yes: as before (emblem pack through afs2fs, kits in GDB\uni).
  - No: **straight into the game's files**: emblem in img\dt04.img #77; kits in img\dt0c.img 6358+2B (goalkeeper)
    and 6359+2B (home = texture 0, away = texture 1), B = the team's kit base (EDIT.bin, or dt04.img #35 when 256+).
    Teams without a kit base cannot get kits without kitserver (reported). Each changed AFS entry is written in its
    place when it fits, otherwise at the end of the .img; its original table line and bytes go to
    <game>\OTPE-backups\<img>\<entry>.bin; **Restore game files...** puts them all back.
- The top field is now the **PES 2013 folder** (the game folder; kitserver and GDB are found inside).

## 0.0.8
- The EDIT.bin edited-emblem option is marked experimental: in the game, a team pointing to edited emblem 1 (with
  the 0x200000 flag and the in-use byte) still showed the X. Use the game's emblem pack (default).

## 0.0.7
- Stolen emblems go by default **into the game's emblem pack** (dt04.img #77, and the patch's dt0f.img #2739 when it
  has one) through afs2fs, as `emblem_8080_<team id>_r` (128x128 8-bit like the game's): no 50-slot limit, and the
  team keeps pointing to its own id (an edited-emblem pointer and its flag are removed). The afs2fs file found in the
  kitserver's img.dir is updated (backup in kitserver\editor-backups\dt04.img); without one, the game's entry is the
  base. Rebuilding the game's dt04.img #76/#77 gives the same bytes. "As an edited emblem of the EDIT.bin" stays as an option.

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
