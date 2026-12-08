"""Kits of Football Life: which texture each team uses and the texture itself, from the game's .cpk files.

A team's kits are described by common/character0/model/character/uniform/team/<id>/<id>_DEF_<kit>[_realUni].bin
(kits 1st, 2nd, 3rd, GK1st; ACL_ files are for continental cups). In the 120-byte "realUni" files the texture
names are 16-byte strings at 40 (kit), 56 (_back: back numbers), 72 (_chest: front numbers), 88 (_leg: shorts
numbers), 104 (_name: letters of the name); the texture itself is
Asset/model/character/uniform/texture/#windx11/<name>.ftex (2048x2048, PES 2021 layout: it is what kit
converters such as PES Master's take).

Files are looked up like the game does: loose files of the Sider livecpk folders first (sider.ini, in order),
then download/data_s*.cpk (newest first), download/*.cpk, and Data/dt*.cpk (highest first).
"""

import io
import json
import os
import re
import unicodedata

from . import cpk
from . import ftex

TEAM_DIR = "common/character0/model/character/uniform/team/"
TEX_DIR = "Asset/model/character/uniform/texture/#windx11/"
KINDS = (("1st", "Home"), ("2nd", "Away"), ("3rd", "Third"), ("GK1st", "Goalkeeper"), ("GK2nd", "Goalkeeper 2"))


def mod_studio_game():
    """The FL folder FL Mod Studio uses (its settings.json), or None."""
    app = os.environ.get("APPDATA")
    if not app:
        return None
    try:
        with open(os.path.join(app, "FL26ModStudio", "settings.json"), encoding="utf-8") as f:
            g = json.load(f).get("game")
        return g if g and os.path.isdir(g) else None
    except (OSError, ValueError):
        return None


def _steam_libraries():
    """Steam library roots from libraryfolders.vdf plus common Steam paths."""
    roots = []
    for base in (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"):
        if os.path.isdir(base):
            roots.append(base)
        vdf = os.path.join(base, "steamapps", "libraryfolders.vdf")
        if os.path.isfile(vdf):
            try:
                with open(vdf, encoding="utf-8", errors="replace") as f:
                    for m in re.finditer(r'"path"\s+"([^"]+)"', f.read()):
                        p = m.group(1).replace("\\\\", "\\")
                        if os.path.isdir(p) and p not in roots:
                            roots.append(p)
            except OSError:
                pass
    for drive in ("C", "D", "E", "F"):
        for sub in ("SteamLibrary", "Steam"):
            p = "%s:\\%s" % (drive, sub)
            if os.path.isdir(p) and p not in roots:
                roots.append(p)
    return roots


def default_game(source="fl2027"):
    """Default game folder for 'fl2027' or 'pes2021', or None if not found."""
    if source == "pes2021":
        for lib in _steam_libraries():
            p = os.path.join(lib, "steamapps", "common", "eFootball PES 2021")
            if is_game(p):
                return p
        return None
    g = mod_studio_game()
    if g and is_game(g):
        return g
    for drive in ("D", "C", "E", "F"):
        for name in ("SP Football Life 2027", "SP Football Life 2026"):
            p = "%s:\\%s" % (drive, name)
            if is_game(p):
                return p
    return None


def is_game(folder):
    return bool(folder) and os.path.isdir(os.path.join(folder, "Data")) and any(
        n.lower().endswith(".exe") for n in os.listdir(folder))


def sider_dir(game):
    """Sider directory inside game (SiderAddons, sider, or game root with sider.ini), or None."""
    if not game or not os.path.isdir(game):
        return None
    for sub in ("SiderAddons", "sider", ""):
        sa = os.path.join(game, sub) if sub else game
        if os.path.isfile(os.path.join(sa, "sider.ini")):
            return sa
    return None


def sider_roots(game):
    """Loose-file folders of Sider (cpk.root lines of sider.ini), in priority order.

    If PES21EditorAIo is registered, it is promoted to the front so edits saved by
    PES 2021 Editor AIo always override FL Mod Studio worlds and base CPKs.
    """
    roots = []
    sa = sider_dir(game)
    if sa:
        ini = os.path.join(sa, "sider.ini")
        with open(ini, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith(";") or line.startswith("#") or not line.lower().startswith("cpk.root"):
                    continue
                v = line.split("=", 1)[1].strip().strip('"')
                p = v if os.path.isabs(v) else os.path.normpath(os.path.join(sa, v))
                if os.path.isdir(p) and p not in roots:
                    roots.append(p)
    # Promote PES21EditorAIo overlay to top priority when present
    for i, r in enumerate(roots):
        if os.path.basename(r).lower() == "pes21editoraio" and i > 0:
            roots.insert(0, roots.pop(i))
            break
    return roots


_MAP_QUOTED = re.compile(r'^\s*(\d+)\s*,\s*"([^"]+)"')
_MAP_PLAIN = re.compile(r"^\s*(\d+)\s*,\s*([^#;]+)")


def sider_kits_map(game):
    """Parses SiderAddons/content/kits/map.txt (and content/kit-server/map.txt) -> {team_id: folder}."""
    out = {}
    sa = sider_dir(game)
    if not sa:
        return out
    for sub in ("kits", "kit-server"):
        kits_root = os.path.join(sa, "content", sub)
        mf = os.path.join(kits_root, "map.txt")
        if not os.path.isfile(mf):
            continue
        try:
            with open(mf, encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#") or s.startswith(";"):
                        continue
                    m = _MAP_QUOTED.match(s) or _MAP_PLAIN.match(s)
                    if not m:
                        continue
                    tid = int(m.group(1))
                    rel = m.group(2).strip().strip('"')
                    if not rel:
                        continue
                    folder = rel if os.path.isabs(rel) else os.path.normpath(os.path.join(kits_root, rel))
                    if os.path.isdir(folder):
                        out[tid] = folder
        except OSError:
            pass
    return out


def archives(game):
    """The .cpk files of the game in lookup order (first wins)."""
    out = []
    dl = os.path.join(game, "download")
    if os.path.isdir(dl):
        names = [n for n in os.listdir(dl) if n.lower().endswith(".cpk")]
        data_s = sorted((n for n in names if n.lower().startswith("data_s")), reverse=True)
        others = sorted((n for n in names if n not in data_s), reverse=True)
        out += [os.path.join(dl, n) for n in data_s + others]
    d = os.path.join(game, "Data")
    if os.path.isdir(d):
        out += [os.path.join(d, n) for n in sorted(os.listdir(d), reverse=True) if n.lower().endswith(".cpk")]
    return out


class FLFiles:
    """Reads files of the game by their inner path, like the game would."""

    def __init__(self, game, cache_dir=None):
        self.game = game
        self.sider = sider_dir(game)
        self.roots = sider_roots(game)
        self.sider_kits = sider_kits_map(game)
        self.cpks = []
        self.errors = []
        self._index = {}  # inner path -> Cpk
        self.cache_dir = cache_dir
        for p in archives(game):
            try:
                c = self._open(p)
            except (OSError, ValueError) as e:
                self.errors.append("%s: %s" % (os.path.basename(p), e))
                continue
            self.cpks.append(c)
            for name in c.files:
                self._index.setdefault(name, c)

    def _open(self, path):
        """Opens a .cpk, using a cached table of contents when the file did not change."""
        st = os.stat(path)
        key = "%s|%d|%d" % (os.path.basename(path), st.st_size, int(st.st_mtime))
        cf = None
        if self.cache_dir:
            os.makedirs(self.cache_dir, exist_ok=True)
            cf = os.path.join(self.cache_dir, re.sub(r"[^\w.-]", "_", os.path.basename(path)) + ".json")
            try:
                with open(cf, encoding="utf-8") as f:
                    j = json.load(f)
                if j.get("key") == key:
                    c = cpk.Cpk.__new__(cpk.Cpk)
                    c.path = path
                    c.files = {k: tuple(v) for k, v in j["files"].items()}
                    return c
            except (OSError, ValueError, KeyError):
                pass
        c = cpk.Cpk(path)
        if cf:
            # keep only what the Stealer uses
            keep = {k: v for k, v in c.files.items() if k.startswith(("common/", "Asset/model/character/uniform"))}
            try:
                with open(cf, "w", encoding="utf-8") as f:
                    json.dump({"key": key, "files": keep}, f)
            except OSError:
                pass
        return c

    def read(self, inner):
        for r in self.roots:
            p = os.path.join(r, *inner.split("/"))
            if os.path.isfile(p):
                with open(p, "rb") as f:
                    return f.read()
        c = self._index.get(inner)
        return c.read(inner) if c else None

    def where(self, inner):
        for r in self.roots:
            if os.path.isfile(os.path.join(r, *inner.split("/"))):
                return r
        c = self._index.get(inner)
        return os.path.basename(c.path) if c else None

    def names(self, prefix):
        out = set(k for k in self._index if k.startswith(prefix))
        for r in self.roots:
            d = os.path.join(r, *prefix.rstrip("/").split("/"))
            if os.path.isdir(d):
                for n in os.listdir(d):
                    out.add(prefix + n)
        return out


class Kit:
    def __init__(self, team_id, kind, label, config, texture):
        self.team_id, self.kind, self.label = team_id, kind, label
        self.config = config          # inner path of the .bin
        self.texture = texture        # texture name (u1027p1), or None for a plain-colour kit
        self.parts = []               # extra textures (_back, _chest, _leg, _name)


_SIDER_PLAYER_KINDS = (("1st", "Home"), ("2nd", "Away"), ("3rd", "Third"), ("4th", "Fourth"), ("5th", "Fifth"))
_SIDER_GK_KINDS = (("GK1st", "Goalkeeper"), ("GK2nd", "Goalkeeper 2"), ("GK3rd", "Goalkeeper 3"))
_SKIP_TEX_SUFFIXES = ("_back", "_chest", "_leg", "_name", "_name_ex", "_srm", "_nrm", "_mask")


def _read_order_ini(path):
    if not os.path.isfile(path):
        return []
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                s = line.split(";", 1)[0].split("#", 1)[0].strip()
                if s and s not in out:
                    out.append(s)
    except OSError:
        pass
    return out


def _parse_sider_kit_dir(sub_path):
    """Returns (main_tex_path, extra_parts_paths, config_path) for a Sider kitserver kit subfolder."""
    cfg_path = os.path.join(sub_path, "config.txt")
    cfg = {}
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    s = line.split(";", 1)[0].strip()
                    if "=" in s:
                        k, v = s.split("=", 1)
                        cfg[k.strip().lower()] = v.strip().strip('"')
        except OSError:
            pass

    def resolve_tex(stem):
        if not stem:
            return None
        for cand in (stem, stem + ".ftex", stem + ".png", stem + ".dds"):
            p = os.path.join(sub_path, cand)
            if os.path.isfile(p):
                return p
        return None

    main_tex = resolve_tex(cfg.get("kitfile", ""))
    if main_tex is None:
        try:
            files = sorted(os.listdir(sub_path))
        except OSError:
            files = []
        for ext in (".ftex", ".png", ".dds"):
            for fn in files:
                low = fn.lower()
                if not low.endswith(ext):
                    continue
                stem = os.path.splitext(low)[0]
                if any(stem.endswith(suf) for suf in _SKIP_TEX_SUFFIXES):
                    continue
                main_tex = os.path.join(sub_path, fn)
                break
            if main_tex:
                break

    parts = []
    for key in ("backnumbersfile", "chestnumbersfile", "legnumbersfile", "namefontfile"):
        p = resolve_tex(cfg.get(key, ""))
        if p and p not in parts:
            parts.append(p)
    return main_tex, parts, (cfg_path if os.path.isfile(cfg_path) else sub_path)


def _sider_team_kits(folder, team_id):
    """Reads kits from a Sider kitserver team folder (order.ini, gk_order.ini, p1/p2/g1...)."""
    if not folder or not os.path.isdir(folder):
        return []
    p_order = _read_order_ini(os.path.join(folder, "order.ini"))
    g_order = _read_order_ini(os.path.join(folder, "gk_order.ini"))
    if not p_order and not g_order:
        try:
            subs = sorted(n for n in os.listdir(folder) if os.path.isdir(os.path.join(folder, n)))
        except OSError:
            subs = []
        p_order = [n for n in subs if n.lower().startswith("p")]
        g_order = [n for n in subs if n.lower().startswith("g")]

    out = []
    for idx, sub in enumerate(p_order):
        sp = os.path.join(folder, sub)
        if not os.path.isdir(sp):
            continue
        tex, parts, cfg = _parse_sider_kit_dir(sp)
        if not tex:
            continue
        kind, label = _SIDER_PLAYER_KINDS[min(idx, len(_SIDER_PLAYER_KINDS) - 1)]
        k = Kit(team_id, kind, label, cfg, tex)
        k.parts = parts
        out.append(k)
    for idx, sub in enumerate(g_order):
        sp = os.path.join(folder, sub)
        if not os.path.isdir(sp):
            continue
        tex, parts, cfg = _parse_sider_kit_dir(sp)
        if not tex:
            continue
        kind, label = _SIDER_GK_KINDS[min(idx, len(_SIDER_GK_KINDS) - 1)]
        k = Kit(team_id, kind, label, cfg, tex)
        k.parts = parts
        out.append(k)
    return out


def team_kits(files, team_id):
    """The kits of a team (WEPES .ted/.png, Sider content/kits, or CPK/livecpk realUni)."""
    if hasattr(files, "wepes_kits"):
        return [Kit(team_id, kind, label, cfg, png_path) for kind, label, cfg, png_path in files.wepes_kits(team_id)]
    sider_folder = getattr(files, "sider_kits", {}).get(team_id)
    if sider_folder:
        sk = _sider_team_kits(sider_folder, team_id)
        if sk:
            return sk
    kits = []
    base = "%s%d/%d_DEF_" % (TEAM_DIR, team_id, team_id)
    for kind, label in KINDS:
        data, path = None, None
        for suffix in ("_realUni.bin", ".bin"):
            path = base + kind + suffix
            data = files.read(path)
            if data is not None:
                break
        if data is None:
            continue
        tex, parts = None, []
        if len(data) >= 120:
            names = [data[o:o + 16].split(b"\0", 1)[0].decode("ascii", errors="replace") for o in range(40, 120, 16)]
            if names[0]:
                tex = names[0]
            parts = [n for n in names[1:] if n]
        k = Kit(team_id, kind, label, path, tex)
        k.parts = parts
        kits.append(k)
    return kits


def texture(files, name):
    """The kit texture as an RGBA image, or None if the game does not have it."""
    if hasattr(files, "wepes_texture"):
        return files.wepes_texture(name)
    if name and os.path.isfile(name):
        if name.lower().endswith(".ftex"):
            with open(name, "rb") as f:
                return ftex.to_image(f.read())
        from PIL import Image
        return Image.open(name).convert("RGBA")
    b = files.read(TEX_DIR + name + ".ftex")
    if b is None:
        return None
    return ftex.to_image(b)


def safe(name):
    return re.sub(r'[<>:"/\\|?*]+', "_", name).strip() or "team"


def export(files, team_name, kits, out_dir, parts=True):
    """Saves the kit textures as PNG into out_dir/<team>/. Returns (saved files, problems)."""
    d = os.path.join(out_dir, safe(team_name))
    saved, problems = [], []
    for k in kits:
        if not k.texture:
            problems.append("%s: plain-colour kit (no texture in FL)" % k.label)
            continue
        names = [k.texture] + (k.parts if parts else [])
        for n in names:
            try:
                im = texture(files, n)
            except (OSError, ValueError) as e:
                problems.append("%s: %s" % (n, e))
                continue
            if im is None:
                if n == k.texture:
                    problems.append("%s: %s.ftex is not in the game files" % (k.label, n))
                continue
            base_tex = os.path.splitext(os.path.basename(k.texture))[0]
            base_n = os.path.splitext(os.path.basename(n))[0]
            suffix = base_n[len(base_tex):].strip("_") if base_n.startswith(base_tex) else base_n
            label = k.label if n == k.texture else (k.label + " " + suffix).strip()
            os.makedirs(d, exist_ok=True)
            f = os.path.join(d, "%s - %s (%s).png" % (safe(team_name), label, safe(base_n)))
            im.save(f)
            saved.append(f)
    return saved, problems


# ---------------------------------------------------------------- emblem

EMBLEM = "common/render/symbol/flag/e_%06d%s.png"
COMPETITION_DIR = "common/render/symbol/emblemlc/"


def competition_logos(files):
    """[(number, inner path)] of the competition logos of the game, the biggest variant of each."""
    found = set(k for k in getattr(files, "_index", {}) if k.lower().startswith(COMPETITION_DIR))
    for r in getattr(files, "roots", []):
        d = os.path.join(r, "common", "render", "symbol", "emblemLc")
        if os.path.isdir(d):
            found.update("common/render/symbol/emblemLc/" + n for n in os.listdir(d))
    best = {}
    for path in sorted(found):
        m = re.match(r"emb_(\d+)(.*)\.(png|dds)$", path.rsplit("/", 1)[-1], re.I)
        if not m:
            continue
        tail = m.group(2).lower()
        rank = (tail.endswith("_ll"), tail.startswith("_r"), tail.startswith("_w"))
        n = int(m.group(1))
        if n not in best or rank > best[n][0]:
            best[n] = (rank, path)
    return [(n, best[n][1]) for n in sorted(best)]


def emblem(files, team_id):
    """The team's emblem as PNG bytes (the biggest the game has), or None."""
    if hasattr(files, "wepes_emblem"):
        return files.wepes_emblem(team_id)
    for suffix in ("_r_ll", "_r_l", "_r", "_r_w_ll", "_r_b_ll", "_r_w_l", "_r_b_l", "_r_w", "_r_b"):
        b = files.read(EMBLEM % (team_id, suffix))
        if b:
            return b
    return None


# ---------------------------------------------------------------- PES 6 kits
