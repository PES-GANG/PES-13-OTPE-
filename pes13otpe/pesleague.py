"""The club leagues of PES 2013: which teams each one has, its name and its logo (the layout comes from the
maintainer's PES-13-EDITOR).

- Teams: EDIT.bin, u16 team ids from STRUCT (slot 0 = header).
- Names: EDIT.bin, 196-byte competition records from COMP (two 76-byte UTF-8 names, flag bit 0 at +191).
- Logos: dt04.img #45..#73, one WE00 texture per entry, replaced through kitserver's afs2fs."""

import os
import shutil
import struct
import time

from . import afs, gamefiles

STRUCT = 5336492
COMP = 5331394
SPECIAL = (199, 200)                 # PES United / WE United: only used when chosen by hand

# default name, first slot, slots, competition record, logo entry of dt04.img
_LEAGUES = (("English League", 1, 20, 0, 45), ("Ligue 1", 21, 20, 2, 46), ("Serie A", 41, 20, 8, 47),
            ("Eredivisie", 61, 18, 6, 48), ("Liga BBVA", 79, 20, 10, 49), ("Liga Portuguesa", 99, 16, 12, 51),
            ("Liga do Brasil", 115, 20, 14, 52), ("PES League", 135, 18, 4, 50), ("WE League", 193, 18, 16, 71),
            ("Other European teams", 153, 24, -1, -1))


class PesLeague:
    def __init__(self, name, ids, record, logo):
        self.name, self.ids, self.record, self.logo = name, ids, record, logo

    def label(self):
        return "%s (%d teams)" % (self.name, len([i for i in self.ids if i not in SPECIAL]))


def leagues(eb):
    """The leagues of this EDIT.bin with their current names; [] when the table is not where it should be."""
    d = eb.data
    if len(d) < STRUCT + 211 * 2 or struct.unpack_from("<H", d, STRUCT)[0] != 1:
        return []
    out = []
    for name, start, size, record, logo in _LEAGUES:
        ids = [i for i in struct.unpack_from("<%dH" % size, d, STRUCT + start * 2) if i in eb.teams]
        if record >= 0:
            o = COMP + record * 196
            name = bytes(d[o:o + 76]).split(b"\0")[0].decode("utf-8", "replace") or name
        if ids:
            out.append(PesLeague(name, ids, record, logo))
    return out


def rename(eb, lg, name):
    if lg.record < 0 or not name.strip():
        raise ValueError("this group of teams has no competition name")
    b = name.strip().encode("utf-8")[:75].decode("utf-8", "ignore").encode("utf-8")
    o = COMP + lg.record * 196
    eb.data[o:o + 152] = b.ljust(76, b"\0") * 2
    eb.data[o + 191] |= 1


def write_logo(place, entry, img, stamp=None):
    """Replaces the logo in dt04.img #entry with an afs2fs file of the same format. Returns the path written."""
    if entry < 0:
        raise ValueError("this group of teams has no logo")
    ks = afs.kitserver_dir(place or "")
    roots = afs.afs2fs_roots(ks) if ks else []
    if not roots:
        raise ValueError("the league logo needs kitserver with an [afs2fs] img.dir")
    path = afs.afs2fs_file(roots, "dt04.img", entry)
    if path:
        with open(path, "rb") as f:
            src = f.read()
    else:
        src = afs.read_img_entry(os.path.join(os.path.dirname(ks), "img", "dt04.img"), entry)
    body, packed = afs.unpack_entry(src)
    count, table = struct.unpack_from("<II", body, 0)
    off, size = struct.unpack_from("<II", body, table) if count else (0, 0)
    old = body[off:off + size]
    if not off or old[:4] != b"WE00":
        raise ValueError("dt04.img #%d is not a logo" % entry)
    # only the texture changes: the rest of the entry (it has no name table) stays byte for byte
    new = gamefiles._emblem_texture(old, img, 256)
    out = body[:off] + new + body[off + size:]
    dest = path or os.path.join(roots[-1], "img", "dt04.img", "leaguelogo_%d.bin" % entry)
    if path:
        bak = os.path.join(ks, "editor-backups", "dt04.img")
        os.makedirs(bak, exist_ok=True)
        shutil.copyfile(path, os.path.join(bak, "%s.bak-%s" % (os.path.basename(path),
                                                               stamp or time.strftime("%Y%m%d-%H%M%S"))))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(afs.pack_entry(out, packed))
    return dest


def assign(fl_teams, lg, names, sure):
    """{fl id: team id} to replace a whole PES league: the sure name matches, then the other FL teams take the
    remaining places in order. names: {team id: name} of the teams that can be chosen."""
    free = [i for i in lg.ids if i in names and i not in SPECIAL]
    out = {k: v for k, v in sure.items() if v in free}
    rest = iter([i for i in free if i not in out.values()])
    for t in fl_teams:
        if t.id not in out:
            n = next(rest, None)
            if n is None:
                break
            out[t.id] = n
    return out
