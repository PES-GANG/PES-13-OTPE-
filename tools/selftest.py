"""Self-test without game files: encryption against the reference, EDIT.bin fields, and a whole steal."""

import os
import struct
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from pes13otpe import afs, editbin as E, fl, steal  # noqa: E402


# ---- reference algorithm (pes-2013-conocimietnos/tools/pes13crypt.py), slow but plain
def _s32(x):
    x &= 0xFFFFFFFF
    return x - (1 << 32) if x & 0x80000000 else x


def ref_xor(b, start, end, key):
    key = _s32(key)
    for i in range(start, end):
        b[i] ^= (key >> ((key >> 16) & 15)) & 0xFF
        key = _s32(key * 1103515245 + 12345)


def ref_crc16(b, off, n):
    t = []
    for i in range(256):
        c = i << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) & 0xFFFF if c & 0x8000 else (c << 1) & 0xFFFF
        t.append(c)
    c = 0
    for i in range(off, off + n):
        c = ((c << 8) ^ t[((c >> 8) ^ b[i]) & 0xFF]) & 0xFFFF
    return (~c) & 0xFFFF


def check(cond, msg):
    if not cond:
        raise SystemExit("FAIL: " + msg)
    print("ok  " + msg)


def crypt_tests():
    import random
    rnd = random.Random(5)
    b = bytearray(rnd.getrandbits(8) for _ in range(20000))
    for key in (0, 1, 0x1234, 0xFFFF, 0xBEEF):
        x, y = bytearray(b), bytearray(b)
        ref_xor(x, 4, len(x), key)
        E._xor(y, 4, len(y), key)
        check(x == y, "key stream = reference (key %#x)" % key)
    check(E.crc16(b, 3, 5000) == ref_crc16(b, 3, 5000), "crc16 = reference")


def build_edit():
    d = bytearray(E.SIZE)
    d[:4] = E.MAGIC
    struct.pack_into("<HHI", d, 776, 1, 0x106, len(d) - 808)
    for i in range(300):
        pid = 1000 + i
        a = E.P_OFF + i * E.P_REC
        struct.pack_into("<I", d, a, pid)
        struct.pack_into("<I", d, a + 112, pid)
        E.put_str(d, a + 50, 46, "OLD PLAYER %d" % i)
        for k in range(26):
            d[a + 122 + k] = 40 + (i % 30)
    teams = [(47, "CHILE"), (101, "OLD CLUB"), (102, "OTHER CLUB")]
    for i, (tid, name) in enumerate(teams):
        o = E.N_OFF + i * E.N_REC
        for k in range(E.LANGS):
            E.put_str(d, o + k * 72, 72, name)
        struct.pack_into("<H", d, o + 1444, tid)
        struct.pack_into("<I", d, E.S_OFF + i * E.S_REC, tid)
        struct.pack_into("<H", d, E.T_OFF + i * E.T_REC, tid)
        d[E.T_OFF + i * E.T_REC + E.FORM_OFF + 24:E.T_OFF + i * E.T_REC + E.FORM_OFF + 35] = bytes(
            [0, 9, 3, 3, 8, 21, 17, 19, 23, 22, 38])
        ids = [1000 + i * 30 + k for k in range(25)]
        struct.pack_into("<32I", d, E.S_OFF + i * E.S_REC + 4, *(ids + [0] * 7))
        d[E.S_OFF + i * E.S_REC + 132:E.S_OFF + i * E.S_REC + 157] = bytes(range(1, 26))
    # Chile's players are Chilean (nationality 30); one of them is "Alexis Sanchez" aged 37
    eb = E.EditBin(data=bytes(d))
    for k in range(25):
        eb.set(1000 + k, "nationality", 30)
    eb.set_player_name(1040, "Alexis Sanchez")      # plays for OTHER CLUB? no: 1040 is in OLD CLUB (1030..1054)
    eb.set(1040, "age", 37 - 15)
    eb.set(1040, "nationality", 30)
    eb.set(1040, "reg_pos", 10)
    return eb


class FakeDB:
    pass


def fl_player(pid, name, pos, age, nation=10, abil=75):
    p = object.__new__(fl.FLPlayer)
    p.id, p.names = pid, [name, name.split()[-1].upper(), "", name]
    p.reg_pos, p.height, p.weight, p.age, p.nation = pos, 178, 75, age, nation
    p.foot, p.weak_use, p.weak_acc, p.form, p.injury, p.style = 0, 1, 1, 4, 1, 0
    p.pos_rating = [2 if i == pos else 0 for i in range(13)]
    p.abil = [abil] * 25
    p.skill = [False] * len(fl.SKILL)
    p._ovr = None
    return p


def steal_test(eb):
    db = FakeDB()
    db.players = {}
    db.countries = {10: ["Chile", "Chile", "Chile"]}
    team = fl.FLTeam(9, "Universidad de Chile")
    pos = [0, 1, 1, 2, 3, 4, 5, 6, 7, 11, 12, 0, 1, 5, 12]
    for k, ps in enumerate(pos):
        name = "Alexis Sanchez" if k == 10 else "New Player%c" % (65 + k)
        p = fl_player(500 + k, name, ps, 37 if k == 10 else 20 + k)
        if k == 10:
            p.skill[fl.SKILL.index("Captaincy")] = True
        db.players[p.id] = p
        team.squad.append((k, k + 1, p.id))
    nat = steal.Nations(eb, db)
    check(nat.get(10) == 30, "nationality learned from the national team (Chile -> 30)")
    target = eb.teams[102]
    t0 = time.time()
    pl = steal.plan(eb, target, db, team, keep=True, nations=nat)
    check(any(e.match_id == 1040 for e in pl.entries), "existing player matched by name (Alexis Sanchez)")
    check(pl.entries[0].p.reg_pos == 0, "goalkeeper in slot 0")
    pl.rename = True
    rep = steal.apply(eb, nat, pl)
    print(rep)
    sq = [p for p, _ in eb.squad(target) if p]
    check(len(sq) == 15, "15 players in the squad")
    check(1040 in sq and 1040 not in [p for p, _ in eb.squad(eb.teams[101])], "matched player left his old club")
    new = [e.new_id for e in pl.entries if e.match_id < 0]
    check(all(eb.get(p, "nationality") == 30 for p in new), "new players got nationality 30")
    check(eb.player_name(new[0]).startswith("New Player"), "new player renamed")
    check(eb.teams[102].name() == "Universidad de Chile", "team renamed")
    cap = eb.takers(target)[6]
    check(sq[cap] == 1040, "captain = player with Captaincy")
    check(eb.flag(sq[0], E.POS_BYTE[0], 7) == 1, "GK position flag set")
    print("plan+apply %.2fs" % (time.time() - t0))


def save_test(eb):
    fd, path = tempfile.mkstemp(suffix=".bin")
    os.close(fd)
    t0 = time.time()
    eb.save(path)
    raw = open(path, "rb").read()
    check(raw[:4] == E.MAGIC and raw[776:780] != eb.data[776:780], "saved file is encrypted")
    back = E.EditBin(path)
    check(back.data[808:] == eb.data[808:], "save -> load gives the same data")
    check(E.encrypt(back.data) == raw, "encrypt(decrypt(x)) == x")
    print("save+load %.2fs" % (time.time() - t0))
    os.remove(path)
    for f in os.listdir(os.path.dirname(path)):
        if f.startswith(os.path.basename(path) + ".bak-"):
            os.remove(os.path.join(os.path.dirname(path), f))


def assets_test(eb):
    from PIL import Image
    from pes13otpe import assets, flkits
    team = eb.teams[101]
    img = Image.new("RGBA", (200, 180), (200, 30, 30, 255))
    n = assets.set_emblem(eb, team, img)
    back = assets.get_emblem(eb, n)
    px = back.getpixel((64, 64))
    check(abs(px[0] - 200) <= 4 and px[3] == 255, "emblem written and read back (slot %d)" % n)
    o = E.N_OFF + team.n_idx * E.N_REC + 1446
    check(eb.data[o] | eb.data[o + 1] << 8 == 0x8000 | n, "team points to its edited emblem")
    check(int.from_bytes(eb.data[o + 10:o + 14], "little") & E.EMB_FLAG and eb.data[E.EMB_USED + n] == 1,
          "edited-emblem flag of the team and slot in-use byte set")
    src = Image.new("RGB", (2048, 2048), (20, 40, 160))
    kit = assets.convert(src)
    check(kit.mode == "P" and kit.size == (1024, 512), "PES 2021 kit -> 1024x512 8-bit kit.png")
    gdb = tempfile.mkdtemp()
    tpl = os.path.join(gdb, "uni", "X", "pa")
    os.makedirs(tpl)
    for f in ("font.png", "numbers.png"):
        Image.new("P", (8, 8)).save(os.path.join(tpl, f))
    open(os.path.join(tpl, "config.txt"), "w").write("model = 12\nmain.color = 000000\n")
    open(os.path.join(gdb, "uni", "map.txt"), "w").write('101, "X"\n')

    class K:
        kind, label, texture = "1st", "Home", "t"
    flkits.team_kits = lambda files, tid: [K()]
    flkits.texture = lambda files, name: src
    ft = fl.FLTeam(9, "Universidad de Chile")
    rep = assets.steal_kits(object(), ft, team, gdb)
    print("\n".join(rep))
    d = os.path.join(gdb, "uni", "OTPE", "Universidad de Chile", "pa")
    check(all(os.path.isfile(os.path.join(d, f)) for f in ("kit.png", "font.png", "numbers.png", "config.txt")),
          "kit folder installed with font/numbers from the GDB")
    cfg = open(os.path.join(d, "config.txt"), encoding="utf-8").read()
    check("model = 12" in cfg and "main.color = 1428A0" in cfg, "config.txt from the template with the kit colours")
    m = open(os.path.join(gdb, "uni", "map.txt"), encoding="utf-8").read()
    check('#101, "X"' in m and '101, "OTPE\\Universidad de Chile"' in m, "map.txt: old line commented, new line added")


def pack_test():
    from PIL import Image
    from pes13otpe import afs
    c = afs.Container(afs.Container.__new__(afs.Container).build() if False else
                      b"".join([b"\2\0\0\0\x08\0\0\0", b"\0" * 24]))
    c.items = [["emblem_8080_0001_r", afs.pack_item(afs.we00_8bit(Image.new("RGBA", (64, 64), (9, 9, 9, 255))))],
               [None, b""]]
    body = c.build()
    c2 = afs.Container(body)
    check(c2.build() == body and c2.find("emblem_8080_0001_r"), "emblem pack container rebuilds byte-exact")
    im = afs.we00_image(afs.item_texture(c2.find("emblem_8080_0001_r")[1]))
    check(im.size == (128, 128) and im.getpixel((64, 64))[:3] == (9, 9, 9), "WE00 8-bit emblem written and read")


def gamefiles_test():
    from pes13otpe import gamefiles

    def check_adxf(path):
        with open(path, "rb") as fp:
            _, toc = gamefiles._toc(fp)
        cur = toc[0][0]
        for i, (o, s) in enumerate(toc):
            check(s == 0 or o == cur, "CRI ADXF sequential offset matches TOC for entry %d" % i)
            cur += (s + 2047) & ~2047

    g = tempfile.mkdtemp()
    os.makedirs(os.path.join(g, "img"))
    p = os.path.join(g, "img", "dt0c.img")
    # Entry 0: 2 sectors (3000 bytes), Entry 1: 1 sector (50 bytes), Entry 2: 1 sector (10 bytes)
    f = bytearray(b"AFS\0" + struct.pack("<I", 3)
                  + struct.pack("<II", 2048, 3000)
                  + struct.pack("<II", 6144, 50)
                  + struct.pack("<II", 8192, 10)
                  + struct.pack("<II", 8192, 0))
    f += b"\0" * (2048 - len(f)) + b"A" * 3000 + b"\0" * 1096 + b"B" * 50 + b"\0" * 1998 + b"C" * 10 + b"\0" * 2038
    open(p, "wb").write(f)
    # 1. Shrinking entry 0 from 2 sectors (3000 B) to 1 sector (300 B) must keep 2-sector TOC size & zero padding
    gamefiles.replace_entry(g, "dt0c.img", 0, b"x" * 300)
    check_adxf(p)
    e0 = afs.read_img_entry(p, 0)
    check(e0.startswith(b"x" * 300) and e0[300:] == b"\0" * (len(e0) - 300) and len(e0) == 3000,
          "shrunk AFS entry keeps CRI ADXF sector count with zero padding")
    # 2. An entry that needs more sectors is refused and nothing changes: entries never move
    before = open(p, "rb").read()
    try:
        gamefiles.replace_entry(g, "dt0c.img", 1, b"y" * 5000)
        check(False, "oversized entry refused")
    except ValueError:
        check(open(p, "rb").read() == before, "oversized entry refused, .img untouched")
    # 3. Restore all must bring back the exact original bytes
    check(gamefiles.restore_all(g) == 1 and open(p, "rb").read() == bytes(f), "game files restored byte-exact")


def emblem_patch_test():
    from PIL import Image
    from pes13otpe import gamefiles
    noise = Image.effect_noise((128, 128), 90).convert("RGBA")
    c = afs.Container(b"\0\0\0\0\x08\0\0\0")
    c.items = [["emblem_8080_%04d_r" % n, afs.pack_item(afs.we00_8bit(noise))] for n in (7, 8)]
    entry = afs.pack_entry(c.build())
    out = gamefiles.patch_emblem(entry, "emblem_8080_0007_r", Image.new("RGBA", (64, 64), (200, 0, 0, 255)))
    check(len(out) == len(entry), "emblem patch keeps the pack size")
    back = afs.Container(afs.unpack_entry(out)[0])
    check(back.find("emblem_8080_0008_r")[1] == c.items[1][1], "other emblems untouched")
    im = afs.we00_image(afs.item_texture(back.find("emblem_8080_0007_r")[1]))
    check(im.getpixel((64, 64))[0] > 190, "new emblem readable")
    check(gamefiles.patch_emblem(entry, "emblem_8080_0009_r", noise) is None, "team without emblem reported")


def libertadores_test():
    from pes13otpe import gamefiles, libertadores

    def entry(body):
        return struct.pack("<IIIIi12x", 1, 8, 32, len(body), -16) + body

    ids = [5000 + i for i in range(20)]
    players = bytearray(len(ids) * E.P_REC)
    for i, pid in enumerate(ids):
        struct.pack_into("<I", players, i * E.P_REC, pid)
        E.put_str(players, i * E.P_REC + 50, 46, "LIB PLAYER %d" % i)
    names = bytearray(E.N_REC)
    E.put_str(names, 0, 72, "OLD LIB")
    struct.pack_into("<H", names, 1444, 2288)
    squads = bytearray(E.S_REC)
    struct.pack_into("<I20I", squads, 0, 2288, *ids)
    tactics = bytearray(libertadores.TAC_REC)
    struct.pack_into("<H", tactics, 0, 2288)
    tactics[79:90] = bytes([0, 9, 3, 3, 8, 21, 17, 19, 23, 22, 38])
    kits = bytearray(E.K_REC)
    struct.pack_into("<HH", kits, 0, 2288, 249)
    key = b"OLD_LIB".ljust(76, b"\0")
    extra = struct.pack("<II", 4, 8) + struct.pack("<IIi", 64, 0, -16) * 3 + struct.pack("<IIi", 64, 152, -16)
    extra = extra.ljust(64, b"\0") + b"OLD LIB".ljust(76, b"\0") + key

    bodies = {"players": entry(players), "tactics": entry(tactics), "names": entry(names),
              "squads": entry(squads), "extra": extra, "kits": entry(kits)}
    read = libertadores.Lib._read
    libertadores.Lib._read = lambda self, img, n: afs.pack_entry(bodies[n], compressed=True)
    try:
        main = build_edit()
        o = E.N_OFF + 5 * E.N_REC
        main.data[o:o + E.N_REC] = names
        main.data[100000 + E.SIZE // 2:100000 + E.SIZE // 2 + 1444] = names[:1444]     # the second copy
        lib = libertadores.Lib(tempfile.mkdtemp(), main, "Lib", "Lib", "dt04.img", {k: k for k in bodies})
    finally:
        libertadores.Lib._read = read
    team = lib.teams[2288]
    check(lib.kit_base(team) == 249 and len(lib.squad_teams()) == 1, "Libertadores database read")
    db = FakeDB()
    db.players, db.countries = {}, {}
    flt = fl.FLTeam(9, "Audax Italiano")
    for k, ps in enumerate([0, 1, 1, 2, 3, 4, 5, 6, 7, 11, 12, 0, 1]):
        p = fl_player(800 + k, "Audax %c" % (65 + k), ps, 22)
        db.players[p.id] = p
        flt.squad.append((k, k + 1, p.id))
    nat = steal.Nations(main, db)
    pl = steal.plan(lib, team, db, flt, nations=nat)
    pl.rename = True
    steal.apply(lib, nat, pl)
    sq = lib.squad(team)
    check(sum(1 for p, _ in sq if p) == 13 and set(p for p, _ in sq if p) <= set(ids), "new players reuse Lib records")
    check(sq[-1] == (0, 0xFF), "empty slots keep shirt number 0xFF")
    check(lib.body["extra"][64 + 76:] == key, "internal team key kept")
    check(main.data[100000 + E.SIZE // 2:][:14] == b"Audax Italiano" and main.data[o:o + 14] == b"Audax Italiano",
          "every name copy in the EDIT.bin updated")
    lib.use_kitserver = True
    check(len(lib.prepare()) == 5, "changed entries listed (players, tactics, names, squads, extra)")


def extract_team_test(eb):
    import io
    import zipfile
    from PIL import Image
    from pes13otpe import flkits, teamio

    db = FakeDB()
    db.players = {}
    db.countries = {10: ["Chile", "Chile", "Chile"]}
    flt = fl.FLTeam(269, "CD Palestino")
    pos = [0, 1, 1, 2, 3, 4, 5, 6, 7, 11, 12, 0, 1, 5, 12]
    for k, ps in enumerate(pos):
        p = fl_player(700 + k, "Palestino %c" % (65 + k), ps, 22 + (k % 10))
        db.players[p.id] = p
        flt.squad.append((k, k + 1, p.id))

    orig_emblem, orig_kits, orig_tex = flkits.emblem, flkits.team_kits, flkits.texture
    try:
        emb_buf = io.BytesIO()
        Image.new("RGBA", (128, 128), (20, 140, 40, 255)).save(emb_buf, format="PNG")
        flkits.emblem = lambda files, tid: emb_buf.getvalue()

        class K:
            kind, label, texture = "1st", "Home", "t"

        kit_src = Image.new("RGB", (2048, 2048), (180, 20, 20))
        flkits.team_kits = lambda files, tid: [K()]
        flkits.texture = lambda files, name: kit_src

        fd, out = tempfile.mkstemp(suffix=".pes13team")
        os.close(fd)
        nat = steal.Nations(eb, db)
        rep = teamio.extract_team(flt, db, out, eb=eb, team=eb.teams[102], nations=nat, files=object(),
                                  include_emblem=True, include_kits=True)
        print(rep)
        with zipfile.ZipFile(out, "r") as zf:
            names = set(zf.namelist())
            check({"info.txt", "names.bin", "squad.bin", "tactics.bin", "emblem.bin",
                   "uni/pa/kit.png", "uni/pa/config.txt"}.issubset(names), ".pes13team has expected entries")
            check(len(zf.read("names.bin")) == E.N_REC, ".pes13team names.bin is 1460 bytes")
            check(len(zf.read("squad.bin")) == E.S_REC, ".pes13team squad.bin is 164 bytes")
            check(len(zf.read("tactics.bin")) == E.T_REC, ".pes13team tactics.bin is 2756 bytes")
            check(len(zf.read("emblem.bin")) == E.EMB_SIZE, ".pes13team emblem.bin is 49152 bytes")
            check(all(len(zf.read("players/%d.bin" % i)) == E.P_REC for i in range(15)),
                  ".pes13team has 15 valid 228-byte player records")
        os.remove(out)
        # Also test standalone extraction without EDIT.bin
        fd2, out2 = tempfile.mkstemp(suffix=".pes13team")
        os.close(fd2)
        teamio.extract_team(flt, db, out2, files=object(), include_emblem=True, include_kits=True)
        with zipfile.ZipFile(out2, "r") as zf:
            check("squad.bin" in zf.namelist() and "tactics.bin" not in zf.namelist()
                  and "players/0.bin" in zf.namelist(), ".pes13team works without EDIT.bin")
        os.remove(out2)
    finally:
        flkits.emblem, flkits.team_kits, flkits.texture = orig_emblem, orig_kits, orig_tex


def kitmaker_test():
    from pes13otpe import gamefiles, kit3d, kitmaker as K

    class Src:
        def __init__(self, squad, base):
            self.teams = {2360: type("T", (), {"s_idx": squad, "name": lambda s: "CD Palestino"})()}
            self.kit_base = lambda team: base

    empty, lib = Src(None, None), Src(3, 232)
    check(K.kit_owner("", [empty, lib], 2360)[0] == 232, "empty EDIT.bin entry skipped for the Libertadores team")
    check(gamefiles.kit_entry_of(232, False) == ("dt0c.img", 6823), "kit entry of base 232")
    white, black = (255, 255, 255), (0, 0, 0)
    n = K.render_numbers("", {p: (white, black) for p in ("back", "front", "shorts")})
    f = K.render_font("", white, black)
    check(n.mode == "P" and n.size == (512, 256) and f.mode == "P" and f.size == (256, 64), "numbers/font formats")
    a = n.convert("RGBA").getchannel("A")
    check(all(a.crop((x * 64, y * 128, x * 64 + 64, y * 128 + 128)).getbbox() for x in range(5) for y in range(2)),
          "ten back digits")
    check(a.crop((480, 0, 512, 256)).getbbox() is None, "nothing right of the digits")
    a = f.convert("RGBA").getchannel("A")
    check(all(a.crop((x0, row, x1, row + 32)).getbbox() for x0, x1, row in K.LETTERS.values()), "all letters")
    with tempfile.TemporaryDirectory() as uni:
        with open(os.path.join(uni, "map.txt"), "wb") as fh:
            fh.write(b'101, "EPL\\Arsenal"\r\n')
        kit = K.plain_kit(white, black, white, black)
        d = K.install(uni, 101, "Arsenal", "pa", kit, {"number.size": "20"}, n, f)
        check(d == os.path.join(uni, "EPL", "Arsenal", "pa"), "a mapped team keeps its folder")
        d = K.install(uni, 269, "Audax", "pa", kit, {"number.size": "20"}, stamp="1")
        K.install(uni, 269, "Audax", "pa", kit, {"number.size": "25"}, stamp="2")
        check(K.mapped_folder(uni, 269) == "OTPE\\Audax_269", "new team mapped")
        got = K.load_kit(uni, 269, "Audax", "pa")
        check(K.parse_config(got["config"])["number.size"] == "25" and got["numbers"] is None, "config updated")
        check(os.path.isfile(os.path.join(d, "kit.png.bak-2")), "backup of the replaced kit")
        dressed = K.dressed(got["kit"], n, f, {"name.shape": "type4"}, "ABUFOM ECHEVERRIA", "10")
        check(dressed.size == (1024, 512) and dressed.tobytes() != got["kit"].tobytes(), "name and number on the kit")
        view = kit3d.Model(0.004).render(dressed, 30.0, 200, 300)
        check(view.shape == (300, 200, 3) and len(set(map(tuple, view[::7, ::7].reshape(-1, 3)))) > 2, "3D preview")


def league_test():
    from pes13otpe import league

    def team(tid, name):
        return fl.FLTeam(tid, name)

    names = [(1, "JUVENTUS F.C."), (2, "INTER"), (3, "A.C. MILAN"), (4, "Universidad Católica"),
             (5, "CD Palestino"), (6, "Audax Italiano")]
    got = league.match_teams([team(10, "Juventus"), team(11, "Inter Milan"), team(12, "Universidad de Chile"),
                              team(13, "Palestino"), team(14, "AC Milan")], names)
    check(got == {10: 1, 13: 5, 14: 3}, "only sure team matches: %s" % got)

    eb = build_edit()
    db = FakeDB()
    db.countries = {10: ["Chile"] * 3}
    db.players = {}
    teams = []
    for t in range(2):
        club = team(90 + t, "League Club %d" % t)
        for k in range(14):
            pid = 700 + t * 20 + k
            name = "Alexis Sanchez" if k == 10 else "Club%d Player%c" % (t, 65 + k)
            db.players[pid] = fl_player(pid, name, [0, 1, 1, 2, 3, 4, 5, 6, 7, 11, 12, 0, 1, 5][k],
                                        37 if k == 10 else 20 + k)
            club.squad.append((k, k + 1, pid))
        teams.append(club)
    nat = steal.Nations(eb, db)
    pairs = [(eb, eb.teams[101], teams[0]), (eb, eb.teams[102], teams[1])]
    claimed = league.claims(db, pairs, nat, True)
    check(1040 in claimed[0] and 1040 not in claimed[1], "a player is claimed by one club of the league only")
    for i, (target, club, flt) in enumerate(pairs):
        pl = steal.plan(target, club, db, flt, nations=nat, reserved=league.reserved_for(pairs, claimed, i))
        check(i == 0 or all(e.match_id != 1040 and e.new_id != 1040 for e in pl.entries), "reserved player untouched")
        steal.apply(target, nat, pl)
    a, b = ({p for p, _ in eb.squad(eb.teams[t]) if p} for t in (101, 102))
    check(1040 in a and not a & b and len(a) == len(b) == 14, "two clubs stolen without sharing players")


def pesleague_test():
    import tempfile
    from PIL import Image
    from pes13otpe import afs, flkits, pesleague

    eb = build_edit()
    check(pesleague.leagues(eb) == [], "no league table, no leagues")
    struct.pack_into("<H", eb.data, pesleague.STRUCT, 1)
    struct.pack_into("<2H", eb.data, pesleague.STRUCT + 193 * 2, 101, 102)
    lg = pesleague.leagues(eb)[0]
    check((lg.name, lg.ids, lg.logo) == ("WE League", [101, 102], 71), "WE League read from the EDIT.bin")
    pesleague.rename(eb, lg, "Primera División")
    check(pesleague.leagues(eb)[0].name == "Primera División", "league renamed")
    clubs = [fl.FLTeam(i, "Club %d" % i) for i in (1, 2, 3)]
    check(pesleague.assign(clubs, lg, {101: "A", 102: "B"}, {2: 101}) == {2: 101, 1: 102},
          "name match kept, the rest fill the free places")

    with tempfile.TemporaryDirectory() as d:
        ks, red = os.path.join(d, "kitserver"), Image.new("RGBA", (128, 128), (200, 0, 0, 255))
        os.makedirs(os.path.join(ks, "GDB"))
        open(os.path.join(ks, "kload.dll"), "w").close()
        with open(os.path.join(ks, "config.txt"), "w") as f:
            f.write('[afs2fs]\nimg.dir = "root"\n')
        img = os.path.join(ks, "root", "img", "dt04.img")
        os.makedirs(img)
        c = afs.Container(struct.pack("<II", 0, 8))
        c.items = [["emblem_8080_2240_f", afs.pack_item(afs.we00_8bit(Image.new("RGBA", (128, 128))))]]
        with open(os.path.join(img, "emblems_77.bin"), "wb") as f:
            f.write(afs.pack_entry(c.build(), True))
        afs.write_emblem(d, 2240, red)
        with open(os.path.join(img, "emblems_77.bin"), "rb") as f:
            c = afs.Container(afs.unpack_entry(f.read())[0])
        check([n for n, _ in c.items] == ["emblem_8080_2240_f"], "unlicensed team: its _f emblem is replaced")
        check(afs.read_emblem(d, 2240).getpixel((5, 5))[0] > 150, "and it is the new picture")

        tex = afs.we00_8bit(Image.new("RGBA", (256, 256)), 256)
        body = struct.pack("<IIIIi", 1, 8, 32, len(tex), -16).ljust(32, b"\0") + tex
        logo = os.path.join(img, "leaguelogo_71.bin")
        with open(logo, "wb") as f:
            f.write(afs.pack_entry(body, True))
        pesleague.write_logo(d, 71, red)
        with open(logo, "rb") as f:
            out = afs.unpack_entry(f.read())[0]
        check(len(out) == len(body) and out[:32] == body[:32], "league logo: only the texture changes")
        check(afs.we00_image(out[32:]).getpixel((128, 128))[0] > 150, "league logo is the new picture")

        class Files:
            _index = {"common/render/symbol/emblemLc/emb_0009%s.png" % s: 0 for s in ("_w_l", "_r_ll", "_b_ll")}
            roots = []

        check(flkits.competition_logos(Files()) == [(9, "common/render/symbol/emblemLc/emb_0009_r_ll.png")],
              "one logo per competition")


def faces_and_facemaker_test():
    import io
    import tempfile
    import numpy as np
    from PIL import Image
    from pes13otpe import faces13, facemaker13, gdb13

    # 1. Face/hair bitmask: high nibble (bits 12-15) must NOT exclude players; DLC 6.0 ids 2001-2002 map to dt0f.img
    eb = build_edit()
    pids = list(eb.pidx.keys())
    a0, a1, a2 = eb.padr(pids[0]), eb.padr(pids[1]), eb.padr(pids[2])
    # Player 0: high nibble 0x2 (like Pepe 0x2523), preset face 1315, preset hair 1315
    struct.pack_into("<HH", eb.data, a0 + 168, 0x2523, 0x2523)
    eb.data[a0 + 167] |= 0x40
    eb.data[a0 + 218] |= 0x20
    # Player 1: DLC 6.0 face 2001 (high nibble 0x1, like Otsu 0x17d1), standard hair 55 (bit 6 = 0 -> dt0d #219)
    struct.pack_into("<HH", eb.data, a1 + 168, 0xE037, 0x17D1)
    eb.data[a1 + 167] &= ~0x40
    eb.data[a1 + 218] |= 0x20
    # Player 2: build face (id 1, high nibble 0xD) -> must NOT appear as preset face
    struct.pack_into("<HH", eb.data, a2 + 168, 0xF070, 0xD001)
    eb.data[a2 + 218] &= ~0x20

    pf = faces13.player_faces(eb)
    check(1315 in pf and pf[1315][1] == 1315, "high-nibble preset face & hair recognized")
    check(2001 in pf and pf[2001][1] is None, "DLC 6.0 face id 2001 recognized")
    check(1 not in pf, "build face id 1 excluded from preset faces")

    fo, ho, _ = faces13.all_face_owners(eb)
    check(("dt0c.img", 1445) in fo and fo[("dt0c.img", 1445)][1] == ("dt0c.img", 5520), "dt0c face & preset hair mapped")
    check(("dt0f.img", 156) in fo and fo[("dt0f.img", 156)][1] == ("dt0d.img", 219), "dt0f face & dt0d standard hair mapped")
    check(("dt0c.img", 5520) in ho, "preset hair owner mapped")

    # 2. DXT1 DDS encoder: exact PES 2013 size (87,528 B for 256x512 with 10 mipmaps) and readable by Pillow
    im = Image.new("RGB", (256, 512), (200, 150, 120))
    dds = facemaker13.encode_dds_dxt1(im)
    check(len(dds) == 87528 and dds[:4] == b"DDS ", "DXT1 DDS 256x512 has exact PES 2013 size")
    back = Image.open(io.BytesIO(dds)).convert("RGB")
    r, g, b = back.getpixel((128, 256))
    check(back.size == (256, 512) and abs(r - 200) < 12 and abs(g - 150) < 12 and abs(b - 120) < 12,
          "DXT1 DDS decodes back to expected RGB")

    # 3. blend_skin produces valid uint8 RGB
    n = np.full((8, 8, 3), [180, 140, 120], np.uint8)
    p = np.full((8, 8, 3), [210, 160, 130], np.float32)
    out = facemaker13.blend_skin(n, p, np.full((8, 8), 0.9, np.float32), np.ones((8, 8), np.float32),
                                 np.array([180, 140, 120], np.float32), np.array([210, 160, 130], np.float32),
                                 facemaker13.FaceColour(match=50, softness=20, brightness=5, warmth=5))
    check(out.shape == (8, 8, 3) and out.dtype == np.uint8, "blend_skin output valid")

    # 4. gdb13.set_face backs up, comments out old entry, and appends new entry
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "GDB", "faces"))
        mp = os.path.join(d, "GDB", "faces", "map.txt")
        open(mp, "w", encoding="utf-8").write('7511, "old/face.bin", "old/hair.bin"\n')
        gdb13.set_face(d, 7511, r"OTPE\7511_MESSI\face.bin", r"OTPE\7511_MESSI\hair.bin", stamp="test")
        rows = gdb13.read_faces(d)
        check(len(rows) == 1 and rows[0][0] == 7511 and rows[0][1].endswith(os.path.join("OTPE", "7511_MESSI", "face.bin")),
              "gdb13.set_face replaces active entry")
        check(os.path.isfile(mp + ".bak-test") and "#7511," in open(mp, encoding="utf-8").read(),
              "gdb13.set_face keeps backup and comments out previous line")


def daily_updater_test():
    from pes13otpe import daily_sources as ds, daily_updater as du

    # 1. FotMob URL/ID parsing + position normalization (English & Spanish)
    check(ds.parse_fotmob_id("https://www.fotmob.com/teams/6455/overview/palestino") == 6455, "FotMob URL parsed")
    check(ds.parse_fotmob_id("6455") == 6455, "FotMob numeric ID parsed")
    check(ds.norm_pos("POR") == "GK" and ds.norm_pos("DFC") == "CB" and ds.norm_pos("MCD") == "CDM", "Spanish positions normalized")

    # 2. AI prompt + lenient JSON response parsing (with ```json fences and Spanish positions)
    prompt = ds.build_ai_prompt([("-1:101", "CD Palestino", [("Sebastián Pérez", "GK")])])
    check("CD Palestino" in prompt and "pes13-ai-import/1" in prompt, "AI prompt built")
    sample_ai = 'Here is the squad:\n```json\n{"format":"pes13-ai-import/1","clubs":[{"team_id":"-1:101","club":"CD Palestino","squad_complete":true,"formation":"4-2-3-1","captain":"S. Perez","starting_xi":["S. Perez","P2","P3","P4","P5","P6","P7","P8","P9","P10","P11"],"players":[{"name":"S. Perez","position":"POR","shirt":"25","age":34,"height_cm":184,"nationality":"Chile","foot":"Right"},' + ",".join(
        '{"name":"P%d","position":"%s","shirt":%d,"age":24}' % (i, pos, i)
        for i, pos in [(2, "LD"), (3, "DFC"), (4, "DFC"), (5, "LI"), (6, "MCD"), (7, "MC"), (8, "ED"), (9, "MCO"), (10, "EI"), (11, "DC"), (12, "MC")]
    ) + ']}]}\n```'
    parsed = ds.parse_ai_response(sample_ai)
    check(len(parsed) == 1 and len(parsed[0][2].members) == 12 and parsed[0][2].formation == "4-2-3-1", "AI JSON parsed leniently")

    # 3. Plan + apply on synthetic EDIT.bin (transfers, new players, formation, captain, shirt numbers)
    eb = build_edit()
    team = eb.teams[101]
    live = parsed[0][2]
    pl = du.plan_club(eb, team, live, update_bio=True, update_stats=True, update_formation=True, release_missing=True)
    check(len(pl.slots) == 12 and pl.roles == du.FORMATIONS["4-2-3-1"], "Daily Updater plan built with 4-2-3-1 roles")
    summary = du.apply_club(pl, eb_for_nations=eb)
    check("4-2-3-1" in summary and eb.roles(team) == du.FORMATIONS["4-2-3-1"], "Daily Updater applied formation & squad")
    blk = eb.tadr(team) + E.FORM_OFF
    xy = [(eb.data[blk + 4 + 2 * i], eb.data[blk + 5 + 2 * i]) for i in range(10)]
    expected_xy = [(d, x) for _, d, x in du.FORMATION_SPECS["4-2-3-1"][1:]]
    check(xy == expected_xy and 23 in eb.roles(team) and 26 in eb.roles(team) and 22 in eb.roles(team),
          "Daily Updater wrote doc 03 role codes and 10 (depth, across) pitch coordinates")
    sq_pids = [p for p, _ in eb.squad(team) if p]
    check(len(sq_pids) == 12 and eb.takers(team)[6] == pl.captain_slot, "Daily Updater wrote 12 players and captain")

    # Average of last 6 matches aggregation
    base_xi = [("GK1", "GK"), ("RB1", "RB"), ("CB1", "CB"), ("CB2", "CB"), ("LB1", "LB"),
               ("DM1", "CDM"), ("DM2", "CDM"), ("RM1", "RM"), ("AM1", "CAM"), ("LM1", "LM"), ("ST1", "ST")]
    rot_xi = [("GK1", "GK"), ("YouthRB", "RB"), ("CB1", "CB"), ("CB2", "CB"), ("LB1", "LB"),
              ("DM1", "CDM"), ("DM2", "CDM"), ("RM1", "RM"), ("AM1", "CAM"), ("LM1", "LM"), ("YouthST", "ST")]
    matches = [{"formation": "4-2-3-1", "starters": base_xi, "captain": "CB1", "subs": ["SubGK", "SubFW"]}] * 5 + [
        {"formation": "3-4-2-1", "starters": rot_xi, "captain": "GK1", "subs": ["SubGK"]}
    ]
    fmt, xi, cap, st_map, sub_map = ds._build_avg_lineup(matches, [])
    xi_names = [n for n, _ in xi]
    check(fmt == "4-2-3-1" and cap == "CB1" and "RB1" in xi_names and "ST1" in xi_names and "YouthST" not in xi_names and st_map["gk1"] == 6 and sub_map["subgk"] == 6,
          "Daily Updater avg6 lineup picks most-used formation, captain, regular starters and matchday subs")

    # Balanced bench selection: backup GK in slot 12, max 3 GKs, balanced youth DEF/MID/FWD (never 4 GKs & 0 FWDs)
    st_list = [ds.LivePlayer(f"S{i}", p) for i, p in enumerate(["GK","RB","CB","CB","LB","CDM","CDM","RM","CAM","LM","ST"])]
    rem_list = (
        [ds.LivePlayer(f"GK{i}", "GK", age=18+i, shirt=12+i) for i in range(4)] +
        [ds.LivePlayer(f"DF{i}", "CB", age=18+i, shirt=20+i) for i in range(6)] +
        [ds.LivePlayer(f"MD{i}", "CM", age=18+i, shirt=30+i) for i in range(6)] +
        [ds.LivePlayer(f"FW{i}", "ST", age=18+i, shirt=40+i) for i in range(6)]
    )
    rem_list[0].bench_apps = 6  # Backup GK
    b_sel = du._select_balanced_bench(rem_list, st_list, 12)
    b_lines = [du._pos_line(m.position) for m in b_sel]
    check(b_sel[0].name == "GK0" and b_lines.count("GK") <= 2 and b_lines.count("DEF") >= 2 and b_lines.count("MID") >= 2 and b_lines.count("FWD") >= 2,
          "Daily Updater balanced bench puts backup GK first, caps GKs, and balances youth DEF/MID/FWD")

    # Calibrated PES 2013 abilities (no more 64 -> 45 OVR collapse for South American / veteran players)
    vet = ds.LivePlayer(name="Joe Abrigo", position="CAM", transfer_value=150_000, age=31)
    ab_cam = du._build_abilities("CAM", du._estimate_ovr(vet, club_key_avg=76, median_value=180_000))
    check(ab_cam[0] >= 74 and ab_cam[10] >= 74 and ab_cam[22] >= 74 and ab_cam[5] == 1 and ab_cam[16] == 0 and ab_cam[23] == 3,
          "Daily Updater CAM abilities keep real PES 2013 key stats (Attack, Short pass, Technique >= 74)")
    ovr_amf = du.pes_overall(ab_cam, 9, can_play=True)
    ovr_oop = du.pes_overall(ab_cam, 2, can_play=False)
    check(68 <= ovr_amf <= 82 and ovr_oop < ovr_amf - 15 and all(s.ovr > 0 for s in pl.slots),
          "Daily Updater computes PES 2013 positional OVR preview for starters and bench")
    youth = ds.LivePlayer(name="Youth GK", position="GK", age=18, transfer_value=0, rating=0.0, starts=0)
    ovr_youth = du.pes_overall(du._build_abilities("GK", du._estimate_ovr(youth, club_key_avg=76, median_value=200_000)), 0, True)
    check(52 <= ovr_youth <= 63 and ovr_youth < ovr_amf - 8,
          "Daily Updater gives unrated 18yo youth reserves realistic ~56-62 OVR below first-team starters")

    # Transfermarkt secondary source URL & currency/position parsers + unified stat specialization
    check(ds.parse_tm_url("https://www.transfermarkt.com/cd-palestino/kader/verein/6536/plus/1") == ("cd-palestino", 6536),
          "Transfermarkt club URL parsed")
    check(ds.parse_tm_url("tm:deportes-recoleta:61808") == ("deportes-recoleta", 61808),
          "Transfermarkt shorthand parsed")
    check(ds._parse_eur_value("€1.50m") == 1_500_000 and ds._parse_eur_value("€250k") == 250_000,
          "Transfermarkt market values parsed to EUR")
    tall_scorer = ds.LivePlayer(name="Tall ST", position="ST", height_cm=191, goals=12, assists=1, minutes=1200)
    short_play = ds.LivePlayer(name="Short AM", position="CAM", height_cm=169, goals=2, assists=8, minutes=1200)
    ab_t = du._build_abilities("ST", 76, member=tall_scorer, is_captain=True)
    ab_s = du._build_abilities("CAM", 76, member=short_play)
    check(ab_t[19] > ab_s[19] and ab_t[14] > ab_s[14] and ab_s[10] > ab_t[10] and ab_s[7] > ab_t[7],
          "Unified ability builder differentiates height, goals, assists and captaincy for both FotMob and Transfermarkt")


def kitphoto_test():
    from PIL import Image, ImageDraw
    from pes13otpe import kitphoto, kit13

    photo = Image.new("RGB", (400, 440), (245, 245, 245))
    d = ImageDraw.Draw(photo)
    d.polygon([(95, 80), (25, 175), (72, 215), (118, 145)], fill=(210, 30, 35))
    d.polygon([(305, 80), (375, 175), (328, 215), (282, 145)], fill=(210, 30, 35))
    d.rectangle([100, 64, 300, 390], fill=(255, 255, 255))
    for x in range(100, 300, 34):
        d.rectangle([x, 64, min(x + 17, 300), 390], fill=(210, 30, 35))
    d.ellipse([162, 42, 238, 96], fill=(245, 245, 245), outline=(25, 25, 25), width=10)
    d.rectangle([130, 175, 270, 220], fill=(25, 35, 110))

    kit, info = kitphoto.photo_to_kit(photo, use_rembg=False)
    check(kit.size == (kit13.W, kit13.H) and kit.mode == "RGBA", "kitphoto produces 1024x512 RGBA texture")
    check(info["collar"][0] < 60 and info["primary"][0] > 180, "kitphoto detects collar and primary shirt colours")
    # Back centre should be sponsor-free (no blue sponsor leaked onto back centre x=493, y=130)
    r, g, b, _ = kit.getpixel((kit13.BACK_CENTRE_X, 130))
    check(not (b > 90 and r < 50), "kitphoto keeps back centre clean without front sponsor")

    teams = [(2293, "Cobreloa"), (2297, "Curicó Unido"), (2353, "Santiago Wanderers"), (2354, "Unión Española")]
    check(kitphoto.match_team("Cobreloa_home", teams)[0] == 2293, "kitphoto matches home team filename")
    check(kitphoto.match_team("Union Espanola 2026 visita", teams)[0] == 2354, "kitphoto matches accented team name")
    check(kitphoto.detect_slot("Wanderers_arquero.webp") == "ga", "kitphoto detects goalkeeper slot")
    check(kitphoto.detect_slot("Cobreloa_visita.png") == "pb", "kitphoto detects away slot")


def commentary_test():
    import math
    import numpy as np
    from pes13otpe import commentary13 as c13

    # 1. Pure-Python CRI ADX encode <-> decode round-trip on a 24 kHz sine wave
    sr = 24000
    t = np.arange(sr // 4) / float(sr)
    tone = (np.sin(2.0 * math.pi * 440.0 * t) * 18000.0).astype(np.int16)
    adx = c13.encode_pcm_to_adx(tone, sr)
    sr2, ch2, ns2, dur2 = c13.adx_info(adx)
    check(sr2 == sr and ch2 == 1 and ns2 == tone.size and abs(dur2 - 0.25) < 0.01,
          "CRI ADX encoder writes valid 24 kHz mono header")
    wav = c13.decode_adx_to_wav(adx)
    adx2 = c13.encode_wav_to_adx(wav, target_rate=sr)
    _, _, pcm2 = c13.decode_adx_pcm(adx2)
    corr = float(np.corrcoef(tone[:4000], pcm2[:4000])[0, 1])
    check(corr > 0.99, "CRI ADX <-> WAV round-trip preserves waveform (corr=%.4f)" % corr)

    # 2. EDIT.bin offset 112 Callname ID read/write
    eb_c = build_edit()
    pid = next(iter(eb_c.pidx))
    c13.set_player_callname(eb_c, pid, 7511)
    check(c13.get_player_callname(eb_c, pid) == 7511, "EDIT.bin player callname ID (offset 112) read/write")

    # 3. Synthetic dt0f #3012 player callname & #3032 team callname parsers
    item0_p = struct.pack("<III", 1, 7511, 0)
    rec_p = struct.pack("<I6I", 7511, 4895, 0, 0, 7861, 0, 0) + b"MESSI".ljust(60, b"\x00")
    item1_p = struct.pack("<I", 1) + rec_p
    item2_p = struct.pack("<28I", *([0] * 27 + [0xFFFFFFFF]))
    c_p = afs.Container.__new__(afs.Container)
    c_p.items = [(None, item0_p), (None, item1_p), (None, item2_p)]
    c_p.named = False
    raw_p = afs.pack_entry(c_p.build(), True)
    pcs = c13.parse_player_callnames(raw_p)
    check(len(pcs) == 1 and pcs[0].callname_id == 7511 and pcs[0].name == "MESSI" and pcs[0].pass_adx == 4895 and pcs[0].shot_adx == 7861,
          "dt0f player callname table parsed (Pass + Shot ADX)")

    rec_t = struct.pack("<15I", 5, 1, 1363, 1, 271, *([0] * 10))
    c_t = afs.Container.__new__(afs.Container)
    c_t.items = [(None, struct.pack("<I", 1) + rec_t)]
    c_t.named = False
    tcs = c13.parse_team_callnames(afs.pack_entry(c_t.build(), True))
    check(len(tcs) == 1 and tcs[0].team_id == 5 and tcs[0].clips == [1, 1363, 271],
          "dt0f team callname table parsed (unique variants)")


if __name__ == "__main__":
    crypt_tests()
    eb = build_edit()
    check(len(eb.squad_teams()) == 3, "3 teams with squads")
    steal_test(eb)
    save_test(eb)
    assets_test(eb)
    pack_test()
    gamefiles_test()
    emblem_patch_test()
    libertadores_test()
    extract_team_test(eb)
    from pes13otpe import kit13
    k = kit13.uv_test_kit()
    check(k.mode == "P" and k.size == (1024, 512), "UV test kit is 1024x512 8-bit")
    kitmaker_test()
    kitphoto_test()
    league_test()
    pesleague_test()
    faces_and_facemaker_test()
    daily_updater_test()
    commentary_test()
    print("ALL OK")
