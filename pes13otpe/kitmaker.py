"""Kit maker for kitserver 13: numbers.png, font.png, config.txt and installation in GDB\\uni.

Layouts measured on the kitserver 13 sample kit (GDB\\uni\\EPL\\Arsenal) and kitserver's manual:
- numbers.png 512x256 8-bit: back digits 64x128 at x 0-320 (0-4 / 5-9); front digits 32x64 at x 320-480, y 0-128;
  shorts digits 32x64 at x 320-480, y 128-256.
- font.png 256x64 8-bit: A-N in the top row, O-Z and "." in the bottom one, each letter in its own fixed x range.
"""

import os
import re
import shutil
import time

from PIL import Image, ImageDraw, ImageFont

from . import afs, assets, gamefiles, kit13

SLOTS = (("pa", "Home"), ("pb", "Away"), ("ga", "Goalkeeper 1"), ("gb", "Goalkeeper 2"))

_ROW1 = ((2, 19), (24, 37), (42, 57), (62, 77), (81, 93), (97, 109), (114, 129), (133, 147), (152, 157),
         (162, 173), (178, 192), (196, 209), (212, 231), (236, 252))
_ROW2 = ((2, 19), (23, 37), (42, 59), (63, 79), (83, 97), (102, 117), (122, 135), (140, 157), (160, 181),
         (185, 201), (205, 221), (226, 241), (246, 250))
LETTERS = {c: (x0, x1 + 1, 0) for c, (x0, x1) in zip("ABCDEFGHIJKLMN", _ROW1)}
LETTERS.update({c: (x0, x1 + 1, 32) for c, (x0, x1) in zip("OPQRSTUVWXYZ.", _ROW2)})

# part -> (x of the digit 0, y of the digit 0, cell width, cell height, ink top, ink bottom)
DIGITS = {"back": (0, 0, 64, 128, 3, 114), "front": (320, 0, 32, 64, 2, 59), "shorts": (320, 128, 32, 64, 2, 59)}

# config.txt keys the kit maker edits -> (default, min, max)
NUMERIC = {
    "name.size": (28, 1, 35), "name.y": (22, 0, 30),
    "number.size": (18, 1, 35), "number.y": (11, 0, 30),
    "front.number.size": (12, 1, 30), "front.number.x": (14, 0, 30), "front.number.y": (14, 0, 30),
    "shorts.number.size": (16, 1, 35), "shorts.number.x": (12, 0, 30), "shorts.number.y": (8, 0, 30),
}
CHOICES = {
    "name.show": ("1", "0"),
    "name.shape": ("type1", "type2", "type3", "type4"),
    "front.number.show": ("0", "1"),
    "shorts.number.location": ("left", "right", "off"),
}


# ------------------------------------------------------------------ glyphs
def load_font(path, size):
    if path:
        return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _glyph(font, ch, fill, outline, stroke):
    """The character drawn big and cropped to its ink (outline included)."""
    x0, y0, x1, y1 = font.getbbox(ch, stroke_width=stroke)
    im = Image.new("RGBA", (max(1, x1 - x0) + 4, max(1, y1 - y0) + 4), tuple(outline or fill)[:3] + (0,))
    d = ImageDraw.Draw(im)
    d.text((2 - x0, 2 - y0), ch, font=font, fill=tuple(fill) + (255,), stroke_width=stroke,
           stroke_fill=tuple(outline or fill) + (255,))
    box = im.getchannel("A").getbbox()
    return im.crop(box) if box else im


def _stroke(outline, width, size):
    """width: outline thickness in percent of the letter height."""
    return int(round(size * width / 100.0)) if outline and width > 0 else 0


def to_8bit(im):
    """RGBA -> 8-bit palette with alpha (what kitserver 13 asks for)."""
    return im.quantize(256, method=Image.FASTOCTREE)


def render_numbers(font_path, styles, width=5):
    """styles: {"back"|"front"|"shorts": (fill rgb, outline rgb or None)}; width: outline in % of the height."""
    size = 400
    font = load_font(font_path, size)
    sheet = Image.new("RGBA", (512, 256), (0, 0, 0, 0))
    for part, (ox, oy, cw, ch, top, bottom) in DIGITS.items():
        fill, outline = styles[part]
        glyphs = [_glyph(font, str(n), fill, outline, _stroke(outline, width, size)) for n in range(10)]
        h = bottom - top
        tall = max(g.height for g in glyphs)
        # one horizontal scale for the ten digits, so a "1" stays narrow
        sx = (cw - 4) / float(max(g.width for g in glyphs))
        for n, g in enumerate(glyphs):
            w = max(1, int(round(g.width * sx)))
            gh = max(1, int(round(g.height * h / float(tall))))
            g = g.resize((w, gh), Image.LANCZOS)
            cx = ox + (n % 5) * cw + (cw - w) // 2
            cy = oy + (n // 5) * ch + top + (h - gh) // 2
            sheet.alpha_composite(g, (cx, cy))
    return to_8bit(sheet)


def render_font(font_path, fill, outline=None, width=5):
    size = 200
    font = load_font(font_path, size)
    stroke = _stroke(outline, width, size)
    sheet = Image.new("RGBA", (256, 64), (0, 0, 0, 0))
    cap = _glyph(font, "H", fill, outline, stroke).height
    for ch, (x0, x1, row) in LETTERS.items():
        g = _glyph(font, ch, fill, outline, stroke)
        w = x1 - x0
        if ch == ".":
            side = min(w, 5)
            sheet.alpha_composite(g.resize((side, side), Image.LANCZOS), (x0 + (w - side) // 2, row + 23))
            continue
        if ch == "I":                      # keep the stem thin
            w = max(2, min(w, int(round(g.width * 20.0 / cap))))
        sheet.alpha_composite(g.resize((w, 20), Image.LANCZOS), (x0 + (x1 - x0 - w) // 2, row + 8))
    return to_8bit(sheet)


# ------------------------------------------------------------------ fonts on this computer
def system_fonts(extra_dirs=()):
    """{display name: path} of the TrueType/OpenType fonts of this computer."""
    dirs = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"),
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
            "/usr/share/fonts"] + list(extra_dirs)
    out = {}
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for root, _, files in os.walk(d):
            for f in files:
                if os.path.splitext(f)[1].lower() not in (".ttf", ".otf"):
                    continue
                p = os.path.join(root, f)
                try:
                    family, style = ImageFont.truetype(p, 12).getname()
                except (OSError, ValueError):
                    continue
                out.setdefault("%s %s" % (family, style), p)
    return dict(sorted(out.items(), key=lambda kv: kv[0].lower()))


def default_font():
    """A plain bold font of this computer, or None (Pillow's own)."""
    d = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for p in (os.path.join(d, "arialbd.ttf"), os.path.join(d, "bahnschrift.ttf"),
              "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        if os.path.isfile(p):
            return p
    return None


def contrast(rgb):
    """(fill, outline) readable on a cloth of this colour."""
    light = (299 * rgb[0] + 587 * rgb[1] + 114 * rgb[2]) / 1000.0 > 150
    white, black = (255, 255, 255), (20, 20, 20)
    return (black, white) if light else (white, black)


def plain_set(shirt, shorts, font_path=None):
    """(numbers.png, font.png) with no badges, in colours that show on the shirt and the shorts."""
    font_path = font_path or default_font()
    top = contrast(shirt)
    numbers = render_numbers(font_path, {"back": top, "front": top, "shorts": contrast(shorts)})
    return numbers, render_font(font_path, top[0], top[1])


# ------------------------------------------------------------------ config.txt
def parse_config(text):
    out = {}
    for ln in (text or "").splitlines():
        m = re.match(r"\s*([\w.]+)\s*=\s*([^#\r\n]*)", ln)
        if m:
            out[m.group(1).lower()] = m.group(2).strip()
    return out


def update_config(text, values):
    """Sets the given keys, keeping every other line (and comment) as it was."""
    out, done = [], set()
    for ln in (text or "").splitlines():
        m = re.match(r"\s*([\w.]+)\s*=", ln)
        key = m.group(1).lower() if m else None
        if key in values:
            if key not in done:
                out.append("%s = %s" % (key, values[key]))
                done.add(key)
            continue
        out.append(ln)
    out += ["%s = %s" % (k, v) for k, v in values.items() if k not in done]
    return "\r\n".join(out) + "\r\n"


def colour_keys(kit):
    c = assets.colours(kit)
    return {k + ".color": "%02X%02X%02X" % c[k] for k in ("main", "second", "shorts", "socks")}


# ------------------------------------------------------------------ the GDB
_MAP = re.compile(r'^\s*(0x[0-9a-fA-F]+|\d+)\s*,\s*"?([^"#\r\n]*)"?')


def mapped_folder(uni, team_id):
    """The folder (relative to uni) that map.txt gives to the team, or None. The last line wins."""
    path = os.path.join(uni, "map.txt")
    if not os.path.isfile(path):
        return None
    rel = None
    with open(path, "rb") as f:
        text = f.read().decode("utf-8-sig", "replace")
    for ln in text.splitlines():
        m = _MAP.match(ln)
        if m and int(m.group(1), 0) == team_id:
            rel = m.group(2).strip()
    return rel


def team_folder(uni, team_id, team_name):
    rel = mapped_folder(uni, team_id)
    if rel:
        return rel
    safe = re.sub(r'[\\/:*?"<>|#]+', "_", team_name).strip(" .") or "team"
    return "OTPE\\%s_%d" % (safe, team_id)


def _path(uni, rel):
    return os.path.join(uni, *[p for p in re.split(r"[\\/]+", rel) if p])


def load_kit(uni, team_id, team_name, slot):
    """What the team has in the GDB for a slot: {"kit", "numbers", "font": image or None, "config": text}."""
    d = os.path.join(_path(uni, team_folder(uni, team_id, team_name)), slot)
    out = {"dir": d, "kit": None, "numbers": None, "font": None, "config": ""}
    for key in ("kit", "numbers", "font"):
        p = os.path.join(d, key + ".png")
        if os.path.isfile(p):
            with Image.open(p) as im:
                out[key] = im.convert("RGBA")
    p = os.path.join(d, "config.txt")
    if os.path.isfile(p):
        with open(p, "rb") as f:
            out["config"] = f.read().decode("utf-8-sig", "replace")
    return out


def install(uni, team_id, team_name, slot, kit, values, numbers=None, font=None, stamp=None):
    """Writes the slot's files (a .bak-<stamp> of each one replaced) and maps the team if it was not mapped.
    numbers/font None = keep the ones in the folder. Returns the folder."""
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    rel = team_folder(uni, team_id, team_name)
    d = os.path.join(_path(uni, rel), slot)
    os.makedirs(d, exist_ok=True)

    def backup(name):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            shutil.copy2(p, "%s.bak-%s" % (p, stamp))
        return p

    old = ""
    if os.path.isfile(os.path.join(d, "config.txt")):
        with open(os.path.join(d, "config.txt"), "rb") as f:
            old = f.read().decode("utf-8-sig", "replace")
    kit13.to_kit_png(kit).save(backup("kit.png"))
    if numbers is not None:
        numbers.save(backup("numbers.png"))
    if font is not None:
        font.save(backup("font.png"))
    text = update_config(old, values)
    with open(backup("config.txt"), "w", encoding="utf-8", newline="") as f:
        f.write(text)
    if mapped_folder(uni, team_id) is None:
        assets._map_team(uni, team_id, rel, stamp)
    return d


# ------------------------------------------------------------------ the game's own kits
def kit_owner(game, sources, team_id):
    """(kit base, team) of a team. A Libertadores team can also be in the EDIT.bin as an entry with no squad and no
    kit (CD Palestino, id 2360), so every source is tried, the ones where it has a squad first."""
    found = [(s, s.teams[team_id]) for s in sources if team_id in s.teams]
    for src, team in sorted(found, key=lambda st: st[1].s_idx is None):
        base = gamefiles.kit_base(src, team, game)
        if base is not None:
            return base, team
    name = found[0][1].name() if found else "team %d" % team_id
    raise ValueError("%s has no kit of its own in the game files (no kit base)." % name)


def game_kit(game, sources, team_id, slot):
    """(kit image, "dt0c.img #n") of the team's kit inside the game's .img files. sources: EDIT.bin, Libertadores."""
    base = kit_owner(game, sources, team_id)[0]
    img, n = gamefiles.kit_entry_of(base, slot in ("ga", "gb"))
    body = afs.unpack_entry(afs.read_img_entry(gamefiles.img_path(game, img), n))[0]
    items = afs.Container(body).items
    k = 1 if slot in ("pb", "gb") else 0
    if k >= len(items):
        raise ValueError("%s #%d has no second kit." % (img, n))
    return afs.we00_image(afs.item_texture(items[k][1])).convert("RGBA"), "%s #%d" % (img, n)


# ------------------------------------------------------------------ new kit and preview
def plain_kit(shirt, shorts, socks, trim):
    """A one-colour kit to start painting."""
    im = Image.new("RGBA", (kit13.W, kit13.H), tuple(shirt) + (255,))
    d = ImageDraw.Draw(im)
    for region, rgb in (("shorts", shorts), ("socks", socks), ("trim", trim)):
        x0, y0, x1, y1 = kit13.REGIONS[region][0]
        d.rectangle([x0, y0, x1 - 1, y1 - 1], fill=tuple(rgb) + (255,))
    return im


def dressed(kit, numbers, font, values, name, number):
    """A copy of the kit with name and numbers drawn on it, for the 3D preview. Sizes and places are approximate
    (the game draws them itself from config.txt)."""
    im = kit.convert("RGBA").copy()

    def val(key):
        try:
            return float(values.get(key, NUMERIC[key][0]))
        except ValueError:
            return float(NUMERIC[key][0])

    digits = [int(c) for c in (number or "") if c in "0123456789"]

    def put_number(part, cx, y, h):
        if numbers is None or not digits:
            return
        sheet = numbers.convert("RGBA")
        ox, oy, cw, ch = DIGITS[part][:4]
        w = max(1, h // 2)
        x = int(cx - w * len(digits) / 2)
        for n in digits:
            g = sheet.crop((ox + n % 5 * cw, oy + n // 5 * ch, ox + n % 5 * cw + cw, oy + n // 5 * ch + ch))
            g = g.resize((w, h), Image.LANCZOS)
            im.paste(g, (x, int(y)), g)
            x += w

    cx = kit13.BACK_CENTRE_X
    put_number("back", cx, 190 - val("number.y") * 5, int(30 + val("number.size") * 4))
    if values.get("front.number.show") == "1":
        put_number("front", kit13.FRONT_CENTRE_X + (val("front.number.x") - 14) * 8,
                   200 - val("front.number.y") * 5, int(10 + val("front.number.size") * 4))
    side = values.get("shorts.number.location", "left")
    if side != "off":                       # the player's left leg is x 195..493
        put_number("shorts", (280 if side == "left" else 110) + (val("shorts.number.x") - 12) * 4,
                   465 - val("shorts.number.y") * 6, int(14 + val("shorts.number.size") * 2))

    if font is not None and name and values.get("name.show", "1") != "0":
        sheet = font.convert("RGBA")
        h = int(8 + val("name.size"))
        curve = {"type2": 4, "type3": 8, "type4": 13}.get(values.get("name.shape"), 0)
        glyphs = []
        for ch in name.upper():
            if ch in LETTERS:
                x0, x1, row = LETTERS[ch]
                g = sheet.crop((x0, row, x1, row + 32))
                glyphs.append(g.resize((max(1, (x1 - x0) * h // 28), h * 32 // 28), Image.LANCZOS))
            else:
                glyphs.append(Image.new("RGBA", (h // 2, 1)))
        total = sum(g.width + 2 for g in glyphs)
        if total > 210:                     # long names are squeezed, as the game does
            glyphs = [g.resize((max(1, g.width * 210 // total), g.height), Image.LANCZOS) for g in glyphs]
            total = sum(g.width + 2 for g in glyphs)
        x = cx - total // 2
        y = int(145 - val("name.y") * 4.5)
        for g in glyphs:
            t = (x + g.width / 2.0 - cx) / max(1.0, total / 2.0)
            im.paste(g, (x, y + int(curve * t * t)), g)
            x += g.width + 2
    return im
