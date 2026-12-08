"""PES 2013 .img (AFS) entries, their containers and WE00 textures, and afs2fs replacement files (docs 04, 10, 11).

Emblem packs (dt04.img #77 in the original game, dt0f.img #2739 in patches) are a container saved without compression
(`00 01 00 WESYS`, u32 body size, u32 0) whose items are compressed one by one (`00 00 01 WESYS`, u32 zlib size,
u32 real size, zlib) and hold WE00 textures named emblem_8080_<team id, 4 digits>_r (licensed) or _f (the
unlicensed teams: the game never reads an _r item for those).
The .img files are never rewritten: changed entries go to the afs2fs folder (kitserver config.txt, [afs2fs] img.dir).
"""

import glob
import os
import re
import shutil
import struct
import time
import zlib

from PIL import Image


# ------------------------------------------------------------------ AFS and afs2fs

def read_img_entry(img_path, n):
    with open(img_path, "rb") as f:
        head = f.read(8)
        if head[:4] != b"AFS\0":
            raise ValueError("%s is not an AFS file" % img_path)
        f.seek(8 + 8 * n)
        off, size = struct.unpack("<II", f.read(8))
        f.seek(off)
        return f.read(size)


def kitserver_dir(path):
    """The kitserver folder from the GDB folder, the kitserver folder or the game folder."""
    if not path:
        return None
    for p in (path, os.path.dirname(path.rstrip("\\/")), os.path.join(path, "kitserver")):
        if os.path.isfile(os.path.join(p, "config.txt")) and os.path.isdir(os.path.join(p, "GDB")):
            return p
    return None


def afs2fs_roots(ks):
    """img.dir roots of [afs2fs] in kitserver/config.txt (the last one wins in the game)."""
    roots, section = [], ""
    try:
        text = open(os.path.join(ks, "config.txt"), "rb").read().decode("utf-8-sig", "replace")
    except OSError:
        return roots
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("["):
            section = s.lower()
        elif section == "[afs2fs]":
            m = re.match(r'img\.dir\s*=\s*"?([^"]+)"?', s)
            if m:
                p = m.group(1).strip()
                roots.append(os.path.normpath(p if os.path.isabs(p) else os.path.join(ks, p)))
    return roots


def afs2fs_file(roots, img_name, n):
    """The afs2fs file that replaces entry n of img_name (the last root that has one), or None."""
    found = None
    for r in roots:
        for f in glob.glob(os.path.join(r, "img", img_name, "*_%d.bin" % n)):
            found = f
    return found


def attached(game):
    """Whether kitserver is attached to the game: pes2013.exe loads <folder>\\kload (True when there is no exe)."""
    exe = os.path.join(game, "pes2013.exe")
    if not os.path.isfile(exe):
        return True
    with open(exe, "rb") as f:
        return b"\\kload" in f.read().lower()


def find_dlc(game):
    """The dt0f.img of Data Pack 6.0 (ProgramData download folder first, then img), or None (doc 17)."""
    pd = os.environ.get("ProgramData") or r"C:\ProgramData"
    for p in (os.path.join(pd, "KONAMI", "Pro Evolution Soccer 2013", "download", "dt0f.img"),
              os.path.join(game or "", "img", "dt0f.img")):
        try:
            with open(p, "rb") as f:
                head = f.read(8)
                if head[:4] != b"AFS\0" or struct.unpack_from("<I", head, 4)[0] <= 2001:
                    continue
                f.seek(8 + 8 * 1997)
                if struct.unpack("<II", f.read(8))[1] > 0:
                    return p
        except OSError:
            continue
    return None


# ------------------------------------------------------------------ containers

def _wesys(b):
    return len(b) >= 16 and b[3:8] == b"WESYS"


def unpack_entry(b):
    """Entry bytes -> (container body, whether it was zlib-compressed)."""
    if _wesys(b):
        if b[2] == 1:
            return zlib.decompress(b[16:]), True
        return b[16:16 + struct.unpack_from("<I", b, 8)[0]], False
    return b, False


def pack_entry(body, compressed=False):
    if compressed:
        z = zlib.compress(body, 9)
        return b"\x00\x01\x01WESYS" + struct.pack("<II", len(z), len(body)) + z
    return b"\x00\x01\x00WESYS" + struct.pack("<II", len(body), 0) + body


class Container:
    """Items of a container: list of [name, data] (data may be b"" for empty slots)."""

    def __init__(self, body):
        cnt, st = struct.unpack_from("<II", body, 0)
        self.items = []
        for k in range(cnt):
            off, size, no = struct.unpack_from("<IIi", body, st + 12 * k)
            name = body[no:body.index(b"\0", no)].decode("ascii", "replace") if no > 0 else None
            self.items.append([name, bytes(body[off:off + size]) if off else b""])

    def find(self, name):
        for it in self.items:
            if it[0] == name:
                return it
        return None

    def build(self):
        cnt = len(self.items)
        table = 8 + 12 * cnt
        pos = (table + 3) & ~3
        data, entries = bytearray(), []
        for name, b in self.items:
            if b:
                pad = (-pos) % 4
                data += b"\0" * pad
                pos += pad
                entries.append([pos, len(b)])
                data += b
                pos += len(b)
            else:
                entries.append([0, 0])
        pad = (-((table + 3 & ~3) + len(data))) % 4
        data += b"\0" * pad
        names_start = (table + 3 & ~3) + len(data)
        names = bytearray()
        for (name, _), e in zip(self.items, entries):
            if name is None:
                e.append(0)
            else:
                e.append(names_start + len(names))
                names += name.encode("ascii") + b"\0"
                names += b"\0" * ((-len(names)) % 4)
        out = bytearray(struct.pack("<II", cnt, 8))
        for off, size, no in entries:
            out += struct.pack("<IIi", off, size, no)
        out += b"\0" * (((table + 3) & ~3) - table)
        return bytes(out + data + names)


# ------------------------------------------------------------------ WE00 textures

def we00_8bit(img, size=128, tag=b"\0\0"):
    """RGBA image -> WE00 8-bit texture (256-colour RGBA palette), fitted in size x size."""
    im = img.convert("RGBA")
    im.thumbnail((size, size), Image.LANCZOS)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.paste(im, ((size - im.width) // 2, (size - im.height) // 2), im)
    q = canvas.quantize(256, method=Image.FASTOCTREE)
    pal = bytes(q.getpalette("RGBA") or b"")
    pal = (pal + b"\0" * 1024)[:1024]
    head = b"WE00" + tag + b"\x03\x08" + struct.pack("<HHHH", size, size, 0x10, 0x410)
    return head + pal + q.tobytes()


def we00_image(t):
    bits = t[7]
    w, h = struct.unpack_from("<HH", t, 8)
    po, xo = struct.unpack_from("<HH", t, 12)
    if bits == 8:
        im = Image.frombytes("P", (w, h), bytes(t[xo:xo + w * h]))
        im.putpalette(bytes(t[po:po + 1024]), rawmode="RGBA")
        return im.convert("RGBA")
    if bits == 32:
        return Image.frombytes("RGBA", (w, h), bytes(t[xo:xo + w * h * 4]))
    raise ValueError("texture format %d not supported" % bits)


def item_texture(b):
    """Item bytes (compressed one by one, or plain) -> WE00 bytes."""
    if _wesys(b):
        return zlib.decompress(b[16:]) if b[2] == 1 else b[16:]
    return b


def pack_item(we00, compressed=True):
    if not compressed:
        return we00
    z = zlib.compress(we00, 9)
    return b"\x00\x00\x01WESYS" + struct.pack("<II", len(z), len(we00)) + z


# ------------------------------------------------------------------ emblem packs

PACKS = (("dt04.img", 77, "emblems"), ("dt0f.img", 2739, "emblems"))


def emblem_names(team_id):
    """The names the team's emblem can have, the one the game prefers first."""
    return ["emblem_8080_%04d_%s" % (team_id, s) for s in "fr"]


def write_emblem(game_or_gdb, team_id, img, stamp=None):
    """Puts img as the team's emblem in the game's emblem pack (dt04.img #77) through afs2fs, and in a patch's
    pack (dt0f.img #2739) when the patch has one. Returns report lines; raises ValueError when impossible."""
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    ks = kitserver_dir(game_or_gdb)
    if ks is None:
        raise ValueError("kitserver folder not found (choose the kitserver GDB folder at the top)")
    game = os.path.dirname(ks)
    roots = afs2fs_roots(ks)
    if not roots:
        raise ValueError("kitserver config.txt has no [afs2fs] img.dir")
    rep = []
    for img_name, n, stem in PACKS:
        path = afs2fs_file(roots, img_name, n)
        if path is not None:
            src = open(path, "rb").read()
        elif img_name == "dt04.img":
            src = read_img_entry(os.path.join(game, "img", img_name), n)
        elif find_dlc(game):
            src = read_img_entry(find_dlc(game), n)
        else:
            continue                                  # dt0f #2739 is empty in the original game
        body, compressed = unpack_entry(src)
        c = Container(body)
        for name in [n for n in emblem_names(team_id) if c.find(n)] or ["emblem_8080_%04d_r" % team_id]:
            it = c.find(name)
            old_tag, item_compressed = b"\0\0", True
            if it is not None and it[1]:
                t = item_texture(it[1])
                old_tag, item_compressed = t[4:6], _wesys(it[1])
            new = pack_item(we00_8bit(img, 128, old_tag), item_compressed)
            if it is not None:
                it[1] = new
            else:
                c.items.append([name, new])
        out = pack_entry(c.build(), compressed)
        dest = path or os.path.join(roots[-1], "img", img_name, "%s_%d.bin" % (stem, n))
        if path is not None:
            bak = os.path.join(ks, "editor-backups", img_name)
            os.makedirs(bak, exist_ok=True)
            shutil.copyfile(path, os.path.join(bak, "%s.bak-%s" % (os.path.basename(path), stamp)))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(out)
        rep.append("%s #%d (%s)" % (img_name, n, os.path.relpath(dest, ks)))
    return rep


def read_emblem(game_or_gdb, team_id):
    """The team's emblem as the game will show it (afs2fs file first), or None."""
    ks = kitserver_dir(game_or_gdb)
    if ks is None:
        return None
    roots = afs2fs_roots(ks)
    path = afs2fs_file(roots, "dt04.img", 77)
    src = open(path, "rb").read() if path else read_img_entry(os.path.join(os.path.dirname(ks), "img", "dt04.img"), 77)
    c = Container(unpack_entry(src)[0])
    it = next((c.find(n) for n in emblem_names(team_id) if c.find(n)), None)
    return we00_image(item_texture(it[1])) if it and it[1] else None
