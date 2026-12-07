"""Extract a Football Life team into PES 2013 Editor's .pes13team format (TeamIO.java).

A .pes13team file is a ZIP archive containing:
- info.txt        : metadata (name, id, player0..playerN)
- names.bin       : 1,460-byte team names record (20 languages + 3-letter abbreviation)
- squad.bin       : 164-byte squad record (team id, 32 player ids, 32 shirt numbers)
- players/<i>.bin : 228-byte PES 2013 player records (slots 0..N-1)
- tactics.bin     : optional 2,756-byte tactics record (when a PES 2013 team is selected)
- emblem.bin      : optional 49,152-byte edited emblem (128x128 6-bit RGBA)
- uni/<slot>/...  : optional GDB kits (pa, pb, ga, gb: kit.png, config.txt, font.png, numbers.png)
"""

import io
import os
import struct
import zipfile

from . import assets, editbin as E, fl, flkits, steal

DEFAULT_ROLES = [0, 9, 3, 3, 8, 21, 17, 19, 23, 22, 38]  # 4-4-2-ish fallback (same as EditBin.roles)


class _SinglePlayerEdit:
    """Minimal EditBin-compatible view over a single 228-byte player record."""

    def __init__(self, buf=None):
        self.data = bytearray(buf) if buf is not None else bytearray(E.P_REC)

    def padr(self, _pid):
        return 0

    get = E.EditBin.get
    set = E.EditBin.set
    flag = E.EditBin.flag
    set_flag = E.EditBin.set_flag
    ability = E.EditBin.ability
    set_ability = E.EditBin.set_ability
    set_player_name = E.EditBin.set_player_name
    set_shirt_name = E.EditBin.set_shirt_name


def _order_fl_squad(db, fl_team, roles=DEFAULT_ROLES, size=E.SLOTS):
    """Order FL players into starting XI (for roles) + bench (up to size) with unique shirt numbers."""
    allp, num = [], {}
    for _, shirt, pid in fl_team.squad:
        p = db.players.get(pid)
        if p is not None and p.id not in num:
            allp.append(p)
            num[p.id] = shirt + 1
    want = [steal.fl_pos_of_place(c) for c in roles]
    n = len(allp)
    rows = min(11, n)
    order, used = [], set()
    if rows:
        a = steal.hungarian([[steal.cost(allp[j], want[k]) for j in range(n)] for k in range(rows)])
        for k in range(rows):
            order.append(allp[a[k]])
            used.add(a[k])
    bench = sorted((allp[j] for j in range(n) if j not in used), key=lambda p: -p.overall())
    for j, p in enumerate(bench):
        if p.reg_pos == 0:
            bench.insert(0, bench.pop(j))
            break
    left = []
    for p in bench:
        (order if len(order) < size else left).append(p)
    entries, taken = [], set()
    for k, p in enumerate(order):
        e = steal.Entry(p, k)
        w = num[p.id]
        e.number = w if 1 <= w <= 99 and w not in taken else 0
        taken.add(e.number)
        entries.append(e)
    for e in entries:
        if e.number == 0:
            e.number = next(w for w in range(1, 100) if w not in taken)
            taken.add(e.number)
    return entries, left


def _takers_for_xi(entries, base_takers):
    xi = [e for e in entries if e.slot < 11]
    if not xi:
        return list(base_takers)
    out = [e for e in xi if e.p.reg_pos != 0] or xi

    def best(f, skip=()):
        c = [e for e in out if e.slot not in skip] or out
        return max(c, key=f).slot

    a = lambda e, k: e.p.abil[k]
    fk = best(lambda e: a(e, fl.PK) * 2 + a(e, fl.KP))
    pen = [e.slot for e in out if e.p.has("Penalty Specialist")]
    cap = [e.slot for e in xi if e.p.has("Captaincy")]
    t = list(base_takers)
    t[0] = fk
    t[1] = best(lambda e: a(e, fl.PK) * 2 + a(e, fl.CURL))
    t[2] = t[3] = best(lambda e: a(e, fl.CURL) * 2 + a(e, fl.LOP))
    t[4] = pen[0] if pen else best(lambda e: a(e, fl.FIN) + a(e, fl.PK))
    t[5] = best(lambda e: a(e, fl.PK) * 2 + a(e, fl.KP), skip=(fk,))
    t[6] = cap[0] if cap else max(xi, key=lambda e: (e.p.age >= 26, e.p.overall())).slot
    return t


def _build_names(name, abbr, team_id, base=None):
    buf = bytearray(base) if base is not None else bytearray(E.N_REC)
    for k in range(E.LANGS):
        E.put_str(buf, k * E.LANG_LEN, E.LANG_LEN, name)
    E.put_str(buf, 1440, 4, abbr[:3])
    struct.pack_into("<H", buf, 1444, team_id & 0xFFFF)
    return bytes(buf)


def _build_squad(team_id, entries):
    buf = bytearray(E.S_REC)
    struct.pack_into("<I", buf, 0, team_id)
    for i, e in enumerate(entries[:E.SLOTS]):
        struct.pack_into("<I", buf, 4 + 4 * i, e.p.id)
        buf[132 + i] = e.number & 0xFF
    return bytes(buf)


def extract_team(fl_team, db, dest, eb=None, team=None, nations=None, files=None, gdb=None,
                 keep=True, stats=False, include_emblem=True, include_kits=True):
    """Exports fl_team to dest (.pes13team zip) compatible with PES 2013 Editor AIo. Returns a report."""
    name = steal.jtrim(fl_team.name) or ("Team %d" % fl_team.id)
    abbr = steal.abbreviation(name)

    if eb is not None and team is not None:
        pl = steal.plan(eb, team, db, fl_team, keep=keep, nations=nations)
        entries, left = pl.entries, pl.left
    else:
        entries, left = _order_fl_squad(db, fl_team)

    zdata = {}
    info_lines = ["PES Editor 2013 AIo team", "name=%s" % name, "id=%d" % fl_team.id]

    base_names = (eb.data[E.N_OFF + team.n_idx * E.N_REC:E.N_OFF + (team.n_idx + 1) * E.N_REC]
                  if eb is not None and team is not None else None)
    zdata["names.bin"] = _build_names(name, abbr, fl_team.id, base_names)
    zdata["squad.bin"] = _build_squad(fl_team.id, entries)

    if eb is not None and team is not None and team.t_idx is not None:
        tac = bytearray(eb.data[eb.tadr(team):eb.tadr(team) + E.T_REC])
        for k in range(E.LANGS):
            E.put_str(tac, 2 + k * E.LANG_LEN, E.LANG_LEN, name)
        E.put_str(tac, 1442, 4, abbr[:3])
        takers = _takers_for_xi(entries, tac[1620:1627])
        tac[1620:1627] = bytes(v & 0xFF for v in takers)
        zdata["tactics.bin"] = bytes(tac)

    kept = created = 0
    for i, e in enumerate(entries[:E.SLOTS]):
        if eb is not None and keep and e.match_id >= 0:
            a = eb.padr(e.match_id)
            me = _SinglePlayerEdit(eb.data[a:a + E.P_REC])
            if stats:
                steal.write_player(me, e.match_id, nations, e.p, e.rename)
            elif e.rename:
                me.set_player_name(e.match_id, steal.pes_name(e.p))
                me.set_shirt_name(e.match_id, steal.pes_shirt(e.p))
            kept += 1
        else:
            me = _SinglePlayerEdit()
            struct.pack_into("<I", me.data, 0, e.p.id)
            struct.pack_into("<I", me.data, 112, e.p.id)
            steal.write_player(me, e.p.id, nations, e.p, True)
            created += 1
        zdata["players/%d.bin" % i] = bytes(me.data)
        info_lines.append("player%d=%s" % (i, steal.pes_name(e.p)))

    extra = []
    if include_emblem:
        if files is None:
            extra.append("  Emblem: skipped (needs Football Life's game folder).")
        else:
            img = assets.emblem_image(files, fl_team.id)
            if img is None:
                extra.append("  Emblem: FL has none for this team.")
            else:
                zdata["emblem.bin"] = assets.encode_emblem(img)
                extra.append("  Emblem: included (emblem.bin, 128x128).")

    if include_kits:
        if files is None:
            extra.append("  Kits: skipped (needs Football Life's game folder).")
        else:
            uni = assets.uni_dir(gdb) if gdb else None
            tdir, tfiles = assets._template(uni) if uni else (None, None)
            ttext = None
            if tdir:
                with open(os.path.join(tdir, tfiles["config.txt"]), "rb") as f:
                    ttext = f.read().decode("utf-8-sig", "replace")
            done, problems = [], []
            for k in flkits.team_kits(files, fl_team.id):
                slot = assets.SLOTS.get(k.kind) or assets.SLOTS.get(
                    {"Home": "1st", "Away": "2nd", "Goalkeeper": "GK1st", "Goalkeeper 2": "GK2nd"}.get(k.label, ""))
                if not slot or slot in done:
                    continue
                if not k.texture:
                    problems.append("%s: plain-colour kit" % k.label)
                    continue
                img = flkits.texture(files, k.texture)
                if img is None:
                    problems.append("%s: texture not found" % k.label)
                    continue
                kit = assets.convert(img)
                buf = io.BytesIO()
                kit.save(buf, format="PNG")
                zdata["uni/%s/kit.png" % slot] = buf.getvalue()
                cfg = assets._config(ttext, "%s %s" % (name, k.label), assets.colours(kit))
                zdata["uni/%s/config.txt" % slot] = cfg.encode("utf-8")
                if tdir:
                    for fn in ("font.png", "numbers.png"):
                        with open(os.path.join(tdir, tfiles[fn]), "rb") as f:
                            zdata["uni/%s/%s" % (slot, fn)] = f.read()
                done.append(slot)
            if done:
                extra.append("  Kits: %s included (uni/)." % "/".join(done))
            else:
                extra.append("  Kits: none converted.")
            if problems:
                extra.append("  Kits skipped: " + "; ".join(problems) + ".")

    zdata["info.txt"] = ("\n".join(info_lines) + "\n").encode("utf-8")

    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for k, v in zdata.items():
            zf.writestr(k, v)

    rep = ["Extracted %s -> %s (%d players)." % (name, dest, len(entries[:E.SLOTS]))]
    if kept:
        rep.append("  %d matched from EDIT.bin (kept face/hair/boots), %d converted fresh." % (kept, created))
    if "tactics.bin" in zdata:
        rep.append("  Tactics: included from %s with updated set-piece takers and captain." % team.name())
    if left:
        rep.append("  Did not fit (squad of %d): %s." % (len(entries[:E.SLOTS]), ", ".join(p.name() for p in left)))
    rep.extend(extra)
    rep.append("")
    rep.append("Import this .pes13team file in PES 2013 Editor AIo (Teams > Import team...).")
    return "\n".join(rep)
