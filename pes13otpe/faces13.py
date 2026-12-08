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


def _compute_normals(pos, tri):
    """Smooth welded outward vertex normals for a triangle mesh."""
    _, weld = np.unique(np.round(pos, 5), axis=0, return_inverse=True)
    nrm = np.zeros((int(weld.max()) + 1, 3), np.float32)
    t = pos[tri]
    area = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    for c in tri.T:
        np.add.at(nrm, weld[c], area)
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-8)
    out = nrm[weld]
    # Ensure normals point outward from the mesh centroid (handles CW vs CCW strip polarity)
    radial = pos - pos.mean(axis=0, keepdims=True)
    if float(np.sum(out * radial)) < 0.0:
        out = -out
    return out


def model_meshes(b):
    """KTMDL -> [(positions N x 3, uv N x 2, triangles T x 3, normals N x 3)]."""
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
        nrm_at = [b[decl + 4 * e + 1] for e in range(elements) if b[decl + 4 * e + 3] == 0x12 and b[decl + 4 * e + 2] == 2]
        raw = np.frombuffer(b, np.uint8, count * stride, v + off).reshape(count, stride)
        pos = raw[:, :12].copy().view("<f4").astype(np.float32)
        uv = (raw[:, uv_at[0]:uv_at[0] + 8].copy().view("<f4").astype(np.float32) if uv_at
              else np.zeros((count, 2), np.float32))
        ioff, icount = struct.unpack_from("<II", b, i)
        s = np.frombuffer(b, "<u2", icount, i + ioff).astype(np.int32)
        if len(s) < 3:
            continue
        tri = np.stack([s[:-2], s[1:-1], s[2:]], 1)
        # Triangle strips alternate winding on every odd triangle: swap (v1, v2) so all normals point outward
        tri[1::2, 1:] = tri[1::2, :0:-1]
        tri = tri[(tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])]
        if len(tri) == 0:
            continue
        if nrm_at and nrm_at[0] + 12 <= stride:
            nrm = raw[:, nrm_at[0]:nrm_at[0] + 12].copy().view("<f4").astype(np.float32)
            lens = np.linalg.norm(nrm, axis=1, keepdims=True)
            nrm = np.where(lens > 1e-6, nrm / np.maximum(lens, 1e-6), _compute_normals(pos, tri))
        else:
            nrm = _compute_normals(pos, tri)
        out.append((pos, uv, tri, nrm))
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
# dt0c.img holds 2000 faces (131-2130) and 2000 hairs (4206-6205): face/hair id n (2..2000) is the n-th.
# dt0f.img (Data Pack 6.0) holds 2 extra faces (156-157) and 2 extra hairs (1436-1437) for ids 2001-2002.
# dt0d.img holds 400 standard Edit Mode hairs (165-564, byte 167 bit 6 == 0) and 200 paired extra faces/hairs (2642-2841 / 2842-3041).
FACE_FIRST, HAIR_FIRST, PAIRS = 131, 4206, 2000
DLC_FACE_FIRST, DLC_HAIR_FIRST, DLC_PAIRS = 156, 1436, 2
STD_HAIR_FIRST, STD_HAIRS = 165, 400
EXTRA_FACE_FIRST, EXTRA_HAIR_FIRST, EXTRA_PAIRS = 2642, 2842, 200


def paired_hair(img, n):
    """The hair entry in the same .img that goes with a face entry of the game, or None."""
    if img == "dt0c.img" and FACE_FIRST <= n < FACE_FIRST + PAIRS:
        return n - FACE_FIRST + HAIR_FIRST
    if img == "dt0f.img" and DLC_FACE_FIRST <= n < DLC_FACE_FIRST + DLC_PAIRS:
        return n - DLC_FACE_FIRST + DLC_HAIR_FIRST
    if img == "dt0d.img" and EXTRA_FACE_FIRST <= n < EXTRA_FACE_FIRST + EXTRA_PAIRS:
        return n - EXTRA_FACE_FIRST + EXTRA_HAIR_FIRST
    return None


def face_entry_for_id(fid):
    """Preset face id (2..2002) -> (img_name, entry_index) or None."""
    if 1 < fid <= PAIRS:
        return "dt0c.img", FACE_FIRST + fid - 1
    if PAIRS < fid <= PAIRS + DLC_PAIRS:
        return "dt0f.img", DLC_FACE_FIRST + (fid - PAIRS - 1)
    return None


def hair_entry_for_id(hid, preset=True):
    """Hair id -> (img_name, entry_index) or None. preset=True for special hair (byte 167 bit 6 == 1)."""
    if preset:
        if 1 < hid <= PAIRS:
            return "dt0c.img", HAIR_FIRST + hid - 1
        if PAIRS < hid <= PAIRS + DLC_PAIRS:
            return "dt0f.img", DLC_HAIR_FIRST + (hid - PAIRS - 1)
    else:
        if 1 <= hid <= STD_HAIRS:
            return "dt0d.img", STD_HAIR_FIRST + hid - 1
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
    """Natural shaded eye texture: the eye meshes centre their texture at (-0.5, 0.5)."""
    du, dv = u + 0.5, v - 0.5
    r = np.hypot(du, dv)
    colour = np.empty((len(r), 4), np.float32)
    # Soft sclera with subtle radial shading & upper-lid shadow
    sclera_shade = np.clip(1.0 - 0.18 * (r / 0.45) ** 2 - np.clip(-dv * 0.55, 0.0, 0.25), 0.70, 1.0)
    colour[:, 0] = 224.0 * sclera_shade
    colour[:, 1] = 212.0 * sclera_shade
    colour[:, 2] = 205.0 * sclera_shade
    colour[:, 3] = 255.0
    # Limbal ring
    limbal = r < 0.162
    colour[limbal, :3] = (38.0, 26.0, 20.0)
    # Iris with subtle radial gradient
    iris = r < 0.142
    if iris.any():
        t_ir = np.clip((r[iris] - 0.06) / 0.082, 0.0, 1.0)
        colour[iris, 0] = 112.0 - 38.0 * t_ir
        colour[iris, 1] = 74.0 - 28.0 * t_ir
        colour[iris, 2] = 46.0 - 18.0 * t_ir
    # Pupil
    colour[r < 0.062, :3] = (14.0, 11.0, 10.0)
    # Primary + secondary specular catchlights
    hi1 = np.exp(-((du + 0.045) ** 2 + (dv + 0.048) ** 2) / (2.0 * 0.022 ** 2))
    hi2 = 0.45 * np.exp(-((du - 0.055) ** 2 + (dv - 0.052) ** 2) / (2.0 * 0.014 ** 2))
    hi = np.clip(hi1 + hi2, 0.0, 1.0)[:, None]
    colour[:, :3] = colour[:, :3] * (1.0 - hi) + 250.0 * hi
    return np.clip(colour, 0, 255).astype(np.uint8)


def _scan_player_buf(buf, face_owners, hair_owners, player_names):
    """Scan a packed 228-byte PES 2013 player table (EDIT.bin or dt04/dt0f) for preset face/hair owners.
    Byte 168: u16 hair (bits 0-10 = id), u16 face (bits 0-10 = id). Bits 12-15 are unrelated signed appearance
    sliders (-7..+7). Byte 218 bit 5 == 1 marks a preset face; byte 167 bit 6 == 1 marks a preset hair."""
    n = len(buf) // 228
    for i in range(n):
        a = i * 228
        pid = struct.unpack_from("<I", buf, a)[0]
        if pid == 0:
            continue
        name = buf[a + 50:a + 96].split(b"\0", 1)[0].decode("utf-8", "replace").strip()
        if not name:
            continue
        player_names.setdefault(pid, name)
        hair_raw, face_raw = struct.unpack_from("<HH", buf, a + 168)
        hid, fid = hair_raw & 0x7FF, face_raw & 0x7FF
        preset_hair = bool((buf[a + 167] >> 6) & 1)
        fref = face_entry_for_id(fid)
        if fref:
            href = hair_entry_for_id(hid, preset_hair)
            face_owners.setdefault(fref, (name, href, pid))
        if preset_hair:
            href = hair_entry_for_id(hid, True)
            if href:
                hair_owners.setdefault(href, (name, pid))


def all_face_owners(eb=None, game=None):
    """Build complete face/hair owner maps from EDIT.bin + game databases (dt0f.img / dt04.img).
    Returns (face_owners, hair_owners, player_names):
      face_owners: {(img, entry): (player_name, (hair_img, hair_entry) or None, pid)}
      hair_owners: {(img, entry): (player_name, pid)}
      player_names: {pid: player_name}
    """
    from . import editbin

    face_owners, hair_owners, player_names = {}, {}, {}
    if eb is not None:
        buf = eb.data[editbin.P_OFF:editbin.P_OFF + editbin.P_N * editbin.P_REC]
        _scan_player_buf(buf, face_owners, hair_owners, player_names)
    if game:
        sources = []
        dlc = afs.find_dlc(game)
        if dlc:
            sources += [(dlc, 1975), (dlc, 1994), (dlc, 1985)]
        dt04 = os.path.join(game, "img", "dt04.img")
        if os.path.isfile(dt04):
            sources += [(dt04, 26), (dt04, 36)]
        for path, entry in sources:
            try:
                raw = afs.unpack_entry(afs.read_img_entry(path, entry))[0]
                items = afs.Container(raw).items
                if items and len(items[0][1]) >= 228:
                    _scan_player_buf(items[0][1], face_owners, hair_owners, player_names)
            except Exception:
                continue
    return face_owners, hair_owners, player_names


def player_faces(eb):
    """{face id: (player name, hair id)} of the players with a face of their own in the EDIT.bin: face id n is
    dt0c.img entry FACE_FIRST + n - 1 (or dt0f.img 156-157 for 2001-2002). Id 1 is shared (build face)."""
    out = {}
    if eb is None:
        return out
    for pid, idx in eb.pidx.items():
        a = eb.padr(pid)
        name = eb.player_name(pid)
        if not name:
            continue
        hair_raw, face_raw = struct.unpack_from("<HH", eb.data, a + 168)
        fid, hid = face_raw & 0x7FF, hair_raw & 0x7FF
        preset_hair = bool((eb.data[a + 167] >> 6) & 1)
        if 1 < fid <= PAIRS + DLC_PAIRS:
            out.setdefault(fid, (name, hid if preset_hair and 1 < hid <= PAIRS + DLC_PAIRS else None))
    return out


def _studio_bg(size, background):
    """Subtle radial studio vignette backdrop."""
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    r2 = ((xx - size * 0.5) / (size * 0.62)) ** 2 + ((yy - size * 0.42) / (size * 0.62)) ** 2
    vig = np.clip(1.18 - 0.42 * r2, 0.62, 1.18)[..., None]
    bg = np.asarray(background, np.float32)[None, None, :] * vig
    return np.clip(bg, 0, 255)


def _bilinear(t, u, v):
    """Vectorized bilinear RGBA texture lookup (wrapped)."""
    th, tw = t.shape[:2]
    fx = (u * tw - 0.5) % tw
    fy = (v * th - 0.5) % th
    x0 = fx.astype(np.int32)
    y0 = fy.astype(np.int32)
    x1 = (x0 + 1) % tw
    y1 = (y0 + 1) % th
    dx = (fx - x0)[:, None]
    dy = (fy - y0)[:, None]
    c00 = t[y0, x0]
    c10 = t[y0, x1]
    c01 = t[y1, x0]
    c11 = t[y1, x1]
    return (1.0 - dy) * ((1.0 - dx) * c00 + dx * c10) + dy * ((1.0 - dx) * c01 + dx * c11)


_GRID_CACHE = {}


def _grid(size):
    """Cached pixel-centre coordinate grids (GX, GY) to avoid per-triangle np.meshgrid allocations."""
    g = _GRID_CACHE.get(size)
    if g is None:
        c = np.arange(size, dtype=np.float32) + 0.5
        gx = np.broadcast_to(c[None, :], (size, size))
        gy = np.broadcast_to(c[:, None], (size, size))
        g = (gx, gy)
        _GRID_CACHE[size] = g
    return g


def _render_core(parts, yaw=0.0, pitch=0.0, zoom=1.0, size=420, background=(52, 58, 68), fast=False):
    """Perspective 3D renderer with smooth Phong/wrap lighting, bilinear textures, and soft alpha-blended hair."""
    img = _studio_bg(size, background)
    depth = np.full((size, size), -1e9, np.float32)
    GX, GY = _grid(size)

    ay, ap = np.radians(yaw), np.radians(pitch)
    cy, sy = np.cos(ay), np.sin(ay)
    cp, sp = np.cos(ap), np.sin(ap)
    rot_y = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]], np.float32)
    rot_x = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]], np.float32)
    rot = rot_x @ rot_y

    cam_z = 0.72
    scale = (size / 0.29) * float(zoom)

    # 3-point studio lights (camera space, +z toward camera)
    l_key = np.array([-0.34, 0.44, 0.83], np.float32)
    l_key /= np.linalg.norm(l_key)
    l_fill = np.array([0.55, 0.14, 0.82], np.float32)
    l_fill /= np.linalg.norm(l_fill)
    h_key = l_key + np.array([0.0, 0.0, 1.0], np.float32)
    h_key /= np.linalg.norm(h_key)

    k_tint = np.array([1.02, 1.00, 0.98], np.float32)
    f_tint = np.array([0.92, 0.96, 1.04], np.float32)
    translucent_tris = []

    def shade(rgb, n):
        nd_k = np.clip((n @ l_key + 0.25) / 1.25, 0.0, 1.0)
        nd_f = np.clip((n @ l_fill + 0.15) / 1.15, 0.0, 1.0)
        nd_v = np.clip(n[:, 2], 0.0, 1.0)
        rim = ((1.0 - nd_v) ** 2.6) * 19.2
        nd_h = np.clip(n @ h_key, 0.0, 1.0)
        spec = (nd_h ** 18.0) * 18.0
        k_col = (0.34 + 0.60 * nd_k)[:, None] * k_tint
        f_col = (0.16 * nd_f)[:, None] * f_tint
        return np.clip(rgb * (k_col + f_col) + (spec + rim)[:, None], 0.0, 255.0)

    for meshes, texture in parts:
        t = np.asarray(texture, np.float32)
        th, tw = t.shape[:2]
        has_soft_alpha = bool((t[:, :, 3] < 245).any())
        for mesh in meshes:
            pos, uv, tri = mesh[0], mesh[1], mesh[2]
            if uv[:, 0].max() < 0:
                continue                             # skip shared-texture eyeball meshes
            nrm = mesh[3] if len(mesh) > 3 else _compute_normals(pos, tri)
            p = pos @ rot.T
            n_rot = nrm @ rot.T
            persp = cam_z / np.maximum(cam_z - p[:, 2], 0.15)
            x = size * 0.5 + p[:, 0] * scale * persp
            y = size * 0.5 - (p[:, 1] - 0.036) * scale * persp
            z = p[:, 2]

            # Vectorized pre-filter: bounding boxes, determinant, and back-face culling for opaque meshes
            tx_all = x[tri]
            ty_all = y[tri]
            d_all = (ty_all[:, 1] - ty_all[:, 2]) * (tx_all[:, 0] - tx_all[:, 2]) + (tx_all[:, 2] - tx_all[:, 1]) * (ty_all[:, 0] - ty_all[:, 2])
            x0_all = np.maximum(tx_all.min(axis=1).astype(np.int32), 0)
            x1_all = np.minimum(tx_all.max(axis=1).astype(np.int32) + 2, size)
            y0_all = np.maximum(ty_all.min(axis=1).astype(np.int32), 0)
            y1_all = np.minimum(ty_all.max(axis=1).astype(np.int32) + 2, size)
            vis_tri = (x1_all > x0_all) & (y1_all > y0_all) & (np.abs(d_all) >= 1e-5)
            if not has_soft_alpha:
                # Cull triangles whose mean vertex normal faces strongly away from camera
                nz_mean = n_rot[tri, 2].mean(axis=1)
                vis_tri &= (nz_mean > -0.25)

            thresh = 120.0 if (has_soft_alpha and fast) else (215.0 if has_soft_alpha else 100.0)
            if fast:
                # Per-vertex lighting factor (Gouraud) for 10+ FPS interactive dragging/sculpting
                nv_all = np.where(n_rot[:, 2:3] < 0, -n_rot, n_rot) if has_soft_alpha else n_rot
                nd_k = np.clip((nv_all @ l_key + 0.25) / 1.25, 0.0, 1.0)
                nd_f = np.clip((nv_all @ l_fill + 0.15) / 1.15, 0.0, 1.0)
                v_mul = (0.34 + 0.60 * nd_k)[:, None] * k_tint + (0.16 * nd_f)[:, None] * f_tint
            for ti in np.nonzero(vis_tri)[0]:
                tr = tri[ti]
                t0, t1, t2 = int(tr[0]), int(tr[1]), int(tr[2])
                x0, x1, y0, y1 = int(x0_all[ti]), int(x1_all[ti]), int(y0_all[ti]), int(y1_all[ti])
                d = float(d_all[ti])
                tx0, tx1, tx2 = float(tx_all[ti, 0]), float(tx_all[ti, 1]), float(tx_all[ti, 2])
                ty0, ty1, ty2 = float(ty_all[ti, 0]), float(ty_all[ti, 1]), float(ty_all[ti, 2])
                if has_soft_alpha and not fast:
                    translucent_tris.append((float(z[tr].mean()), t0, t1, t2, x0, x1, y0, y1, tx0, tx1, tx2, ty0, ty1, ty2, d, z, uv, n_rot, t))
                gx = GX[y0:y1, x0:x1]
                gy = GY[y0:y1, x0:x1]
                inv_d = 1.0 / d
                w0 = ((ty1 - ty2) * (gx - tx2) + (tx2 - tx1) * (gy - ty2)) * inv_d
                w1 = ((ty2 - ty0) * (gx - tx2) + (tx0 - tx2) * (gy - ty2)) * inv_d
                w2 = 1.0 - w0 - w1
                zz = w0 * z[t0] + w1 * z[t1] + w2 * z[t2]
                zb = depth[y0:y1, x0:x1]
                m = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4) & (zz > zb)
                if not m.any():
                    continue
                b0, b1, b2 = w0[m], w1[m], w2[m]
                u = b0 * uv[t0, 0] + b1 * uv[t1, 0] + b2 * uv[t2, 0]
                v = b0 * uv[t0, 1] + b1 * uv[t1, 1] + b2 * uv[t2, 1]
                if fast:
                    colour = t[(v * th).astype(np.int32) % th, (u * tw).astype(np.int32) % tw]
                    keep = colour[:, 3] > thresh
                    if not keep.any():
                        continue
                    mul = b0[keep, None] * v_mul[t0] + b1[keep, None] * v_mul[t1] + b2[keep, None] * v_mul[t2]
                    lit = np.clip(colour[keep, :3] * mul, 0.0, 255.0)
                else:
                    colour = _bilinear(t, u, v)
                    keep = colour[:, 3] > thresh
                    if not keep.any():
                        continue
                    nv = b0[keep, None] * n_rot[t0] + b1[keep, None] * n_rot[t1] + b2[keep, None] * n_rot[t2]
                    nv /= np.maximum(np.linalg.norm(nv, axis=1, keepdims=True), 1e-8)
                    if has_soft_alpha:
                        nv = np.where(nv[:, 2:3] < 0, -nv, nv)
                    lit = shade(colour[keep, :3], nv)
                rows, cols = np.nonzero(m)
                rows, cols = rows[keep] + y0, cols[keep] + x0
                img[rows, cols] = lit
                depth[rows, cols] = zz[m][keep]

    # Pass 2: soft alpha-blended hair fringes (sorted back-to-front; skipped during fast drag)
    if translucent_tris:
        translucent_tris.sort(key=lambda item: item[0])
        for _, t0, t1, t2, x0, x1, y0, y1, tx0, tx1, tx2, ty0, ty1, ty2, d, z, uv, n_rot, t in translucent_tris:
            gx = GX[y0:y1, x0:x1]
            gy = GY[y0:y1, x0:x1]
            inv_d = 1.0 / d
            w0 = ((ty1 - ty2) * (gx - tx2) + (tx2 - tx1) * (gy - ty2)) * inv_d
            w1 = ((ty2 - ty0) * (gx - tx2) + (tx0 - tx2) * (gy - ty2)) * inv_d
            w2 = 1.0 - w0 - w1
            zz = w0 * z[t0] + w1 * z[t1] + w2 * z[t2]
            zb = depth[y0:y1, x0:x1]
            m = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4) & (zz > zb - 0.002)
            if not m.any():
                continue
            b0, b1, b2 = w0[m], w1[m], w2[m]
            u = b0 * uv[t0, 0] + b1 * uv[t1, 0] + b2 * uv[t2, 0]
            v = b0 * uv[t0, 1] + b1 * uv[t1, 1] + b2 * uv[t2, 1]
            colour = _bilinear(t, u, v)
            keep = (colour[:, 3] > 18.0) & (colour[:, 3] <= 215.0)
            if not keep.any():
                continue
            nv = b0[keep, None] * n_rot[t0] + b1[keep, None] * n_rot[t1] + b2[keep, None] * n_rot[t2]
            nv /= np.maximum(np.linalg.norm(nv, axis=1, keepdims=True), 1e-8)
            nv = np.where(nv[:, 2:3] < 0, -nv, nv)
            lit = shade(colour[keep, :3], nv)
            a = (colour[keep, 3] / 255.0)[:, None]
            rows, cols = np.nonzero(m)
            rows, cols = rows[keep] + y0, cols[keep] + x0
            img[rows, cols] = img[rows, cols] * (1.0 - a) + lit * a

    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


def render(parts, yaw=0.0, size=420, background=(52, 58, 68), pitch=0.0, zoom=1.0, supersample=1, fast=False):
    """parts = [(meshes, texture)] (face, hair) -> RGB picture seen from (yaw, pitch) degrees."""
    ss = 1 if fast else max(1, int(supersample))
    im = _render_core(parts, yaw=yaw, pitch=pitch, zoom=zoom, size=size * ss, background=background, fast=fast)
    if ss > 1:
        im = im.resize((size, size), Image.Resampling.LANCZOS)
    return im
