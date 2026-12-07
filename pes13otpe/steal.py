"""Squad of a Football Life team -> a PES 2013 team of the EDIT.bin.

Ported from PES 6 Stealer (steal.py) to the PES 2013 EDIT.bin:
- The starting eleven is chosen for the PES 2013 team's own formation (formation copy 1, role codes of doc 03:
  the same place codes as PES 6, so fl_pos_of_place is shared).
- Players already in the EDIT.bin are kept (matched by name and other checks): they keep their id, face, hair,
  boots and national team; if they were at another club they leave it.
- New players take the records of free agents (players in no squad): copies of a squad player first, then the
  weakest. Their id stays, so their old kitserver face/hair lines (GDB/faces/map.txt) are commented out.
- Abilities, cards, positions, foot, age, height, weight and nationality are converted from PES 2021 values.
"""

import re
import time
import unicodedata

from . import editbin as E
from . import fl

JWS = " \t\n\x0b\x0c\r"


def jtrim(s):
    return s.strip(JWS)


def words(s):
    w = [x for x in re.split(r"[ \t\n\x0b\x0c\r.]+", jtrim(s)) if x]
    return w or [""]


def avg(*v):
    return int(round(sum(v) / float(len(v))))


def clamp(v, lo, hi):
    return max(lo, min(hi, int(v)))


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", s.lower())


def ascii_(s):
    s = unicodedata.normalize("NFD", s or "")
    return "".join(c for c in s if ord(c) < 128)


def lev(a, b):
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


# FL position index (fl.POS: GK CB LB RB DMF CMF LMF RMF AMF LWF RWF SS CF) -> PES 2013 code (editbin.POS)
REG = (0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13)


def line(reg13):
    """0 goalkeeper, 1 defender, 2 midfielder, 3 forward (PES 2013 registered position)."""
    return 0 if reg13 == 0 else 1 if reg13 <= 4 else 2 if reg13 <= 9 else 3


def fl_pos_of_place(code):
    """Formation role code (doc 03, same scheme as PES 6) -> FL position index."""
    if code == 0:
        return 0
    if 1 <= code <= 7:
        return 1
    if code in (8, 15):
        return 2
    if code in (9, 16):
        return 3
    if 10 <= code <= 14:
        return 4
    if 17 <= code <= 21:
        return 5
    if code == 22:
        return 6
    if code == 23:
        return 7
    if 24 <= code <= 28:
        return 8
    if code == 29:
        return 9
    if code == 30:
        return 10
    if 31 <= code <= 35:
        return 11
    return 12


class Entry:
    __slots__ = ("p", "number", "match_id", "match_name", "rename", "new_id", "slot")

    def __init__(self, p, slot):
        self.p, self.slot = p, slot
        self.number = 0
        self.match_id = -1
        self.match_name = ""
        self.rename = False
        self.new_id = -1


class Plan:
    def __init__(self):
        self.team = self.fl_team = None
        self.size = 32
        self.entries = []
        self.left = []
        self.ids = []
        self.missing = 0
        self.keep = True
        self.stats = False
        self.rename = False


def cost(p, pos):
    r = p.pos_rating[pos]
    pen = 0 if r >= 2 else 6 if r == 1 else 30
    if pos == 0 and r == 0:
        pen = 200
    if pos != 0 and p.reg_pos == 0:
        pen = 200
    return 100 - p.overall() + pen


def hungarian(a):
    """Minimum-cost assignment (rows <= cols); returns the column of each row."""
    n, m = len(a), len(a[0])
    INF = 1 << 29
    u, v, p, way = [0] * (n + 1), [0] * (m + 1), [0] * (m + 1), [0] * (m + 1)
    for i in range(1, n + 1):
        p[0], j0 = i, 0
        minv, used = [INF] * (m + 1), [False] * (m + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], INF, 0
            for j in range(1, m + 1):
                if not used[j]:
                    cur = a[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j], way[j] = cur, j0
                    if minv[j] < delta:
                        delta, j1 = minv[j], j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    r = [0] * n
    for j in range(1, m + 1):
        if p[j]:
            r[p[j] - 1] = j - 1
    return r


# ------------------------------------------------------------------ nationality

class Nations:
    """FL country id -> PES 2013 nationality number, learned from the EDIT.bin itself (its nationality list
    is not documented): 1) the most common nationality of each national team's squad, matched with the FL
    country by name in any language; 2) votes of players with the same unique name and age in both games."""

    def __init__(self, eb, db):
        self.map = {}
        by_name = {}
        for t in eb.teams.values():
            if not t.national() or t.s_idx is None:
                continue
            count = {}
            for pid, _ in eb.squad(t):
                if pid in eb.pidx:
                    n = eb.get(pid, "nationality")
                    count[n] = count.get(n, 0) + 1
            if count:
                nat = max(count, key=count.get)
                for nm in t.names:
                    if nm:
                        by_name.setdefault(norm(nm), nat)
        for cid, names in db.countries.items():
            for nm in names:
                k = norm(nm)
                if k and k in by_name:
                    self.map[cid] = by_name[k]
                    break
        uniq = {}
        for pid in eb.pidx:
            k = norm(eb.player_name(pid))
            if len(k) >= 6:
                uniq[k] = None if k in uniq else pid
        votes = {}
        for p in db.players.values():
            pid = uniq.get(norm(p.name()))
            if pid and abs(eb.get(pid, "age") + 15 - p.age) <= 1:
                v = votes.setdefault(p.nation, {})
                n = eb.get(pid, "nationality")
                v[n] = v.get(n, 0) + 1
        for cid, v in votes.items():
            if cid not in self.map:
                n = max(v, key=v.get)
                if v[n] >= 2:
                    self.map[cid] = n

    def get(self, cid):
        return self.map.get(cid)


# ------------------------------------------------------------------ plan

def plan(eb, team, db, fl_team, keep=True, nations=None, reserved=()):
    """reserved: players another team of a league claims: neither matched nor their record reused."""
    pl = Plan()
    pl.team, pl.fl_team, pl.keep = team, fl_team, keep
    pl.size = 23 if team.national() else E.SLOTS
    allp, num = [], {}
    for _, shirt, pid in fl_team.squad:
        p = db.players.get(pid)
        if p is not None and p.id not in num:
            allp.append(p)
            num[p.id] = shirt + 1
    want = [fl_pos_of_place(c) for c in eb.roles(team)]
    n = len(allp)
    rows = min(11, n)
    order, used = [], set()
    if rows:
        a = hungarian([[cost(allp[j], want[k]) for j in range(n)] for k in range(rows)])
        for k in range(rows):
            order.append(allp[a[k]])
            used.add(a[k])
    bench = sorted((allp[j] for j in range(n) if j not in used), key=lambda p: -p.overall())
    for j, p in enumerate(bench):
        if p.reg_pos == 0:
            bench.insert(0, bench.pop(j))
            break
    for p in bench:
        (order if len(order) < pl.size else pl.left).append(p)
    taken = set()
    for k, p in enumerate(order):
        e = Entry(p, k)
        w = num[p.id]
        e.number = w if 1 <= w <= 99 and w not in taken else 0
        taken.add(e.number)
        pl.entries.append(e)
    for e in pl.entries:
        if e.number == 0:
            e.number = next(w for w in range(1, 100) if w not in taken)
            taken.add(e.number)
    if keep:
        match(eb, pl, db, nations, reserved)
    needed = sum(1 for e in pl.entries if e.match_id < 0)
    pl.ids = allocate(eb, pl, needed, reserved)
    pl.missing = needed - len(pl.ids)
    it = iter(pl.ids)
    for e in pl.entries:
        if e.match_id < 0:
            e.new_id = next(it, -1)
    return pl


def allocate(eb, pl, needed, reserved=()):
    """Records for new players: the team's own leavers that play nowhere else, then free agents
    (in no squad): copies of a squad player first, then the weakest."""
    if needed <= 0:
        return []
    ref = eb.referenced()
    kept = {e.match_id for e in pl.entries if e.match_id >= 0} | set(reserved)
    out = []
    for pid, _ in eb.squad(pl.team):
        if len(out) >= needed:
            return out
        if pid and pid in eb.pidx and pid not in kept and len(ref.get(pid, ())) == 1:
            out.append(pid)
    names = {}
    for pid in ref:
        if pid in eb.pidx:
            names.setdefault(norm(eb.player_name(pid)), []).append(pid)
    dups, rest = [], []
    for pid in eb.pidx:
        if pid in ref or pid in kept or pid in out:
            continue
        twins = names.get(norm(eb.player_name(pid)), ())
        if any(eb.get(o, "nationality") == eb.get(pid, "nationality") for o in twins):
            dups.append(pid)
        else:
            rest.append(pid)
    dups.sort(key=eb.overall)
    rest.sort(key=eb.overall)
    return (out + dups + rest)[:needed]


def keys(p):
    k = []

    def add(s):
        if len(s) >= 3 and s not in k:
            k.append(s)

    full = p.name()
    add(norm(full))
    add(norm(p.names[3]))
    w = words(full)
    if len(w) >= 2:
        add(norm(w[0][:1] + w[-1]))
        add(norm(w[0] + w[-1]))
        if len(w) >= 3:
            add(norm(w[0][:1] + w[-2] + w[-1]))
            add(norm(w[0] + w[-2]))
        add(norm(w[-1]))
    return k


_INDEX = {}


def _name_index(eb):
    c = _INDEX.get(id(eb))
    if c and c[0] == eb.revision:
        return c[1:]
    by_name, by_surname, names = {}, {}, {}
    for pid in eb.pidx:
        n = eb.player_name(pid)
        names[pid] = n
        k = norm(n)
        if len(k) >= 3:
            by_name.setdefault(k, []).append(pid)
        s = norm(words(n)[-1])
        if len(s) >= 3:
            by_surname.setdefault(s, []).append(pid)
    clubbed = set()
    for t in eb.teams.values():
        if t.s_idx is not None and not t.national():
            clubbed.update(p for p, _ in eb.squad(t) if p)
    _INDEX.clear()
    _INDEX[id(eb)] = (eb.revision, by_name, by_surname, names, clubbed)
    return by_name, by_surname, names, clubbed


def match(eb, pl, db, nations=None, reserved=()):
    by_name, by_surname, names, clubbed = _name_index(eb)
    own = [(p, n) for p, n in eb.squad(pl.team) if p in eb.pidx]
    mine = {p for p, _ in own}
    own_number = dict(own)
    given = set(reserved)

    def page(pid):
        return eb.get(pid, "age") + 15

    def nat_ok(pid, p):
        n = nations.get(p.nation) if nations else None
        return n is None or eb.get(pid, "nationality") == n

    for e in pl.entries:
        best, best_score = -1, -1
        nw = words(e.p.name())
        surname_key = norm(nw[-1]) if len(nw) >= 2 else ""
        strong = {norm(e.p.name()), norm(e.p.names[3])}
        for key in keys(e.p):
            for pid in by_name.get(key, ()):
                if pid in given:
                    continue
                age = page(pid)
                is_own = pid in mine
                if is_own and key not in strong and key == surname_key and abs(age - e.p.age) > 4:
                    continue
                if not is_own:
                    full = key in strong and abs(age - e.p.age) <= 2
                    short = (abs(age - e.p.age) <= 1 and nat_ok(pid, e.p)
                             and line(REG[min(e.p.reg_pos, 12)]) == line(eb.get(pid, "reg_pos")))
                    if not full and not short:
                        continue
                sc = (30 if is_own else 20 if pid in clubbed else 10) - min(9, abs(age - e.p.age))
                if sc > best_score:
                    best, best_score = pid, sc
        if best < 0:
            # own squad, looser: surname / shirt name / same number and body
            w = words(e.p.name())
            sur, sh = norm(w[-1]), norm(e.p.shirt())
            ini = norm(w[0])[:1]
            found, count = -1, 0
            for pid in mine:
                if pid in given:
                    continue
                if (eb.get(pid, "reg_pos") == 0) != (e.p.reg_pos == 0):
                    continue
                age_ok = abs(page(pid) - e.p.age) <= 4
                ow = words(names[pid])
                osur, osh = norm(ow[-1]), norm(eb.shirt_name(pid))
                shirt_ok = len(sh) >= 4 and len(osh) >= 4 and lev(sh, osh) <= 2
                sur_ok = len(sur) >= 4 and len(osur) >= 4 and lev(sur, osur) <= 1
                ini_ok = len(ow) == 1 or norm(ow[0]).startswith(ini)
                num_ok = own_number.get(pid) == e.number
                twin = (num_ok and abs(page(pid) - e.p.age) <= 1
                        and abs(eb.get(pid, "height") + 148 - e.p.height) <= 3
                        and eb.get(pid, "foot") == e.p.foot)
                if (age_ok and (shirt_ok or (sur_ok and ini_ok) or twin)) or (sur_ok and num_ok):
                    found, count = pid, count + 1
            if count == 1:
                best = found
        if best >= 0:
            e.match_id, e.match_name = best, names[best]
            given.add(best)
    for e in pl.entries:
        if e.match_id >= 0:
            sur = norm(words(e.p.name())[-1])
            have = norm(e.match_name) + norm(eb.shirt_name(e.match_id))
            e.rename = len(sur) >= 3 and sur not in have and lev(sur, norm(e.match_name)) > 2


# ------------------------------------------------------------------ conversion

def pes_name(p):
    return jtrim(p.name())          # UTF-8, up to 45 bytes (cut in editbin.put_str)


def pes_shirt(p):
    s = jtrim(re.sub(r"[^A-Z. ]", "", ascii_(p.shirt()).upper()))
    if not s:
        s = re.sub(r"[^A-Z. ]", "", ascii_(words(p.name())[-1]).upper())
    return jtrim(s[:15])


def abilities(p):
    """The 26 PES 2013 abilities (editbin.ABIL order) from the 25 PES 2021 ones. None = keep the old value."""
    a = p.abil
    gk = p.reg_pos == 0
    oa, da = a[fl.OA], a[fl.DA]
    gk_all = avg(a[fl.GKA], a[fl.GKC], a[fl.GKCL], a[fl.GKR], a[fl.GKREACH])

    def aware(v):
        return 3 if v >= 80 else 2 if v >= 65 else 1

    r = [min(oa, 40) if gk else oa,
         avg(da, a[fl.GKA]) if gk else da,
         avg(a[fl.BAL], a[fl.PC]),
         a[fl.STA],
         a[fl.SPD],
         ("aware", aware(da)),
         avg(a[fl.GKR], a[fl.GKA]) if gk else avg(max(oa, da), a[fl.ACC], a[fl.BAL]),
         avg(a[fl.ACC], a[fl.ACC], a[fl.BAL]),
         a[fl.DR],
         avg(a[fl.DR], a[fl.SPD]),
         a[fl.LP],
         avg(a[fl.LP], a[fl.LP], a[fl.KP]),
         a[fl.LOP],
         avg(a[fl.LOP], a[fl.KP]),
         a[fl.FIN],
         a[fl.KP],
         None,                              # tactical awareness: 0 in the game's data, left alone
         a[fl.PK],
         a[fl.CURL],
         a[fl.HEAD],
         a[fl.JUMP],
         avg(a[fl.LP], a[fl.STA], max(oa, da)),
         a[fl.BC],
         ("aware", aware(oa)),
         avg(a[fl.BW], a[fl.PC], a[fl.AGG]),
         gk_all if gk else min(gk_all, 50)]
    return [x if x is None or isinstance(x, tuple) else clamp(x, 1, 99) for x in r]


def cards(p):
    """Cards (doc 06 names) that follow clearly from FL skills/abilities. Everything else is cleared."""
    a, h, pos = p.abil, p.has, p.reg_pos
    gk, cb, fb = pos == 0, pos == 1, pos in (2, 3)
    c = {
        "S01": h("Weighted Pass"), "S02": h("Double Touch"), "S04": h("Penalty Specialist"),
        "S05": h("One-touch Pass"), "S06": h("Outside Curler"), "S08": h("Heading") and not gk,
        "S09": h("Interception") or (cb and a[fl.DA] >= 84), "S10": h("GK Long Throw"),
        "S11": h("GK Penalty Saver"), "S12": gk and a[fl.GKR] >= 82, "S13": h("Long Throw"),
        "S14": h("Speeding Bullet"), "S16": h("Marseille Turn"), "S17": h("Flip Flap"),
        "S18": h("Cross Over Turn") or h("Cut Behind & Turn"), "S19": h("Scissors Feint"),
        "S20": h("Heel Trick"), "S26": h("Acrobatic Finishing"), "S27": h("Acrobatic Finishing"),
        "S28": h("Knuckle Shot"), "S29": h("Heel Trick"),
        "P02": pos == 4 and a[fl.DA] >= 78, "P03": h("Trickster"), "P05": h("Mazing Run"),
        "P06": h("Through Passing"), "P07": h("Early Cross"), "P08": pos == 5 and a[fl.STA] >= 85,
        "P10": h("Incisive Run"), "P11": h("Long Ranger") or h("Long Range Drive"),
        "P13": pos == 12 and a[fl.OA] >= 85, "P19": pos >= 11 and a[fl.FIN] >= 85,
        "P20": h("Track Back"), "P21": fb and a[fl.OA] >= 75, "P23": h("Sombrero"),
    }
    return c


def write_player(eb, pid, nations, p, names):
    if names:
        eb.set_player_name(pid, pes_name(p))
        eb.set_shirt_name(pid, pes_shirt(p))
    reg = REG[p.reg_pos] if p.reg_pos < len(REG) else 13
    for k in range(len(E.POS)):
        eb.set_flag(pid, E.POS_BYTE[k], 7, False)
    for i in range(len(fl.POS)):
        if p.pos_rating[i] >= 1:
            eb.set_flag(pid, E.POS_BYTE[REG[i]], 7, True)
    eb.set_flag(pid, E.POS_BYTE[reg], 7, True)
    eb.set(pid, "reg_pos", reg)
    eb.set(pid, "height", clamp(p.height, 148, 210) - 148)
    eb.set(pid, "weight", clamp(p.weight, 40, 127))
    eb.set(pid, "age", clamp(p.age, 15, 46) - 15)
    n = nations.get(p.nation) if nations else None
    if n is not None:
        eb.set(pid, "nationality", n)
    eb.set(pid, "foot", p.foot)
    left, right = p.reg_pos in (2, 6, 9), p.reg_pos in (3, 7, 10)
    if left or right:
        side = 1 if left else 0
    else:
        side = 2 if p.reg_pos >= 8 else (1 if p.foot == 1 else 0)
    eb.set(pid, "side", side)
    weak = (2, 4, 6, 7)                       # 3, 5, 7, 8 on the game's 1-8 scale
    eb.set(pid, "weak_acc", weak[clamp(p.weak_acc, 0, 3)])
    eb.set(pid, "weak_use", weak[clamp(p.weak_use, 0, 3)])
    eb.set(pid, "form", clamp(p.form, 0, 7))
    eb.set(pid, "injury", clamp(p.injury, 0, 2))
    for k, v in enumerate(abilities(p)):
        if v is None:
            continue
        if isinstance(v, tuple):
            old = eb.ability(pid, k)
            eb.set_ability(pid, k, (old & 0x7C) | v[1])
        else:
            eb.set_ability(pid, k, v)
    want = cards(p)
    for name, (byte, bit) in E.CARDS.items():
        eb.set_flag(pid, byte, bit, bool(want.get(name)))


def set_takers(eb, team, pl):
    """Set-piece takers and captain among the starting eleven (slots 0..10)."""
    xi = [e for e in pl.entries if e.slot < 11]
    if not xi:
        return
    out = [e for e in xi if e.p.reg_pos != 0] or xi

    def best(f, skip=()):
        c = [e for e in out if e.slot not in skip] or out
        return max(c, key=f).slot

    a = lambda e, k: e.p.abil[k]
    fk = best(lambda e: a(e, fl.PK) * 2 + a(e, fl.KP))
    pen = [e.slot for e in out if e.p.has("Penalty Specialist")]
    cap = [e.slot for e in xi if e.p.has("Captaincy")]
    t = eb.takers(team)
    t[0] = fk
    t[1] = best(lambda e: a(e, fl.PK) * 2 + a(e, fl.CURL))
    t[2] = t[3] = best(lambda e: a(e, fl.CURL) * 2 + a(e, fl.LOP))
    t[4] = pen[0] if pen else best(lambda e: a(e, fl.FIN) + a(e, fl.PK))
    t[5] = best(lambda e: a(e, fl.PK) * 2 + a(e, fl.KP), skip=(fk,))
    t[6] = cap[0] if cap else max(xi, key=lambda e: (e.p.age >= 26, e.p.overall())).slot
    eb.set_takers(team, t)


SKIP_ABV = ("CD", "CSD", "FC", "CF", "SC", "AC", "CA", "CS", "AS", "SD", "UD", "CLUB", "DEPORTES", "DE", "DEL",
            "LA", "EL", "UNIVERSIDAD")


def abbreviation(name):
    for w in re.split(r"[^A-Z]+", ascii_(name).upper()):
        if len(w) >= 3 and w not in SKIP_ABV:
            return w[:3]
    return (re.sub(r"[^A-Z]", "", ascii_(name).upper()) + "XXX")[:3]


def apply(eb, nations, pl, gdb=None):
    """Writes the plan into the EDIT.bin (in memory). Returns a report."""
    team = pl.team
    title = team.name()
    moved = 0
    for e in pl.entries:
        if e.match_id < 0 or team.national():
            continue
        for other in eb.squads_of(e.match_id):
            if other.id != team.id and not other.national():
                eb.remove_from(other, e.match_id)
                moved += 1
    squad, kept, created, fresh, unknown = [], 0, 0, [], 0
    for e in pl.entries:
        pid = e.match_id if e.match_id >= 0 else e.new_id
        if pid <= 0 or e.slot >= pl.size:
            continue
        if e.match_id >= 0:
            kept += 1
            if pl.stats:
                write_player(eb, pid, nations, e.p, e.rename)
            elif e.rename:
                eb.set_player_name(pid, pes_name(e.p))
                eb.set_shirt_name(pid, pes_shirt(e.p))
        else:
            created += 1
            fresh.append(pid)
            write_player(eb, pid, nations, e.p, True)
            if nations.get(e.p.nation) is None:
                unknown += 1
        squad.append((pid, e.number))
    eb.set_squad(team, squad)
    if team.t_idx is not None:
        set_takers(eb, team, pl)
    if pl.rename:
        nm = jtrim(pl.fl_team.name)
        if nm:
            eb.rename_team(team, nm, abbreviation(nm))
    eb.revision += 1
    rep = ["%s <- %s (FL): %d players." % (title, pl.fl_team.name, kept + created),
           "  %d already in the EDIT.bin (kept their face, hair and boots)%s."
           % (kept, ", %d of them left another club" % moved if moved else ""),
           "  %d new (records of free agents, weakest first)%s." % (
               created, ", %d without a free record (not imported)" % pl.missing if pl.missing else "")]
    if unknown:
        rep.append("  %d new players kept the old nationality (their FL country is not known in this EDIT.bin)."
                   % unknown)
    if pl.left:
        rep.append("  Did not fit (squad of %d): %s." % (pl.size, ", ".join(p.name() for p in pl.left)))
    if gdb and fresh:
        from . import gdb13
        n = gdb13.comment_faces(gdb, fresh, time.strftime("%Y%m%d-%H%M%S"))
        if n:
            rep.append("  %d old face/hair lines of the reused ids commented out in GDB\\faces\\map.txt (backup made)."
                       % n)
    rep.append("")
    rep.append("Abilities and cards are converted from PES 2021 values (approximate). Save the EDIT.bin to keep it.")
    return "\n".join(rep)
