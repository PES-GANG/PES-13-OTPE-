"""Copa Libertadores teams: databases of their own in the game's .img files, not in the EDIT.bin (doc 17).

Game 1.00: dt04.img #36, #38-#43. With Data Pack 6.0: Libertadores 2012 (dt0f.img #1985-#1992) and 2013 (#1994-#2001).
Lib offers the same methods as editbin.EditBin, so the Stealer plans and applies on it unchanged. A new player takes
the record of one who leaves, so ids (and the #1984 / #1993 id lists) stay as they are.
"""

import os
import shutil
import struct
import time

import zopfli.zlib

from . import afs, editbin as E, gamefiles

HEAD, TAC_REC = 32, 132
NAME_BLOCK = E.LANGS * E.LANG_LEN + 4       # 20 names + short name: the block the EDIT.bin keeps copies of

# label, short label, image, entries
BASE = ("Copa Libertadores", "Libertadores", "dt04.img",
        {"players": 36, "tactics": 38, "names": 39, "squads": 40, "extra": 41, "kits": 43})
DLC = (("Copa Libertadores 2012", "Lib 2012", "dt0f.img",
        {"players": 1985, "tactics": 1987, "names": 1988, "squads": 1989, "extra": 1990, "kits": 1992}),
       ("Copa Libertadores 2013", "Lib 2013", "dt0f.img",
        {"players": 1994, "tactics": 1996, "names": 1997, "squads": 1998, "extra": 1999, "kits": 2001}))


def load_all(game, main):
    return [Lib(game, main, *spec) for spec in (DLC if afs.find_dlc(game) else (BASE,))]


def _pack(body):
    """A compressed entry, as small as zlib gets (zopfli): the room left in the game's .img entries is tiny."""
    z = zopfli.zlib.compress(body)
    return b"\x00\x01\x01WESYS" + struct.pack("<II", len(z), len(body)) + z


def _records(body, size):
    end = HEAD + struct.unpack_from("<I", body, 12)[0]
    return range((end - HEAD) // size)


class Lib(E.EditBin):
    def __init__(self, game, main, label, short, img, entries):
        self.game, self.main = game, main
        self.label, self.short, self.img, self.entries = label, short, img, entries
        self.ks = afs.kitserver_dir(game) if afs.attached(game) else None
        self.use_kitserver = self.ks is not None
        self.revision = 0
        self.renamed = set()
        self.body = {k: bytearray(afs.unpack_entry(self._read(img, n))[0]) for k, n in entries.items()}
        self.original = {k: bytes(v) for k, v in self.body.items()}
        self.index()

    # -------------------------------------------------- reading
    def _override(self, img, n):
        return afs.afs2fs_file(afs.afs2fs_roots(self.ks), img, n) if self.ks else None

    def _read(self, img, n):
        f = self._override(img, n)
        if f:
            with open(f, "rb") as g:
                return g.read()
        return afs.read_img_entry(gamefiles.img_path(self.game, img), n)

    @property
    def data(self):
        return self.body["players"]

    def padr(self, pid):
        return HEAD + self.pidx[pid] * E.P_REC

    def index(self):
        self.pidx = {}
        for i in _records(self.data, E.P_REC):
            pid = struct.unpack_from("<I", self.data, HEAD + i * E.P_REC)[0]
            if pid:
                self.pidx[pid] = i
        self.teams = {}
        names = self.body["names"]
        for i in _records(names, E.N_REC):
            o = HEAD + i * E.N_REC
            tid = struct.unpack_from("<H", names, o + 1444)[0]
            if tid == 0 or tid in self.teams:
                continue
            t = E.Team()
            t.id, t.n_idx, t.s_idx, t.t_idx = tid, i, None, None
            t.names = [E.cstr(names, o + k * E.LANG_LEN, E.LANG_LEN) for k in range(E.LANGS)]
            t.abbr = E.cstr(names, o + 1440, 4)
            self.teams[tid] = t
        for i in _records(self.body["squads"], E.S_REC):
            tid = struct.unpack_from("<I", self.body["squads"], HEAD + i * E.S_REC)[0]
            if tid in self.teams:
                self.teams[tid].s_idx = i
        for i in _records(self.body["tactics"], TAC_REC):
            tid = struct.unpack_from("<H", self.body["tactics"], HEAD + i * TAC_REC)[0]
            if tid in self.teams:
                self.teams[tid].t_idx = i
        self.revision += 1

    # -------------------------------------------------- squads, tactics, kits
    def squad(self, team):
        a = HEAD + team.s_idx * E.S_REC
        ids = struct.unpack_from("<32I", self.body["squads"], a + 4)
        nums = self.body["squads"][a + 132:a + 164]
        return [(ids[k], nums[k]) for k in range(E.SLOTS)]

    def set_squad(self, team, entries):
        a = HEAD + team.s_idx * E.S_REC
        entries = [e for e in list(entries)[:E.SLOTS]]
        entries += [(0, 0)] * (E.SLOTS - len(entries))
        struct.pack_into("<32I", self.body["squads"], a + 4, *[e[0] for e in entries])
        self.body["squads"][a + 132:a + 164] = bytes((e[1] & 0xFF) if e[0] else 0xFF for e in entries)
        self.revision += 1

    def roles(self, team):
        if team.t_idx is None:
            return [0, 9, 3, 3, 8, 21, 17, 19, 23, 22, 38]
        a = HEAD + team.t_idx * TAC_REC + 79
        return list(self.body["tactics"][a:a + 11])

    def takers(self, team):
        a = HEAD + team.t_idx * TAC_REC + 2
        return list(self.body["tactics"][a:a + 7])

    def set_takers(self, team, values):
        a = HEAD + team.t_idx * TAC_REC + 2
        self.body["tactics"][a:a + 7] = bytes(v & 0xFF for v in values)

    def kit_base(self, team):
        kits = self.body["kits"]
        for i in _records(kits, E.K_REC):
            tid, base = struct.unpack_from("<HH", kits, HEAD + i * E.K_REC)
            if tid == team.id:
                return base
        return None

    # -------------------------------------------------- names
    def rename_team(self, team, name, abbr):
        names = self.body["names"]
        o = HEAD + team.n_idx * E.N_REC
        old_block = bytes(names[o:o + NAME_BLOCK])
        for k in range(E.LANGS):
            if k not in (5, 12, 13):
                E.put_str(names, o + k * E.LANG_LEN, E.LANG_LEN, name)
                team.names[k] = name
        E.put_str(names, o + 1440, 4, abbr[:3])
        team.abbr = abbr[:3]
        # sub-item 3 of the extra entry: 72 B name + 4 B short name + 76 B internal key (kept as it is)
        extra = self.body["extra"]
        at, length = struct.unpack_from("<II", extra, 8 + 3 * 12)
        i = team.n_idx
        if (i + 1) * 152 <= length:
            E.put_str(extra, at + i * 152, 72, name)
            E.put_str(extra, at + i * 152 + 72, 4, abbr[:3])
        self._copy_to_edit(team.id, old_block, bytes(names[o:o + NAME_BLOCK]))
        self.renamed.add(team.id)

    def _copy_to_edit(self, tid, old, new):
        """The game shows the names kept in the EDIT.bin: replace every copy of the old block there."""
        d = self.main.data
        p = d.find(old) if old[0] else -1
        while p >= 0:
            d[p:p + NAME_BLOCK] = new
            p = d.find(old, p + NAME_BLOCK)
        for i in range(E.N_N):
            o = E.N_OFF + i * E.N_REC
            if struct.unpack_from("<H", d, o + 1444)[0] == tid:
                d[o:o + NAME_BLOCK] = new

    def _base_mirror(self):
        """With the Data Pack, dt04.img #39 / #41 keep their own copy of the names: {entry: new body}."""
        out = {}
        if self.img != "dt0f.img" or not self.renamed:
            return out
        names = bytearray(afs.unpack_entry(self._read("dt04.img", 39))[0])
        extra = bytearray(afs.unpack_entry(self._read("dt04.img", 41))[0])
        before = bytes(names), bytes(extra)
        mine_x = self.body["extra"]
        at_mine = struct.unpack_from("<I", mine_x, 8 + 3 * 12)[0]
        at, length = struct.unpack_from("<II", extra, 8 + 3 * 12)
        for tid in self.renamed:
            i = self.teams[tid].n_idx
            for r in _records(names, E.N_REC):
                o = HEAD + r * E.N_REC
                if struct.unpack_from("<H", names, o + 1444)[0] == tid:
                    src = HEAD + i * E.N_REC
                    names[o:o + NAME_BLOCK] = self.body["names"][src:src + NAME_BLOCK]
            rec = mine_x[at_mine + i * 152:at_mine + (i + 1) * 152]
            for r in range(at, at + length - 151, 152):
                if rec[76] and extra[r + 76:r + 152] == rec[76:152]:
                    extra[r:r + 76] = rec[:76]
        if bytes(names) != before[0]:
            out[39] = bytes(names)
        if bytes(extra) != before[1]:
            out[41] = bytes(extra)
        return out

    # -------------------------------------------------- saving
    def snapshot(self):
        return ({k: bytes(v) for k, v in self.body.items()}, set(self.renamed), bytes(self.main.data))

    def rollback(self, state):
        body, renamed, main = state
        self.body = {k: bytearray(v) for k, v in body.items()}
        self.renamed = set(renamed)
        self.main.data[:] = main
        self.main.index()
        self.index()

    def modified(self):
        return any(bytes(v) != self.original[k] for k, v in self.body.items())

    def prepare(self):
        """[(img, entry, bytes)] to write; raises ValueError when writing into the .img and something does not fit."""
        out = [(self.img, self.entries[k], _pack(bytes(v)))
               for k, v in self.body.items() if bytes(v) != self.original[k]]
        out += [("dt04.img", n, _pack(v)) for n, v in self._base_mirror().items()]
        if not self.use_kitserver:
            for img, n, data in out:
                if not gamefiles.fits(self.game, img, n, len(data)):
                    raise ValueError("%s: the new %s #%d does not fit in its place inside the game's file "
                                     "(with kitserver there is no limit)." % (self.label, img, n))
        return out

    def save(self):
        """Writes the changed entries (kitserver afs2fs, or in place with a backup). Returns what was written."""
        done = []
        if not self.modified():
            return done
        for img, n, data in self.prepare():
            if self.use_kitserver:
                roots = afs.afs2fs_roots(self.ks)
                if not roots:
                    raise ValueError("kitserver config.txt has no [afs2fs] img.dir")
                dest = afs.afs2fs_file(roots, img, n)
                if dest:
                    bak = os.path.join(self.ks, "editor-backups", img)
                    os.makedirs(bak, exist_ok=True)
                    shutil.copyfile(dest, os.path.join(bak, "%s.bak-%s" % (os.path.basename(dest),
                                                                          time.strftime("%Y%m%d-%H%M%S"))))
                else:
                    dest = os.path.join(roots[-1], "img", img, "otpe_%d.bin" % n)
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                with open(dest, "wb") as f:
                    f.write(data)
                done.append("%s #%d (afs2fs)" % (img, n))
            else:
                done.append(gamefiles.replace_entry(self.game, img, n, data))
        self.original = {k: bytes(v) for k, v in self.body.items()}
        self.renamed.clear()
        return done
