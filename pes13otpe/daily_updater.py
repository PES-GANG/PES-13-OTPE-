"""PES 2013 Daily Updater engine: plans and applies live FotMob / AI squads, transfers,
shirt numbers, formations, starting XIs, captains, and new players to EDIT.bin / Libertadores."""

from dataclasses import dataclass, field
import re
import struct

from . import editbin as E, steal

# Canonical 13 positions -> PES 2013 registered position index (editbin.POS 0..13)
POS_TO_REG = {
    "GK": 0, "CB": 2, "LB": 3, "RB": 4, "CDM": 5, "CM": 6,
    "LM": 7, "RM": 8, "CAM": 9, "LW": 10, "RW": 11, "SS": 12, "ST": 13,
}

# PES 2013 formation role codes (pes-2013-conocimietnos doc 03):
# 0=GK, 1/3/7=CB (L/C/R), 8=LB, 9=RB, 10/12/14=DMF (L/C/R), 17/19/21=CMF (L/C/R),
# 22=LMF, 23=RMF, 24/26/28=AMF (L/C/R), 29=LWF, 30=RWF, 31/33/35=SS (L/C/R), 36/38/40=CF (L/C/R)
ROLE_NAME = {
    0: "GK",
    1: "CB", 2: "CB", 3: "CB", 4: "CWP", 7: "CB",
    8: "LB", 9: "RB",
    10: "DMF", 11: "DMF", 12: "DMF", 14: "DMF",
    17: "CMF", 18: "CMF", 19: "CMF", 20: "CMF", 21: "CMF",
    22: "LMF", 23: "RMF",
    24: "AMF", 25: "AMF", 26: "AMF", 28: "AMF",
    29: "LWF", 30: "RWF",
    31: "SS", 32: "SS", 33: "SS", 35: "SS",
    36: "CF", 37: "CF", 38: "CF", 40: "CF",
}

# Each formation: 11 tuples of (role_code, depth, across).
# Slot 0 = GK (no XY). Slots 1..10: depth 6..44 (own goal -> attack), across 0=left .. 50=center .. 100=right.
FORMATION_SPECS = {
    "4-2-3-1": [(0, 0, 50), (9, 13, 82), (7, 10, 62), (1, 10, 38), (8, 13, 18),
                (14, 21, 61), (10, 21, 39), (23, 33, 82), (26, 33, 50), (22, 33, 18), (38, 42, 50)],
    "4-3-3":   [(0, 0, 50), (9, 13, 82), (7, 10, 62), (1, 10, 38), (8, 13, 18),
                (12, 21, 50), (21, 28, 67), (17, 28, 33), (30, 39, 82), (38, 42, 50), (29, 39, 18)],
    "4-4-2":   [(0, 0, 50), (9, 13, 82), (7, 10, 62), (1, 10, 38), (8, 13, 18),
                (23, 27, 83), (21, 25, 61), (17, 25, 39), (22, 27, 17), (40, 42, 62), (36, 42, 38)],
    "4-1-4-1": [(0, 0, 50), (9, 13, 82), (7, 10, 62), (1, 10, 38), (8, 13, 18),
                (12, 20, 50), (23, 31, 83), (21, 29, 62), (17, 29, 38), (22, 31, 17), (38, 42, 50)],
    "4-3-1-2": [(0, 0, 50), (9, 13, 82), (7, 10, 62), (1, 10, 38), (8, 13, 18),
                (12, 21, 50), (21, 26, 68), (17, 26, 32), (26, 34, 50), (40, 42, 62), (36, 42, 38)],
    "4-4-1-1": [(0, 0, 50), (9, 13, 82), (7, 10, 62), (1, 10, 38), (8, 13, 18),
                (23, 28, 83), (21, 24, 61), (17, 24, 39), (22, 28, 17), (33, 35, 50), (38, 43, 50)],
    "4-1-2-1-2": [(0, 0, 50), (9, 13, 82), (7, 10, 62), (1, 10, 38), (8, 13, 18),
                  (12, 20, 50), (23, 27, 76), (22, 27, 24), (26, 34, 50), (40, 42, 62), (36, 42, 38)],
    "3-5-2":   [(0, 0, 50), (7, 10, 71), (3, 9, 50), (1, 10, 29),
                (23, 25, 84), (12, 20, 50), (21, 28, 65), (17, 28, 35), (22, 25, 16), (40, 42, 62), (36, 42, 38)],
    "3-4-3":   [(0, 0, 50), (7, 10, 71), (3, 9, 50), (1, 10, 29),
                (23, 26, 84), (21, 24, 61), (17, 24, 39), (22, 26, 16), (30, 39, 80), (38, 42, 50), (29, 39, 20)],
    "3-4-2-1": [(0, 0, 50), (7, 10, 71), (3, 9, 50), (1, 10, 29),
                (23, 25, 84), (21, 23, 61), (17, 23, 39), (22, 25, 16), (28, 34, 65), (24, 34, 35), (38, 42, 50)],
    "3-4-1-2": [(0, 0, 50), (7, 10, 71), (3, 9, 50), (1, 10, 29),
                (23, 25, 84), (21, 23, 61), (17, 23, 39), (22, 25, 16), (26, 34, 50), (40, 42, 62), (36, 42, 38)],
    "5-3-2":   [(0, 0, 50), (9, 15, 84), (7, 10, 69), (3, 9, 50), (1, 10, 31), (8, 15, 16),
                (21, 26, 66), (12, 22, 50), (17, 26, 34), (40, 42, 62), (36, 42, 38)],
    "5-4-1":   [(0, 0, 50), (9, 15, 84), (7, 10, 69), (3, 9, 50), (1, 10, 31), (8, 15, 16),
                (23, 29, 82), (21, 26, 61), (17, 26, 39), (22, 29, 18), (38, 42, 50)],
}

FORMATIONS = {k: [r for r, _, _ in v] for k, v in FORMATION_SPECS.items()}

# Which canonical positions fit each PES 2013 role best
ROLE_COMPAT = {
    0:  ("GK",),
    1:  ("CB", "LB", "CDM", "RB"), 3: ("CB", "CDM", "LB", "RB"), 7: ("CB", "RB", "CDM", "LB"),
    8:  ("LB", "LM", "CB", "RB"),
    9:  ("RB", "RM", "CB", "LB"),
    10: ("CDM", "CM", "CB", "CAM"), 12: ("CDM", "CM", "CB", "CAM"), 14: ("CDM", "CM", "CB", "CAM"),
    17: ("CM", "CDM", "CAM", "LM", "RM"), 19: ("CM", "CDM", "CAM", "LM", "RM"), 21: ("CM", "CDM", "CAM", "RM", "LM"),
    22: ("LM", "LW", "LB", "CM", "CAM"),
    23: ("RM", "RW", "RB", "CM", "CAM"),
    24: ("CAM", "CM", "LM", "LW", "SS"), 26: ("CAM", "CM", "SS", "LW", "RW"), 28: ("CAM", "CM", "RM", "RW", "SS"),
    29: ("LW", "LM", "SS", "ST", "RW"),
    30: ("RW", "RM", "SS", "ST", "LW"),
    31: ("SS", "ST", "CAM", "LW", "RW"), 33: ("SS", "ST", "CAM", "LW", "RW"), 35: ("SS", "ST", "CAM", "RW", "LW"),
    36: ("ST", "SS", "LW", "RW", "CAM"), 38: ("ST", "SS", "LW", "RW", "CAM"), 40: ("ST", "SS", "RW", "LW", "CAM"),
}


def _tokens(name):
    return [t for t in re.split(r"[^a-z0-9]+", steal.norm(name)) if t]


def match_name_in_pool(name, pool):
    """Match `name` against [(pid, player_name)] using exact folded -> initial+surname -> unique surname."""
    target = steal.norm(name)
    if not target:
        return None
    for pid, pn in pool:
        if steal.norm(pn) == target:
            return pid
    toks = _tokens(name)
    if not toks:
        return None
    first, last = toks[0], toks[-1]
    init = first[0]
    same_last = [(pid, pn) for pid, pn in pool if _tokens(pn) and _tokens(pn)[-1] == last]
    if len(toks) > 1:
        with_init = [(pid, pn) for pid, pn in same_last if _tokens(pn)[0][0] == init]
        if len(with_init) == 1:
            return with_init[0][0]
    if len(same_last) == 1 and len(last) >= 4:
        return same_last[0][0]
    # Compound Spanish surnames: "S. Perez" vs "Sebastián Pérez Kirby"
    surnames = [t for t in toks if len(t) >= 4]
    initials = [t[0] for t in toks if len(t) >= 1]
    if not same_last and surnames and initials:
        hits = []
        for pid, pn in pool:
            mt = _tokens(pn)
            if mt and any(s in mt for s in surnames) and mt[0][0] in initials:
                hits.append(pid)
        if len(hits) == 1:
            return hits[0]
    return None


def _nation_map(eb):
    """Learn {normalized country name: nationality id} from EDIT.bin national teams (ids 1..99)."""
    out = {}
    if eb is None:
        return out
    for t in eb.squad_teams():
        if not t.national():
            continue
        counts = {}
        for pid, _ in eb.squad(t):
            if pid:
                try:
                    n = eb.get(pid, "nationality")
                    counts[n] = counts.get(n, 0) + 1
                except Exception:
                    pass
        if counts:
            nat_id = max(counts, key=counts.get)
            for nm in t.names:
                k = steal.norm(nm)
                if k:
                    out.setdefault(k, nat_id)
    # Common aliases (FotMob uses English names)
    aliases = {
        "usa": "united states", "united states": "usa",
        "korea republic": "south korea", "south korea": "korea republic",
        "bosnia and herzegovina": "bosnia-herzegovina",
        "czechia": "czech republic", "cote d'ivoire": "ivory coast",
    }
    for a, b in aliases.items():
        if b in out and a not in out:
            out[a] = out[b]
    return out


# PES 2013 positional Overall Rating weights over editbin.ABIL indices (0..25, skipping 5/16/23)
PES_OVR_WEIGHTS = {
    0:  {25: 0.42, 6: 0.22, 20: 0.14, 1: 0.08, 2: 0.08, 24: 0.06},  # GK
    1:  {1: 0.28, 2: 0.16, 6: 0.14, 19: 0.10, 20: 0.10, 4: 0.08, 24: 0.07, 21: 0.07},  # CWP
    2:  {1: 0.28, 2: 0.16, 6: 0.14, 19: 0.12, 20: 0.12, 4: 0.07, 24: 0.06, 3: 0.05},   # CB
    3:  {1: 0.14, 3: 0.16, 4: 0.16, 7: 0.12, 6: 0.10, 12: 0.10, 9: 0.08, 10: 0.07, 21: 0.07},  # LB
    4:  {1: 0.14, 3: 0.16, 4: 0.16, 7: 0.12, 6: 0.10, 12: 0.10, 9: 0.08, 10: 0.07, 21: 0.07},  # RB
    5:  {1: 0.18, 2: 0.12, 3: 0.14, 6: 0.10, 10: 0.14, 12: 0.10, 21: 0.10, 22: 0.06, 24: 0.06},  # DMF
    6:  {3: 0.14, 10: 0.16, 11: 0.08, 12: 0.12, 21: 0.12, 22: 0.12, 6: 0.08, 8: 0.08, 1: 0.05, 0: 0.05},  # CMF
    7:  {4: 0.15, 7: 0.14, 3: 0.12, 8: 0.12, 9: 0.12, 12: 0.11, 22: 0.10, 10: 0.08, 0: 0.06},  # LMF
    8:  {4: 0.15, 7: 0.14, 3: 0.12, 8: 0.12, 9: 0.12, 12: 0.11, 22: 0.10, 10: 0.08, 0: 0.06},  # RMF
    9:  {0: 0.14, 10: 0.14, 22: 0.14, 8: 0.12, 6: 0.10, 7: 0.10, 12: 0.08, 14: 0.08, 21: 0.06, 11: 0.04},  # AMF
    10: {0: 0.12, 4: 0.16, 7: 0.16, 8: 0.14, 9: 0.14, 22: 0.10, 14: 0.08, 12: 0.05, 6: 0.05},  # LWF
    11: {0: 0.12, 4: 0.16, 7: 0.16, 8: 0.14, 9: 0.14, 22: 0.10, 14: 0.08, 12: 0.05, 6: 0.05},  # RWF
    12: {0: 0.18, 14: 0.14, 8: 0.12, 22: 0.12, 7: 0.12, 6: 0.10, 4: 0.08, 10: 0.08, 15: 0.06},  # SS
    13: {0: 0.22, 14: 0.20, 6: 0.14, 15: 0.10, 7: 0.08, 4: 0.08, 19: 0.06, 2: 0.06, 22: 0.06},  # CF
}


def pes_overall(abilities, pos_idx, can_play=True):
    """Estimate the PES 2013 in-game Overall Rating (40..99) at position `pos_idx` (0..13)."""
    w = PES_OVR_WEIGHTS.get(pos_idx, PES_OVR_WEIGHTS[6])
    raw = sum(abilities[k] * wt for k, wt in w.items())
    ovr = (80.0 - (80.0 - raw) * 2.0) if raw <= 80.0 else (80.0 + (raw - 80.0) * 1.15)
    if not can_play:
        ovr -= 16.0
    return int(max(40, min(99, round(ovr))))


def _player_key_level(src, pid):
    """Average of a PES 2013 player's top 8 non-awareness abilities (matches PES 2013 real OVR + ~4..6)."""
    vals = sorted((src.ability(pid, k) for k in range(26) if k not in (5, 16, 23)), reverse=True)
    return sum(vals[:8]) // 8 if vals else 74


def _estimate_ovr(member, club_key_avg=76, median_value=0):
    """Estimate realistic PES 2013 key-ability level (64..92) anchored to the club's real PES 2013 level.

    Uses the exact same unified pipeline for both FotMob (primary) and Transfermarkt (secondary):
    performance rating, relative market value, recent starts / bench / minutes, goal+assist production,
    and realistic age discount for unproven youth reserves.
    """
    base = max(68, min(89, int(club_key_avg)))
    adj = 0.0
    if member.rating and 4.5 <= member.rating <= 9.5:
        # 6.8 FotMob rating ~= club starter baseline; each +/-0.5 rating ~= +/-3 ability pts
        adj += (member.rating - 6.8) * 6.0
    elif member.transfer_value and member.transfer_value > 0:
        import math
        if median_value and median_value > 0:
            # Relative to teammates (avoids penalizing South American/older veterans on a European €10M scale)
            ratio = math.log10(max(member.transfer_value, 25_000) / max(median_value, 25_000))
            adj += max(-4.0, min(4.0, ratio * 4.5))
            if not member.starts and member.minutes < 250:
                adj -= 1.5
        else:
            v = math.log10(max(member.transfer_value, 50_000))
            return int(max(68, min(90, round(70 + (v - 5.0) * 6.0))))
    elif member.starts or member.minutes >= 250:
        # Regular starter / established contributor when neither rating nor transfer value is available
        if member.starts:
            adj += min(2.0, (member.starts - 3) * 0.8)
        elif member.minutes >= 900:
            adj += 1.0
    else:
        # Unrated, 0-value, 0-starts/low-minutes reserve or youth academy player -> ~56..62 OVR
        adj -= 5.0
        if 15 <= member.age <= 19:
            adj -= 2.0
        elif 20 <= member.age <= 21:
            adj -= 1.0

    # Shared production bonus (goals & assists — works identically for FotMob & Transfermarkt)
    if member.goals >= 10:
        adj += 1.0
    elif member.goals >= 5 or (member.position in ("CB", "LB", "RB") and member.goals >= 3):
        adj += 0.5
    if member.assists >= 7:
        adj += 1.0
    elif member.assists >= 4:
        adj += 0.5

    return int(max(64, min(92, round(base + adj))))


def _build_abilities(pos, key_level, member=None, is_captain=False):
    """Generate 26 PES 2013 abilities (editbin.ABIL / doc 02) calibrated for real PES 2013 in-game OVR.

    Indices:
      0=Attack, 1=Defence, 2=Body balance, 3=Stamina, 4=Top speed, 5=DEF awareness(1..3),
      6=Responsiveness, 7=Explosive power, 8=Dribble acc, 9=Dribble spd,
      10=Short pass acc, 11=Short pass spd, 12=Long pass acc, 13=Long pass spd,
      14=Shot acc, 15=Shot power, 16=Tactical awareness(0), 17=Free kick acc, 18=Swerve,
      19=Header acc, 20=Jump, 21=Teamwork, 22=Technique, 23=ATK awareness(1..3),
      24=Mentality, 25=Goalkeeping.
    """
    k = max(64, min(92, int(key_level)))
    mid = max(56, k - 4)
    a = [mid] * 26
    # Special awareness fields (indices 5=DEF awareness, 16=Tactical, 23=ATK awareness)
    a[5] = 2
    a[16] = 0
    a[23] = 2

    def bump(idxs, delta):
        for i in idxs:
            a[i] = max(40, min(96, a[i] + delta))

    if pos == "GK":
        bump([25], k - mid + 2)                    # Goalkeeping (aligned with outfield OVR scale)
        bump([6, 20, 2, 24], +3)                   # Responsiveness, Jump, Body balance, Mentality
        bump([0, 8, 9, 14, 15, 17, 18, 19], -14)   # Outfield attacking stats
        a[5], a[23] = 3, 1
    elif pos == "CB":
        bump([1, 2, 19, 20, 6, 24], +5)            # Defence, Balance, Header, Jump, Responsiveness, Mentality
        bump([3, 4, 21], +3)                       # Stamina, Speed, Teamwork
        bump([0, 8, 14, 17, 18], -8)
        a[25] = 44
        a[5], a[23] = 3, 1
    elif pos in ("LB", "RB"):
        bump([3, 4, 7, 1, 6, 12, 13], +5)          # Stamina, Speed, Explosive, Defence, Resp, Long pass
        bump([8, 9, 10, 21, 22], +3)
        a[25] = 44
        a[5], a[23] = 2, 2
    elif pos == "CDM":
        bump([1, 2, 3, 6, 10, 11, 12, 21, 24], +5) # Defence, Balance, Stamina, Resp, Passing, Teamwork, Mentality
        bump([22, 13], +3)
        a[25] = 44
        a[5], a[23] = 3, 1
    elif pos == "CM":
        bump([3, 6, 10, 11, 12, 13, 21, 22], +5)   # Stamina, Resp, Short/Long pass, Teamwork, Technique
        bump([0, 1, 7, 8, 24], +2)
        a[25] = 44
        a[5], a[23] = 2, 2
    elif pos == "CAM":
        bump([0, 6, 7, 8, 10, 11, 12, 14, 21, 22], +5)  # Attack, Resp, Exp, Drib, Passing, Shot acc, Team, Tech
        bump([9, 15, 17, 18], +3)
        bump([1], -12)                             # Defence
        a[25] = 42
        a[5], a[23] = 1, 3
    elif pos in ("LM", "RM", "LW", "RW"):
        bump([0, 4, 6, 7, 8, 9, 12, 18, 22], +5)   # Attack, Speed, Resp, Exp, Dribble, Long pass, Swerve, Tech
        bump([3, 10, 13, 14, 21], +3)
        bump([1], -10)
        a[25] = 42
        a[5], a[23] = 1, 3
    else:  # ST, SS
        bump([0, 6, 7, 14, 15, 19, 22], +5)        # Attack, Resp, Exp, Shot acc/pow, Header, Technique
        bump([2, 4, 8, 9, 20, 21], +3)
        bump([1], -16)
        a[25] = 42
        a[5], a[23] = 1, 3

    # Shared real-data specialization (identical for FotMob & Transfermarkt)
    if member is not None:
        if member.height_cm >= 186:
            bump([2, 19, 20], +2)                  # Body balance, Header, Jump
            bump([7], -1)                          # Explosive power
        elif 148 <= member.height_cm <= 173:
            bump([7, 9], +2)                       # Explosive power, Dribble speed
            bump([2], -1)
        if member.goals >= 10:
            bump([0, 14], +3)
        elif member.goals >= 5:
            bump([0, 14], +2)
        elif pos in ("CB", "LB", "RB") and member.goals >= 3:
            bump([19, 0], +2)
        if member.assists >= 7:
            bump([10, 12, 22], +3)
        elif member.assists >= 4:
            bump([10, 12, 22], +2)
        if member.minutes >= 900 or member.starts >= 5:
            bump([3, 24], +2)                      # Stamina, Mentality
    if is_captain:
        bump([21, 24], +2)                         # Teamwork, Mentality
    return a


@dataclass
class PlannedSlot:
    slot: int               # 0..31
    role: str               # "GK", "CB", ..., or "Sub"
    member: object          # LivePlayer
    shirt: int
    match_pid: int          # >= 0 if existing EDIT.bin player, -1 if new record needed
    match_name: str
    from_club: str          # previous club name if transferred in
    new_pid: int = 0        # allocated free-agent pid if match_pid < 0
    action: str = ""        # "Keep", "Transfer in", "New player"
    ovr: int = 0            # Estimated PES 2013 in-game Overall Rating (at pitch role for 0..10, reg_pos for bench)


@dataclass
class ClubUpdatePlan:
    team: object
    src: object
    live: object            # LiveSquad
    roles: list             # 11 PES 2013 role codes
    slots: list = field(default_factory=list)       # [PlannedSlot]
    released: list = field(default_factory=list)    # [(pid, name)]
    captain_slot: int = 0
    update_bio: bool = True
    update_stats: bool = False
    update_formation: bool = True
    release_missing: bool = False


def _pos_line(pos):
    if pos == "GK":
        return "GK"
    if pos in ("CB", "LB", "RB"):
        return "DEF"
    if pos in ("CDM", "CM", "CAM", "LM", "RM"):
        return "MID"
    return "FWD"


def _select_balanced_bench(rem_members, starters, max_bench):
    """Select and order up to `max_bench` bench/reserve players (slots 12..32):
      1. Best backup GK in slot 12 (so the 7-man PES 2013 matchday bench always has a keeper).
      2. Active/proven squad players (recent starts, matchday bench appearances, rating, or market value),
         capping total GKs in the 32-man squad at 3.
      3. Remaining youth/reserve players distributed round-robin across DEF/MID/FWD (and 3rd GK if needed)
         favoring whichever line currently has the fewest players in the squad.
    """
    if max_bench <= 0 or not rem_members:
        return []

    counts = {"GK": 0, "DEF": 0, "MID": 0, "FWD": 0}
    for m in starters:
        if m is not None:
            counts[_pos_line(m.position)] += 1

    def _active_key(m):
        return (m.starts, m.bench_apps, m.minutes > 0, m.minutes, m.rating > 0, m.rating, m.transfer_value, m.shirt > 0)

    def _is_active(m):
        return bool(m.starts > 0 or m.bench_apps > 0 or m.minutes > 0 or m.rating > 0 or m.transfer_value > 0)

    chosen = []
    chosen_ids = set()

    def _add(m):
        chosen.append(m)
        chosen_ids.add(id(m))
        counts[_pos_line(m.position)] += 1

    # 1. Backup GK in slot 12 (matchday bench keeper)
    gks = sorted((m for m in rem_members if m.position == "GK"), key=_active_key, reverse=True)
    if gks and len(chosen) < max_bench:
        _add(gks[0])

    # 2. All other active/proven first-team players (starts, matchday subs, rating, or transfer value)
    #    Keep at most 3 GKs in the whole 32-man squad (unless we run out of outfield players later)
    active_out = sorted(
        (m for m in rem_members if id(m) not in chosen_ids and _is_active(m)),
        key=_active_key,
        reverse=True,
    )
    for m in active_out:
        if len(chosen) >= max_bench:
            break
        if m.position == "GK" and counts["GK"] >= 3:
            continue
        _add(m)

    # 3. Fill remaining reserve/youth slots balanced across lines (never 4 GKs & 0 forwards!)
    leftover = [m for m in rem_members if id(m) not in chosen_ids]
    if leftover and len(chosen) < max_bench:
        buckets = {"GK": [], "DEF": [], "MID": [], "FWD": []}
        for m in leftover:
            buckets[_pos_line(m.position)].append(m)
        # Within each line: prefer players with shirt numbers, slightly older/closer to first team, then lower shirt
        for ln in buckets:
            buckets[ln].sort(key=lambda m: (m.shirt > 0, m.age if m.age else 18, -m.shirt if m.shirt else -99), reverse=True)

        # Ensure a 3rd GK if we only have 2 and still have >= 4 reserve spots left
        if counts["GK"] < 3 and buckets["GK"] and (max_bench - len(chosen)) >= 4:
            _add(buckets["GK"].pop(0))

        # Round-robin across DEF / MID / FWD, always picking from the line with the fewest players in the squad
        while len(chosen) < max_bench:
            avail_lines = [ln for ln in ("DEF", "MID", "FWD") if buckets[ln]]
            if not avail_lines:
                break
            best_ln = min(avail_lines, key=lambda ln: counts[ln])
            _add(buckets[best_ln].pop(0))

        # Final fallback if total squad still < 32 and only extra GKs remain
        while len(chosen) < max_bench and buckets["GK"]:
            _add(buckets["GK"].pop(0))

    return chosen


def plan_club(src, team, live, *, update_bio=True, update_stats=False, update_formation=True,
              release_missing=False, reserved=None):
    """Build a dry-run ClubUpdatePlan for `team` from `live` (LiveSquad) without modifying `src`."""
    reserved = set(reserved or ())
    cur_sq = [(p, n) for p, n in src.squad(team) if p]
    cur_pool = [(p, src.player_name(p)) for p, _ in cur_sq]
    cur_ids = {p for p, _ in cur_sq}

    # Global pool (all named players in src)
    ref_map = src.referenced()
    global_pool = [(pid, src.player_name(pid)) for pid in src.pidx if src.player_name(pid)]

    # Free-agent pool (unreferenced players, weakest first) for creating missing players
    free_pool = []
    for pid in src.pidx:
        if pid not in ref_map and pid not in reserved:
            free_pool.append((src.overall(pid), pid))
    free_pool.sort()
    free_iter = [pid for _, pid in free_pool]

    # Choose formation roles
    roles = list(FORMATIONS.get(live.formation, src.roles(team))) if update_formation else list(src.roles(team))
    if len(roles) != 11:
        roles = list(FORMATIONS["4-2-3-1"])

    # Order members: real Starting XI first (up to 11), then remaining squad members (up to 32)
    ordered = []
    used_m = set()

    # Place real Starting XI into slots 0..10 (remembering tactical pos from FotMob/AI)
    xi_members = []
    xi_tac_pos = {}
    for xi_name, xi_pos in live.starting_xi[:11]:
        m_pool = [(idx, m.name) for idx, m in enumerate(live.members) if idx not in used_m]
        hit = match_name_in_pool(xi_name, m_pool)
        if hit is not None:
            used_m.add(hit)
            mem = live.members[hit]
            xi_members.append(mem)
            if xi_pos:
                xi_tac_pos[id(mem)] = xi_pos

    # Assign XI members to the 11 formation roles (GK in slot 0)
    starters = [None] * 11
    pool_xi = list(xi_members)
    # Fill remaining XI spots if FotMob/AI had fewer than 11 starters
    if len(pool_xi) < 11:
        rem = [m for idx, m in enumerate(live.members) if idx not in used_m]
        # Prefer regular starters, then rated / valued / numbered first-team players
        rem.sort(key=lambda m: (m.starts, m.rating > 0, m.rating, m.transfer_value, m.shirt > 0), reverse=True)
        for m in rem:
            if len(pool_xi) >= 11:
                break
            idx = live.members.index(m)
            used_m.add(idx)
            pool_xi.append(m)

    # Greedy best-fit assignment of the 11 starters to the 11 formation roles
    for slot_i, rc in enumerate(roles):
        compat = ROLE_COMPAT.get(rc, ("CM",))
        best_j, best_score = None, 99
        for j, m in enumerate(pool_xi):
            if m is None:
                continue
            tpos = xi_tac_pos.get(id(m), "")
            if tpos and tpos in compat:
                sc = compat.index(tpos)
            elif m.position in compat:
                sc = compat.index(m.position) + (0.5 if tpos else 0)
            elif any(ep in compat for ep in m.extra_positions):
                sc = 4
            elif rc == 0 and m.position != "GK":
                sc = 50
            elif rc != 0 and m.position == "GK":
                sc = 50
            else:
                sc = 10
            if sc < best_score:
                best_j, best_score = j, sc
        if best_j is not None:
            starters[slot_i] = pool_xi[best_j]
            pool_xi[best_j] = None

    for m in starters:
        if m is not None:
            ordered.append(m)
    # Balanced bench selection: backup GK in slot 12, active/matchday subs next, balanced youth reserves across all lines
    rem_bench = [m for idx, m in enumerate(live.members) if idx not in used_m]
    ordered.extend(_select_balanced_bench(rem_bench, starters, E.SLOTS - len(ordered)))

    # Club baseline for computing post-update OVR previews (matches apply_club)
    cur_keys = [_player_key_level(src, p) for p, _ in cur_sq if p]
    club_avg = max(74, sum(cur_keys) // len(cur_keys)) if cur_keys else 76
    tvals = sorted(m.transfer_value for m in ordered[:E.SLOTS] if m.transfer_value > 0)
    median_val = tvals[len(tvals) // 2] if tvals else 0

    def _slot_ovr(slot_i, role_lbl, m, pid, action):
        role_pos_idx = E.POS.index(role_lbl) if (slot_i < 11 and role_lbl in E.POS) else None
        if m is not None and (action == "New player" or update_stats):
            reg = POS_TO_REG.get(m.position, 6)
            play = {reg} | {POS_TO_REG[ep] for ep in m.extra_positions if ep in POS_TO_REG}
            if update_formation and slot_i < 11 and role_pos_idx is not None:
                play.add(role_pos_idx)
            if pid >= 0 and action != "New player":
                play |= {k for k in range(len(E.POS)) if src.flag(pid, E.POS_BYTE[k], 7)}
            ab = _build_abilities(m.position, _estimate_ovr(m, club_avg, median_val), member=m,
                                  is_captain=(bool(live.captain) and steal.norm(m.name) == steal.norm(live.captain)))
            p_idx = role_pos_idx if role_pos_idx is not None else reg
            return pes_overall(ab, p_idx, (p_idx in play))
        if pid >= 0:
            ab = [src.ability(pid, k) for k in range(26)]
            reg = src.get(pid, "reg_pos")
            p_idx = role_pos_idx if role_pos_idx is not None else reg
            # Starters in update_formation will have their real tactical role enabled as playable
            can = (p_idx == reg) or bool(src.flag(pid, E.POS_BYTE[p_idx], 7)) or (update_formation and slot_i < 11 and role_pos_idx is not None)
            return pes_overall(ab, p_idx, can)
        return 0

    # Match each ordered LivePlayer to current squad -> global EDIT.bin -> free agent slot
    claimed = set(reserved)
    used_shirts = set()
    slots = []
    for slot_i, m in enumerate(ordered[:E.SLOTS]):
        # Match in current squad first
        pid = match_name_in_pool(m.name, [(p, n) for p, n in cur_pool if p not in claimed])
        from_club = ""
        if pid is not None:
            action = "Keep"
            match_name = src.player_name(pid)
            new_pid = 0
        else:
            pid = match_name_in_pool(m.name, [(p, n) for p, n in global_pool if p not in claimed])
            if pid is not None:
                prev_clubs = [t.name() for t in ref_map.get(pid, []) if not t.national() and t.id != team.id]
                from_club = prev_clubs[0] if prev_clubs else "Free Agent"
                action = "Transfer in"
                match_name = src.player_name(pid)
                new_pid = 0
            else:
                pid = -1
                match_name = ""
                new_pid = free_iter.pop(0) if free_iter else 0
                action = "New player" if new_pid else "No free slot"

        if pid >= 0:
            claimed.add(pid)
        elif new_pid:
            claimed.add(new_pid)

        # Shirt number (preserve real number, avoid duplicates)
        sh = m.shirt
        if not sh and pid in cur_ids:
            sh = next((n for p, n in cur_sq if p == pid and 1 <= n <= 99), 0)
        if not (1 <= sh <= 99) or sh in used_shirts:
            for cand in range(1, 100):
                if cand not in used_shirts:
                    sh = cand
                    break
        used_shirts.add(sh)

        role_lbl = ROLE_NAME.get(roles[slot_i], "?") if slot_i < 11 else "Sub"
        slots.append(PlannedSlot(
            slot=slot_i, role=role_lbl, member=m, shirt=sh,
            match_pid=pid, match_name=match_name, from_club=from_club,
            new_pid=new_pid, action=action,
            ovr=_slot_ovr(slot_i, role_lbl, m, pid, action),
        ))

    # Players currently in the club who are NOT in the live squad
    released = []
    if not (release_missing and live.squad_complete):
        # Keep remaining existing squad players on the bench if room remains
        for p, n in cur_sq:
            if p not in claimed and len(slots) < E.SLOTS:
                sh = n if (1 <= n <= 99 and n not in used_shirts) else next(c for c in range(1, 100) if c not in used_shirts)
                used_shirts.add(sh)
                slots.append(PlannedSlot(
                    slot=len(slots), role="Sub", member=None, shirt=sh,
                    match_pid=p, match_name=src.player_name(p), from_club="",
                    new_pid=0, action="Retained",
                    ovr=_slot_ovr(len(slots), "Sub", None, p, "Retained"),
                ))
                claimed.add(p)
    for p, _ in cur_sq:
        if p not in claimed:
            released.append((p, src.player_name(p)))

    # Captain slot
    cap_slot = 0
    if live.captain:
        hit = match_name_in_pool(live.captain, [(s.slot, s.member.name) for s in slots[:11] if s.member])
        if hit is not None:
            cap_slot = hit

    return ClubUpdatePlan(
        team=team, src=src, live=live, roles=roles, slots=slots, released=released,
        captain_slot=cap_slot, update_bio=update_bio, update_stats=update_stats,
        update_formation=update_formation, release_missing=release_missing,
    )


def _shirt_name(name):
    toks = _tokens(name)
    s = (toks[-1] if toks else name).upper()
    return s[:15]


def apply_club(plan, eb_for_nations=None):
    """Apply a ClubUpdatePlan to `plan.src` (EDIT.bin or Libertadores) in memory. Returns summary string."""
    src, team = plan.src, plan.team
    nations = _nation_map(eb_for_nations or src)
    cur_keys = [_player_key_level(src, p) for p, _ in src.squad(team) if p]
    # Guard against previously deflated squads: floor club key-level at 74 (typical ~67-70 OVR club)
    club_avg = max(74, sum(cur_keys) // len(cur_keys)) if cur_keys else 76
    tvals = sorted(s.member.transfer_value for s in plan.slots if s.member and s.member.transfer_value > 0)
    median_val = tvals[len(tvals) // 2] if tvals else 0

    squad_entries = []
    n_kept = n_xfer = n_new = 0
    for s in plan.slots:
        pid = s.match_pid if s.match_pid >= 0 else s.new_pid
        if not pid:
            continue
        m = s.member
        if s.action == "Transfer in":
            for old_t in src.squads_of(pid):
                if not old_t.national() and old_t.id != team.id:
                    src.remove_from(old_t, pid)
            n_xfer += 1
        elif s.action == "New player":
            n_new += 1
        else:
            n_kept += 1

        if m is not None and (s.action == "New player" or plan.update_bio or plan.update_stats):
            if s.action == "New player":
                src.set_player_name(pid, m.name)
                src.set_shirt_name(pid, _shirt_name(m.name))
            if s.action == "New player" or plan.update_bio:
                if 15 <= m.age <= 46:
                    src.set(pid, "age", m.age - 15)
                if 148 <= m.height_cm <= 215:
                    src.set(pid, "height", m.height_cm - 148)
                if m.nationality:
                    nid = nations.get(steal.norm(m.nationality))
                    if nid:
                        src.set(pid, "nationality", nid)
                if m.foot:
                    f = m.foot.lower()
                    if f.startswith("l"):
                        src.set(pid, "foot", 1)
                    elif f.startswith("r"):
                        src.set(pid, "foot", 0)
            if s.action == "New player" or plan.update_stats:
                reg = POS_TO_REG.get(m.position, 6)
                src.set(pid, "reg_pos", reg)
                # Set playable positions (for existing players, keep previously playable positions too)
                play = {reg} | {POS_TO_REG[ep] for ep in m.extra_positions if ep in POS_TO_REG}
                if s.slot < 11 and s.role in E.POS and plan.update_formation:
                    play.add(E.POS.index(s.role))
                if s.action != "New player":
                    play |= {k for k in range(len(E.POS)) if src.flag(pid, E.POS_BYTE[k], 7)}
                for k in range(len(E.POS)):
                    src.set_flag(pid, E.POS_BYTE[k], 7, k in play)
                ovr = _estimate_ovr(m, club_avg, median_val)
                for k, val in enumerate(_build_abilities(m.position, ovr, member=m, is_captain=(s.slot == plan.captain_slot))):
                    src.set_ability(pid, k, val)
        if plan.update_formation and s.slot < 11 and s.role in E.POS:
            # Ensure real Starting XI player can play their tactical role without touching their abilities
            src.set_flag(pid, E.POS_BYTE[E.POS.index(s.role)], 7, True)

        squad_entries.append((pid, s.shirt))

    src.set_squad(team, squad_entries)

    # Update formation roles, (depth, across) pitch positions (all 4 copies in EDIT.bin, or compact tactics in Lib) & captain
    if plan.update_formation and team.t_idx is not None and len(plan.roles) == 11:
        spec = FORMATION_SPECS.get(plan.live.formation)
        if hasattr(src, "tadr"):
            # EDIT.bin: 4 copies of 196-byte formation block at FORM_OFF + 196*c (doc 03)
            for c in range(4):
                blk = src.tadr(team) + E.FORM_OFF + c * E.FORM_LEN
                src.data[blk + 24:blk + 35] = bytes(r & 0xFF for r in plan.roles)
                if spec is not None:
                    for i in range(10):
                        _, d, x = spec[i + 1]
                        src.data[blk + 4 + 2 * i] = d & 0xFF
                        src.data[blk + 5 + 2 * i] = x & 0xFF
        elif hasattr(src, "tactics") and team.t_idx is not None:
            # Libertadores compact 132-byte tactics (doc 17): roles at +79..90, depth +90..100, across +100..110
            off = team.t_idx * 132
            src.tactics[off + 79:off + 90] = bytes(r & 0xFF for r in plan.roles)
            if spec is not None:
                src.tactics[off + 90:off + 100] = bytes(spec[i + 1][1] & 0xFF for i in range(10))
                src.tactics[off + 100:off + 110] = bytes(spec[i + 1][2] & 0xFF for i in range(10))
        tk = list(src.takers(team))
        if len(tk) >= 7:
            tk[6] = plan.captain_slot
            src.set_takers(team, tk)

    return "%s (%s): %d kept, %d transfers in, %d new, %d released%s." % (
        team.name(), plan.live.source, n_kept, n_xfer, n_new, len(plan.released),
        (", formation %s" % plan.live.formation) if plan.live.formation else "",
    )
