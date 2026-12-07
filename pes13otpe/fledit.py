"""Football Life's option file (Documents/SPGAME/Football Life/2027/save/EDIT00000000).

The file is encrypted like PES 2016-2021 save files (pesXdecrypter by the 4chan Cup, public domain:
320-byte encryption header, Mersenne Twister key stream), with a master key of FL's own. The key is not
part of PES 6 Stealer: the user gives it (a 64-byte key file, or the "modified decrypter21.exe for
Football Life 2027" that carries it), and it is kept in the settings folder.

Decrypted data (PES 2021 layout, offsets as in 4ccEditor, checked on FL 2027's file):
  0x60  u16  edited players        0x64  u16  teams
  0x7C        players: 30000 x 312 B (only the edited ones are filled)
  0x8ED2FC    teams: 588 B each: id u32 @0, name UTF-8 70 B @104, short name 4 B @174
  0x9D4648    squads: 284 B each: team id u32, 40 player ids u32, 40 shirt numbers u16, 40 B
"""

import os
import struct

import numpy as np

HEADER = 320
FILE_HEADER = 208
KEY_SIZE = 64

P_START, P_SIZE, P_MAX = 0x7C, 312, 30000
T_START, T_SIZE = 0x8ED2FC, 588
R_START, R_SIZE = 0x9D4648, 284
GP_START, GP_SIZE, GP_LINEUP_OFF = 0xA09880, 628, 0x1E4


# ---------------------------------------------------------------- Mersenne Twister (mt19937ar)

class _MT:
    def __init__(self, key_words):
        mt = [0] * 624
        mt[0] = 19650218
        for i in range(1, 624):
            mt[i] = (1812433253 * (mt[i - 1] ^ (mt[i - 1] >> 30)) + i) & 0xFFFFFFFF
        i, j = 1, 0
        n = len(key_words)
        for _ in range(max(624, n)):
            mt[i] = ((mt[i] ^ ((mt[i - 1] ^ (mt[i - 1] >> 30)) * 1664525)) + key_words[j] + j) & 0xFFFFFFFF
            i += 1
            j += 1
            if i >= 624:
                mt[0] = mt[623]
                i = 1
            if j >= n:
                j = 0
        for _ in range(623):
            mt[i] = ((mt[i] ^ ((mt[i - 1] ^ (mt[i - 1] >> 30)) * 1566083941)) - i) & 0xFFFFFFFF
            i += 1
            if i >= 624:
                mt[0] = mt[623]
                i = 1
        mt[0] = 0x80000000
        self.mt = np.array(mt, dtype=np.uint32)
        self.i = 624

    def _twist(self):
        m = self.mt
        up, low = np.uint32(0x80000000), np.uint32(0x7FFFFFFF)
        mag = np.uint32(0x9908B0DF)
        for a in range(0, 623, 227):          # chunks whose inputs are already final
            b = min(a + 227, 623)
            y = (m[a:b] & up) | (m[a + 1:b + 1] & low)
            src = m[(np.arange(a, b) + 397) % 624]
            m[a:b] = src ^ (y >> 1) ^ np.where(y & 1, mag, np.uint32(0))
        y = (m[623] & up) | (m[0] & low)
        m[623] = m[396] ^ (y >> 1) ^ (mag if y & 1 else np.uint32(0))
        self.i = 0

    def words(self, n):
        out = np.empty(n, dtype=np.uint32)
        pos = 0
        while pos < n:
            if self.i >= 624:
                self._twist()
            take = min(624 - self.i, n - pos)
            y = self.mt[self.i:self.i + take].copy()
            y ^= y >> np.uint32(11)
            y ^= (y << np.uint32(7)) & np.uint32(0x9D2C5680)
            y ^= (y << np.uint32(15)) & np.uint32(0xEFC60000)
            y ^= y >> np.uint32(18)
            out[pos:pos + take] = y
            pos += take
            self.i += take
        return out


def _rol(a, s):
    return (a << np.uint32(s)) | (a >> np.uint32(32 - s))


def _ror(a, s):
    return (a >> np.uint32(s)) | (a << np.uint32(32 - s))


def crypt_stream(key, data):
    """pesXdecrypter's cryptStream (the same for encrypting and decrypting)."""
    n = len(data)
    nw = (n + 3) // 4
    mt = _MT(list(struct.unpack("<16I", key)))
    c = mt.words(4)
    r = mt.words(nw)
    # key word i = r[i] ^ c3 ^ c2 ^ c1 ^ c0, where c3 = ror(r[i-1],13), c2 = ror(r[i-2],6),
    # c1 = rol(r[i-3],5), c0 = ror(r[i-4],10); before that the first four words of the generator
    full = np.concatenate([np.zeros(4, dtype=np.uint32), r])
    k = r.copy()
    k ^= _ror(full[3:3 + nw], 13)
    k ^= _ror(full[2:2 + nw], 6)
    k ^= _rol(full[1:1 + nw], 5)
    k ^= _ror(full[0:nw], 10)
    # the first words use the generator's first four outputs (rotated as the chain goes)
    c0, c1, c2, c3 = (int(x) for x in c)
    rl = [int(x) for x in r[:4]]
    for i in range(min(4, nw)):
        k[i] = (rl[i] ^ c3 ^ c2 ^ c1 ^ c0) & 0xFFFFFFFF
        c0, c1, c2, c3 = _r32(c1, 15), _l32(c2, 11), _l32(c3, 7), _r32(rl[i], 13)
    ks = k.tobytes()[:n]
    return (np.frombuffer(bytes(data), dtype=np.uint8) ^ np.frombuffer(ks, dtype=np.uint8)).tobytes()


def _l32(a, s):
    return ((a << s) | (a >> (32 - s))) & 0xFFFFFFFF


def _r32(a, s):
    return ((a >> s) | (a << (32 - s))) & 0xFFFFFFFF


def _xor_rep(out, inp):
    out = bytearray(out)
    for i, b in enumerate(inp):
        out[i & 63] ^= b
    return bytes(out)


def _rev_longs(k):
    return b"".join(k[i * 8:i * 8 + 8][::-1] for i in range(8))


def _xor_long(b, p):
    return b"".join(struct.pack("<Q", struct.unpack_from("<Q", b, i * 8)[0] ^ p) for i in range(8))


def _headers(raw, key):
    hk = _xor_rep(raw[256:320], _rev_longs(key))
    eh = crypt_stream(hk, raw[:HEADER])
    eh = eh[:256] + raw[256:320]
    rk = _xor_rep(eh[:64], eh[64:320])
    fh = crypt_stream(_xor_long(rk, FILE_HEADER), raw[HEADER:HEADER + FILE_HEADER])
    return rk, fh


def key_fits(raw, key):
    """True when key opens this file (the sizes in its header add up to the file size)."""
    if len(raw) < HEADER + FILE_HEADER or len(key) != KEY_SIZE:
        return False
    _, fh = _headers(raw, key)
    ds, ls, dsc, sl = struct.unpack_from("<4I", fh, 64)
    return HEADER + FILE_HEADER + ds + ls + dsc + sl * 2 == len(raw)


def decrypt(raw, key):
    """The data part of the file (bytes). ValueError when the key does not open it."""
    if not key_fits(raw, key):
        raise ValueError("this key does not open the file")
    rk, fh = _headers(raw, key)
    ds, ls, dsc, sl = struct.unpack_from("<4I", fh, 64)
    p = HEADER + FILE_HEADER + dsc + ls
    return crypt_stream(_xor_long(rk, 2), raw[p:p + ds])


def find_key(blob, raw):
    """A 64-byte key inside blob (a key file or a decrypter .exe) that opens raw, or None."""
    if len(blob) == KEY_SIZE:
        return blob if key_fits(raw, blob) else None
    tried = set()
    for off in [14080] + list(range(0, len(blob) - KEY_SIZE + 1, 8)):
        if off in tried or off + KEY_SIZE > len(blob):
            continue
        tried.add(off)
        k = blob[off:off + KEY_SIZE]
        if len(set(k)) < 24:       # keys look random
            continue
        if key_fits(raw, k):
            return k
    return None


# ---------------------------------------------------------------- contents

def _cstr(b):
    return b.split(b"\0", 1)[0].decode("utf-8", errors="replace").strip()


class FLEdit:
    """Edited/created players, teams, squads and Game Plan lineup order of FL / PES 2021 EDIT00000000."""

    def __init__(self, data):
        from . import fl
        if len(data) < R_START:
            raise ValueError("unexpected FL option file layout")
        self.edited_players = struct.unpack_from("<H", data, 0x60)[0]
        n = struct.unpack_from("<H", data, 0x64)[0]
        self.players = {}
        for i in range(min(self.edited_players, P_MAX)):
            a = P_START + i * P_SIZE
            if a + P_SIZE > len(data):
                break
            rec = data[a:a + P_SIZE]
            pid = struct.unpack_from("<I", rec, 8)[0]
            if pid:
                self.players[pid] = fl.parse_player_rec(rec)
        self.teams = {}
        for i in range(n):
            a = T_START + i * T_SIZE
            tid = struct.unpack_from("<I", data, a)[0]
            self.teams[tid] = _cstr(data[a + 104:a + 174])
        raw_squads = {}
        for i in range(n):
            a = R_START + i * R_SIZE
            if a + R_SIZE > len(data):
                break
            tid = struct.unpack_from("<I", data, a)[0]
            if tid not in self.teams:
                raise ValueError("unexpected FL option file layout (squads)")
            ids = struct.unpack_from("<40I", data, a + 4)
            nums = struct.unpack_from("<40H", data, a + 164)
            raw_squads[tid] = list(zip(ids, nums))
        # Apply Game Plan starting XI order (0xA09880 + 0x1E4) when present
        gp_order = {}
        if len(data) >= GP_START + GP_SIZE:
            for i in range(n):
                a = GP_START + i * GP_SIZE
                if a + GP_SIZE > len(data):
                    break
                tid = struct.unpack_from("<I", data, a)[0]
                if tid in raw_squads:
                    gp_order[tid] = list(data[a + GP_LINEUP_OFF:a + GP_LINEUP_OFF + 40])
        self.squads = {}
        for tid, slots in raw_squads.items():
            order = gp_order.get(tid)
            if order:
                ordered, seen = [], set()
                for idx in order:
                    if idx < len(slots) and idx not in seen:
                        pid, num = slots[idx]
                        if pid:
                            ordered.append((pid, num))
                        seen.add(idx)
                for idx, (pid, num) in enumerate(slots):
                    if idx not in seen and pid:
                        ordered.append((pid, num))
                self.squads[tid] = ordered
            else:
                self.squads[tid] = [(pid, num) for pid, num in slots if pid]


def load(path, key):
    with open(path, "rb") as f:
        raw = f.read()
    return FLEdit(decrypt(raw, key))


def default_save_dir(source="fl2027"):
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    if source == "pes2021":
        p = os.path.join(docs, "KONAMI", "eFootball PES 2021 SEASON UPDATE")
        return p if os.path.isdir(p) else os.path.join(docs, "KONAMI")
    p = os.path.join(docs, "SPGAME", "Football Life")
    return p if os.path.isdir(p) else os.path.join(docs, "SPGAME")


def default_path(source="fl2027"):
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    if source == "pes2021":
        base = os.path.join(docs, "KONAMI", "eFootball PES 2021 SEASON UPDATE")
        if os.path.isdir(base):
            found = []
            for entry in os.listdir(base):
                f = os.path.join(base, entry, "save", "EDIT00000000")
                if os.path.isfile(f):
                    found.append(f)
            if found:
                found.sort(key=lambda p: os.stat(p).st_mtime, reverse=True)
                return found[0]
        return None
    fl_docs = os.path.join(docs, "SPGAME", "Football Life")
    for y in ("2027", "2026"):
        f = os.path.join(fl_docs, y, "save", "EDIT00000000")
        if os.path.isfile(f):
            return f
    return None
