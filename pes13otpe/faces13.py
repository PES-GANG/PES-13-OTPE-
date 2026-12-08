"""PES 2013 face / hair .bin (kitserver GDB\\faces, same container as the game's own): read and draw.

WESYS container: KTMDL model (near), KTMDL model (far), WE00 holding a DDS colour texture, and in many of the
game's faces a fourth item, a relief texture (not drawn)
(pes-2013-conocimietnos doc 28). Models are triangle strips; position is float3 at 0, the first UV has usage 0x16.
"""

import io
import os
import struct
import zlib

import numpy as np
from PIL import Image

from . import afs


class FaceError(ValueError):
    pass


def model_meshes(b):
    """KTMDL -> [(positions N x 3, uv N x 2, triangles T x 3)]."""
    if b[:5] != b"KTMDL":
        raise FaceError("not a KTMDL model")
    n, table = struct.unpack_from("<II", b, 0x30)
    out = []
    for k in range(n // 2):
        v = table + 64 * k                  # vertex buffer record, then its index buffer record
        i = v + 32
        off, count = struct.unpack_from("<II", b, v)
        stride, elements = b[v + 9], b[v + 10]
        decl = v + struct.unpack_from("<I", b, v + 12)[0]
        uv_at = [b[decl + 4 * e + 1] for e in range(elements) if b[decl + 4 * e + 3] == 0x16]
        raw = np.frombuffer(b, np.uint8, count * stride, v + off).reshape(count, stride)
        pos = raw[:, :12].copy().view("<f4").astype(np.float32)
        uv = (raw[:, uv_at[0]:uv_at[0] + 8].copy().view("<f4").astype(np.float32) if uv_at
              else np.zeros((count, 2), np.float32))
        ioff, icount = struct.unpack_from("<II", b, i)
        s = np.frombuffer(b, "<u2", icount, i + ioff).astype(np.int32)
        if len(s) < 3:
            continue
        tri = np.stack([s[:-2], s[1:-1], s[2:]], 1)
        tri = tri[(tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])]
        out.append((pos, uv, tri))
    return out


def load(data):
    """Face or hair .bin bytes -> (near model's meshes, RGBA texture)."""
    try:
        items = afs.Container(afs.unpack_entry(data)[0]).items
        tex = items[2][1]
        if len(items) < 3 or tex[:4] != b"WE00" or tex[16:20] != b"DDS ":
            raise FaceError("not a PES 2013 face/hair file")
        meshes = model_meshes(items[0][1])
        if struct.unpack_from("<I", items[0][1], 0x18)[0] == FACE_BONES:
            # the small layer in front of the eyes has its own material: drawn with the skin it hides them
            meshes = [m for m in meshes
                      if not (len(m[0]) < 100 and m[1][:, 0].min() > 0.55 and m[1][:, 1].max() < 0.2)]
        return meshes, Image.open(io.BytesIO(tex[16:])).convert("RGBA")
    except FaceError:
        raise
    except Exception as e:                          # a damaged or foreign file
        raise FaceError("not a PES 2013 face/hair file (%s)" % e)


FACE_BONES, HAIR_BONES = 29, 3        # seen in kitserver's example face and hair
INDEX = "OTPE-faces-index.txt"
# dt0c.img holds 2000 faces (131-2130) and 2000 hairs (4206-6205): face/hair id n of the EDIT.bin is the n-th
FACE_FIRST, HAIR_FIRST, PAIRS = 131, 4206, 2000


def paired_hair(img, n):
    """The hair entry that goes with a face entry of the game, or None."""
    if img == "dt0c.img" and FACE_FIRST <= n < FACE_FIRST + PAIRS:
        return n - FACE_FIRST + HAIR_FIRST
    return None


def _peek(raw):
    """First bytes of an entry -> (kind, items, bones) when its first item is a KTMDL model, else None."""
    try:
        if raw[3:8] == b"WESYS":
            raw = zlib.decompressobj().decompress(raw[16:], 512) if raw[2] == 1 else raw[16:528]
        items, table, first = struct.unpack_from("<III", raw, 0)
        if table != 8 or not 0 < items <= 16 or raw[first:first + 5] != b"KTMDL":
            return None
        bones = struct.unpack_from("<I", raw, first + 0x18)[0]
    except (zlib.error, struct.error):
        return None
    kind = "face" if bones == FACE_BONES else "hair" if bones == HAIR_BONES else "model"
    return kind, items, bones


def scan(game, progress=None):
    """Every model entry of the game's img\\*.img -> [(img, entry, kind, items, bones)], also saved in the game
    folder. progress(done, total) returns False to stop."""
    from . import gamefiles

    folder = os.path.join(game, "img")
    tables = []
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(".img"):
            try:
                with open(os.path.join(folder, name), "rb") as f:
                    tables.append((name, gamefiles._toc(f)[1]))
            except (OSError, ValueError, struct.error):
                continue
    total, done, found = sum(len(t) for _, t in tables), 0, []
    for name, table in tables:
        with open(os.path.join(folder, name), "rb") as f:
            for n, (off, size) in enumerate(table):
                done += 1
                if progress and done % 200 == 0 and progress(done, total) is False:
                    return found
                if size < 256:
                    continue
                f.seek(off)
                got = _peek(f.read(min(size, 4096)))
                if got:
                    found.append((name, n) + got)
    with open(os.path.join(game, INDEX), "w", encoding="utf-8") as f:
        f.write("# img, entry, kind, items, bones\n")
        f.writelines("%s,%d,%s,%d,%d\n" % row for row in found)
    return found


def read_index(game):
    out = []
    try:
        with open(os.path.join(game, INDEX), encoding="utf-8") as f:
            for ln in f:
                p = ln.strip().split(",")
                if len(p) == 5 and not ln.startswith("#"):
                    out.append((p[0], int(p[1]), p[2], int(p[3]), int(p[4])))
    except (OSError, ValueError):
        return []
    return out


def _eye(u, v):
    """A plain brown eye: the eye meshes centre their texture at (-0.5, 0.5); 1 unit of UV is about 4 cm."""
    r = np.hypot(u + 0.5, v - 0.5)
    colour = np.empty((len(r), 4), np.uint8)
    colour[:] = (188, 172, 166, 255)                       # white of the eye
    colour[r < 0.155] = (46, 30, 22, 255)                  # rim of the iris
    colour[r < 0.135] = (88, 57, 36, 255)                  # iris
    colour[r < 0.062] = (14, 10, 9, 255)                   # pupil
    colour[np.hypot(u + 0.55, v - 0.45) < 0.028] = (225, 225, 225, 255)
    return colour


def player_faces(eb):
    """{face id: (player name, hair id)} of the players with a face of their own in the EDIT.bin: face id n is
    dt0c.img entry FACE_FIRST + n - 1. Id 1 is shared by hundreds of players (no face of their own)."""
    out = {}
    for pid in range(1, 70000):
        try:
            a = eb.padr(pid)
            name = eb.player_name(pid)
        except Exception:                                  # an id the EDIT.bin does not have
            continue
        hair, face = struct.unpack_from("<HH", eb.data, a + 168)
        if name and face >> 11 == 0 and 1 < face <= PAIRS:
            h = hair & 0x7FF
            out.setdefault(face, (name, h if hair >> 11 == 0 and 0 < h <= PAIRS else None))
    return out


def render(parts, yaw=0.0, size=420, background=(60, 64, 72)):
    """parts = [(meshes, texture)] (face, hair) -> RGB picture seen from `yaw` degrees."""
    img = np.empty((size, size, 3), np.uint8)
    img[:] = background
    depth = np.full((size, size), -1e9, np.float32)
    a = np.radians(yaw)
    rot = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]], np.float32)
    scale = size / 0.30
    for meshes, texture in parts:
        t = np.asarray(texture)
        th, tw = t.shape[:2]
        for pos, uv, tri in meshes:
            eyes = uv[:, 0].max() < 0                # the eyes use the game's shared eye texture: drawn here
            p = pos @ rot.T
            x = size / 2 + p[:, 0] * scale
            y = size / 2 - (p[:, 1] - 0.035) * scale
            z = p[:, 2]
            for tr in tri:
                tx, ty = x[tr], y[tr]
                x0, x1 = max(int(tx.min()), 0), min(int(tx.max()) + 2, size)
                y0, y1 = max(int(ty.min()), 0), min(int(ty.max()) + 2, size)
                d = (ty[1] - ty[2]) * (tx[0] - tx[2]) + (tx[2] - tx[1]) * (ty[0] - ty[2])
                if x1 <= x0 or y1 <= y0 or abs(d) < 1e-6:
                    continue
                gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
                w0 = ((ty[1] - ty[2]) * (gx - tx[2]) + (tx[2] - tx[1]) * (gy - ty[2])) / d
                w1 = ((ty[2] - ty[0]) * (gx - tx[2]) + (tx[0] - tx[2]) * (gy - ty[2])) / d
                w2 = 1 - w0 - w1
                zz = w0 * z[tr[0]] + w1 * z[tr[1]] + w2 * z[tr[2]]
                zb = depth[y0:y1, x0:x1]
                m = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4) & (zz > zb)
                if not m.any():
                    continue
                u = w0[m] * uv[tr[0], 0] + w1[m] * uv[tr[1], 0] + w2[m] * uv[tr[2], 0]
                v = w0[m] * uv[tr[0], 1] + w1[m] * uv[tr[1], 1] + w2[m] * uv[tr[2], 1]
                if eyes:
                    colour = _eye(u, v)
                else:
                    colour = t[(v * th).astype(int) % th, (u * tw).astype(int) % tw]
                keep = colour[:, 3] > 100
                rows, cols = np.nonzero(m)
                rows, cols = rows[keep] + y0, cols[keep] + x0
                img[rows, cols] = colour[keep, :3]
                depth[rows, cols] = zz[m][keep]
    return Image.fromarray(img)
