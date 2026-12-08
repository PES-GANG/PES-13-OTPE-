"""Live football data sources for PES 13: OTPE Daily Updater (ported from PES-GANG/pes6-daily-updater).

Supports:
- FotMob live club search & SSR team payload (complete squad, shirt numbers, age, height, nationality,
  positions, rating, transfer value, last lineup & formation, captain) with local disk cache.
- AI Import (copy-paste prompt for ChatGPT/Gemini/Claude + lenient JSON parser stored in ai_imports.json).
- Persistent manual FotMob ID/URL links per PES 2013 team.
"""

from dataclasses import dataclass, field
import datetime
import html as _html
import json
import os
import re
import time
import urllib.parse
import urllib.request

from . import steal


HEADERS_JSON = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.fotmob.com/",
}
HEADERS_HTML = {
    "User-Agent": HEADERS_JSON["User-Agent"],
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

AI_FORMAT = "pes13-ai-import/1"
CACHE_TTL = 12 * 3600       # 12 hours

# Position normalization (English + Spanish + FotMob codes -> canonical 13 codes)
POS_MAP = {
    "GK": "GK", "G": "GK", "POR": "GK", "ARQ": "GK", "KEEPER": "GK", "GOALKEEPER": "GK",
    "CB": "CB", "DFC": "CB", "DC": "CB", "SW": "CB", "CWP": "CB", "DEF": "CB", "DEFENDER": "CB",
    "LB": "LB", "LI": "LB", "LWB": "LB", "DL": "LB",
    "RB": "RB", "LD": "RB", "RWB": "RB", "DR": "RB",
    "CDM": "CDM", "DMF": "CDM", "DM": "CDM", "MCD": "CDM", "MC DEF": "CDM",
    "CM": "CM", "CMF": "CM", "MC": "CM", "MID": "CM", "MIDFIELDER": "CM",
    "CAM": "CAM", "AMF": "CAM", "AM": "CAM", "MCO": "CAM", "MP": "CAM",
    "LM": "LM", "LMF": "LM", "MI": "LM", "ML": "LM",
    "RM": "RM", "RMF": "RM", "MD": "RM", "MR": "RM",
    "LW": "LW", "LWF": "LW", "EI": "LW", "WL": "LW",
    "RW": "RW", "RWF": "RW", "ED": "RW", "WR": "RW",
    "SS": "SS", "SD": "SS", "CF": "ST", "ST": "ST", "FW": "ST", "ATT": "ST",
    "DEL": "ST", "DELANTERO": "ST", "STRIKER": "ST", "ATTACKER": "ST",
}


def norm_pos(raw):
    s = (raw or "").strip().upper()
    if s in POS_MAP:
        return POS_MAP[s]
    for tok in re.split(r"[,/\s]+", s):
        if tok in POS_MAP:
            return POS_MAP[tok]
    return "CM"


def _data_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    d = os.path.join(base, "PES13OTPE", "daily")
    os.makedirs(d, exist_ok=True)
    return d


def _cache_dir():
    d = os.path.join(_data_dir(), "cache")
    os.makedirs(d, exist_ok=True)
    return d


@dataclass
class LivePlayer:
    name: str
    position: str = "CM"
    extra_positions: list = field(default_factory=list)
    shirt: int = 0
    age: int = 0
    height_cm: int = 0
    nationality: str = ""
    foot: str = ""          # "Right", "Left", "Both", or ""
    rating: float = 0.0     # FotMob rating 0 or 5.0..9.5
    transfer_value: int = 0
    fotmob_id: int = 0
    starts: int = 0         # Starts in recent matches (used by avg6 mode & bench ordering)
    bench_apps: int = 0     # Matchday bench appearances in recent matches (subs list)
    goals: int = 0
    assists: int = 0
    ycards: int = 0
    rcards: int = 0
    appearances: int = 0
    minutes: int = 0


@dataclass
class LiveSquad:
    club_name: str
    source: str             # "FotMob" or "AI import"
    source_id: str = ""
    formation: str = ""     # e.g. "4-2-3-1"
    starting_xi: list = field(default_factory=list)   # [(name, pos_code)]
    captain: str = ""
    squad_complete: bool = True
    members: list = field(default_factory=list)       # [LivePlayer]


# ------------------------------------------------------------------ Persistent links & AI store

def _links_path():
    return os.path.join(_data_dir(), "fotmob_links.json")


def load_links():
    try:
        with open(_links_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_link(team_key, fotmob_id, label="", *, source="fotmob", slug="", league=""):
    links = load_links()
    if fotmob_id:
        entry = {"source": source, "id": int(fotmob_id), "name": label}
        if slug:
            entry["slug"] = slug
        if league:
            entry["league"] = league
        links[str(team_key)] = entry
    else:
        links.pop(str(team_key), None)
    with open(_links_path(), "w", encoding="utf-8") as f:
        json.dump(links, f, indent=2, ensure_ascii=False)


def parse_fotmob_id(text):
    """Accept a FotMob numeric ID ('6455') or URL ('https://www.fotmob.com/teams/6455/overview/palestino')."""
    s = (text or "").strip()
    if s.isdigit():
        return int(s)
    m = re.search(r"/teams/(\d+)", s)
    return int(m.group(1)) if m else None


def parse_tm_url(text):
    """Accept a Transfermarkt club URL ('https://www.transfermarkt.com/cd-palestino/kader/verein/6536')
    or shorthand ('tm:cd-palestino:6536') -> (slug, verein_id) or None."""
    s = (text or "").strip()
    m = re.match(r"^tm:([^:]+):(\d+)$", s, flags=re.I)
    if m:
        return m.group(1).strip(), int(m.group(2))
    if "transfermarkt." not in s.lower():
        return None
    m = re.search(r"transfermarkt\.[^/]+/([^/]+)/[^/]+/verein/(\d+)", s, flags=re.I)
    if m:
        return m.group(1).strip(), int(m.group(2))
    return None


# ------------------------------------------------------------------ FotMob HTTP scraper

def _http_get(url, headers, timeout=20):
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def search_fotmob_team(query):
    """Search FotMob for a club name -> [(fotmob_id: int, name: str, league: str)]."""
    q = (query or "").strip()
    if not q:
        return []
    url = "https://www.fotmob.com/api/data/search/suggest?term=%s&lang=en" % urllib.parse.quote(q)
    raw = json.loads(_http_get(url, HEADERS_JSON, timeout=15))
    out, seen = [], set()
    for group in (raw if isinstance(raw, list) else []):
        for sug in group.get("suggestions", []) or []:
            if sug.get("type") != "team":
                continue
            try:
                tid = int(sug["id"])
            except (KeyError, TypeError, ValueError):
                continue
            if tid in seen:
                continue
            seen.add(tid)
            out.append((tid, str(sug.get("name") or "").strip(), str(sug.get("leagueName") or "").strip()))
    return out


def _best_fotmob_match(club_name, prefer_leagues=None):
    """Find the best FotMob (fotmob_id, name, league) for `club_name`.

    Handles:
      - Club prefixes (CD/CSD/CA/FC/SC/AC/UD/RCD/Club Deportivo/Club Atlético).
      - Trailing city qualifiers ('San Luis de Quillota' -> 'San Luis', 'San Marcos de Arica' -> 'San Marcos').
      - Reversed suffix forms ('CD Everton' -> 'Everton CD').
      - League disambiguation using `prefer_leagues` (set of normalized league names from sibling clubs).
    """
    pref = {steal.norm(x) for x in (prefer_leagues or ()) if x}
    m_pref = re.match(
        r"^(c\.?s\.?d\.?|c\.?d\.?|c\.?a\.?|f\.?c\.?|s\.?c\.?|a\.?c\.?|u\.?d\.?|r\.?c\.?d\.?|club\s+deportivo|club\s+atletico)\s+(.+)$",
        club_name.strip(), flags=re.I,
    )
    prefix_tok = re.sub(r"\.", "", m_pref.group(1)).upper() if m_pref else ""
    stripped = m_pref.group(2).strip() if m_pref else club_name.strip()
    no_city = re.sub(r"\s+de\s+[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ\s-]+$", "", stripped).strip()

    queries = []
    for q in (
        club_name.strip(),
        ("%s %s" % (stripped, prefix_tok)) if prefix_tok in ("CD", "FC", "CA", "SC") else "",
        stripped,
        no_city,
    ):
        if q and q.lower() not in [x.lower() for x in queries]:
            queries.append(q)

    want_set = {steal.norm(x) for x in (club_name, stripped, no_city) if x}
    want_s = steal.norm(stripped)
    want_nc = steal.norm(no_city)

    # Collect candidates across queries (stop early only if we get an exact match in a preferred league)
    cands = {}
    for q in queries:
        hits = search_fotmob_team(q)
        for rank, (tid, nm, lg) in enumerate(hits):
            if tid not in cands:
                cands[tid] = (tid, nm, lg, rank)
        # If we already have a strong exact hit (and either no league preference or a league-matched hit), stop early
        if any(
            steal.norm(nm) in want_set and (not pref or steal.norm(lg) in pref)
            for _, nm, lg, _ in cands.values()
        ):
            break

    if not cands:
        return None

    def _score(item):
        tid, nm, lg, rank = item
        n = steal.norm(nm)
        lg_n = steal.norm(lg)
        # Skip women's / youth teams unless explicitly requested
        is_w_or_u = bool(re.search(r"\((w|f)\)|\bu\d{2}\b|\bwomen\b", nm, flags=re.I)) and not re.search(r"\((w|f)\)|\bu\d{2}\b|\bwomen\b", club_name, flags=re.I)
        lg_match = 1 if (pref and lg_n in pref) else 0
        exact = 2 if n in want_set else (1 if (want_s and (want_s in n or n in want_s)) or (want_nc and (want_nc in n or n in want_nc)) else 0)
        return (not is_w_or_u, lg_match, exact, -rank)

    best = max(cands.values(), key=_score)
    # Guard against foreign homonyms when we had to drop a city qualifier ('Rangers de Talca' -> 'Rangers' Premiership)
    if no_city != stripped and pref and steal.norm(best[2]) not in pref and steal.norm(best[1]) == want_nc:
        return None
    return best[0], best[1], best[2]


def _fotmob_pos_from_id(pos_id, usual_id=None):
    """Map FotMob numeric positionId (11..116) / usualPlayingPositionId (0..3) to canonical position."""
    try:
        pid = int(pos_id)
    except (TypeError, ValueError):
        pid = 0
    if pid == 11:
        return "GK"
    if pid in (32, 51, 52):
        return "RB"
    if pid in (33, 34, 35, 36, 37):
        return "CB"
    if pid in (38, 58, 59):
        return "LB"
    if pid in (62, 71, 72):
        return "RM"
    if pid in (64, 65, 66):
        return "CDM"
    if pid in (68, 78, 79):
        return "LM"
    if pid in (73, 74, 75, 76, 77):
        return "CM"
    if pid in (82, 83, 103):
        return "RW"
    if pid in (84, 85, 86):
        return "CAM"
    if pid in (87, 88, 107):
        return "LW"
    if pid in (104, 105, 106):
        return "SS"
    if pid in (114, 115, 116):
        return "ST"
    try:
        uid = int(usual_id)
    except (TypeError, ValueError):
        uid = -1
    return {0: "GK", 1: "CB", 2: "CM", 3: "ST"}.get(uid, "CM")


def _extract_next_data(html):
    idx = html.find("__NEXT_DATA__")
    if idx < 0:
        return None
    s = html.find(">", idx) + 1
    e = html.find("</script>", s)
    if s <= 0 or e <= s:
        return None
    return json.loads(html[s:e])


def _fetch_fotmob_match_lineup(match_id, page_url, fotmob_id, use_cache=True):
    """Fetch & cache a single finished FotMob match's lineup for `fotmob_id` -> {formation, starters, captain} or None."""
    cpath = os.path.join(_cache_dir(), "fotmob_match_%s.json" % str(match_id))
    lu = None
    if use_cache and os.path.isfile(cpath):
        try:
            # Finished match lineups don't change; cache for 7 days
            if time.time() - os.path.getmtime(cpath) < 7 * 24 * 3600:
                with open(cpath, encoding="utf-8") as f:
                    lu = json.load(f)
        except (OSError, ValueError):
            lu = None

    if lu is None:
        clean_path = (page_url or "").split("#")[0]
        if not clean_path.startswith("/"):
            return None
        html = _http_get("https://www.fotmob.com" + clean_path, HEADERS_HTML, timeout=20)
        nd = _extract_next_data(html)
        if not isinstance(nd, dict):
            return None
        lu = (nd.get("props", {}).get("pageProps", {}).get("content") or {}).get("lineup")
        if isinstance(lu, dict):
            try:
                with open(cpath, "w", encoding="utf-8") as f:
                    json.dump(lu, f, ensure_ascii=False)
            except OSError:
                pass

    if not isinstance(lu, dict):
        return None
    team_obj = None
    for side in ("homeTeam", "awayTeam"):
        cand = lu.get(side)
        if isinstance(cand, dict) and int(cand.get("id") or 0) == int(fotmob_id):
            team_obj = cand
            break
    if not isinstance(team_obj, dict):
        return None

    f_raw = str(team_obj.get("formation") or "").strip()
    fm = re.search(r"\b\d+(?:-\d+){2,3}\b", f_raw)
    formation = fm.group(0) if fm else ""
    starters, captain = [], ""
    for st in (team_obj.get("starters") or []):
        if not isinstance(st, dict):
            continue
        sn = str(st.get("name") or "").strip()
        if not sn:
            continue
        sp = _fotmob_pos_from_id(st.get("positionId"), st.get("usualPlayingPositionId"))
        if not starters:
            sp = "GK"
        starters.append((sn, sp))
        if st.get("isCaptain") or st.get("captain"):
            captain = sn
    if len(starters) < 11:
        return None
    subs = []
    for st in (team_obj.get("subs") or []):
        if isinstance(st, dict):
            sn = str(st.get("name") or "").strip()
            if sn:
                subs.append(sn)
    return {"formation": formation, "starters": starters[:11], "captain": captain, "subs": subs}


# Canonical slot compatibility per formation for _build_avg_lineup (GK + 10 outfield slots)
_AVG_SLOTS = {
    "4-2-3-1": ["GK", "RB", "CB", "CB", "LB", "CDM", "CDM", "RM", "CAM", "LM", "ST"],
    "4-3-3":   ["GK", "RB", "CB", "CB", "LB", "CDM", "CM", "CM", "RW", "ST", "LW"],
    "4-4-2":   ["GK", "RB", "CB", "CB", "LB", "RM", "CM", "CM", "LM", "ST", "ST"],
    "4-1-4-1": ["GK", "RB", "CB", "CB", "LB", "CDM", "RM", "CM", "CM", "LM", "ST"],
    "4-4-1-1": ["GK", "RB", "CB", "CB", "LB", "RM", "CM", "CM", "LM", "CAM", "ST"],
    "4-3-1-2": ["GK", "RB", "CB", "CB", "LB", "CM", "CDM", "CM", "CAM", "ST", "ST"],
    "4-3-2-1": ["GK", "RB", "CB", "CB", "LB", "CM", "CDM", "CM", "CAM", "CAM", "ST"],
    "3-5-2":   ["GK", "CB", "CB", "CB", "RM", "CDM", "CM", "CAM", "LM", "ST", "ST"],
    "3-4-3":   ["GK", "CB", "CB", "CB", "RM", "CM", "CM", "LM", "RW", "ST", "LW"],
    "3-4-2-1": ["GK", "CB", "CB", "CB", "RM", "CM", "CM", "LM", "CAM", "CAM", "ST"],
    "3-4-1-2": ["GK", "CB", "CB", "CB", "RM", "CM", "CM", "LM", "CAM", "ST", "ST"],
    "5-3-2":   ["GK", "RB", "CB", "CB", "CB", "LB", "CM", "CDM", "CM", "ST", "ST"],
    "5-4-1":   ["GK", "RB", "CB", "CB", "CB", "LB", "RM", "CM", "CM", "LM", "ST"],
}
_SLOT_COMPAT = {
    "GK":  ("GK",),
    "RB":  ("RB", "CB", "RM"),
    "LB":  ("LB", "CB", "LM"),
    "CB":  ("CB", "RB", "LB", "CDM"),
    "CDM": ("CDM", "CM", "CB"),
    "CM":  ("CM", "CDM", "CAM", "RM", "LM"),
    "CAM": ("CAM", "CM", "SS", "RW", "LW"),
    "RM":  ("RM", "RW", "CAM", "RB", "CM"),
    "LM":  ("LM", "LW", "CAM", "LB", "CM"),
    "RW":  ("RW", "RM", "ST", "SS", "CAM"),
    "LW":  ("LW", "LM", "ST", "SS", "CAM"),
    "SS":  ("SS", "ST", "CAM", "RW", "LW"),
    "ST":  ("ST", "SS", "RW", "LW", "CAM"),
}


def _build_avg_lineup(match_lineups, members):
    """Aggregate up to N recent match lineups (oldest -> newest) into
    (formation, starting_xi, captain, starts_by_norm, bench_by_norm)."""
    if not match_lineups:
        return "", [], "", {}, {}
    form_counts = {}
    cap_counts = {}
    player_starts = {}
    player_bench = {}
    player_recency = {}
    player_display = {}
    player_pos_counts = {}

    for rec_i, ml in enumerate(match_lineups):
        w = rec_i + 1  # newer matches get slightly higher tie-breaker weight
        fmt = ml.get("formation") or ""
        if fmt:
            cnt, last_w = form_counts.get(fmt, (0, 0))
            form_counts[fmt] = (cnt + 1, max(last_w, w))
        cap = ml.get("captain") or ""
        if cap:
            ck = steal.norm(cap)
            cnt, last_w, _ = cap_counts.get(ck, (0, 0, cap))
            cap_counts[ck] = (cnt + 1, max(last_w, w), cap)
        for idx, (sn, sp) in enumerate(ml.get("starters") or []):
            nk = steal.norm(sn)
            if not nk:
                continue
            player_starts[nk] = player_starts.get(nk, 0) + 1
            player_recency[nk] = player_recency.get(nk, 0) + w
            player_display[nk] = sn
            pc = player_pos_counts.setdefault(nk, {})
            pos = "GK" if idx == 0 else sp
            pc[pos] = pc.get(pos, 0) + 1
        for sn in (ml.get("subs") or []):
            nk = steal.norm(sn)
            if nk:
                player_bench[nk] = player_bench.get(nk, 0) + 1

    formation = max(form_counts.items(), key=lambda kv: (kv[1][0], kv[1][1]))[0] if form_counts else ""
    captain = max(cap_counts.values(), key=lambda v: (v[0], v[1]))[2] if cap_counts else ""

    # Rating & natural position lookup from current squad
    sq_info = {steal.norm(m.name): m for m in (members or [])}
    slot_roles = _AVG_SLOTS.get(formation, _AVG_SLOTS["4-2-3-1"])

    def _slot_score(nk, slot_pos):
        pc = player_pos_counts.get(nk) or {}
        compat = _SLOT_COMPAT.get(slot_pos, (slot_pos,))
        # Never put outfield in GK or GK in outfield unless forced
        is_gk = (pc.get("GK", 0) > 0) or (sq_info.get(nk) and sq_info[nk].position == "GK")
        if slot_pos == "GK" and not is_gk:
            return (-100, 0, 0, 0.0)
        if slot_pos != "GK" and is_gk:
            return (-100, 0, 0, 0.0)

        # Tier: 3 = started in exact slot_pos, 2 = started in compatible pos, 1 = natural squad pos compatible, 0 = other
        exact_starts = pc.get(slot_pos, 0)
        compat_starts = sum(pc.get(cp, 0) for cp in compat)
        mem = sq_info.get(nk)
        nat_compat = (mem is not None) and (mem.position in compat or any(ep in compat for ep in mem.extra_positions))
        if exact_starts > 0:
            tier = 3
            pos_fit = exact_starts
        elif compat_starts > 0:
            tier = 2
            pos_fit = compat_starts
        elif nat_compat:
            tier = 1
            pos_fit = 0
        else:
            tier = 0
            pos_fit = 0
        tot = player_starts.get(nk, 0)
        rec = player_recency.get(nk, 0)
        rt = mem.rating if mem else 0.0
        return (tier, pos_fit, tot, rec, rt)

    # Pick 11 starters slot-by-slot (strictest slots first: GK, RB, LB, ST, then CB, CDM, CAM, RM, LM, CM)
    order = sorted(range(11), key=lambda i: {"GK": 0, "RB": 1, "LB": 2, "ST": 3, "CB": 4, "CDM": 5}.get(slot_roles[i], 6))
    picked = [None] * 11
    used = set()
    candidates = list(player_starts.keys())
    for i in order:
        spos = slot_roles[i]
        avail = [nk for nk in candidates if nk not in used]
        if not avail:
            continue
        best = max(avail, key=lambda nk: _slot_score(nk, spos))
        picked[i] = (player_display[best], spos)
        used.add(best)

    starting_xi = [p for p in picked if p is not None]
    return formation, starting_xi, captain, player_starts, player_bench


def fetch_fotmob_team(fotmob_id, use_cache=True, lineup_mode="last"):
    """Fetch a club's live squad, formation, starting XI and captain from FotMob SSR __NEXT_DATA__.

    lineup_mode:
      - "last": uses overview.lastLineupStats (fast, single request).
      - "avg6": aggregates the last 6 finished matches' lineups (most used formation & most started XI).
    """
    cpath = os.path.join(_cache_dir(), "fotmob_%d.json" % int(fotmob_id))
    data = None
    if use_cache and os.path.isfile(cpath):
        try:
            if time.time() - os.path.getmtime(cpath) < CACHE_TTL:
                with open(cpath, encoding="utf-8") as f:
                    data = json.load(f)
        except (OSError, ValueError):
            data = None

    if data is None:
        url = "https://www.fotmob.com/teams/%d/overview/team" % int(fotmob_id)
        html = _http_get(url, HEADERS_HTML, timeout=25)
        nd = _extract_next_data(html)
        if not isinstance(nd, dict):
            raise ValueError("FotMob page did not contain __NEXT_DATA__ for team %d" % fotmob_id)
        fb = nd.get("props", {}).get("pageProps", {}).get("fallback", {})
        data = fb.get("team-%d" % int(fotmob_id))
        if not isinstance(data, dict):
            for v in fb.values():
                if isinstance(v, dict) and "squad" in v:
                    data = v
                    break
        if not isinstance(data, dict):
            raise ValueError("FotMob payload missing team data for %d" % fotmob_id)
        try:
            with open(cpath, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
        except OSError:
            pass

    sq = parse_fotmob_team(data, fotmob_id)
    if lineup_mode == "avg6":
        all_fx = ((data.get("fixtures") or {}).get("allFixtures") or {}).get("fixtures") or []
        finished = [m for m in all_fx if isinstance(m, dict) and (m.get("status") or {}).get("finished")]
        match_lineups = []
        for m in finished[-6:]:
            mid = m.get("id")
            purl = m.get("pageUrl")
            if not mid or not purl:
                continue
            try:
                ml = _fetch_fotmob_match_lineup(mid, purl, fotmob_id, use_cache=use_cache)
                if ml:
                    match_lineups.append(ml)
            except Exception:
                continue
        if match_lineups:
            fmt, xi, cap, starts_map, bench_map = _build_avg_lineup(match_lineups, sq.members)
            if fmt:
                sq.formation = fmt
            if xi:
                sq.starting_xi = xi
            if cap:
                sq.captain = cap
            for mem in sq.members:
                nk = steal.norm(mem.name)
                mem.starts = starts_map.get(nk, 0)
                mem.bench_apps = bench_map.get(nk, 0)
            sq.source = "FotMob (Avg %d matches)" % len(match_lineups)
        else:
            sq.source = "FotMob (Last XI)"
    else:
        sq.source = "FotMob (Last XI)"
    return sq


def parse_fotmob_team(data, fotmob_id=0):
    """Parse FotMob team dict -> LiveSquad."""
    club_name = str(data.get("details", {}).get("name") or data.get("name") or "").strip()
    members, seen = [], set()
    sec_pos_fallback = {"keepers": "GK", "goalkeepers": "GK", "defenders": "CB", "midfielders": "CM", "attackers": "ST"}

    squad_obj = data.get("squad") or {}
    sections = squad_obj.get("squad") if isinstance(squad_obj, dict) else []
    for sec in (sections or []):
        if not isinstance(sec, dict):
            continue
        title = str(sec.get("title") or sec.get("name") or "").strip().lower()
        if title in ("coach", "coaches", "manager", "managers", "staff"):
            continue
        for m in (sec.get("members") or []):
            if not isinstance(m, dict):
                continue
            name = str(m.get("name") or "").strip()
            if not name:
                continue
            role = m.get("role")
            if isinstance(role, dict):
                rk = str(role.get("key") or role.get("fallback") or "").strip().lower()
                if rk in ("coach", "manager"):
                    continue
            pid = int(m.get("id") or 0)
            key = (pid, steal.norm(name)) if pid else (0, steal.norm(name))
            if key in seen:
                continue
            seen.add(key)

            pos_desc = str(m.get("positionIdsDesc") or "").strip()
            parts = [norm_pos(p) for p in pos_desc.split(",") if p.strip()] if pos_desc else []
            pos = parts[0] if parts else sec_pos_fallback.get(title, "CM")
            extra = parts[1:] if len(parts) > 1 else []
            try:
                shirt = int(m.get("shirtNumber") or 0)
                if not 1 <= shirt <= 99:
                    shirt = 0
            except (TypeError, ValueError):
                shirt = 0
            try:
                age = int(m.get("age") or 0)
            except (TypeError, ValueError):
                age = 0
            try:
                height = int(m.get("height") or 0)
                if not 148 <= height <= 215:
                    height = 0
            except (TypeError, ValueError):
                height = 0
            try:
                rating = float(m.get("rating") or 0.0)
                if not 3.0 <= rating <= 10.0:
                    rating = 0.0
            except (TypeError, ValueError):
                rating = 0.0
            try:
                tval = int(m.get("transferValue") or 0)
            except (TypeError, ValueError):
                tval = 0
            def _nz(val):
                try:
                    return max(0, int(val or 0))
                except (TypeError, ValueError):
                    return 0
            nat = str(m.get("countryName") or m.get("cname") or m.get("ccode") or "").strip()
            members.append(LivePlayer(
                name=name, position=pos, extra_positions=extra, shirt=shirt, age=age,
                height_cm=height, nationality=nat, rating=rating, transfer_value=tval, fotmob_id=pid,
                goals=_nz(m.get("goals")), assists=_nz(m.get("assists")),
                ycards=_nz(m.get("ycards")), rcards=_nz(m.get("rcards")),
            ))

    # Last lineup & formation from overview.lastLineupStats
    ov = data.get("overview") or {}
    ll = ov.get("lastLineupStats") if isinstance(ov, dict) else None
    formation, xi, captain = "", [], ""
    mem_by_norm = {steal.norm(m.name): m for m in members}
    if isinstance(ll, dict):
        f_raw = str(ll.get("formation") or "").strip()
        fm = re.search(r"\b\d+(?:-\d+){2,3}\b", f_raw)
        if fm:
            formation = fm.group(0)
        for st in (ll.get("starters") or []):
            if not isinstance(st, dict):
                continue
            sn = str(st.get("name") or "").strip()
            if not sn:
                continue
            sp = _fotmob_pos_from_id(st.get("positionId"), st.get("usualPlayingPositionId"))
            if not xi:
                sp = "GK"
            xi.append((sn, sp))
            if st.get("isCaptain") or st.get("captain"):
                captain = sn
            # Harvest seasonRating when squad.squad had rating=null
            perf = st.get("performance") if isinstance(st.get("performance"), dict) else {}
            sr = perf.get("seasonRating") or perf.get("rating")
            mem = mem_by_norm.get(steal.norm(sn))
            if mem is not None and not mem.rating and sr:
                try:
                    val = float(sr)
                    if 3.0 <= val <= 10.0:
                        mem.rating = val
                except (TypeError, ValueError):
                    pass

    return LiveSquad(
        club_name=club_name,
        source="FotMob",
        source_id=str(fotmob_id),
        formation=formation,
        starting_xi=xi,
        captain=captain,
        squad_complete=len(members) >= 11,
        members=members,
    )


# ------------------------------------------------------------------ Transfermarkt Secondary Source

TM_POS_MAP = [
    ("goalkeeper", "GK"), ("portero", "GK"),
    ("centre-back", "CB"), ("center-back", "CB"), ("defensa central", "CB"),
    ("left-back", "LB"), ("lateral izquierdo", "LB"),
    ("right-back", "RB"), ("lateral derecho", "RB"),
    ("defensive midfield", "CDM"), ("pivote", "CDM"),
    ("attacking midfield", "CAM"), ("mediocentro ofensivo", "CAM"),
    ("left midfield", "LM"), ("interior izquierdo", "LM"),
    ("right midfield", "RM"), ("interior derecho", "RM"),
    ("central midfield", "CM"), ("mediocentro", "CM"),
    ("left winger", "LW"), ("extremo izquierdo", "LW"),
    ("right winger", "RW"), ("extremo derecho", "RW"),
    ("second striker", "SS"), ("mediapunta", "SS"),
    ("centre-forward", "ST"), ("center-forward", "ST"), ("striker", "ST"), ("delantero", "ST"),
    ("defender", "CB"), ("defensa", "CB"),
    ("midfield", "CM"),
]


def _tm_map_pos(raw):
    s = (raw or "").strip().lower()
    for needle, code in TM_POS_MAP:
        if needle in s:
            return code
    return "CM"


def _strip_tags(s):
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _parse_eur_value(raw):
    s = (raw or "").strip()
    if not s or s == "-":
        return 0
    low = s.lower()
    if "r$" in low or "brl" in low:
        fx = 0.16
    elif "£" in s or "gbp" in low:
        fx = 1.17
    elif "$" in s or "usd" in low:
        fx = 0.92
    elif "chf" in low:
        fx = 1.05
    elif "€" in s or "eur" in low:
        fx = 1.0
    else:
        return 0
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(bn|mill\.?|mio\.?|m|th\.?|tsd\.?|mil|k)?", s, flags=re.I)
    if not m:
        return 0
    num = float(m.group(1).replace(",", "."))
    unit = (m.group(2) or "").rstrip(".").lower()
    mult = {"bn": 1_000_000_000, "m": 1_000_000, "mill": 1_000_000, "mio": 1_000_000,
            "k": 1_000, "th": 1_000, "mil": 1_000, "tsd": 1_000}.get(unit, 1)
    return int(round(num * mult * fx))


def _tm_int(raw):
    d = re.sub(r"[^\d]", "", raw or "")
    return int(d) if d else 0


def _tm_height(raw):
    s = (raw or "").strip().lower()
    if "m" not in s:
        return 0
    v = _tm_int(s)
    return v if 148 <= v <= 215 else 0


def search_transfermarkt_team(query):
    """Search Transfermarkt for a club -> [(slug: str, verein_id: int, name: str)]."""
    q = (query or "").strip()
    if not q:
        return []
    url = "https://www.transfermarkt.com/schnellsuche/ergebnis/schnellsuche?query=%s" % urllib.parse.quote(q)
    page = _http_get(url, HEADERS_HTML, timeout=20)
    if "awswaf" in page.lower() or len(page) < 500:
        return []
    out, seen = [], set()
    pat = re.compile(
        r'title="([^"]+)"[^>]*href="/([^/"]+)/startseite/verein/(\d+)"'
        r'|href="/([^/"]+)/startseite/verein/(\d+)"[^>]*title="([^"]+)"'
    )
    for m in pat.finditer(page):
        name = _html.unescape((m.group(1) or m.group(6) or "").strip())
        slug = (m.group(2) or m.group(4) or "").strip()
        vid = int(m.group(3) or m.group(5) or 0)
        if not vid or vid in seen or not name:
            continue
        # Skip Transfermarkt placeholder/garbage links (e.g. slug='-tm', title='---')
        if slug.startswith("-") or not re.search(r"[A-Za-z0-9]", name):
            continue
        # Skip obvious youth/reserve teams unless explicitly asked
        if re.search(r"\b(u\d{2}|b|ii|reserves|youth|juvenil)\b", name, flags=re.I) and not re.search(r"\b(u\d{2}|b|ii)\b", q, flags=re.I):
            continue
        seen.add(vid)
        out.append((slug, vid, name))
    return out


def _best_tm_match(club_name):
    """Find best Transfermarkt (slug, verein_id, name) for `club_name`."""
    queries = [club_name]
    stripped = re.sub(r"^(c\.?s\.?d\.?|c\.?d\.?|c\.?a\.?|f\.?c\.?|s\.?c\.?|a\.?c\.?|u\.?d\.?|r\.?c\.?d\.?|club\s+deportivo|club\s+atletico)\s+",
                      "", club_name, flags=re.I).strip()
    if stripped and stripped.lower() != club_name.lower():
        queries.append(stripped)
    want = steal.norm(club_name)
    want_s = steal.norm(stripped)
    for q in queries:
        hits = search_transfermarkt_team(q)
        if not hits:
            continue
        for slug, vid, nm in hits:
            if steal.norm(nm) in (want, want_s):
                return slug, vid, nm
        for slug, vid, nm in hits:
            n = steal.norm(nm)
            if want_s and (want_s in n or n in want_s):
                return slug, vid, nm
        return hits[0]
    return None


def _split_tm_items_rows(page):
    """Extract outer `<tr class="odd|even">...</tr>` rows from Transfermarkt `<table class="items">`."""
    m = re.search(r'<table[^>]*class="[^"]*\bitems\b[^"]*"[^>]*>.*?<tbody[^>]*>(.*?)</tbody>', page, flags=re.S)
    if not m:
        return []
    body = m.group(1)
    # Outer player rows always have class="odd" or class="even"
    starts = [x.start() for x in re.finditer(r'<tr[^>]*class="[^"]*\b(?:odd|even)\b[^"]*"[^>]*>', body)]
    rows = []
    for i, st in enumerate(starts):
        en = starts[i + 1] if i + 1 < len(starts) else len(body)
        rows.append(body[st:en])
    return rows


def _direct_tds(row_html):
    """Split direct top-level `<td>...</td>` cells of an outer `<tr>`, skipping nested inline-table `<td>`s."""
    cells = []
    depth = 0
    cur_start = None
    for m in re.finditer(r'<(/?)(table|td)\b[^>]*>', row_html, flags=re.I):
        closing = bool(m.group(1))
        tag = m.group(2).lower()
        if tag == "table":
            depth += -1 if closing else 1
        elif tag == "td" and depth == 0:
            if not closing and cur_start is None:
                cur_start = m.end()
            elif closing and cur_start is not None:
                cells.append(row_html[cur_start:m.start()])
                cur_start = None
    return cells


def _parse_tm_kader(page):
    """Parse `/kader/verein/<id>/plus/1` -> {norm_name: {height, foot, value, captain, shirt, age, nat, pos, name, pid}}."""
    out = {}
    for row in _split_tm_items_rows(page):
        m_link = re.search(r'<td[^>]*class="[^"]*hauptlink[^"]*"[^>]*>.*?<a[^>]*href="[^"]*/profil/spieler/(\d+)[^"]*"[^>]*>(.*?)</a>', row, flags=re.S)
        if not m_link:
            continue
        pid = int(m_link.group(1))
        name = _strip_tags(m_link.group(2))
        if not name:
            continue
        nk = steal.norm(name)
        is_cap = bool(re.search(r'kapitaenicon|title="[^"]*(?:Captain|Capit)', row, flags=re.I))
        # Position sits in second <tr> of inline-table
        pos_m = re.findall(r'<table[^>]*class="[^"]*inline-table[^"]*"[^>]*>.*?<tr[^>]*>.*?</tr>.*?<tr[^>]*>(.*?)</tr>', row, flags=re.S)
        pos = _tm_map_pos(_strip_tags(pos_m[0])) if pos_m else "CM"
        nat_m = re.search(r'<img[^>]*class="[^"]*flaggenrahmen[^"]*"[^>]*title="([^"]+)"', row)
        nat = _html.unescape(nat_m.group(1)).strip() if nat_m else ""
        tds = _direct_tds(row)
        shirt = _tm_int(_strip_tags(tds[0])) if tds else 0
        if not 1 <= shirt <= 99:
            shirt = 0
        height, foot, val, age = 0, "", 0, 0
        for cell in tds[2:]:
            txt = _strip_tags(cell)
            tl = txt.lower()
            if not age:
                am = re.search(r"\((\d{2})\)", txt)
                if am and 15 <= int(am.group(1)) <= 48:
                    age = int(am.group(1))
            if not height:
                h = _tm_height(txt)
                if h:
                    height = h
                    continue
            if not foot:
                if tl in ("left", "izquierdo"):
                    foot = "Left"
                    continue
                if tl in ("right", "derecho"):
                    foot = "Right"
                    continue
                if tl in ("both", "ambidiestro"):
                    foot = "Both"
                    continue
            if ("€" in txt or "£" in txt or "$" in txt or "chf" in tl) and not val:
                val = _parse_eur_value(txt)
        out[nk] = {
            "pid": pid, "name": name, "position": pos, "shirt": shirt, "age": age,
            "nationality": nat, "height_cm": height, "foot": foot,
            "transfer_value": val, "captain": is_cap,
        }
    return out


def _parse_tm_stats(page, kader_map):
    """Parse `/leistungsdaten/verein/<id>/plus/1` merged with `kader_map` -> (club_name, [LivePlayer], captain, pid_to_name)."""
    cname_m = re.search(r'<h1[^>]*class="[^"]*data-header__headline-wrapper[^"]*"[^>]*>(.*?)</h1>', page, flags=re.S)
    club_name = _strip_tags(cname_m.group(1)) if cname_m else ""
    members, seen, pid_to_name = [], set(), {}
    captain = ""

    for row in _split_tm_items_rows(page):
        m_link = re.search(r'<td[^>]*class="[^"]*hauptlink[^"]*"[^>]*>.*?<a[^>]*href="[^"]*/profil/spieler/(\d+)[^"]*"[^>]*>(.*?)</a>', row, flags=re.S)
        if not m_link:
            continue
        pid = int(m_link.group(1))
        name = _strip_tags(m_link.group(2))
        if not name:
            continue
        nk = steal.norm(name)
        if nk in seen:
            continue
        seen.add(nk)
        pid_to_name[pid] = name

        pos_m = re.findall(r'<table[^>]*class="[^"]*inline-table[^"]*"[^>]*>.*?<tr[^>]*>.*?</tr>.*?<tr[^>]*>(.*?)</tr>', row, flags=re.S)
        pos = _tm_map_pos(_strip_tags(pos_m[0])) if pos_m else "CM"
        nat_m = re.search(r'<img[^>]*class="[^"]*flaggenrahmen[^"]*"[^>]*title="([^"]+)"', row)
        nat = _html.unescape(nat_m.group(1)).strip() if nat_m else ""
        tds = _direct_tds(row)
        shirt = _tm_int(_strip_tags(tds[0])) if tds else 0
        if not 1 <= shirt <= 99:
            shirt = 0
        age = _tm_int(_strip_tags(tds[2])) if len(tds) > 2 else 0
        if not 15 <= age <= 48:
            age = 0

        apps = goals = assists = ycards = rcards = mins = 0
        if len(tds) >= 15:
            apps = _tm_int(_strip_tags(tds[5]))
            goals = _tm_int(_strip_tags(tds[6]))
            assists = _tm_int(_strip_tags(tds[7]))
            y1 = _tm_int(_strip_tags(tds[8]))
            y2 = _tm_int(_strip_tags(tds[9]))
            red = _tm_int(_strip_tags(tds[10]))
            ycards = y1 + y2
            rcards = red + y2
            mins = _tm_int(_strip_tags(tds[14]))
        else:
            for c in tds:
                t = _strip_tags(c)
                if "'" in t:
                    mins = _tm_int(t)

        k = kader_map.get(nk) or {}
        if k.get("captain"):
            captain = name
        members.append(LivePlayer(
            name=name,
            position=pos or k.get("position", "CM"),
            shirt=shirt or k.get("shirt", 0),
            age=age or k.get("age", 0),
            height_cm=k.get("height_cm", 0),
            nationality=nat or k.get("nationality", ""),
            foot=k.get("foot", ""),
            transfer_value=k.get("transfer_value", 0),
            goals=goals, assists=assists, ycards=ycards, rcards=rcards,
            appearances=apps, minutes=mins,
        ))

    # Add any players present in kader but missing from stats page
    for nk, k in kader_map.items():
        if nk in seen:
            continue
        seen.add(nk)
        pid_to_name[k["pid"]] = k["name"]
        if k.get("captain") and not captain:
            captain = k["name"]
        members.append(LivePlayer(
            name=k["name"], position=k["position"], shirt=k["shirt"], age=k["age"],
            height_cm=k["height_cm"], nationality=k["nationality"], foot=k["foot"],
            transfer_value=k["transfer_value"],
        ))
    return club_name, members, captain, pid_to_name


def _parse_tm_fixtures(page):
    """Parse `/spielplandatum/verein/<id>/plus/1` -> (modal_formation, [recent_report_paths oldest->newest])."""
    reports = []
    forms = []
    for m in re.finditer(r'<tr[^>]*>(.*?)</tr>', page, flags=re.S):
        row = m.group(1)
        rm = re.search(r'href="(/[^"]*?/index/spielbericht/(\d+))"[^>]*>\s*(?:<span[^>]*>)?\s*(\d+\s*:\s*\d+)', row)
        if not rm:
            continue
        path = rm.group(1).split("#")[0]
        reports.append((rm.group(2), path))
        fm = re.search(r'>\s*([345]-[1-5]-[1-5](?:-[1-3])?)\b', row)
        if fm:
            forms.append(fm.group(1))
    modal_form = ""
    if forms:
        last6 = forms[-6:]
        cnts = {}
        for i, f in enumerate(last6):
            c, _ = cnts.get(f, (0, 0))
            cnts[f] = (c + 1, i)
        modal_form = max(cnts.items(), key=lambda kv: (kv[1][0], kv[1][1]))[0]
    return modal_form, reports[-6:]


def _tm_pos_from_coords(top_pct, left_pct):
    """Map Transfermarkt pitch container `(top%, left%)` (attacking upwards: GK at top~80%) to canonical position."""
    # depth: 0 = own goal (top~80%), 1 = opponent goal (top~10%)
    if top_pct >= 72:
        return "GK"
    if top_pct >= 54:
        if left_pct <= 22:
            return "LB"
        if left_pct >= 62:
            return "RB"
        return "CB"
    if top_pct >= 38:
        if left_pct <= 22:
            return "LM"
        if left_pct >= 62:
            return "RM"
        return "CDM" if top_pct >= 46 else "CM"
    if top_pct >= 24:
        if left_pct <= 22:
            return "LW"
        if left_pct >= 62:
            return "RW"
        return "CAM"
    if left_pct <= 22:
        return "LW"
    if left_pct >= 62:
        return "RW"
    return "ST"


def _fetch_tm_match_lineup(match_id, path, verein_id, pid_to_name, use_cache=True):
    """Fetch & cache a Transfermarkt match report lineup for `verein_id` -> {formation, starters, captain, subs}."""
    cpath = os.path.join(_cache_dir(), "tm_match_%s_%d.json" % (str(match_id), int(verein_id)))
    if use_cache and os.path.isfile(cpath):
        try:
            if time.time() - os.path.getmtime(cpath) < 7 * 24 * 3600:
                with open(cpath, encoding="utf-8") as f:
                    return json.load(f)
        except (OSError, ValueError):
            pass

    page = _http_get("https://www.transfermarkt.com" + path, HEADERS_HTML, timeout=20)
    if "awswaf" in page.lower() or len(page) < 1000:
        return None

    # Find the "Starting Line-up:" block closest after a link to `/verein/<verein_id>`
    marker = "Starting Line-up:"
    positions = [m.start() for m in re.finditer(re.escape(marker), page)]
    target_pos = None
    for pos in positions:
        before = page[max(0, pos - 4000):pos]
        v_hits = re.findall(r"/verein/(\d+)", before)
        if v_hits and int(v_hits[-1]) == int(verein_id):
            target_pos = pos
            break
    if target_pos is None:
        return None

    # Slice from this team's Starting Line-up until the next team's box or end
    next_markers = [p for p in positions if p > target_pos]
    chunk_end = next_markers[0] if next_markers else min(len(page), target_pos + 35000)
    chunk = page[target_pos:chunk_end]

    fm = re.search(r"Starting Line-up:\s*([345]-[1-5]-[1-5](?:-[1-3])?)", chunk)
    formation = fm.group(1) if fm else ""

    # Starters sit in <div class="formation-player-container" style="top: T%; left: L%;">
    starters = []
    sub_cut = chunk.find("bench-table")
    pitch_chunk = chunk[:sub_cut] if sub_cut > 0 else chunk
    for cm in re.finditer(
        r'class="formation-player-container"[^>]*style="[^"]*top:\s*([\d.]+)%[^"]*left:\s*([\d.]+)%[^"]*"(.*?)</div>\s*</div>',
        pitch_chunk, flags=re.S
    ):
        top_v, left_v, inner = float(cm.group(1)), float(cm.group(2)), cm.group(3)
        pm = re.search(r'href="[^"]*/profil/spieler/(\d+)[^"]*"[^>]*>(.*?)</a>', inner, flags=re.S)
        if not pm:
            continue
        pid = int(pm.group(1))
        name = pid_to_name.get(pid) or _strip_tags(pm.group(2))
        pos = _tm_pos_from_coords(top_v, left_v)
        starters.append((name, pos, top_v))

    # Fallback if container regex missed markup variations
    if len(starters) < 11:
        starters = []
        for pm in re.finditer(r'<span class="formation-number-name"[^>]*>\s*<a[^>]*href="[^"]*/profil/spieler/(\d+)[^"]*"[^>]*>(.*?)</a>', pitch_chunk, flags=re.S):
            pid = int(pm.group(1))
            name = pid_to_name.get(pid) or _strip_tags(pm.group(2))
            starters.append((name, "GK" if not starters else "CM", 80.0 if not starters else 50.0))

    if len(starters) < 11:
        return None
    # Sort deepest first so GK is index 0
    starters.sort(key=lambda x: x[2], reverse=True)
    clean_starters = [(nm, "GK" if i == 0 else p) for i, (nm, p, _) in enumerate(starters[:11])]

    # Subs sit after `bench-table`
    subs = []
    if sub_cut > 0:
        sub_chunk = chunk[sub_cut:sub_cut + 18000]
        for pm in re.finditer(r'href="[^"]*/profil/spieler/(\d+)[^"]*"[^>]*>(.*?)</a>', sub_chunk, flags=re.S):
            pid = int(pm.group(1))
            nm = pid_to_name.get(pid) or _strip_tags(pm.group(2))
            if nm and nm not in subs:
                subs.append(nm)

    res = {"formation": formation, "starters": clean_starters, "captain": "", "subs": subs}
    try:
        with open(cpath, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False)
    except OSError:
        pass
    return res


def fetch_transfermarkt_team(slug, verein_id, use_cache=True, lineup_mode="avg6"):
    """Fetch a club's squad, stats, formation, Starting XI & matchday subs from Transfermarkt (secondary source),
    using the exact same lineup/avg6 aggregation pipeline as FotMob."""
    cpath = os.path.join(_cache_dir(), "tm_%d.json" % int(verein_id))
    cached = None
    if use_cache and os.path.isfile(cpath):
        try:
            if time.time() - os.path.getmtime(cpath) < CACHE_TTL:
                with open(cpath, encoding="utf-8") as f:
                    cached = json.load(f)
        except (OSError, ValueError):
            cached = None

    if cached is None:
        base = "https://www.transfermarkt.com/%s" % slug
        stats_html = _http_get("%s/leistungsdaten/verein/%d/plus/1" % (base, int(verein_id)), HEADERS_HTML, timeout=25)
        if "awswaf" in stats_html.lower() or len(stats_html) < 1000:
            raise ValueError("Transfermarkt blocked request (WAF) for %s" % slug)
        try:
            kader_html = _http_get("%s/kader/verein/%d/plus/1" % (base, int(verein_id)), HEADERS_HTML, timeout=25)
        except Exception:
            kader_html = ""
        try:
            fix_html = _http_get("%s/spielplandatum/verein/%d/plus/1" % (base, int(verein_id)), HEADERS_HTML, timeout=25)
        except Exception:
            fix_html = ""
        kader_map = _parse_tm_kader(kader_html) if kader_html else {}
        club_name, members, captain, pid_to_name = _parse_tm_stats(stats_html, kader_map)
        modal_form, reports = _parse_tm_fixtures(fix_html) if fix_html else ("", [])
        cached = {
            "club_name": club_name or slug.replace("-", " ").title(),
            "captain": captain,
            "modal_form": modal_form,
            "reports": reports,
            "pid_to_name": {str(k): v for k, v in pid_to_name.items()},
            "members": [m.__dict__ for m in members],
        }
        try:
            with open(cpath, "w", encoding="utf-8") as f:
                json.dump(cached, f, ensure_ascii=False)
        except OSError:
            pass

    members = [LivePlayer(**d) for d in cached.get("members", [])]
    pid_to_name = {int(k): v for k, v in (cached.get("pid_to_name") or {}).items()}
    reports = cached.get("reports") or []
    want_reports = reports[-6:] if lineup_mode == "avg6" else reports[-1:]

    match_lineups = []
    for mid, path in want_reports:
        try:
            ml = _fetch_tm_match_lineup(mid, path, verein_id, pid_to_name, use_cache=use_cache)
            if ml:
                match_lineups.append(ml)
        except Exception:
            continue

    formation = cached.get("modal_form") or ""
    captain = cached.get("captain") or ""
    xi = []
    if match_lineups:
        fmt, xi, cap, starts_map, bench_map = _build_avg_lineup(match_lineups, members)
        if fmt:
            formation = fmt
        if cap and not captain:
            captain = cap
        for mem in members:
            nk = steal.norm(mem.name)
            mem.starts = starts_map.get(nk, 0)
            mem.bench_apps = bench_map.get(nk, 0)
        src_lbl = ("Transfermarkt (Avg %d matches)" % len(match_lineups)) if lineup_mode == "avg6" else "Transfermarkt (Last XI)"
    else:
        # Fallback: pick top GK + top 10 outfield by season minutes (same balanced shape)
        gks = sorted((m for m in members if m.position == "GK"), key=lambda m: (m.minutes, m.appearances, m.transfer_value), reverse=True)
        out = sorted((m for m in members if m.position != "GK"), key=lambda m: (m.minutes, m.appearances, m.transfer_value), reverse=True)
        if gks:
            xi.append((gks[0].name, "GK"))
        for m in out[:10]:
            xi.append((m.name, m.position))
        src_lbl = "Transfermarkt"

    return LiveSquad(
        club_name=cached.get("club_name") or slug,
        source=src_lbl,
        source_id="tm:%s:%d" % (slug, int(verein_id)),
        formation=formation or "4-2-3-1",
        starting_xi=xi,
        captain=captain,
        squad_complete=len(members) >= 11,
        members=members,
    )


# ------------------------------------------------------------------ AI Import (ported from ai_import.rs)

def _ai_store_path():
    return os.path.join(_data_dir(), "ai_imports.json")


def load_ai_imports():
    """Returns {team_key: LiveSquad} from ai_imports.json."""
    try:
        with open(_ai_store_path(), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    out = {}
    for k, v in (raw.items() if isinstance(raw, dict) else []):
        try:
            out[k] = _ai_dict_to_squad(v)
        except Exception:
            continue
    return out


def save_ai_imports(squads_by_key):
    raw = {}
    try:
        with open(_ai_store_path(), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    for k, sq in squads_by_key.items():
        raw[str(k)] = sq
    with open(_ai_store_path(), "w", encoding="utf-8") as f:
        json.dump(raw, f, indent=2, ensure_ascii=False)


def build_ai_prompt(clubs):
    """Build a ready-to-paste prompt for ChatGPT / Gemini / Claude (clubs = [(team_key, name, [(pname, pos)])])."""
    today = datetime.date.today().isoformat()
    many = len(clubs) > 1
    lines = [
        "I need the CURRENT data (today is %s) of %s for a PES 2013 editor. "
        "Search the web (Transfermarkt, Flashscore, Soccerway, FotMob, official site) "
        "and answer ONLY with one JSON code block in the format below.\n"
        % (today, ("%d clubs" % len(clubs)) if many else "this club"),
        "RULES:",
        "1. Verified data only. Use null if unknown. NEVER invent players.",
        '2. "position": one of GK, CB, LB, RB, CDM, CM, CAM, LM, RM, LW, RW, ST, SS.',
        '3. "squad_complete": true ONLY if you found the full current first-team squad.',
        '4. "formation": most used formation of recent matches (e.g. "4-3-3", "4-2-3-1").',
        '5. "starting_xi": 11 EXACT names from "players" (GK first, then defenders, mids, forwards right->left).',
        '6. Copy "team_id" and "club" exactly as given.',
        '7. "foot": "Right", "Left" or "Both"; "height_cm" in cm; "nationality" in English.',
        "",
        "ANSWER FORMAT:",
        "```json",
        json.dumps({
            "format": AI_FORMAT,
            "clubs": [{
                "team_id": clubs[0][0] if clubs else "101",
                "club": clubs[0][1] if clubs else "Club Name",
                "squad_complete": True,
                "formation": "4-2-3-1",
                "starting_xi": ["GK Name", "RB Name", "...11 names"],
                "captain": "Captain Name",
                "players": [{"name": "First Last", "position": "CB", "shirt": 4, "age": 27,
                             "nationality": "Chile", "height_cm": 184, "foot": "Right"}],
            }],
        }, indent=2, ensure_ascii=False),
        "```",
        "",
        "CLUBS (current squad in the game):",
    ]
    for tid, name, players in clubs:
        lines.append('\n- team_id "%s" · "%s"' % (tid, name))
        if players:
            lines.append("  " + ", ".join("%s (%s)" % (n, p) if p else n for n, p in players))
        else:
            lines.append("  (no players in the game)")
    return "\n".join(lines)


def _ai_dict_to_squad(c):
    members = []
    for p in (c.get("players") or []):
        if not isinstance(p, dict):
            continue
        nm = str(p.get("name") or "").strip()
        if not nm:
            continue
        def _int(val, lo=0, hi=999):
            try:
                x = int(str(val).strip())
                return x if lo <= x <= hi else 0
            except (TypeError, ValueError):
                return 0
        members.append(LivePlayer(
            name=nm,
            position=norm_pos(p.get("position")),
            shirt=_int(p.get("shirt"), 1, 99),
            age=_int(p.get("age"), 15, 46),
            height_cm=_int(p.get("height_cm"), 148, 215),
            nationality=str(p.get("nationality") or "").strip(),
            foot=str(p.get("foot") or "").strip(),
        ))
    xi = [(str(n).strip(), "") for n in (c.get("starting_xi") or []) if str(n).strip()]
    return LiveSquad(
        club_name=str(c.get("club") or "").strip(),
        source="AI import",
        source_id=str(c.get("team_id") or c.get("pes_index") or ""),
        formation=str(c.get("formation") or "").strip(),
        starting_xi=xi,
        captain=str(c.get("captain") or "").strip(),
        squad_complete=bool(c.get("squad_complete")),
        members=members,
    )


def parse_ai_response(text):
    """Leniently parse an AI JSON response (with or without ```json fences) -> [(team_key, raw_club_dict, LiveSquad)]."""
    s = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.S)
    if m:
        s = m.group(1)
    else:
        i0, i1 = s.find("{"), s.rfind("}")
        if i0 >= 0 and i1 > i0:
            s = s[i0:i1 + 1]
    obj = json.loads(s)
    clubs = obj.get("clubs") if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
    if not isinstance(clubs, list) or not clubs:
        raise ValueError("No clubs array found in the AI JSON answer.")
    out = []
    for c in clubs:
        if not isinstance(c, dict):
            continue
        sq = _ai_dict_to_squad(c)
        if len(sq.members) < 11:
            continue
        key = str(c.get("team_id") if c.get("team_id") is not None else (c.get("pes_index") or sq.club_name))
        out.append((key, c, sq))
    if not out:
        raise ValueError("No valid club with >= 11 players found in the AI JSON answer.")
    return out
