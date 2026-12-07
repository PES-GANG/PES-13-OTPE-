"""Install stolen emblems and kits straight into the game's .img files (for games without kitserver).

- Emblem: dt04.img #77 (emblem_8080_<id>_r, doc 11).
- Kits: dt0c.img 6358 + 2B (goalkeeper) and 6359 + 2B (texture 0 home, texture 1 away), B = the team's kit base:
  u16 at 2 of its kits record in the EDIT.bin; when it is 256 or more, the base of its record in dt04.img #35
  (doc 15). Teams without a base (FFFF) have no kit of their own in the game: they need kitserver.

A changed entry is written in its own place when it fits (AFS entries are aligned to 2048), keeping the slot's
2048-byte sector count in the AFS table because PES 2013's CRI ADXF reader computes every entry's offset by summing
ceil(size / 2048) from entry 0 instead of reading the per-entry offsets. When a new entry is larger than its slot,
the .img is rebuilt sequentially so subsequent entries stay aligned. The first time an entry is changed, its original
table line and bytes are kept in <game>/OTPE-backups/<img>/<entry>.bin (restore() puts them back).
"""

import os
import struct
import zlib

from . import afs, assets, editbin as E

KIT_FIRST = 6358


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


def _backup_path(game, img, n):
    return os.path.join(game, "OTPE-backups", img, "%d.bin" % n)


def _pad2048(n):
    return (n + 2047) & ~2047


def _copy_range(src, dst, off, n, buf=1 << 20):
    src.seek(off)
    while n > 0:
        chunk = src.read(min(buf, n))
        if not chunk:
            break
        dst.write(chunk)
        n -= len(chunk)


def _write_entry(path, n, data, exact_size=False):
    """Write data into AFS entry n while keeping CRI ADXF's sequential 2048-byte sector layout intact.

    Returns True when the .img was rebuilt sequentially, False when updated in place.
    """
    with open(path, "r+b") as f:
        cnt, toc = _toc(f)
        fn_off, fn_size = struct.unpack("<II", f.read(8))
        off, size = toc[n]
        f.seek(0, 2)
        end = f.tell()
        next_offs = [o for o, s in toc if o > off]
        if fn_size > 0 and fn_off > off:
            next_offs.append(fn_off)
        room = min(next_offs + [end]) - off
        new_room = _pad2048(len(data))
        if not exact_size and len(data) <= room:
            toc_size = max(len(data), size) if size <= room else len(data)
            if _pad2048(toc_size) != room:
                toc_size = room
            f.seek(off)
            f.write(data + b"\0" * (room - len(data)))
            f.seek(8 + 8 * n)
            f.write(struct.pack("<II", off, toc_size))
            return False
        if exact_size and len(data) <= room and new_room == room:
            f.seek(off)
            f.write(data + b"\0" * (room - len(data)))
            f.seek(8 + 8 * n)
            f.write(struct.pack("<II", off, len(data)))
            return False

    delta = new_room - room
    tmp = path + ".otpe-tmp"
    try:
        with open(path, "rb") as src, open(tmp, "wb") as dst:
            cnt, toc = _toc(src)
            fn_off, fn_size = struct.unpack("<II", src.read(8))
            src.seek(0, 2)
            end = src.tell()
            first_off = min([o for o, s in toc if o > 0] + [end])
            dst.write(b"AFS\0" + struct.pack("<I", cnt))
            for i, (o, s) in enumerate(toc):
                if i == n:
                    dst.write(struct.pack("<II", off, len(data)))
                elif o > off:
                    dst.write(struct.pack("<II", o + delta, s))
                else:
                    dst.write(struct.pack("<II", o, s))
            new_fn_off = fn_off + delta if fn_off > off else fn_off
            dst.write(struct.pack("<II", new_fn_off, fn_size))
            hdr_end = 8 + 8 * cnt + 8
            if first_off > hdr_end:
                _copy_range(src, dst, hdr_end, first_off - hdr_end)
            if off > first_off:
                _copy_range(src, dst, first_off, off - first_off)
            dst.write(data + b"\0" * (new_room - len(data)))
            after = off + room
            if end > after:
                _copy_range(src, dst, after, end - after)
        os.replace(tmp, path)
    except BaseException:
        if os.path.isfile(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    return True


def replace_entry(game, img, n, data):
    path = os.path.join(game, "img", img)
    bak = _backup_path(game, img, n)
    if not os.path.isfile(bak):
        with open(path, "rb") as f:
            _, toc = _toc(f)
            off, size = toc[n]
            f.seek(off)
            old = f.read(size)
        os.makedirs(os.path.dirname(bak), exist_ok=True)
        with open(bak, "wb") as g:
            g.write(struct.pack("<II", off, size) + old)
    rebuilt = _write_entry(path, n, data, exact_size=False)
    return "%s #%d%s" % (img, n, " (rebuilt .img)" if rebuilt else "")


def restore(game, img, n):
    bak = _backup_path(game, img, n)
    b = open(bak, "rb").read()
    _, size = struct.unpack_from("<II", b, 0)
    _write_entry(os.path.join(game, "img", img), n, b[8:8 + size], exact_size=True)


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

def write_emblem(game, team_id, img):
    src = afs.read_img_entry(os.path.join(game, "img", "dt04.img"), 77)
    body, compressed = afs.unpack_entry(src)
    c = afs.Container(body)
    name = "emblem_8080_%04d_r" % team_id
    it = c.find(name)
    tag, item_compressed = b"\0\0", True
    if it is not None and it[1]:
        t = afs.item_texture(it[1])
        tag, item_compressed = t[4:6], afs._wesys(it[1])
    new = afs.pack_item(afs.we00_8bit(img, 128, tag), item_compressed)
    if it is not None:
        it[1] = new
    else:
        c.items.append([name, new])
    return replace_entry(game, "dt04.img", 77, afs.pack_entry(c.build(), compressed))


# ------------------------------------------------------------------ kits

def kit_base(eb, team, game):
    d = eb.data
    base = None
    for i in range(E.K_N):
        o = E.K_OFF + i * E.K_REC
        if (d[o] | d[o + 1] << 8) == team.id:
            base = d[o + 2] | d[o + 3] << 8
            break
    if base is None or base == 0xFFFF:
        return None
    if base >= 256:
        body, _ = afs.unpack_entry(afs.read_img_entry(os.path.join(game, "img", "dt04.img"), 35))
        base = None
        for p in range(32, len(body) - 315, 316):
            tid, b = struct.unpack_from("<HH", body, p)
            if tid == team.id:
                base = b
                break
    return base if base is not None and base < 256 else None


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


def write_kits(game, eb, team, kits):
    """kits: {'1st': kit_png, '2nd': ..., 'GK1st': ...}. Returns report lines."""
    base = kit_base(eb, team, game)
    if base is None:
        return ["  Kits: %s has no kit of its own in the game (no kit base): without kitserver they cannot be "
                "installed for this team." % team.name()]
    rep = []
    img = os.path.join(game, "img", "dt0c.img")
    pl = KIT_FIRST + 1 + 2 * base
    gk = KIT_FIRST + 2 * base
    if "1st" in kits or "2nd" in kits:
        old = afs.unpack_entry(afs.read_img_entry(img, pl))[0]
        c = afs.Container(old)
        texs = [afs.item_texture(it[1]) for it in c.items]
        for k, key in ((0, "1st"), (1, "2nd")):
            if key in kits and k < len(texs):
                texs[k] = _we00_kit(kits[key])
        rep.append(replace_entry(game, "dt0c.img", pl, _kit_entry(texs)))
    if "GK1st" in kits:
        t = _we00_kit(kits["GK1st"])
        rep.append(replace_entry(game, "dt0c.img", gk, _kit_entry([t, t])))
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
