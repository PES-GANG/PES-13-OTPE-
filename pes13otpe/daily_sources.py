"""Live football data sources for PES 13: OTPE Daily Updater (ported from PES-GANG/pes6-daily-updater).

Supports:
- FotMob live club search & SSR team payload (complete squad, shirt numbers, age, height, nationality,
  positions, rating, transfer value, last lineup & formation, captain) with local disk cache.
- AI Import (copy-paste prompt for ChatGPT/Gemini/Claude + lenient JSON parser stored in ai_imports.json).
- Persistent manual FotMob ID/URL links per PES 2013 team.
"""

from dataclasses import dataclass, field
import datetime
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


def save_link(team_key, fotmob_id, label=""):
    links = load_links()
    if fotmob_id:
        links[str(team_key)] = {"id": int(fotmob_id), "name": label}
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


def _best_fotmob_match(club_name):
    """Find the best FotMob team id for `club_name` (trying clean name, then stripped prefixes like CD/FC/CA)."""
    queries = [club_name]
    stripped = re.sub(r"^(c\.?d\.?|c\.?a\.?|f\.?c\.?|s\.?c\.?|a\.?c\.?|u\.?d\.?|r\.?c\.?d\.?|club\s+deportivo|club\s+atletico)\s+",
                      "", club_name, flags=re.I).strip()
    if stripped and stripped.lower() != club_name.lower():
        queries.append(stripped)
    want = steal.norm(club_name)
    want_s = steal.norm(stripped)
    for q in queries:
        hits = search_fotmob_team(q)
        if not hits:
            continue
        # Prefer exact normalized match, then substring match, then top FotMob suggestion
        for tid, nm, lg in hits:
            if steal.norm(nm) in (want, want_s):
                return tid, nm, lg
        for tid, nm, lg in hits:
            n = steal.norm(nm)
            if want_s and (want_s in n or n in want_s):
                return tid, nm, lg
        return hits[0]
    return None


def fetch_fotmob_team(fotmob_id, use_cache=True):
    """Fetch a club's live squad, formation, starting XI and captain from FotMob SSR __NEXT_DATA__."""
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
        idx = html.find("__NEXT_DATA__")
        if idx < 0:
            raise ValueError("FotMob page did not contain __NEXT_DATA__ for team %d" % fotmob_id)
        s = html.find(">", idx) + 1
        e = html.find("</script>", s)
        nd = json.loads(html[s:e])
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

    return parse_fotmob_team(data, fotmob_id)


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
            nat = str(m.get("countryName") or m.get("cname") or m.get("ccode") or "").strip()
            members.append(LivePlayer(
                name=name, position=pos, extra_positions=extra, shirt=shirt, age=age,
                height_cm=height, nationality=nat, rating=rating, transfer_value=tval, fotmob_id=pid,
            ))

    # Last lineup & formation from overview.lastLineupStats
    ov = data.get("overview") or {}
    ll = ov.get("lastLineupStats") if isinstance(ov, dict) else None
    formation, xi, captain = "", [], ""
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
            sp = norm_pos(str(st.get("usualPlayingPositionId") or st.get("position") or ""))
            if not xi:
                sp = "GK"
            xi.append((sn, sp))
            if st.get("isCaptain") or st.get("captain"):
                captain = sn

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
