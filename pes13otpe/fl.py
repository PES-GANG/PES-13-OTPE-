"""SP Football Life 2026/2027 (PES 2021 based): squads from the game's database tables.

Player.bin, Team.bin, PlayerAssignment.bin, Country.bin, Competition.bin and
CompetitionEntry.bin of common/etc/pesdb. FL Mod Studio unpacks them
(Settings > The game's tables > Unpack the game's tables) into
%APPDATA%/FL26ModStudio/tables27/common/etc/pesdb (FL27); a built world's
SiderAddons/livecpk/_FL26.../common/etc/pesdb works too.

The layout of the player record and of the competition tables was learned from
FL Mod Studio (Matozanato and the FL Mod Studio team, free licence / MIT parts)
and checked against the data (docs/01-football-life-tablas.md).
"""

import os
import struct
import zlib

P_REC, T_REC, A_REC, C_REC, COMP_REC, E_REC = 312, 1532, 16, 1420, 36, 12

POS = ("GK", "CB", "LB", "RB", "DMF", "CMF", "LMF", "RMF", "AMF", "LWF", "RWF", "SS", "CF")
POS_BIT = (350, 468, 318, 474, 414, 456, 466, 460, 464, 472, 476, 478, 470)

ABIL = ("Offensive Awareness", "Ball Control", "Dribbling", "Tight Possession", "Low Pass", "Lofted Pass",
        "Finishing", "Heading", "Place Kicking", "Curl", "Speed", "Acceleration", "Kicking Power", "Jump",
        "Physical Contact", "Balance", "Stamina", "Defensive Awareness", "Ball Winning", "Aggression",
        "GK Awareness", "GK Catching", "GK Clearing", "GK Reflexes", "GK Reach")
ABIL_BIT = (370, 281, 352, 416, 263, 402, 396, 288, 250, 332, 306, 344, 358, 294, 390, 376, 338, 275, 312,
            384, 326, 364, 269, 320, 300)
(OA, BC, DR, TP, LP, LOP, FIN, HEAD, PK, CURL, SPD, ACC, KP, JUMP, PC, BAL, STA, DA, BW, AGG,
 GKA, GKC, GKCL, GKR, GKREACH) = range(25)

SKILL = ("Scissors Feint", "Double Touch", "Flip Flap", "Marseille Turn", "Sombrero", "Cross Over Turn",
         "Cut Behind & Turn", "Scotch Move", "Step On Skill control", "Heading", "Long Range Drive",
         "Chip shot control", "Long Range Shooting", "Knuckle Shot", "Dipping Shot", "Rising Shots",
         "Acrobatic Finishing", "Heel Trick", "First-time Shot", "One-touch Pass", "Through Passing",
         "Weighted Pass", "Pinpoint Crossing", "Outside Curler", "Rabona", "No Look Pass", "Low Lofted Pass",
         "GK Low Punt", "GK High Punt", "Long Throw", "GK Long Throw", "Penalty Specialist", "GK Penalty Saver",
         "Gamesmanship", "Man Marking", "Track Back", "Interception", "Acrobatic Clear", "Captaincy",
         "Super-Sub", "Fighting Spirit", "Trickster", "Mazing Run", "Speeding Bullet", "Incisive Run",
         "Long Ball Expert", "Early Cross", "Long Ranger")
SKILL_BIT = (519, 523, 485, 497, 482, 287, 528, 525, 500, 495, 527, 506, 518, 513, 494, 499, 524, 505, 511,
             507, 487, 484, 483, 493, 515, 512, 488, 490, 496, 521, 522, 501, 502, 491, 504, 517, 503, 530,
             492, 516, 486, 489, 531, 526, 510, 529, 447, 520)

_OVERALL = {
    0: (GKA, GKC, GKCL, GKR, GKREACH),
    1: (DA, BW, HEAD, JUMP, PC, SPD, AGG, STA),
    2: (DA, BW, SPD, STA, LP, ACC, DR, BAL), 3: (DA, BW, SPD, STA, LP, ACC, DR, BAL),
    4: (DA, BW, LP, LOP, STA, PC, BC, AGG),
    5: (LP, LOP, BC, STA, DA, OA, TP, DR),
    6: (LP, BC, DR, OA, TP, SPD, ACC, FIN), 7: (LP, BC, DR, OA, TP, SPD, ACC, FIN),
    8: (LP, BC, DR, OA, TP, SPD, ACC, FIN),
    9: (OA, DR, BC, SPD, ACC, FIN, TP, BAL), 10: (OA, DR, BC, SPD, ACC, FIN, TP, BAL),
}
_OVERALL_CF = (OA, FIN, BC, KP, ACC, SPD, HEAD, PC)


def jround(x):
    """Java Math.round."""
    import math
    return int(math.floor(x + 0.5))


class FLPlayer:
    __slots__ = ("id", "names", "reg_pos", "height", "weight", "age", "nation", "foot", "weak_use",
                 "weak_acc", "form", "injury", "style", "pos_rating", "abil", "skill", "_ovr")

    def name(self):
        return self.names[3] if self.names[3] else self.names[0]

    def shirt(self):
        return self.names[1] if self.names[1] else self.names[2]

    def pos(self):
        return POS[self.reg_pos] if self.reg_pos < len(POS) else "?"

    def has(self, s):
        try:
            return self.skill[SKILL.index(s)]
        except ValueError:
            return False

    def overall(self):
        """A rough overall: average of the abilities that matter for his registered position."""
        if self._ovr is None:
            k = _OVERALL.get(self.reg_pos, _OVERALL_CF)
            self._ovr = jround(sum(self.abil[i] for i in k) / float(len(k)))
        return self._ovr


class FLTeam:
    __slots__ = ("id", "name", "league", "squad")

    def __init__(self, tid, name):
        self.id, self.name, self.league, self.squad = tid, name, "", []

    def __str__(self):
        return self.name


def unpack(b):
    """WESYS container: [4 bytes] "WESYS" packed size, real size (LE) then zlib data."""
    i = b.find(b"WESYS", 0, 21)
    if i < 0:
        return b
    cs, us = struct.unpack_from("<II", b, i + 5)
    d = zlib.decompress(b[i + 13:i + 13 + cs])
    if len(d) != us:
        raise ValueError("bad WESYS data")
    return d


def cstr(d, a, n):
    s = bytes(d[a:a + n]).split(b"\0", 1)[0]
    return s.decode("utf-8", errors="replace").strip()


def bits(v, bit, width):
    return (v >> bit) & ((1 << width) - 1)


def pesdb_in(folder):
    """The pesdb folder inside folder (folder itself, .../common/etc/pesdb ...), or None."""
    if not folder:
        return None
    for f in (folder, os.path.join(folder, "pesdb"), os.path.join(folder, "etc", "pesdb"),
              os.path.join(folder, "common", "etc", "pesdb")):
        if all(os.path.isfile(os.path.join(f, n)) for n in ("Player.bin", "Team.bin", "PlayerAssignment.bin")):
            return f
    return None


def guesses():
    """Folders where FL Mod Studio leaves the unpacked tables, newest game first."""
    out = []
    app = os.environ.get("APPDATA")
    if app:
        for n in ("tables27", "tables26", "tables"):
            f = pesdb_in(os.path.join(app, "FL26ModStudio", n))
            if f:
                out.append(f)
    return out


def pretty(code):
    """CHILE_D1_LEAGUE -> Chile D1 League."""
    import re
    w = []
    for p in code.split("_"):
        if not p:
            continue
        if re.fullmatch(r"D\d", p) or p in ("US", "KSA"):
            w.append(p)
        else:
            w.append(p[0] + p[1:].lower())
    return " ".join(w)


PESDB = "common/etc/pesdb/"


def parse_player_rec(rec):
    """Parses one 312-byte Player.bin / EDIT00000000 player record into an FLPlayer."""
    v = int.from_bytes(rec, "little")
    p = FLPlayer()
    p.id = struct.unpack_from("<I", rec, 8)[0]
    p.names = [cstr(rec, 68 + 61 * k, 61) for k in range(4)]
    p.reg_pos = bits(v, 434, 4)
    p.height = bits(v, 216, 7) + 100
    p.weight = bits(v, 256, 7) + 30
    p.age = bits(v, 408, 6) + 15
    p.nation = bits(v, 233, 9)
    p.foot = bits(v, 514, 1)
    p.weak_use = bits(v, 454, 2)
    p.weak_acc = bits(v, 462, 2)
    p.form = bits(v, 438, 3)
    p.injury = bits(v, 458, 2)
    p.style = bits(v, 155, 5)
    p.pos_rating = [bits(v, b, 2) for b in POS_BIT]
    p.abil = [bits(v, b, 6) + 40 for b in ABIL_BIT]
    p.skill = [bits(v, b, 1) == 1 for b in SKILL_BIT]
    p._ovr = None
    return p


def read_fl26world_names(paths):
    """Parses FL Mod Studio's fl26world.txt -> ({cid: name}, {league_num: name})."""
    import re
    by_cid, by_num = {}, {}
    pat = re.compile(r"^league\s+(\d+)\s+.*?\bcid=(\d+)\b.*?\bname=(.+?)\s*$")
    for p in paths:
        if not p or not os.path.isfile(p):
            continue
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    m = pat.match(line.strip())
                    if m:
                        lnum, cid, name = int(m.group(1)), int(m.group(2)), m.group(3).strip()
                        if name:
                            by_cid.setdefault(cid, name)
                            by_num.setdefault(lnum, name)
        except OSError:
            pass
    return by_cid, by_num


class FLDatabase:
    """FL squads. source: a folder with the tables (FL Mod Studio) or a kits.FLFiles (the game's .cpk files)."""

    def __init__(self, source):
        self.source = source
        self.dir = source if isinstance(source, str) else None
        self.players = {}
        self.teams = {}
        self.countries = {}
        self.leagues = []
        self._read_players(self._table("Player"))
        self._read_teams(self._table("Team"))
        self._read_assignments(self._table("PlayerAssignment"))
        try:
            self._read_countries(self._table("Country"))
        except (OSError, ValueError):
            pass
        try:
            self._read_leagues(self._table("Competition"), self._table("CompetitionEntry"))
        except (OSError, ValueError):
            pass

    def _table(self, name):
        if self.dir is None:
            b = self.source.read(PESDB + name + ".bin")
            if b is None:
                raise OSError("%s.bin is not in the game's files" % name)
            return unpack(b)
        f = os.path.join(self.dir, name + ".bin")
        with open(f, "rb") as fh:
            return unpack(fh.read())

    def describe(self):
        """Where the tables come from, for the status line."""
        if self.dir is not None:
            return self.dir
        w = self.source.where(PESDB + "Player.bin")
        return "the game's files (%s)" % w if w else "the game's files"

    def _read_players(self, d):
        for r in range(0, len(d) - P_REC + 1, P_REC):
            p = parse_player_rec(d[r:r + P_REC])
            self.players[p.id] = p

    def _read_teams(self, d):
        for r in range(0, len(d) - T_REC + 1, T_REC):
            tid = struct.unpack_from("<I", d, r + 8)[0]
            name = cstr(d, r + 368, 70)
            if name:
                self.teams[tid] = FLTeam(tid, name)

    def _read_assignments(self, d):
        for r in range(0, len(d) - A_REC + 1, A_REC):
            _, pid, tid, pack = struct.unpack_from("<IIII", d, r)
            t = self.teams.get(tid)
            if t is not None and pid in self.players:
                t.squad.append(((pack >> 10) & 63, pack & 1023, pid))
        for t in self.teams.values():
            t.squad.sort(key=lambda s: s[0])

    def _read_countries(self, d):
        for r in range(0, len(d) - C_REC + 1, C_REC):
            v = int.from_bytes(d[r:r + 8], "little")
            cid = bits(v, 10, 9)
            self.countries[cid] = [cstr(d, r + 148 + 70 * k, 70) for k in range(9)]

    def country(self, cid):
        n = self.countries.get(cid)
        if not n:
            return ""
        return n[2] if n[2] else n[0]

    def _world_txt_paths(self):
        paths = []
        if self.dir is not None:
            d = self.dir
            for _ in range(4):
                paths.append(os.path.join(d, "fl26world.txt"))
                up = os.path.dirname(d)
                if up == d:
                    break
                d = up
        else:
            for r in getattr(self.source, "roots", ()):
                paths.append(os.path.join(r, "fl26world.txt"))
            sa = getattr(self.source, "sider", None)
            if sa:
                paths.append(os.path.join(sa, "modules", "fl26world.txt"))
        return paths

    def _read_leagues(self, comp, entry):
        import re
        world_cid, world_num = read_fl26world_names(self._world_txt_paths())
        code, area = {}, {}
        for r in range(0, len(comp) - COMP_REC + 1, COMP_REC):
            cid = comp[r + 5] | (comp[r + 7] << 8)
            code[cid] = cstr(comp, r + 8, 28)
            area[cid] = comp[r + 3] >> 3
        fl_code_re = re.compile(r"^FL_(\d+)_LEAGUE$", re.IGNORECASE)
        league, national = {}, set()
        for r in range(0, len(entry) - E_REC + 1, E_REC):
            team, _, cs = struct.unpack_from("<III", entry, r)
            c = (cs & 0xFF) | (((cs >> 24) & 0xFF) << 8)
            k = code.get(c)
            if k is None:
                continue
            if k.endswith("_LEAGUE") and not k.startswith("CUSTOM") and team not in league:
                wname = world_cid.get(c)
                if not wname:
                    m = fl_code_re.match(k)
                    if m:
                        wname = world_num.get(int(m.group(1)))
                league[team] = wname if wname else pretty(k)
            if area.get(c) == 25:
                national.add(team)
        names = set()
        for t in self.teams.values():
            n = league.get(t.id)
            if n is None:
                n = "National teams" if t.id in national else "Other teams"
            t.league = n
            if n not in ("National teams", "Other teams"):
                names.add(n)
        self.leagues = sorted(names) + ["National teams", "Other teams"]

    def apply_edit(self, edit):
        """Takes the edited/created players, squads and team names of FL's option file (fledit.FLEdit):
        what the game uses after changes made in the game or by tools like PES 2021 Editor AIo.
        Returns (teams changed, players that are not in the database and were left out)."""
        for pid, p in getattr(edit, "players", {}).items():
            self.players[pid] = p
        changed, missing = 0, 0
        for tid, sq in edit.squads.items():
            t = self.teams.get(tid)
            if t is None:
                continue
            new = []
            for k, (pid, num) in enumerate(sq):
                if pid in self.players:
                    new.append((k, (num - 1) & 1023, pid))
                else:
                    missing += 1
            name = edit.teams.get(tid) or ""
            if len(name.strip(" -.")) < 2:      # placeholders ("-") of generic teams
                name = t.name
            if sorted((p, n) for _, n, p in new) != sorted((p, n) for _, n, p in t.squad) or name != t.name:
                changed += 1
            t.squad = new
            t.name = name
        return changed, missing

    def teams_of(self, league=None):
        l = [t for t in self.teams.values() if league is None or t.league == league]
        return sorted(l, key=lambda t: t.name.lower())
