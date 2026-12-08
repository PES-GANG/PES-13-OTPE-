"""Kitserver 13 GDB: faces and hair by player id (GDB/faces/map.txt, doc 08 of pes-2013-conocimietnos)."""

import os
import re

_LINE = re.compile(r"^\s*(0x[0-9a-fA-F]+|\d+)\s*,")


def faces_map(gdb):
    """gdb: the kitserver GDB folder (or the game / kitserver folder: GDB is looked for inside)."""
    for p in (os.path.join(gdb, "faces", "map.txt"), os.path.join(gdb, "GDB", "faces", "map.txt"),
              os.path.join(gdb, "kitserver", "GDB", "faces", "map.txt")):
        if os.path.isfile(p):
            return p
    return None


def read_faces(gdb):
    """[(player id, face path or "", hair path or "")] of faces/map.txt, paths absolute."""
    path = faces_map(gdb)
    if path is None:
        return []
    base, out = os.path.dirname(path), []
    with open(path, "rb") as f:
        text = f.read().decode("utf-8-sig", "replace")
    for ln in text.splitlines():
        if not _LINE.match(ln):
            continue
        fields, quoted, cur = [], False, ""
        for ch in ln:
            if ch == '"':
                quoted = not quoted
            elif ch == "#" and not quoted:
                break
            elif ch == "," and not quoted:
                fields.append(cur.strip())
                cur = ""
            else:
                cur += ch
        fields = (fields + [cur.strip(), "", ""])[:3]
        files = [os.path.join(base, *x.replace("\\", "/").split("/")) if x else "" for x in fields[1:]]
        out.append((int(fields[0], 0), files[0], files[1]))
    return out


def comment_faces(gdb, ids, stamp):
    """Comments out (never deletes) the lines of these player ids; keeps encoding/BOM; backup first."""
    path = faces_map(gdb)
    if path is None:
        return 0
    ids = set(ids)
    raw = open(path, "rb").read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw[3:].decode("utf-8", "replace") if bom else raw.decode("utf-8", "replace")
    out, n = [], 0
    for ln in text.splitlines(True):
        m = _LINE.match(ln)
        if m and int(m.group(1), 0) in ids:
            end = "\r\n" if ln.endswith("\r\n") else "\n" if ln.endswith("\n") else ""
            ln = "#" + ln.rstrip("\r\n") + "   # replaced by PES 13 OTPE " + stamp + end
            n += 1
        out.append(ln)
    if n:
        with open(path + ".bak-" + stamp, "wb") as f:
            f.write(raw)
        data = "".join(out).encode("utf-8")
        with open(path, "wb") as f:
            f.write((b"\xef\xbb\xbf" if bom else b"") + data)
    return n
