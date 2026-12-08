"""Install stolen emblems and kits straight into the game's .img files (for games without kitserver).

- Emblem: Data Pack 6.0's dt0f.img #2739 when the team is there, else dt04.img #77 (doc 11). Only the bytes of the
  team's current emblem are changed: rebuilding the pack stops the game from starting.
- Kits: bases 0-255 in dt0c.img (6358 + 2B goalkeeper, 6359 + 2B home/away); bases 256-383 in Data Pack 6.0's
  dt0f.img (2741 + 2(B-256), +1). Without the Data Pack a base of 256 or more is taken from dt04.img #35 (doc 15).

Entries never move and no .img changes size: PES 2013 finds each entry by adding up the 2048-byte sector counts, and
rejects a Data Pack that grew. What does not fit gets fewer colours, or is refused. The first time an entry is
changed, its original table line and bytes are kept in <game>/OTPE-backups/<img>/<entry>.bin (restore() puts them back).
"""

import os
import struct
import zlib

import zopfli.zlib
from PIL import Image

from . import afs, assets, editbin as E

KIT_FIRST, DLC_KIT_FIRST = 6358, 2741


def game_dir(path):
    """The game folder from the game folder itself, its kitserver folder or the GDB folder."""
    if not path:
        return None
    p = os.path.normpath(path)
    for _ in range(3):
        if os.path.isfile(os.path.join(p, "img", "dt04.img")):
            return p
        p = os.path.dirname(p)
    return None


def _toc(f):
    f.seek(0)
    head = f.read(8)
    if head[:4] != b"AFS\0":
        raise ValueError("not an AFS file")
    n = struct.unpack_from("<I", head, 4)[0]
    f.seek(8)
    return n, [struct.unpack_from("<II", f.read(8)) for _ in range(n)]


def img_path(game, img):
    if img == "dt0f.img":
        return afs.find_dlc(game) or os.path.join(game, "img", img)
    return os.path.join(game, "img", img)


def _backup_path(game, img, n):
    return os.path.join(game, "OTPE-backups", img, "%d.bin" % n)


def _sectors(n):
    return (n + 2047) // 2048


def _entry_size(path, n):
    with open(path, "rb") as f:
        return _toc(f)[1][n][1]


def fits(game, img, n, length):
    return _sectors(length) <= _sectors(_entry_size(img_path(game, img), n))


def _write_entry(path, n, data, size=None):
    """Writes entry n in its own place. size: table size to set (default: the larger of old and new)."""
    with open(path, "r+b") as f:
        off, old = _toc(f)[1][n]
        if _sectors(len(data)) > _sectors(old):
            raise ValueError("%s #%d: %d bytes do not fit in its place (%d)" % (
                os.path.basename(path), n, len(data), _sectors(old) * 2048))
        f.seek(off)
        f.write(data + b"\0" * (_sectors(old) * 2048 - len(data)))
        f.seek(8 + 8 * n)
        f.write(struct.pack("<II", off, size if size is not None else max(old, len(data))))


def replace_entry(game, img, n, data):
    path = img_path(game, img)
    bak = _backup_path(game, img, n)
    if not fits(game, img, n, len(data)):
        raise ValueError("%s #%d: the new data does not fit in its place" % (img, n))
    if not os.path.isfile(bak):
        with open(path, "rb") as f:
            off, size = _toc(f)[1][n]
            f.seek(off)
            old = f.read(size)
        os.makedirs(os.path.dirname(bak), exist_ok=True)
        with open(bak, "wb") as g:
            g.write(struct.pack("<II", off, size) + old)
    _write_entry(path, n, data)
    return "%s #%d" % (img, n)


def restore(game, img, n):
    b = open(_backup_path(game, img, n), "rb").read()
    _, size = struct.unpack_from("<II", b, 0)
    _write_entry(img_path(game, img), n, b[8:8 + size], size=size)


def restore_all(game):
    """Puts back every entry kept in OTPE-backups. Returns how many."""
    root = os.path.join(game, "OTPE-backups")
    n = 0
    for img in (os.listdir(root) if os.path.isdir(root) else []):
        for f in os.listdir(os.path.join(root, img)):
            if f.endswith(".bin") and f[:-4].isdigit():
                restore(game, img, int(f[:-4]))
                os.remove(os.path.join(root, img, f))
                n += 1
    return n


# ------------------------------------------------------------------ emblem

COLOURS = (256, 128, 64, 48, 32, 24, 16, 12, 8)


def _emblem_texture(old, img, colours):
    """A texture with the format and size of the old WE00 one."""
    bits = old[7]
    w, h = struct.unpack_from("<HH", old, 8)
    po, xo = struct.unpack_from("<HH", old, 12)
    im = img.convert("RGBA")
    im.thumbnail((w, h), Image.LANCZOS)
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    canvas.paste(im, ((w - im.width) // 2, (h - im.height) // 2), im)
    q = canvas.quantize(colours, method=Image.FASTOCTREE)
    out = bytearray(old)
    if bits == 8:
        pal = bytes(q.getpalette("RGBA") or b"")
        out[po:po + 1024] = (pal + b"\0" * 1024)[:1024]
        out[xo:xo + w * h] = q.tobytes()
    elif bits == 32:
        out[xo:xo + w * h * 4] = (canvas if colours == 256 else q.convert("RGBA")).tobytes()
    else:
        raise ValueError("emblem texture format %d not supported" % bits)
    return bytes(out)


def patch_emblem(entry, name, img):
    """The pack entry with only the bytes of item `name` changed, or None when the pack has no such emblem."""
    if entry[3:8] != b"WESYS" or entry[2] != 0:
        raise ValueError("the emblem pack is not stored uncompressed")
    body = entry[16:]
    cnt, table = struct.unpack_from("<II", body, 0)
    for k in range(cnt):
        off, size, no = struct.unpack_from("<IIi", body, table + 12 * k)
        if off and no > 0 and body[no:body.index(b"\0", no)] == name.encode("ascii"):
            break
    else:
        return None
    item = body[off:off + size]
    packed = afs._wesys(item) and item[2] == 1
    old = afs.item_texture(item)
    for colours in COLOURS:
        tex = _emblem_texture(old, img, colours)
        if packed:
            z = zlib.compress(tex, 6)
            new = item[:8] + struct.pack("<II", len(z), len(tex)) + z
        else:
            new = tex
        if len(new) <= size:
            out = bytearray(entry)
            out[16 + off:16 + off + size] = new + b"\0" * (size - len(new))
            return bytes(out)
    raise ValueError("the emblem does not fit in the space of the current one")


def write_emblem(game, team_id, img):
    packs = ([("dt0f.img", 2739)] if afs.find_dlc(game) else []) + [("dt04.img", 77)]
    for item in afs.emblem_names(team_id):
        for name, n in packs:
            out = patch_emblem(afs.read_img_entry(img_path(game, name), n), item, img)
            if out is not None:
                return replace_entry(game, name, n, out)
    raise ValueError("the game has no emblem for team %d; adding one needs kitserver" % team_id)


# ------------------------------------------------------------------ kits

def kit_base(eb, team, game):
    """The kit base the game uses for a team (doc 15), or None. eb: EDIT.bin or a Libertadores database."""
    if hasattr(eb, "kit_base"):
        base = eb.kit_base(team)
    else:
        d = eb.data
        base = None
        for i in range(E.K_N):
            o = E.K_OFF + i * E.K_REC
            if (d[o] | d[o + 1] << 8) == team.id:
                base = d[o + 2] | d[o + 3] << 8
                break
    if base is None or base == 0xFFFF:
        return None
    dlc = afs.find_dlc(game)
    if base < 256 or (dlc and base < 384):
        return base
    body, _ = afs.unpack_entry(afs.read_img_entry(os.path.join(game, "img", "dt04.img"), 35))
    for p in range(32, len(body) - 315, 316):
        tid, b = struct.unpack_from("<HH", body, p)
        if tid == team.id:
            return b if b < 256 else None
    return None


def kit_entry_of(base, goalkeeper):
    """(img, entry) of a base's goalkeeper kit or of its home/away pair."""
    if base < 256:
        return "dt0c.img", KIT_FIRST + 2 * base + (0 if goalkeeper else 1)
    return "dt0f.img", DLC_KIT_FIRST + 2 * (base - 256) + (0 if goalkeeper else 1)


def _we00_kit(kit_png):
    """PES 2013 kit.png (8-bit palette with alpha, 1024x512) -> WE00 8-bit texture."""
    im = kit_png if kit_png.mode == "P" else assets.kit13.to_kit_png(kit_png)
    pal = bytes(im.getpalette("RGBA") or b"")
    pal = (pal + b"\0" * 1024)[:1024]
    w, h = im.size
    return b"WE00\0\0\x03\x08" + struct.pack("<HHHH", w, h, 0x10, 0x410) + pal + im.tobytes()


def _kit_entry(textures):
    """Container of unnamed WE00 textures, items aligned to 16, compressed (like the game's / PES-13-EDITOR's)."""
    cnt = len(textures)
    pos = 8 + 12 * cnt
    pos = (pos + 15) & ~15
    head = bytearray(struct.pack("<II", cnt, 8))
    data = bytearray()
    start = pos
    for t in textures:
        head += struct.pack("<IIi", pos, len(t), -16)
        data += t
        pos += len(t)
        pad = (-pos) % 16
        data += b"\0" * pad
        pos += pad
    body = bytes(head) + b"\0" * (start - len(head)) + bytes(data)
    return afs.pack_entry(body, compressed=True)


def _fitting_kit_entry(game, img, n, textures, new):
    """Entry bytes with textures[k] replaced by the PNGs of new {k: image}, with fewer colours until it fits."""
    for colours in (256, 128, 64, 48, 32, 16):
        texs = list(textures)
        for k, png in new.items():
            if colours < 256:
                png = png.convert("RGBA").quantize(colours, method=Image.FASTOCTREE)
            texs[k] = _we00_kit(png)
        data = _kit_entry(texs)
        if colours == 256 and not fits(game, img, n, len(data)):     # try harder before losing colours
            body = zlib.decompress(data[16:])
            z = zopfli.zlib.compress(body, numiterations=5)
            data = data[:8] + struct.pack("<II", len(z), len(body)) + z
        if fits(game, img, n, len(data)):
            return data
    raise ValueError("%s #%d: the kit does not fit in its place even with 16 colours" % (img, n))


def write_kits(game, eb, team, kits):
    """kits: {'1st': kit_png, '2nd': ..., 'GK1st': ...}. Returns report lines."""
    base = kit_base(eb, team, game)
    if base is None:
        return ["  Kits: %s has no kit of its own in the game (no kit base): without kitserver they cannot be "
                "installed for this team." % team.name()]
    rep = []
    for goalkeeper in (False, True):
        keys = {0: "GK1st", 1: "GK1st"} if goalkeeper else {0: "1st", 1: "2nd"}
        new = {k: kits[v] for k, v in keys.items() if v in kits}
        if not new:
            continue
        img, n = kit_entry_of(base, goalkeeper)
        old = afs.unpack_entry(afs.read_img_entry(img_path(game, img), n))[0]
        texs = [afs.item_texture(it[1]) for it in afs.Container(old).items]
        new = {k: v for k, v in new.items() if k < len(texs)}
        rep.append(replace_entry(game, img, n, _fitting_kit_entry(game, img, n, texs, new)))
    return ["  Kits (game files, base %d): %s." % (base, "; ".join(rep))]


def steal_kits(game, files, fl_team, eb, team):
    from . import flkits
    kits = {}
    for k in flkits.team_kits(files, fl_team.id):
        if k.kind in ("1st", "2nd", "GK1st") and k.kind not in kits and k.texture:
            img = flkits.texture(files, k.texture)
            if img is not None:
                kits[k.kind] = assets.convert(img)
    if not kits:
        return ["  Kits: none converted."]
    return write_kits(game, eb, team, kits)
