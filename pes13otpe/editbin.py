"""PES 2013 (PC) EDIT.bin: encryption, players, team names, squads and tactics.

Formats: github.com/javierchileno33/pes-2013-conocimietnos (docs 01, 02, 03). Offsets are absolute in the
decrypted file. Player ids are the u32 at 0 of each 228-byte record; teams are joined by their id, never by
position.
"""

import binascii
import os
import struct
import time
import zlib

import numpy as np

MAGIC = b"\x00\x00\x73\xf5"
SIZE = 7906768

P_OFF, P_REC, P_N = 808, 228, 12000
N_OFF, N_REC, N_N = 2736808, 1460, 610
S_OFF, S_REC, S_N = 3685968, 164, 480
K_OFF, K_REC, K_N = 3764688, 316, 480
T_OFF, T_REC, T_N = 3916368, 2756, 480
LANGS, LANG_LEN = 20, 72
SLOTS = 32
FORM_OFF = 1628          # first of the 4 formation copies (the one the game uses)
FORM_LEN = 196
EMB_OFF, EMB_W, EMB_N = 5380840, 128, 50   # edited emblems (doc 13; 756 bytes before the old 5,381,596)
EMB_SIZE = EMB_W * EMB_W * 3
EMB_USED = EMB_OFF + 51 * EMB_SIZE          # one byte per slot, 1 = in use (set by the game with the emblem)
EMB_FLAG = 0x200000                         # names record u32 at 1456: the team uses an edited emblem
NATIONAL_MAX_ID = 99     # team ids 1..99 are national teams (assumption, see docs)

# registered position codes (byte 121 bits 4-7)
POS = ("GK", "CWP", "CB", "LB", "RB", "DMF", "CMF", "LMF", "RMF", "AMF", "LWF", "RWF", "SS", "CF")
# byte whose bit 7 says the player can play that position (same order as POS)
POS_BYTE = (122, 123, 124, 135, 136, 126, 128, 137, 138, 130, 140, 142, 132, 133)

ABIL = ("Attack", "Defence", "Body balance", "Stamina", "Top speed", "DEF awareness", "Responsiveness",
        "Explosive power", "Dribble accuracy", "Dribble speed", "Short pass accuracy", "Short pass speed",
        "Long pass accuracy", "Long pass speed", "Shot accuracy", "Shot power", "Tactical awareness",
        "Free kick accuracy", "Swerve", "Header accuracy", "Jump", "Teamwork", "Technique", "ATK awareness",
        "Mentality", "Goalkeeping")
ABIL_BYTE = 122          # 26 bytes, bits 0-6; bit 7 = a flag (positions above, cards below)

# cards: name -> (byte, bit)   (doc 02; names doc 06)
CARDS = {}
for _i in range(8):
    CARDS["S%02d" % (5 + _i)] = (150, _i)
    CARDS["P%02d" % (2 + _i)] = (158, _i)
    CARDS["P%02d" % (10 + _i)] = (159, _i)
CARDS.update({"S23": (151, 7), "S13": (152, 7), "S25": (153, 6), "S17": (153, 7), "S24": (155, 1),
              "S16": (155, 2), "S18": (155, 7), "S19": (156, 0), "S20": (156, 1), "S15": (157, 3),
              "S21": (157, 4), "H01": (157, 5), "H02": (157, 6), "P01": (157, 7), "P18": (161, 0),
              "P19": (161, 1), "S14": (162, 0), "S22": (162, 4), "S28": (125, 7), "S26": (127, 7),
              "S27": (129, 7), "S29": (131, 7), "S04": (134, 7), "S01": (139, 7), "S02": (141, 7),
              "S03": (143, 7), "P21": (144, 7), "P20": (145, 7), "P23": (146, 7), "P22": (147, 7)})

# simple fields: name -> (byte, first bit, width, bytes read little-endian)
F = {
    "foot": (120, 0, 1, 1), "reg_pos": (121, 4, 4, 1),
    "weak_use": (148, 3, 3, 1), "injury": (148, 6, 2, 1),
    "form": (149, 0, 3, 1), "weak_acc": (149, 3, 3, 1), "side": (149, 6, 2, 1),
    "weight": (164, 7, 7, 2), "hair_id": (168, 0, 11, 4), "face_id": (168, 16, 11, 4),
    "nationality": (216, 0, 12, 2), "age": (218, 0, 5, 1), "height": (224, 0, 8, 1),
}


# ------------------------------------------------------------------ encryption (doc 01)

_A = _C = None


def _streams(n):
    """a^k and c*(1+a+..+a^(k-1)) mod 2^32 for k < n: the LCG from any start key in one vector step."""
    global _A, _C
    if _A is None or len(_A) < n:
        a = np.full(n, 1103515245, dtype=np.uint32)
        a[0] = 1
        with np.errstate(over="ignore"):
            A = np.cumprod(a, dtype=np.uint32)
            C = np.zeros(n, dtype=np.uint32)
            C[1:] = np.cumsum(A[:-1], dtype=np.uint32) * np.uint32(12345)
        _A, _C = A, C
    return _A[:n], _C[:n]


def _xor(b, start, end, key):
    n = end - start
    if n <= 0:
        return
    A, C = _streams(n)
    with np.errstate(over="ignore"):
        k = (A * np.uint32(key & 0xFFFFFFFF) + C).astype(np.uint32)
    sh = ((k >> 16) & 15).astype(np.int32)
    ks = (k.view(np.int32) >> sh) & 0xFF            # arithmetic shift of the signed key
    seg = np.frombuffer(b, dtype=np.uint8, count=n, offset=start).copy()
    seg ^= ks.astype(np.uint8)
    b[start:end] = seg.tobytes()


def crc16(b, off, n):
    """CRC-16/XMODEM (poly 0x1021, MSB first, init 0), negated."""
    return (~binascii.crc_hqx(bytes(b[off:off + n]), 0)) & 0xFFFF


def decrypt(data):
    b = bytearray(data)
    if b[:4] != MAGIC:
        raise ValueError("not a PES 2013 save file")
    k1 = struct.unpack_from("<H", b, 774)[0]
    _xor(b, 4, 774, k1)
    k2 = k1 ^ struct.unpack_from("<H", b, 772)[0]
    _xor(b, 776, len(b), k2)
    return b


def encrypt(plain):
    b = bytearray(plain)
    b[784:788] = b"\0\0\0\0"
    struct.pack_into("<I", b, 784, zlib.crc32(bytes(b[776:])) & 0xFFFFFFFF)
    struct.pack_into("<H", b, 772, crc16(b, 776, len(b) - 776))
    struct.pack_into("<H", b, 774, crc16(b, 0, 774))
    k1 = struct.unpack_from("<H", b, 774)[0]
    k2 = k1 ^ struct.unpack_from("<H", b, 772)[0]
    _xor(b, 776, len(b), k2)
    _xor(b, 4, 774, k1)
    return b


# ------------------------------------------------------------------ helpers

def cstr(b, off, n):
    raw = bytes(b[off:off + n]).split(b"\0", 1)[0]
    return raw.decode("utf-8", "replace")


def put_str(b, off, n, s):
    """UTF-8, cut on a character boundary so it fits with its terminating zero."""
    raw = s.encode("utf-8")[:n - 1]
    while raw:
        try:
            raw.decode("utf-8")
            break
        except UnicodeDecodeError:
            raw = raw[:-1]
    b[off:off + n] = raw + b"\0" * (n - len(raw))


class Team:
    __slots__ = ("id", "names", "abbr", "n_idx", "s_idx", "t_idx")

    def name(self):
        for i in (0, 1, 2, 3, 4):
            if self.names[i]:
                return self.names[i]
        return "<team %d>" % self.id

    def national(self):
        return 0 < self.id <= NATIONAL_MAX_ID

    def __str__(self):
        return "%s (%d)" % (self.name(), self.id)


class EditBin:
    def __init__(self, path=None, data=None):
        self.path = path
        if data is None:
            with open(path, "rb") as f:
                data = f.read()
        self.data = decrypt(data) if data[:4] == MAGIC and self._encrypted(data) else bytearray(data)
        if len(self.data) < T_OFF + T_REC * T_N:
            raise ValueError("EDIT.bin too short (%d bytes, expected %d)" % (len(self.data), SIZE))
        self.revision = 0
        self.saved_once = False
        self.stamp = self._stamp()
        self.index()

    def _stamp(self):
        """(time, size) of the file on disk, or None."""
        try:
            st = os.stat(self.path)
        except (OSError, TypeError):
            return None
        return st.st_mtime_ns, st.st_size

    def changed_on_disk(self):
        """True when another program wrote the EDIT.bin since it was read or saved here."""
        return self.stamp is not None and self._stamp() != self.stamp

    def held_by_manager(self):
        """True while Master League+ has a temporary session: it puts its copy back over the EDIT.bin on closing."""
        return bool(self.path) and os.path.isfile(self.path + ".mlplus-session-bak")

    @staticmethod
    def _encrypted(data):
        # a decrypted file has type 1 (EDIT) at 776 and the payload size at 780
        return struct.unpack_from("<I", data, 780)[0] != len(data) - 808

    # -------------------------------------------------- indexes
    def index(self):
        d = self.data
        self.pidx = {}
        for i in range(P_N):
            pid = struct.unpack_from("<I", d, P_OFF + i * P_REC)[0]
            if pid:
                self.pidx[pid] = i
        self.teams = {}
        for i in range(N_N):
            o = N_OFF + i * N_REC
            tid = struct.unpack_from("<H", d, o + 1444)[0]
            if tid == 0 or tid in self.teams:
                continue
            t = Team()
            t.id, t.n_idx, t.s_idx, t.t_idx = tid, i, None, None
            t.names = [cstr(d, o + k * LANG_LEN, LANG_LEN) for k in range(LANGS)]
            t.abbr = cstr(d, o + 1440, 4)
            self.teams[tid] = t
        for i in range(S_N):
            tid = struct.unpack_from("<I", d, S_OFF + i * S_REC)[0]
            if tid in self.teams:
                self.teams[tid].s_idx = i
        for i in range(T_N):
            tid = struct.unpack_from("<H", d, T_OFF + i * T_REC)[0]
            if tid in self.teams:
                self.teams[tid].t_idx = i
        self.revision += 1

    def squad_teams(self):
        return sorted((t for t in self.teams.values() if t.s_idx is not None), key=lambda t: t.name().lower())

    # -------------------------------------------------- players
    def padr(self, pid):
        return P_OFF + self.pidx[pid] * P_REC

    def get(self, pid, field):
        byte, bit, width, nb = F[field]
        a = self.padr(pid) + byte
        v = int.from_bytes(self.data[a:a + nb], "little")
        return (v >> bit) & ((1 << width) - 1)

    def set(self, pid, field, value):
        byte, bit, width, nb = F[field]
        a = self.padr(pid) + byte
        v = int.from_bytes(self.data[a:a + nb], "little")
        m = ((1 << width) - 1) << bit
        v = (v & ~m) | ((int(value) << bit) & m)
        self.data[a:a + nb] = v.to_bytes(nb, "little")

    def flag(self, pid, byte, bit):
        return (self.data[self.padr(pid) + byte] >> bit) & 1

    def set_flag(self, pid, byte, bit, on):
        a = self.padr(pid) + byte
        self.data[a] = (self.data[a] | (1 << bit)) if on else (self.data[a] & ~(1 << bit) & 0xFF)

    def ability(self, pid, k):
        return self.data[self.padr(pid) + ABIL_BYTE + k] & 0x7F

    def set_ability(self, pid, k, v):
        a = self.padr(pid) + ABIL_BYTE + k
        self.data[a] = (self.data[a] & 0x80) | (int(v) & 0x7F)

    def overall(self, pid):
        v = [self.ability(pid, k) for k in range(26) if k not in (5, 16, 23)]
        return sum(v) // len(v)

    def player_name(self, pid):
        return cstr(self.data, self.padr(pid) + 50, 46)

    def shirt_name(self, pid):
        return cstr(self.data, self.padr(pid) + 96, 16)

    def set_player_name(self, pid, name):
        a = self.padr(pid)
        put_str(self.data, a + 50, 46, name)
        put_str(self.data, a + 4, 46, name)

    def set_shirt_name(self, pid, name):
        put_str(self.data, self.padr(pid) + 96, 16, name)

    def positions(self, pid):
        return [POS[k] for k in range(len(POS)) if self.flag(pid, POS_BYTE[k], 7)]

    # -------------------------------------------------- squads
    def sadr(self, team):
        return S_OFF + team.s_idx * S_REC

    def squad(self, team):
        """[(player id, shirt number)] for the 32 slots (id 0 = empty)."""
        a = self.sadr(team)
        ids = struct.unpack_from("<32I", self.data, a + 4)
        nums = self.data[a + 132:a + 164]
        return [(ids[k], nums[k]) for k in range(SLOTS)]

    def set_squad(self, team, entries):
        a = self.sadr(team)
        entries = list(entries)[:SLOTS] + [(0, 0)] * (SLOTS - len(entries))
        struct.pack_into("<32I", self.data, a + 4, *[e[0] for e in entries])
        self.data[a + 132:a + 164] = bytes(e[1] & 0xFF for e in entries)
        self.revision += 1

    def squads_of(self, pid):
        return [t for t in self.teams.values() if t.s_idx is not None and any(p == pid for p, _ in self.squad(t))]

    def referenced(self):
        """{player id: [teams]} for every player in some squad."""
        r = {}
        for t in self.teams.values():
            if t.s_idx is None:
                continue
            for p, _ in self.squad(t):
                if p:
                    r.setdefault(p, []).append(t)
        return r

    def remove_from(self, team, pid):
        """Takes pid out of a squad: a starter is replaced by the first substitute; the bench closes up."""
        sq = self.squad(team)
        for k, (p, _) in enumerate(sq):
            if p == pid:
                sq[k] = (0, 0)
                if k < 11:
                    for j in range(11, SLOTS):
                        if sq[j][0]:
                            sq[k], sq[j] = sq[j], (0, 0)
                            break
        bench = [e for e in sq[11:] if e[0]]
        self.set_squad(team, sq[:11] + bench)

    # -------------------------------------------------- tactics
    def tadr(self, team):
        return T_OFF + team.t_idx * T_REC

    def roles(self, team):
        """Formation role codes of the 11 starters (formation copy 1; doc 03)."""
        if team.t_idx is None:
            return [0, 9, 3, 3, 8, 21, 17, 19, 23, 22, 38]  # 4-4-2-ish fallback
        a = self.tadr(team) + FORM_OFF + 24
        return list(self.data[a:a + 11])

    def takers(self, team):
        a = self.tadr(team) + 1620
        return list(self.data[a:a + 7])

    def set_takers(self, team, values):
        a = self.tadr(team) + 1620
        self.data[a:a + 7] = bytes(v & 0xFF for v in values)

    # -------------------------------------------------- team names
    def rename_team(self, team, name, abbr):
        d = self.data
        o = N_OFF + team.n_idx * N_REC
        old = team.names[0]
        for k in range(LANGS):
            if k in (5, 12, 13) and team.names[k] != old:
                continue        # Japanese, Russian, Greek: only when they were the same text
            put_str(d, o + k * LANG_LEN, LANG_LEN, name)
            if team.t_idx is not None:
                put_str(d, self.tadr(team) + 2 + k * LANG_LEN, LANG_LEN, name)
            team.names[k] = name
        put_str(d, o + 1440, 4, abbr[:3])
        if team.t_idx is not None:
            put_str(d, self.tadr(team) + 1442, 4, abbr[:3])
        team.abbr = abbr[:3]

    # -------------------------------------------------- save
    def save(self, path=None):
        path = path or self.path
        if not self.saved_once and os.path.isfile(path):
            bak = "%s.bak-%s" % (path, time.strftime("%Y%m%d-%H%M%S"))
            with open(path, "rb") as f, open(bak, "wb") as g:
                g.write(f.read())
        with open(path, "wb") as f:
            f.write(encrypt(self.data))
        self.saved_once = True
        self.path = path
        self.stamp = self._stamp()
