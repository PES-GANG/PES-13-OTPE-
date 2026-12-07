"""League stealer: which PES 2013 team each Football Life team of a league goes to, and which existing players
each one claims before anything is written."""

import unicodedata

from . import steal

# words that do not tell two clubs apart
_GENERIC = {"fc", "cf", "cd", "ac", "as", "sc", "afc", "sv", "ssc", "ss", "us", "ud", "rc", "rcd", "ca", "se", "ec",
            "cr", "sk", "fk", "club", "deportivo", "deportes", "futbol", "football", "de", "calcio"}


def _words(name):
    plain = unicodedata.normalize("NFKD", name.replace(".", "")).encode("ascii", "ignore").decode().lower()
    words = "".join(c if c.isalnum() else " " for c in plain).split()
    return frozenset(w for w in words if w not in _GENERIC) or frozenset(words)


def match_teams(fl_teams, targets):
    """fl_teams: FL teams; targets: [(key, name)] of PES 2013. Returns {fl id: key} for the safe matches only:
    the same words, or all the words of one name inside the other with a single candidate. A target is used once."""
    names = [(key, _words(name)) for key, name in targets]
    out, used = {}, set()
    for exact in (True, False):
        for t in fl_teams:
            if t.id in out:
                continue
            w = _words(t.name)
            found = [k for k, other in names if (w == other if exact else w and other and (w <= other or other <= w))]
            if not exact and len(found) > 1:
                continue                                   # two clubs could be it: the user chooses
            found = [k for k in found if k not in used]
            if found:
                out[t.id] = found[0]
                used.add(found[0])
    return out


def claims(db, pairs, nations, keep):
    """pairs: [(database, PES team, FL team)]. Returns one set per pair with the existing players it keeps, so no
    other team of the league takes them or reuses their record. First come, first served."""
    taken, out = {}, []
    for target, team, fl_team in pairs:
        mine = set()
        if keep:
            reserved = taken.setdefault(id(target), set())
            pl = steal.plan(target, team, db, fl_team, keep=True, nations=nations, reserved=reserved)
            mine = {e.match_id for e in pl.entries if e.match_id >= 0}
            reserved |= mine
        out.append(mine)
    return out


def reserved_for(pairs, claimed, i):
    """The players claimed by the other teams of pair i's database."""
    target = pairs[i][0]
    return set().union(*[c for k, c in enumerate(claimed) if k != i and pairs[k][0] is target] or [set()])
