"""Stealer assets: Football Life emblems and kits -> PES 2013.

- Emblem: FL's team emblem -> an edited emblem of the EDIT.bin (128x128, RGBA 6 bits; doc 13), the team points to it.
- Kits: FL kit textures (PES 2021 layout, 2048x2048) -> PES 2013 kit.png (1024x512, 8-bit; doc 18) installed for the
  team's id in the kitserver 13 GDB (uni/map.txt; doc 08): 1st -> pa, 2nd -> pb, GK1st -> ga, GK2nd -> gb.

The PES 2021 side of the mapping is PES 6 Stealer's (kitconv.TEMPLATE, measured on FL kits); the PES 2013 side is the
map confirmed in the game with the UV test kit (kit13.REGIONS). Every number is in T below.
"""

import io
import os
import re
import shutil
import time

import numpy as np
from PIL import Image

from . import editbin as E, flkits, kit13

T = {
    # PES 2013 (pixels of 1024x512)
    "torso_y": (0.0, 275.0), "wrap": 605.0, "right_side": 29.0, "left_side": 357.0,
    "shorts_y": (286.0, 498.0), "front_centre": 195.0, "back_centre": 493.0,
    "sleeve_x": (1024.0, 863.0, 629.0),            # shoulder, short-sleeve end, wrist
    "sleeve_y": ((0.0, 184.0), (184.0, 373.0)),    # right, left
    "sock_x": ((629.0, 829.0), (829.0, 1024.0)),   # right, left
    "sock_y": (373.0, 512.0),
    # captain armband: only the part the game samples (where the game's Barcelona has the senyera), so nothing
    # bleeds into the shoulders
    "armbands": ((10, 38, 62, 72), (328, 38, 380, 72)),
    "collar_strip": (605, 0, 629, 286),
    "collar21": (700, 1870, 1350, 2040),             # PES 2021: collar at the bottom of the texture
    # PES 2021 (pixels of 2048x2048; PES 6 Stealer's kitconv.TEMPLATE)
    "front_x": (610.0, 1440.0), "front_y": (930.0, 1860.0),
    "back_x": (1382.0, 666.0), "back_y": (930.0, 13.0),
    "sleeve_r21": ((0.0, 666.0), (154.0, 589.0)),       # x cuff -> shoulder, y round the arm
    "sleeve_l21": ((2048.0, 1382.0), (154.0, 589.0)),
    "leg_r21": ((600.0, 0.0), (1165.0, 1920.0), 1565.0),  # x waist -> hem, y round, outer side
    "leg_l21": ((1448.0, 2048.0), (1165.0, 1920.0), 1565.0),
    "sock_r21": ((1160.0, 590.0), (0.0, 461.0)),        # y top -> foot, x round
    "sock_l21": ((1160.0, 590.0), (2048.0, 1587.0)),
}

ARMBAND = (235, 185, 20)
SLOTS = {"1st": "pa", "2nd": "pb", "GK1st": "ga", "GK2nd": "gb"}


# ------------------------------------------------------------------ emblems

def emblem_image(files, fl_team_id):
    b = flkits.emblem(files, fl_team_id) if files is not None else None
    if not b:
        return None
    return Image.open(io.BytesIO(b)).convert("RGBA")


def encode_emblem(img):
    """RGBA image -> 49,152 bytes (128x128, 6-bit RGBA packed big-endian) for EDIT.bin / .pes13team emblem.bin."""
    im = img.convert("RGBA")
    im.thumbnail((E.EMB_W, E.EMB_W), Image.LANCZOS)
    canvas = Image.new("RGBA", (E.EMB_W, E.EMB_W), (0, 0, 0, 0))
    canvas.paste(im, ((E.EMB_W - im.width) // 2, (E.EMB_W - im.height) // 2), im)
    a = np.asarray(canvas, dtype=np.uint32) >> 2
    v = (a[..., 0] << 18) | (a[..., 1] << 12) | (a[..., 2] << 6) | a[..., 3]
    return np.stack([(v >> 16) & 255, (v >> 8) & 255, v & 255], axis=-1).astype(np.uint8).tobytes()


def set_emblem(eb, team, img):
    """Writes img as an edited emblem and points the team to it. Returns the slot."""
    d = eb.data
    o = E.N_OFF + team.n_idx * E.N_REC + 1446
    cur = d[o] | d[o + 1] << 8
    used = set()
    for t in eb.teams.values():
        a = E.N_OFF + t.n_idx * E.N_REC + 1446
        v = d[a] | d[a + 1] << 8
        if v & 0x8000 and v != 0xFFFF and t.id != team.id:
            used.add(v & 0x7FFF)
    if cur & 0x8000 and cur != 0xFFFF and (cur & 0x7FFF) < E.EMB_N and (cur & 0x7FFF) not in used:
        slot = cur & 0x7FFF
    else:
        free = [n for n in range(E.EMB_N) if n not in used and not d[E.EMB_USED + n]]
        if not free:
            raise ValueError("the 50 edited emblem slots of the EDIT.bin are all in use")
        slot = free[0]
    raw = encode_emblem(img)
    p = E.EMB_OFF + slot * E.EMB_SIZE
    d[p:p + E.EMB_SIZE] = raw
    d[o], d[o + 1] = (0x8000 | slot) & 255, (0x8000 | slot) >> 8
    f = o + 10                                       # u32 at 1456
    v = int.from_bytes(d[f:f + 4], "little") | E.EMB_FLAG
    d[f:f + 4] = v.to_bytes(4, "little")
    d[E.EMB_USED + slot] = 1
    return slot


def use_game_emblem(eb, team):
    """The team shows its own emblem of the game's pack again: 1446 = its id, flag 0x200000 off, and its edited slot
    marked free when no other team uses it."""
    d = eb.data
    o = E.N_OFF + team.n_idx * E.N_REC + 1446
    cur = d[o] | d[o + 1] << 8
    d[o], d[o + 1] = team.id & 255, team.id >> 8
    f = o + 10
    v = int.from_bytes(d[f:f + 4], "little") & ~E.EMB_FLAG
    d[f:f + 4] = v.to_bytes(4, "little")
    if cur & 0x8000 and cur != 0xFFFF and (cur & 0x7FFF) < E.EMB_N:
        n = cur & 0x7FFF
        others = [t for t in eb.teams.values() if t.id != team.id and
                  (d[E.N_OFF + t.n_idx * E.N_REC + 1446] | d[E.N_OFF + t.n_idx * E.N_REC + 1447] << 8) == cur]
        if not others:
            d[E.EMB_USED + n] = 0


def get_emblem(eb, slot):
    p = E.EMB_OFF + slot * E.EMB_SIZE
    b = np.frombuffer(bytes(eb.data[p:p + E.EMB_SIZE]), dtype=np.uint8).reshape(E.EMB_W, E.EMB_W, 3).astype(np.uint32)
    v = (b[..., 0] << 16) | (b[..., 1] << 8) | b[..., 2]
    ch = [(v >> s) & 63 for s in (18, 12, 6, 0)]
    a = np.stack([(c << 2) | (c >> 4) for c in ch], axis=-1).astype(np.uint8)
    return Image.fromarray(a, "RGBA")


# ------------------------------------------------------------------ kits

def _sample(src, x, y):
    h, w = src.shape[:2]
    x = np.clip(x - 0.5, 0, w - 1.001)
    y = np.clip(y - 0.5, 0, h - 1.001)
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    a = src[y0, x0] * (1 - fx) + src[y0, x0 + 1] * fx
    b = src[y0 + 1, x0] * (1 - fx) + src[y0 + 1, x0 + 1] * fx
    return a * (1 - fy) + b * fy


def _lerp(t, a, b):
    return a + (b - a) * t


def _grid(x0, x1, y0, y1):
    xs = np.arange(int(x0), int(x1)) + 0.5
    ys = np.arange(int(y0), int(y1)) + 0.5
    xx, yy = np.meshgrid(xs, ys)
    return slice(int(y0), int(y1)), slice(int(x0), int(x1)), xx, yy


def _mode(src, box, k):
    """Most common colour of a box (a per-channel median of a striped shirt gives a colour that is not in it)."""
    x0, y0, x1, y1 = (int(c * k) for c in box)
    a = src[y0:y1, x0:x1].reshape(-1, 3)
    if not len(a):
        return None
    q = (a // 32).astype(np.int32)
    key = q[:, 0] * 64 + q[:, 1] * 8 + q[:, 2]
    best = np.bincount(key).argmax()
    return a[key == best].mean(axis=0)


def convert(img, t=T):
    """PES 2021 kit texture (any size, PES 2021 layout) -> PES 2013 kit.png (8-bit, 1024x512)."""
    im = img.convert("RGB")
    k = im.size[0] / 2048.0
    src = np.asarray(im, dtype=np.float32)
    out = np.zeros((kit13.H, kit13.W, 3), dtype=np.float32)

    def S(x, y):
        return _sample(src, x * k, y * k)

    shirt = _mode(src, (700, 1250, 1350, 1850), k)
    collar = _mode(src, t["collar21"], k)
    if collar is None or collar.max() < 12:          # empty / black area: use the shirt colour
        collar = shirt
    out[:] = shirt

    # torso: right side -> front -> left side -> back -> right side
    W, rs, ls = t["wrap"], t["right_side"], t["left_side"]
    y0, y1 = t["torso_y"]
    rows, cols, xx, yy = _grid(0, W, y0, y1)
    ty = (yy - y0) / (y1 - y0)
    a = (xx - rs) % W
    fw = ls - rs
    front = a < fw
    x = np.where(front, _lerp(a / fw, *t["front_x"]), _lerp((a - fw) / (W - fw), *t["back_x"]))
    y = np.where(front, _lerp(ty, *t["front_y"]), _lerp(ty, *t["back_y"]))
    out[rows, cols] = S(x, y)

    # shorts: right leg = back centre -> right side -> front centre; left leg = front centre -> left side -> back
    sy0, sy1 = t["shorts_y"]
    fc, bc = t["front_centre"], t["back_centre"]
    rows, cols, xx, yy = _grid(0, W, t["torso_y"][1], kit13.H)
    ty = np.clip((yy - sy0) / (sy1 - sy0), 0, 1)
    pos = xx % W
    right = (pos < fc) | (pos >= bc)
    lw = W / 2.0
    res = np.zeros(xx.shape + (3,), dtype=np.float32)
    for leg, mask, outer in (("leg_r21", right, rs), ("leg_l21", ~right, ls)):
        (wx, hx), (ry0, ry1), side = t[leg]
        circ = ry1 - ry0
        d = ((pos - outer + W / 2) % W - W / 2) / lw
        yy21 = ry0 + ((side - ry0) + d * circ) % circ
        xx21 = _lerp(ty, wx, hx)
        res[mask] = S(xx21[mask], yy21[mask])
    out[rows, cols] = res

    # sleeves: x = shoulder (1024) -> wrist (629); short sleeve = the whole PES 2021 sleeve
    sh, short_end, wrist = t["sleeve_x"]
    for key, (ry0, ry1) in zip(("sleeve_r21", "sleeve_l21"), t["sleeve_y"]):
        (cx, shx), (vy0, vy1) = t[key]
        rows, cols, xx, yy = _grid(wrist, sh, ry0, ry1)
        round_ = _lerp((yy - ry0) / (ry1 - ry0), vy0, vy1)
        along = np.where(xx >= short_end, (sh - xx) / (sh - short_end), 0.65)    # long part: sleeve body
        along = np.where(xx < wrist + 29, 0.97, along)                          # wrist cuff: the cuff colour
        x21 = _lerp(np.clip(along, 0, 1), shx, cx)
        out[rows, cols] = S(x21, round_)

    # socks: x round, y top -> foot
    for key, (sx0, sx1) in zip(("sock_r21", "sock_l21"), t["sock_x"]):
        (ty0, ty1), (rx0, rx1) = t[key]
        rows, cols, xx, yy = _grid(sx0, sx1, *t["sock_y"])
        y21 = _lerp((yy - t["sock_y"][0]) / (t["sock_y"][1] - t["sock_y"][0]), ty0, ty1)
        x21 = _lerp((xx - sx0) / (sx1 - sx0), rx0, rx1)
        out[rows, cols] = S(x21, y21)

    # collar strip next to the torso (the collar: it showed skin-coloured with a median colour); captain armband
    x0, y0, x1, y1 = t["collar_strip"]
    out[y0:y1, x0:x1] = collar
    for x0, y0_, x1, y1_ in t["armbands"]:
        out[y0_:y1_, x0:x1] = ARMBAND
    rgb = Image.fromarray(np.clip(out + 0.5, 0, 255).astype(np.uint8), "RGB")
    return kit13.to_kit_png(rgb)


def colours(kit_png):
    a = np.asarray(kit_png.convert("RGB"), dtype=np.float32)
    med = lambda b: tuple(int(c) for c in _mode(a, b, 1.0))
    return {"main": med((100, 60, 290, 250)), "second": med((360, 60, 600, 250)),
            "shorts": med((100, 320, 290, 480)), "socks": med((660, 420, 800, 500))}


# ------------------------------------------------------------------ GDB

def uni_dir(gdb):
    for p in (os.path.join(gdb, "uni"), os.path.join(gdb, "GDB", "uni"), os.path.join(gdb, "kitserver", "GDB", "uni")):
        if os.path.isdir(p):
            return p
    return None


def _template(uni):
    """A kit folder of the GDB with config.txt, font.png and numbers.png (to copy the settings)."""
    for root, dirs, files in os.walk(uni):
        low = {f.lower(): f for f in files}
        if "config.txt" in low and "font.png" in low and "numbers.png" in low:
            return root, low
    return None, None


def fix_numbers(uni, stamp=None):
    """Kits stolen before 0.0.20 carry a copy of another kit's numbers.png (kitserver's Arsenal, with the Premier
    League badge). Those copies in uni\\OTPE get plain numbers and letters; edited ones are left alone.
    Returns the folders changed."""
    from . import kitmaker

    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    mine = os.path.join(uni, "OTPE")
    others = set()
    for root, _, files in os.walk(uni):
        if not (root + os.sep).startswith(mine + os.sep) and "numbers.png" in files:
            with open(os.path.join(root, "numbers.png"), "rb") as f:
                others.add(f.read())
    done = []
    for root, _, files in os.walk(mine):
        if "numbers.png" not in files or "config.txt" not in files:
            continue
        with open(os.path.join(root, "numbers.png"), "rb") as f:
            if f.read() not in others:
                continue
        with open(os.path.join(root, "config.txt"), "rb") as f:
            cfg = kitmaker.parse_config(f.read().decode("utf-8-sig", "replace"))
        col = []
        for key in ("main.color", "shorts.color"):
            h = cfg.get(key, "")
            col.append(tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if re.match(r"[0-9A-Fa-f]{6}$", h)
                       else (128, 128, 128))
        for name, img in zip(("numbers.png", "font.png"), kitmaker.plain_set(*col)):
            p = os.path.join(root, name)
            if os.path.isfile(p):
                shutil.copyfile(p, "%s.bak-%s" % (p, stamp))
            img.save(p)
        done.append(os.path.relpath(root, uni))
    return done


def _hex(c):
    return "%02X%02X%02X" % c


def _config(template_text, label, col):
    lines = template_text.splitlines() if template_text else []
    want = {"description": '"%s"' % label, "main.color": _hex(col["main"]), "second.color": _hex(col["second"]),
            "shorts.color": _hex(col["shorts"]), "socks.color": _hex(col["socks"])}
    out, done = [], set()
    for ln in lines:
        m = re.match(r"\s*([\w.]+)\s*=", ln)
        if m and m.group(1).lower() in want:
            key = m.group(1).lower()
            out.append("%s = %s" % (key, want[key]))
            done.add(key)
        else:
            out.append(ln)
    for key, v in want.items():
        if key not in done:
            out.append("%s = %s" % (key, v))
    return "\r\n".join(out) + "\r\n"


def steal_kits(files, fl_team, team, gdb, stamp=None):
    """Converts FL's kits and installs them for team.id in the GDB. Returns report lines."""
    from . import kitmaker      # kitmaker imports this module

    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    uni = uni_dir(gdb) if gdb else None
    if uni is None:
        return ["  Kits: no kitserver GDB\\uni folder chosen (top of the window): kits not installed."]
    tdir, tfiles = _template(uni)
    rel = "OTPE\\" + flkits.safe(fl_team.name)
    folder = os.path.join(uni, "OTPE", flkits.safe(fl_team.name))
    done, problems = [], []
    for k in flkits.team_kits(files, fl_team.id):
        slot = SLOTS.get(k.kind) or SLOTS.get({"Home": "1st", "Away": "2nd", "Goalkeeper": "GK1st",
                                                "Goalkeeper 2": "GK2nd"}.get(k.label, ""))
        if not slot or slot in done:
            continue
        if not k.texture:
            problems.append("%s: plain-colour kit" % k.label)
            continue
        img = flkits.texture(files, k.texture)
        if img is None:
            problems.append("%s: texture not found" % k.label)
            continue
        kit = convert(img)
        d = os.path.join(folder, slot)
        if os.path.isdir(d) and not os.path.isdir(d + ".bak-" + stamp):
            shutil.copytree(d, d + ".bak-" + stamp)
        os.makedirs(d, exist_ok=True)
        kit.save(os.path.join(d, "kit.png"))
        # own numbers and letters: the ones of another kit can carry its league's badge (the Premier League lion)
        col = colours(kit)
        numbers, font = kitmaker.plain_set(col["main"], col["shorts"])
        numbers.save(os.path.join(d, "numbers.png"))
        font.save(os.path.join(d, "font.png"))
        text = None
        if tdir:
            with open(os.path.join(tdir, tfiles["config.txt"]), "rb") as f:
                text = f.read().decode("utf-8-sig", "replace")
        with open(os.path.join(d, "config.txt"), "w", encoding="utf-8", newline="") as f:
            f.write(_config(text, "%s %s" % (fl_team.name, k.label), col))
        done.append(slot)
    if done:
        _map_team(uni, team.id, rel, stamp)
    rep = ["  Kits: %s installed in GDB\\uni\\%s (map.txt: %d)." % ("/".join(done) or "none", rel, team.id)
           if done else "  Kits: none converted."]
    if problems:
        rep.append("  Kits skipped: " + "; ".join(problems) + ".")
    return rep


def _map_team(uni, team_id, rel, stamp):
    path = os.path.join(uni, "map.txt")
    raw = open(path, "rb").read() if os.path.isfile(path) else b""
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = (raw[3:] if bom else raw).decode("utf-8", "replace")
    out, rx = [], re.compile(r"^\s*(0x[0-9a-fA-F]+|\d+)\s*,")
    for ln in text.splitlines():
        m = rx.match(ln)
        if m and int(m.group(1), 0) == team_id:
            ln = "#" + ln + "   # replaced by PES 13 OTPE " + stamp
        out.append(ln)
    out.append('%d, "%s"' % (team_id, rel))
    if raw:
        with open(path + ".bak-" + stamp, "wb") as f:
            f.write(raw)
    with open(path, "wb") as f:
        f.write((b"\xef\xbb\xbf" if bom else b"") + ("\r\n".join(out) + "\r\n").encode("utf-8"))
