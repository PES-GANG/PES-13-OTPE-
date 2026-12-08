"""PES 2013 AI/Photo Face Generator engine, adapted from AKralani/pes-2021-ai-face-generator.

Takes a portrait photograph and any PES 2013 template face .bin (KTMDL + WE00 DXT1 DDS),
aligns the photograph to the template's 3D head mesh, projects and bakes the photo into the
native 256x512 UV skin atlas with skin-tone matching and edge feathering, encodes a valid
DXT1 DDS with mipmaps, and repacks a ready-to-play PES 2013 WESYS face .bin.
"""

from dataclasses import dataclass, field
import io
import re
import struct

import numpy as np
from PIL import Image, ImageFilter

from . import afs, faces13


LANDMARK_NAMES = (
    "R.Eye Out", "R.Eye In", "L.Eye In", "L.Eye Out",
    "R.Brow Out", "R.Brow In", "L.Brow In", "L.Brow Out",
    "Nose Top", "Nose Tip", "Nose Base",
    "M.Right", "Lip Top", "M.Left", "Lip Bot",
    "Forehead", "Jaw R", "Chin", "Jaw L",
)

# Wireframe guide edges connecting the 19-point face mask on the portrait canvas
MASK_EDGES = (
    (15, 4), (4, 16), (16, 17), (17, 18), (18, 7), (7, 15),     # outer face contour
    (4, 5), (6, 7),                                             # eyebrows
    (0, 1), (2, 3),                                             # eyes
    (8, 9), (9, 10),                                            # nose
    (11, 12), (12, 13), (13, 14), (14, 11),                     # mouth diamond
)

# Outer contour polygon indices (in clockwise order around the face)
CONTOUR_INDICES = (15, 4, 16, 17, 18, 7)


@dataclass(frozen=True)
class FaceColour:
    """Face-tone controls shared by the live preview and the final texture bake
    (from AKralani/pes-2021-ai-face-generator faceapp/face_colour.py)."""
    match: int = 35
    softness: int = 35
    brightness: int = 0
    warmth: int = 0
    target: str | None = None

    @classmethod
    def from_dict(cls, values):
        s = cls(**(values or {}))
        for k, lo, hi in (("match", 0, 100), ("softness", 0, 100), ("brightness", -40, 40), ("warmth", -30, 30)):
            v = getattr(s, k)
            if not isinstance(v, int) or not lo <= v <= hi:
                raise ValueError("Face colour %s must be between %d and %d." % (k, lo, hi))
        if s.target is not None and not re.fullmatch(r"#[a-fA-F0-9]{6}", s.target):
            raise ValueError("Choose a valid #RRGGBB skin tone.")
        return s


def _rgb_to_ycbcr(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = -0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 0.5 * r - 0.418688 * g - 0.081312 * b
    return np.stack([y, cb, cr], axis=-1)


def _ycbcr_to_rgb(ycc):
    y, cb, cr = ycc[..., 0], ycc[..., 1], ycc[..., 2]
    r = y + 1.402 * cr
    g = y - 0.344136 * cb - 0.714136 * cr
    b = y + 1.772 * cb
    return np.stack([r, g, b], axis=-1)


def blend_skin(native, photo, alpha, edge, donor, desired, settings=FaceColour(),
               donor_std=None, desired_std=None):
    """Composite RGB skin texture using YCbCr chroma-balanced skin matching so indoor yellow/blue
    casts never create orange beards or yellow eye rings while keeping crisp likeness in the face interior."""
    match = settings.match / 100.0
    donor_f = np.asarray(donor, np.float32)
    desired_f = np.asarray(desired, np.float32)
    target = donor_f
    if settings.target is not None:
        target = np.frombuffer(bytes.fromhex(settings.target[1:]), dtype=np.uint8).astype(np.float32)

    # Tint uncovered template skin (forehead, ears, neck) gently toward photo tone when match < 1
    automatic = 0.80 * np.clip(desired_f - donor_f, -40.0, 40.0)
    tint = (1.0 - match) * automatic
    distance = np.linalg.norm((native.astype(np.float32) - donor_f) / np.array([105.0, 85.0, 80.0], np.float32), axis=-1)
    base = np.clip(native.astype(np.float32) + np.exp(-(distance ** 2))[..., None] * tint, 0.0, 255.0)

    # YCbCr mean + chroma-spread matching (removes yellow/orange cast while preserving beard & brow contrast)
    p_ycc = _rgb_to_ycbcr(photo.astype(np.float32))
    d_ycc = _rgb_to_ycbcr(desired_f)
    t_ycc = _rgb_to_ycbcr(target)
    if donor_std is not None and desired_std is not None:
        # Dampen excess chroma spread (Cb/Cr) when photo has harsh warm/cool cast
        scale_c = np.clip(donor_std / np.maximum(desired_std, 4.0), 0.55, 1.25)
        scale = np.array([1.0, float(scale_c[1]), float(scale_c[2])], np.float32)
    else:
        scale = np.array([1.0, 0.85, 0.85], np.float32)
    matched_ycc = (p_ycc - d_ycc) * (1.0 + match * (scale - 1.0)) + (d_ycc + match * (t_ycc - d_ycc))
    balanced = np.clip(_ycbcr_to_rgb(matched_ycc), 0.0, 255.0)

    adjustment = settings.brightness + np.array([0.75, 0.0, -0.75], np.float32) * settings.warmth
    colour = np.clip(balanced + adjustment, 0.0, 255.0)
    # Keep full opacity in the interior (edge ~ 1) and feather only along the outer boundary
    soft = settings.softness / 100.0
    feather = np.clip(edge + (1.0 - soft) * (1.0 - edge), 0.0, 1.0)
    opacity = (alpha * feather)[..., None]
    return np.clip(base * (1.0 - opacity) + colour * opacity, 0.0, 255.0).astype(np.uint8)


# ------------------------------------------------------------------ 3D template analysis

def _skin_mesh(meshes):
    """Select the primary skin mesh (non-eye mesh with the most vertices)."""
    cands = [m for m in meshes if m[1][:, 0].max() >= 0]
    if not cands:
        raise faces13.FaceError("No skin mesh found in template face.")
    return max(cands, key=lambda m: len(m[0]))


def template_landmarks(meshes):
    """Extract 19 canonical 3D facial landmarks (meters) from a PES 2013 KTMDL face mesh matching LANDMARK_NAMES."""
    skin_pos = _skin_mesh(meshes)[0]
    eye_meshes = [m for m in meshes if m[1][:, 0].max() < 0]
    if len(eye_meshes) >= 2:
        eye_r_m = min(eye_meshes, key=lambda m: float(m[0][:, 0].mean()))
        eye_l_m = max(eye_meshes, key=lambda m: float(m[0][:, 0].mean()))
        eye_r = eye_r_m[0].mean(axis=0)
        eye_l = eye_l_m[0].mean(axis=0)
        er_w = max(float(np.ptp(eye_r_m[0][:, 0])) * 0.48, 0.011)
        el_w = max(float(np.ptp(eye_l_m[0][:, 0])) * 0.48, 0.011)
    else:
        eye_r = np.array([-0.029, 0.055, 0.094], np.float32)
        eye_l = np.array([0.029, 0.055, 0.094], np.float32)
        er_w = el_w = 0.013

    eye_mid_x = 0.5 * float(eye_r[0] + eye_l[0])
    eye_y = 0.5 * float(eye_r[1] + eye_l[1])
    eye_sep = max(float(eye_l[0] - eye_r[0]), 0.04)

    mid_band = (np.abs(skin_pos[:, 0] - eye_mid_x) < eye_sep * 0.28) & (skin_pos[:, 1] < eye_y) & (skin_pos[:, 1] > eye_y - eye_sep * 1.1)
    if mid_band.any():
        nose_idx = np.nonzero(mid_band)[0][int(np.argmax(skin_pos[mid_band, 2]))]
        nose_tip = skin_pos[nose_idx].copy()
    else:
        nose_tip = np.array([eye_mid_x, eye_y - 0.036, 0.130], np.float32)

    eye_to_nose = max(float(eye_y - nose_tip[1]), 0.025)

    def nearest_front(tx, ty, z_min=0.04):
        front = skin_pos[:, 2] >= z_min
        pts = skin_pos[front] if front.any() else skin_pos
        d = (pts[:, 0] - tx) ** 2 + (pts[:, 1] - ty) ** 2
        return pts[int(np.argmin(d))].copy()

    # Chin first so we can measure exact PES 2013 facial height H = eye_y - chin_y (~0.118 m)
    chin_band = (np.abs(skin_pos[:, 0] - eye_mid_x) < eye_sep * 0.30) & (skin_pos[:, 1] < nose_tip[1] - 0.050) & (skin_pos[:, 2] > 0.045)
    if chin_band.any():
        cand = skin_pos[chin_band]
        chin = cand[int(np.argmax(-cand[:, 1] + 0.35 * cand[:, 2]))].copy()
    else:
        chin = nearest_front(eye_mid_x, eye_y - 0.118, z_min=0.04)
    H = max(float(eye_y - chin[1]), 0.095)

    # Eyes (0..3)
    r_eye_out = np.array([eye_r[0] - er_w, eye_r[1], eye_r[2]], np.float32)
    r_eye_in = np.array([eye_r[0] + er_w, eye_r[1], eye_r[2]], np.float32)
    l_eye_in = np.array([eye_l[0] - el_w, eye_l[1], eye_l[2]], np.float32)
    l_eye_out = np.array([eye_l[0] + el_w, eye_l[1], eye_l[2]], np.float32)

    # Eyebrows (4..7) — measured at y = eye_y + 0.11 * H (~+0.068 m)
    brow_y = eye_y + 0.11 * H
    r_brow_out = nearest_front(eye_r[0] - er_w * 1.35, brow_y, z_min=0.05)
    r_brow_in = nearest_front(eye_r[0] + er_w * 0.95, brow_y - 0.001, z_min=0.06)
    l_brow_in = nearest_front(eye_l[0] - el_w * 0.95, brow_y - 0.001, z_min=0.06)
    l_brow_out = nearest_front(eye_l[0] + el_w * 1.35, brow_y, z_min=0.05)

    # Nose (8..10) — bridge +0.053, tip +0.020, base +0.009
    nose_top = nearest_front(eye_mid_x, eye_y - 0.02 * H, z_min=0.07)
    nose_base = nearest_front(eye_mid_x, eye_y - 0.39 * H, z_min=0.07)

    # Mouth (11..14) — measured at y = eye_y - 0.58 * H (~-0.014 m)
    mouth_y = eye_y - 0.58 * H
    m_right = nearest_front(eye_mid_x - 0.42 * eye_sep, mouth_y, z_min=0.05)
    lip_top = nearest_front(eye_mid_x, eye_y - 0.53 * H, z_min=0.06)
    m_left = nearest_front(eye_mid_x + 0.42 * eye_sep, mouth_y, z_min=0.05)
    lip_bot = nearest_front(eye_mid_x, eye_y - 0.65 * H, z_min=0.06)

    # Contour (15..18): Forehead (~+0.105 m), Jaw R/L (~-0.026 m), Chin (~-0.063 m)
    forehead = nearest_front(eye_mid_x, eye_y + 0.42 * H, z_min=0.05)
    jaw_y = eye_y - 0.68 * H
    jaw_r = nearest_front(eye_mid_x - 1.05 * eye_sep, jaw_y, z_min=0.03)
    jaw_l = nearest_front(eye_mid_x + 1.05 * eye_sep, jaw_y, z_min=0.03)

    return np.stack([
        r_eye_out, r_eye_in, l_eye_in, l_eye_out,
        r_brow_out, r_brow_in, l_brow_in, l_brow_out,
        nose_top, nose_tip, nose_base,
        m_right, lip_top, m_left, lip_bot,
        forehead, jaw_r, chin, jaw_l,
    ], axis=0).astype(np.float32)


def detect_photo_landmarks(pil_img):
    """Estimate the 19 photo landmarks [(x, y) in pixels] for the face mask.
    Uses MediaPipe FaceMesh automatically if installed; otherwise places the 19-point mask
    over the detected skin region in natural human proportions."""
    im = pil_img.convert("RGB")
    w, h = im.size
    arr = np.asarray(im, np.uint8)

    try:
        import mediapipe as mp
        if hasattr(mp, "solutions") and hasattr(mp.solutions, "face_mesh"):
            with mp.solutions.face_mesh.FaceMesh(static_image_mode=True, max_num_faces=1, refine_landmarks=True) as fm:
                res = fm.process(arr)
                if res.multi_face_landmarks:
                    lm = res.multi_face_landmarks[0].landmark
                    def pt(idx):
                        return np.array([lm[idx].x * w, lm[idx].y * h], np.float32)
                    # MediaPipe indices for the 19 points
                    r_eo, r_ei, l_ei, l_eo = pt(33), pt(133), pt(362), pt(263)
                    r_bo, r_bi, l_bi, l_bo = pt(70), pt(107), pt(336), pt(300)
                    mr, ml = pt(61), pt(291)
                    jr, jl = pt(172), pt(397)
                    if r_eo[0] > l_eo[0]:
                        r_eo, r_ei, l_ei, l_eo = l_eo, l_ei, r_ei, r_eo
                        r_bo, r_bi, l_bi, l_bo = l_bo, l_bi, r_bi, r_bo
                        mr, ml = ml, mr
                        jr, jl = jl, jr
                    pts = np.stack([
                        r_eo, r_ei, l_ei, l_eo,
                        r_bo, r_bi, l_bi, l_bo,
                        pt(168), pt(1), pt(2),
                        mr, pt(0), ml, pt(17),
                        pt(10), jr, pt(152), jl,
                    ], axis=0)
                    return pts, True
    except Exception:
        pass

    # Pure-numpy skin-box fallback (YCbCr skin mask)
    r, g, b = arr[:, :, 0].astype(np.float32), arr[:, :, 1].astype(np.float32), arr[:, :, 2].astype(np.float32)
    cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
    skin = (cb >= 77) & (cb <= 127) & (cr >= 133) & (cr <= 173)
    margin_x, margin_y = int(w * 0.10), int(h * 0.05)
    skin[:margin_y, :] = False
    skin[h - margin_y:, :] = False
    skin[:, :margin_x] = False
    skin[:, w - margin_x:] = False
    ys, xs = np.nonzero(skin)
    if len(xs) > (w * h) * 0.015:
        x0, x1 = np.percentile(xs, [12, 88])
        y0, y1 = np.percentile(ys, [8, 92])
        cx = 0.5 * (x0 + x1)
        fw = max(x1 - x0, w * 0.18)
        fh = max(y1 - y0, h * 0.22)
        cy = y0 + fh * 0.46
    else:
        cx, cy = w * 0.5, h * 0.45
        fw, fh = w * 0.42, h * 0.52

    # Natural 19-point proportions around (cx, cy) with width fw and height fh
    pts = np.array([
        [cx - fw * 0.31, cy - fh * 0.05],   # 0 R.Eye Out
        [cx - fw * 0.12, cy - fh * 0.05],   # 1 R.Eye In
        [cx + fw * 0.12, cy - fh * 0.05],   # 2 L.Eye In
        [cx + fw * 0.31, cy - fh * 0.05],   # 3 L.Eye Out
        [cx - fw * 0.35, cy - fh * 0.14],   # 4 R.Brow Out
        [cx - fw * 0.10, cy - fh * 0.15],   # 5 R.Brow In
        [cx + fw * 0.10, cy - fh * 0.15],   # 6 L.Brow In
        [cx + fw * 0.35, cy - fh * 0.14],   # 7 L.Brow Out
        [cx,             cy - fh * 0.06],   # 8 Nose Top
        [cx,             cy + fh * 0.10],   # 9 Nose Tip
        [cx,             cy + fh * 0.16],   # 10 Nose Base
        [cx - fw * 0.18, cy + fh * 0.27],   # 11 M.Right
        [cx,             cy + fh * 0.24],   # 12 Lip Top
        [cx + fw * 0.18, cy + fh * 0.27],   # 13 M.Left
        [cx,             cy + fh * 0.31],   # 14 Lip Bot
        [cx,             cy - fh * 0.36],   # 15 Forehead
        [cx - fw * 0.40, cy + fh * 0.26],   # 16 Jaw R
        [cx,             cy + fh * 0.46],   # 17 Chin
        [cx + fw * 0.40, cy + fh * 0.26],   # 18 Jaw L
    ], np.float32)
    pts[:, 0] = np.clip(pts[:, 0], 4, w - 5)
    pts[:, 1] = np.clip(pts[:, 1], 4, h - 5)
    return pts, False


# ------------------------------------------------------------------ 3D projection & UV baking

def _fit_projection(xyz_lm, photo_lm):
    """Fit a rigid 3D weak-perspective camera (yaw, pitch, roll, uniform scale, 2D translation)
    from 3D template landmarks to 2D photo landmarks.
    Unlike an unconstrained 3D affine matrix (which explodes along Z for near-planar face landmarks),
    an orthonormal 3D rotation is 100% stable for frontal and 3/4 portrait photos."""
    xyz = np.asarray(xyz_lm, np.float64)
    obs = np.asarray(photo_lm, np.float64)
    c3 = xyz.mean(axis=0)
    p3 = xyz - c3

    def rot_mat(yaw, pitch, roll):
        cy, sy = np.cos(yaw), np.sin(yaw)
        cp, sp = np.cos(pitch), np.sin(pitch)
        cr, sr = np.cos(roll), np.sin(roll)
        ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
        rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
        rz = np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]])
        return rz @ rx @ ry

    def fit_st(angles):
        R = rot_mat(*angles)
        q = p3 @ R.T
        # Screen coords: +x right, -y down
        u0 = np.column_stack([q[:, 0], -q[:, 1]])
        cu, co = u0.mean(axis=0), obs.mean(axis=0)
        du, do = u0 - cu, obs - co
        denom = max(float(np.sum(du * du)), 1e-9)
        s = max(float(np.sum(du * do)) / denom, 1.0)
        t = co - s * cu
        err = obs - (s * u0 + t)
        # Weight eyes, nose, mouth higher than outer contour
        if len(obs) == 19:
            w = np.array([2.0, 2.0, 2.0, 2.0, 1.2, 1.2, 1.2, 1.2, 1.6, 2.2, 1.8,
                          1.6, 1.6, 1.6, 1.6, 0.7, 0.8, 0.9, 0.8])[:, None]
        else:
            w = np.ones((len(obs), 1))
        return float(np.sum(w * err * err)), R, s, t

    # Coarse grid search over yaw (-35..+35 deg), pitch (-20..+20 deg), roll (-20..+20 deg)
    best = (1e18, np.eye(3), 1000.0, obs.mean(axis=0))
    best_ang = np.zeros(3)
    for yd in range(-35, 36, 7):
        for pd in range(-20, 21, 10):
            for rd in (-15, -5, 0, 5, 15):
                ang = np.radians([yd, pd, rd])
                res = fit_st(ang)
                if res[0] < best[0]:
                    best = res
                    best_ang = ang

    # Coordinate refinement down to 0.25 degrees
    for step in (np.radians(4.0), np.radians(1.5), np.radians(0.5), np.radians(0.2)):
        improved = True
        while improved:
            improved = False
            for axis_i in range(3):
                for sgn in (-1.0, 1.0):
                    cand = best_ang.copy()
                    cand[axis_i] += sgn * step
                    res = fit_st(cand)
                    if res[0] < best[0]:
                        best = res
                        best_ang = cand
                        improved = True

    _, R, s, t = best
    # Camera viewing direction in model space (+z in camera space -> R[2] in model space)
    axis = R[2].astype(np.float64)
    axis /= max(np.linalg.norm(axis), 1e-9)
    if axis[2] < 0:
        axis = -axis

    # Small damped 2D residual correction (with 19 points, aligns brows/nose/lips/jaw cleanly)
    q_lm = p3 @ R.T
    base_lm = s * np.column_stack([q_lm[:, 0], -q_lm[:, 1]]) + t
    face_px = max(float(np.ptp(obs[:, 0])), 24.0)
    residual = np.clip(obs - base_lm, -face_px * 0.16, face_px * 0.16)
    xn = np.column_stack([q_lm[:, 0], -q_lm[:, 1]]) / max(float(np.ptp(q_lm[:, 0])), 0.04)
    k = len(xn)
    r = np.linalg.norm(xn[:, None, :] - xn[None, :, :], axis=-1)
    A = np.zeros((k + 3, k + 3), np.float64)
    A[:k, :k] = r + np.eye(k) * 0.15
    A[:k, k:k + 2] = xn
    A[:k, k + 2] = 1.0
    A[k:k + 2, :k] = xn.T
    A[k + 2, :k] = 1.0
    rhs = np.zeros((k + 3, 2), np.float64)
    rhs[:k] = residual
    try:
        sol = np.linalg.solve(A, rhs)
        rbf_w, rbf_p = sol[:k], sol[k:]
    except np.linalg.LinAlgError:
        rbf_w, rbf_p = np.zeros((k, 2)), np.zeros((3, 2))
    scale_2d = max(float(np.ptp(q_lm[:, 0])), 0.04)

    def project(pos):
        q = (np.asarray(pos, np.float64) - c3) @ R.T
        base = s * np.column_stack([q[:, 0], -q[:, 1]]) + t
        a2 = np.column_stack([q[:, 0], -q[:, 1]]) / scale_2d
        d = np.linalg.norm(a2[:, None, :] - xn[None, :, :], axis=-1)
        corr = d @ rbf_w + a2 @ rbf_p[:2] + rbf_p[2]
        dist_c = np.linalg.norm(a2, axis=1, keepdims=True)
        gate = np.exp(-0.5 * (dist_c / 1.25) ** 2)
        corr = np.clip(corr, -face_px * 0.18, face_px * 0.18) * gate
        return (base + 0.72 * corr).astype(np.float32), q[:, 2].astype(np.float32)

    return project, axis.astype(np.float32)


def _vertex_normals(pos, tri):
    """Smooth welded vertex normals for a triangle mesh."""
    _, weld = np.unique(np.round(pos, 5), axis=0, return_inverse=True)
    normals = np.zeros((int(weld.max()) + 1, 3), np.float32)
    t = pos[tri]
    area = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    for corner in tri.T:
        np.add.at(normals, weld[corner], area)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-9)
    return normals[weld]


def _fit_shape_warp(xyz_lm, photo_lm):
    """Build a smooth 3D head-shape warp field (thin-plate spline RBF) from photo proportions to the
    PES 2013 KTMDL head, with neck and back-of-head protection (adapted from AKralani registration.py)."""
    xyz = np.asarray(xyz_lm, np.float64)
    obs = np.asarray(photo_lm, np.float64)
    # 2D frontal template coordinates: +x right, +y down (matching image coordinates)
    tpl_2d = np.column_stack([xyz[:, 0], -xyz[:, 1]])
    ca, cb = obs.mean(axis=0), tpl_2d.mean(axis=0)
    a0, b0 = obs - ca, tpl_2d - cb
    u, sv, vt = np.linalg.svd(a0.T @ b0)
    rot = u @ vt
    if np.linalg.det(rot) < 0:
        u[:, -1] *= -1
        rot = u @ vt
    denom = max(float(np.sum(a0 * a0)), 1e-8)
    scale = float(np.sum(sv)) / denom
    aligned = (a0 @ rot) * scale + cb
    delta_2d = aligned - tpl_2d
    delta_3d = np.column_stack([delta_2d[:, 0], -delta_2d[:, 1], np.zeros(len(xyz))])
    # Clamp landmark shifts to +/-6 mm and enforce left/right vertical symmetry on eyes & brows
    # so tiny 2-3 px click differences never twist one eyebrow higher than the other
    delta_3d = np.clip(delta_3d, -0.006, 0.006)
    if len(delta_3d) >= 19:
        for a_i, b_i in ((0, 3), (1, 2), (4, 7), (5, 6), (11, 13), (16, 18)):
            avg_y = 0.5 * (delta_3d[a_i, 1] + delta_3d[b_i, 1])
            delta_3d[a_i, 1] = delta_3d[b_i, 1] = avg_y

    centre = xyz.mean(axis=0)
    face_scale = max(float(np.ptp(xyz[:, 0])), 0.04)
    xn = (xyz - centre) / face_scale
    k = len(xn)
    r = np.linalg.norm(xn[:, None, :] - xn[None, :, :], axis=-1)
    A = np.zeros((k + 4, k + 4), np.float64)
    A[:k, :k] = r + np.eye(k) * 0.08
    A[:k, k:k + 3] = xn
    A[:k, k + 3] = 1.0
    A[k:k + 3, :k] = xn.T
    A[k + 3, :k] = 1.0
    rhs = np.zeros((k + 4, 3), np.float64)
    rhs[:k] = delta_3d
    try:
        sol = np.linalg.solve(A, rhs)
        rbf_w, rbf_p = sol[:k], sol[k:]
    except np.linalg.LinAlgError:
        rbf_w, rbf_p = np.zeros((k, 3)), np.zeros((4, 3))

    chin_y = float(xyz[17, 1]) if len(xyz) >= 18 else float(xyz[-1, 1])
    # Rigged eyelid and lip-seal pivots: keep vertices right on the lips & eyelids locked so PES 2013
    # facial animations never pinch or pucker the mouth in-game (same rule as AKralani registration.py)
    if len(xyz) >= 19:
        pivots = xyz[[0, 1, 2, 3, 11, 12, 13, 14]]
    else:
        pivots = xyz[[0, 1, 3, 4]]

    def warp(pos, strength=1.0):
        p = np.asarray(pos, np.float64)
        if strength <= 0.0:
            return p.astype(np.float32)
        a = (p - centre) / face_scale
        d = np.linalg.norm(a[:, None, :] - xn[None, :, :], axis=-1)
        raw = d @ rbf_w + a @ rbf_p[:3] + rbf_p[3]
        raw = np.clip(raw, -0.007, 0.007)
        neck_gate = np.clip((p[:, 1] - (chin_y - 0.012)) / 0.028, 0.0, 1.0)
        front_gate = np.clip((p[:, 2] - 0.010) / 0.055, 0.0, 1.0)
        piv_dist = np.min(np.linalg.norm(p[:, None, :] - pivots[None, :, :], axis=-1), axis=1)
        piv_gate = np.clip(piv_dist / 0.018, 0.05, 1.0)
        gate = (neck_gate * front_gate * piv_gate)[:, None]
        return (p + float(strength) * raw * gate).astype(np.float32)

    return warp


def warp_ktmdl(ktmdl_bytes, warp_fn, strength=1.0):
    """In-place warp vertex positions (float3 at offset 0) in a KTMDL model without altering headers/bones/UVs."""
    if strength <= 0.0 or ktmdl_bytes[:5] != b"KTMDL":
        return ktmdl_bytes
    buf = bytearray(ktmdl_bytes)
    n, table = struct.unpack_from("<II", buf, 0x30)
    for k in range(n // 2):
        v = table + 64 * k
        off, count = struct.unpack_from("<II", buf, v)
        stride = buf[v + 9]
        if stride < 12 or count == 0:
            continue
        start = v + off
        raw = np.frombuffer(buf, np.uint8, count * stride, start).reshape(count, stride).copy()
        pos = raw[:, :12].copy().view("<f4").astype(np.float32)
        new_pos = warp_fn(pos, strength)
        raw[:, :12] = new_pos.astype("<f4").view(np.uint8)
        buf[start:start + count * stride] = raw.tobytes()
    return bytes(buf)


@dataclass
class SculptParams:
    """Interactive 3D head sculpt adjustments (-30..+30) + freehand 3D drag strokes."""
    width: int = 0
    height: int = 0
    jaw: int = 0
    nose: int = 0
    cheeks: int = 0
    strokes: list = field(default_factory=list)   # [(center_3d (3,), delta_3d (3,), radius float)]


def _key7(lm):
    """Extract (eye_r, eye_l, nose, mouth_r, mouth_l, forehead, chin) from 19-point (or 7-point) landmarks."""
    a = np.asarray(lm, np.float64)
    if len(a) >= 19:
        return (0.5 * (a[0] + a[1]), 0.5 * (a[2] + a[3]), a[9], a[11], a[13], a[15], a[17])
    return tuple(a[:7])


def make_sculpt_warp(xyz_lm, sculpt, base_warp=None, shape_fit=0.0):
    """Combine photo shape-fit warp + anatomical sliders + interactive 3D drag strokes into one warp(pos, s)."""
    eye_r, eye_l, nose, mouth_r, mouth_l, forehead, chin = _key7(xyz_lm)
    cx = 0.5 * (eye_r[0] + eye_l[0])
    cy = 0.5 * (forehead[1] + chin[1])
    chin_y = float(chin[1])
    jaw_y = float(0.5 * (mouth_r[1] + chin_y))

    has_sculpt = (sculpt is not None and (
        sculpt.width or sculpt.height or sculpt.jaw or sculpt.nose or sculpt.cheeks or sculpt.strokes
    ))

    def combined(pos, strength=1.0):
        p = np.asarray(pos, np.float64)
        if base_warp is not None and shape_fit > 0.0:
            p = base_warp(p, shape_fit).astype(np.float64)
        if not has_sculpt or strength <= 0.0:
            return p.astype(np.float32)

        delta = np.zeros_like(p)
        neck_gate = np.clip((p[:, 1] - (chin_y - 0.014)) / 0.028, 0.0, 1.0)
        front_gate = np.clip((p[:, 2] + 0.020) / 0.060, 0.0, 1.0)
        head_gate = neck_gate * front_gate

        if sculpt.width:
            # Widen / narrow face horizontally
            delta[:, 0] += (p[:, 0] - cx) * (sculpt.width / 30.0) * 0.14 * head_gate
        if sculpt.height:
            # Stretch / shorten face vertically around mid-face
            delta[:, 1] += (p[:, 1] - cy) * (sculpt.height / 30.0) * 0.12 * head_gate
        if sculpt.jaw:
            # Widen / slim lower jaw & chin area
            jw = np.exp(-((p[:, 1] - jaw_y) / 0.038) ** 2) * neck_gate
            delta[:, 0] += (p[:, 0] - cx) * (sculpt.jaw / 30.0) * 0.22 * jw
        if sculpt.nose:
            # Push / pull nose protrusion (+z) and slight length (-y)
            nd = np.linalg.norm(p - nose, axis=1)
            nw = np.exp(-(nd / 0.028) ** 2) * neck_gate
            k = sculpt.nose / 30.0
            delta[:, 2] += k * 0.010 * nw
            delta[:, 1] -= k * 0.005 * nw
        if sculpt.cheeks:
            # Fuller / slimmer cheekbones
            c_r = 0.55 * eye_r + 0.45 * mouth_r + np.array([-0.012, 0.004, 0.0])
            c_l = 0.55 * eye_l + 0.45 * mouth_l + np.array([0.012, 0.004, 0.0])
            cw = np.maximum(
                np.exp(-(np.linalg.norm(p - c_r, axis=1) / 0.032) ** 2),
                np.exp(-(np.linalg.norm(p - c_l, axis=1) / 0.032) ** 2),
            ) * neck_gate
            k = sculpt.cheeks / 30.0
            delta[:, 0] += np.sign(p[:, 0] - cx) * k * 0.008 * cw
            delta[:, 2] += k * 0.006 * cw

        for center, disp, rad in sculpt.strokes:
            d2 = np.sum((p - np.asarray(center, np.float64)) ** 2, axis=1)
            w = np.exp(-d2 / (2.0 * max(float(rad), 0.01) ** 2)) * neck_gate
            delta += w[:, None] * np.asarray(disp, np.float64)[None, :]

        delta = np.clip(delta, -0.022, 0.022)
        return (p + float(strength) * delta).astype(np.float32)

    return combined


class BakedFace:
    """Holds intermediate UV-baked skin layers and 3D shape warp so colour & sculpt adjustments update live."""

    def __init__(self, template_bin, meshes, native_rgba, photo_rgb, alpha, edge, donor, desired,
                 warp_fn=None, xyz_lm=None, donor_std=None, desired_std=None):
        self.template_bin = template_bin
        self.meshes = meshes
        self.native_rgba = native_rgba      # H x W x 4 uint8
        self.photo_rgb = photo_rgb          # H x W x 3 float32
        self.alpha = alpha                  # H x W float32
        self.edge = edge                    # H x W float32
        self.donor = donor                  # (3,) float32
        self.desired = desired              # (3,) float32
        self.donor_std = donor_std
        self.desired_std = desired_std
        self.warp_fn = warp_fn
        self.xyz_lm = xyz_lm if xyz_lm is not None else template_landmarks(meshes)

    def _combined_warp(self, shape_fit=0.0, sculpt=None):
        return make_sculpt_warp(self.xyz_lm, sculpt, self.warp_fn, shape_fit)

    def preview_meshes(self, shape_fit=0.0, sculpt=None):
        """Return template meshes warped by `shape_fit` + `sculpt` with recomputed smooth outward normals."""
        has_s = sculpt is not None and (sculpt.width or sculpt.height or sculpt.jaw or sculpt.nose or sculpt.cheeks or sculpt.strokes)
        if (self.warp_fn is None or shape_fit <= 0.0) and not has_s:
            return self.meshes
        wf = self._combined_warp(shape_fit, sculpt)
        out = []
        for mesh in self.meshes:
            pos, uv, tri = mesh[0], mesh[1], mesh[2]
            npos = wf(pos, 1.0)
            nnrm = faces13._compute_normals(npos, tri)
            out.append((npos, uv, tri, nnrm))
        return out

    def composite_image(self, settings=FaceColour()):
        """Blend baked photo with native template texture -> PIL RGBA Image."""
        out = self.native_rgba.copy()
        out[:, :, :3] = blend_skin(
            self.native_rgba[:, :, :3], self.photo_rgb, self.alpha, self.edge,
            self.donor, self.desired, settings,
            donor_std=self.donor_std, desired_std=self.desired_std,
        )
        return Image.fromarray(out, "RGBA")

    def build_bin(self, settings=FaceColour(), shape_fit=0.0, sculpt=None):
        """Warp KTMDL near+far, encode blended texture to DXT1 DDS, and repack WESYS .bin."""
        has_s = sculpt is not None and (sculpt.width or sculpt.height or sculpt.jaw or sculpt.nose or sculpt.cheeks or sculpt.strokes)
        wf = self._combined_warp(shape_fit, sculpt) if ((self.warp_fn is not None and shape_fit > 0.0) or has_s) else None
        return repack_face_bin(
            self.template_bin, self.composite_image(settings),
            warp_fn=wf, shape_fit=1.0 if wf is not None else 0.0,
        )


def bake_face(template_bin, photo_img, photo_lm):
    """Project `photo_img` onto `template_bin`'s 3D KTMDL head mesh using the 7 `photo_lm` landmarks.
    Returns a BakedFace ready for instant live colour & 3D shape tuning and .bin export."""
    meshes, native_pil = faces13.load(template_bin)
    sm = _skin_mesh(meshes)
    skin_pos, skin_uv, skin_tri = sm[0], sm[1], sm[2]
    xyz_lm = template_landmarks(meshes)
    project, axis = _fit_projection(xyz_lm, photo_lm)
    warp_fn = _fit_shape_warp(xyz_lm, photo_lm)
    normals = sm[3] if len(sm) > 3 else _vertex_normals(skin_pos, skin_tri)

    pic = np.asarray(photo_img.convert("RGB"), np.float32)
    ph, pw = pic.shape[:2]
    native_rgba = np.asarray(native_pil.convert("RGBA"), np.uint8)
    th, tw = native_rgba.shape[:2]

    # 1. Build 256x256 z-buffer in photo space for occlusion testing
    xy, zv = project(skin_pos)
    pmin = photo_lm.min(axis=0) - max(pw, ph) * 0.15
    pmax = photo_lm.max(axis=0) + max(pw, ph) * 0.15
    pscale = 254.0 / max(float((pmax - pmin).max()), 1.0)
    zmap = np.full((256, 256), -1e9, np.float32)
    px2 = (xy - pmin) * pscale
    for tr in skin_tri:
        tx, ty = px2[tr, 0], px2[tr, 1]
        x0, x1 = max(int(tx.min()), 0), min(int(tx.max()) + 2, 256)
        y0, y1 = max(int(ty.min()), 0), min(int(ty.max()) + 2, 256)
        d = (ty[1] - ty[2]) * (tx[0] - tx[2]) + (tx[2] - tx[1]) * (ty[0] - ty[2])
        if x1 <= x0 or y1 <= y0 or abs(d) < 1e-6:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        w0 = ((ty[1] - ty[2]) * (gx - tx[2]) + (tx[2] - tx[1]) * (gy - ty[2])) / d
        w1 = ((ty[2] - ty[0]) * (gx - tx[2]) + (tx[0] - tx[2]) * (gy - ty[2])) / d
        w2 = 1.0 - w0 - w1
        m = (w0 >= -1e-4) & (w1 >= -1e-4) & (w2 >= -1e-4)
        if not m.any():
            continue
        zz = w0[m] * zv[tr[0]] + w1[m] * zv[tr[1]] + w2[m] * zv[tr[2]]
        rr, cc = np.nonzero(m)
        np.maximum.at(zmap, (rr + y0, cc + x0), zz)

    # 2. Sample homologous cheek skin tones (donor template vs photo desired)
    eye_r, eye_l, nose, mouth_r, mouth_l, forehead, chin = _key7(xyz_lm)
    cheek_3d = np.array([
        0.55 * eye_r + 0.45 * mouth_r + np.array([-0.008, 0.005, 0.0]),
        0.55 * eye_l + 0.45 * mouth_l + np.array([0.008, 0.005, 0.0]),
        0.50 * eye_r + 0.50 * nose + np.array([-0.006, -0.004, 0.0]),
        0.50 * eye_l + 0.50 * nose + np.array([0.006, -0.004, 0.0]),
        0.50 * forehead + 0.50 * (0.5 * (eye_r + eye_l)),
    ], np.float32)
    donor_samples, desired_samples = [], []
    for c3 in cheek_3d:
        idx = int(np.argmin(np.linalg.norm(skin_pos - c3, axis=1)))
        u, v = skin_uv[idx]
        ux, uy = int(np.clip(u * tw, 0, tw - 1)), int(np.clip(v * th, 0, th - 1))
        donor_samples.append(native_rgba[uy, ux, :3])
        c2, _ = project(skin_pos[idx:idx + 1])
        cx, cy = int(np.clip(c2[0, 0], 0, pw - 1)), int(np.clip(c2[0, 1], 0, ph - 1))
        patch = pic[max(0, cy - 4):min(ph, cy + 5), max(0, cx - 4):min(pw, cx + 5)]
        if patch.size:
            desired_samples.append(np.median(patch.reshape(-1, 3), axis=0))
    donor = np.median(donor_samples, axis=0).astype(np.float32) if donor_samples else np.array([185, 145, 120], np.float32)
    desired = np.median(desired_samples, axis=0).astype(np.float32) if desired_samples else donor.copy()

    # 3. Rasterize skin triangles in UV space and project into photo
    sums = np.zeros((th, tw, 3), np.float32)
    weights = np.zeros((th, tw), np.float32)
    soft_edge = np.zeros((th, tw), np.float32)

    forehead_y = float(forehead[1])
    chin_y = float(chin[1])
    face_cx = 0.5 * float(eye_r[0] + eye_l[0])
    face_cy = 0.5 * (forehead_y + chin_y)
    face_rx = max(float(eye_l[0] - eye_r[0]) * 1.18, 0.062)
    face_ry = max(0.5 * (forehead_y - chin_y) * 1.08, 0.080)

    # Photo-space mask from the user's placed contour polygon with rounded forehead temples
    # (prevents the triangle Forehead->BrowOut from cutting off the left/right forehead corners!)
    from PIL import ImageDraw
    if len(photo_lm) >= 19:
        fh_p = photo_lm[15]
        rb_p, lb_p = photo_lm[4], photo_lm[7]
        jr_p, ch_p, jl_p = photo_lm[16], photo_lm[17], photo_lm[18]
        # Add rounded upper-temple vertices between Forehead and outer brows
        temple_r = np.array([rb_p[0] + (fh_p[0] - rb_p[0]) * 0.12, fh_p[1] + (rb_p[1] - fh_p[1]) * 0.22])
        temple_l = np.array([lb_p[0] + (fh_p[0] - lb_p[0]) * 0.12, fh_p[1] + (lb_p[1] - fh_p[1]) * 0.22])
        # Slightly raise top of forehead toward hairline
        fh_top = fh_p + np.array([0.0, -(rb_p[1] - fh_p[1]) * 0.22])
        raw_poly = [fh_top, temple_r, rb_p, jr_p, ch_p, jl_p, lb_p, temple_l]
        pc = np.mean(raw_poly, axis=0)
        poly = [(float(pc[0] + (p[0] - pc[0]) * 1.08), float(pc[1] + (p[1] - pc[1]) * 1.08)) for p in raw_poly]
        mask_im = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(mask_im).polygon(poly, fill=255)
        blur_r = max(4, int(max(np.ptp(photo_lm[:, 0]), 24.0) * 0.075))
        photo_mask = np.asarray(mask_im.filter(ImageFilter.GaussianBlur(radius=blur_r)), np.float32) / 255.0
    else:
        photo_mask = np.ones((ph, pw), np.float32)

    uv_px = np.column_stack([skin_uv[:, 0] * tw, skin_uv[:, 1] * th])
    for tr in skin_tri:
        tx, ty = uv_px[tr, 0], uv_px[tr, 1]
        x0, x1 = max(int(tx.min()), 0), min(int(tx.max()) + 2, tw)
        y0, y1 = max(int(ty.min()), 0), min(int(ty.max()) + 2, th)
        d = (ty[1] - ty[2]) * (tx[0] - tx[2]) + (tx[2] - tx[1]) * (ty[0] - ty[2])
        if x1 <= x0 or y1 <= y0 or abs(d) < 1e-6:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        w0 = ((ty[1] - ty[2]) * (gx - tx[2]) + (tx[2] - tx[1]) * (gy - ty[2])) / d
        w1 = ((ty[2] - ty[0]) * (gx - tx[2]) + (tx[0] - tx[2]) * (gy - ty[2])) / d
        w2 = 1.0 - w0 - w1
        m = (w0 >= -1e-3) & (w1 >= -1e-3) & (w2 >= -1e-3)
        if not m.any():
            continue

        b0, b1, b2 = w0[m], w1[m], w2[m]
        p3 = b0[:, None] * skin_pos[tr[0]] + b1[:, None] * skin_pos[tr[1]] + b2[:, None] * skin_pos[tr[2]]
        n3 = b0[:, None] * normals[tr[0]] + b1[:, None] * normals[tr[1]] + b2[:, None] * normals[tr[2]]
        n3 /= np.maximum(np.linalg.norm(n3, axis=1, keepdims=True), 1e-9)

        # Facing angle toward fitted camera (require front-facing surfaces only)
        facing = np.clip((n3 @ axis - 0.15) / 0.55, 0.0, 1.0)
        if not (facing > 0.05).any():
            continue

        p2 = b0[:, None] * xy[tr[0]] + b1[:, None] * xy[tr[1]] + b2[:, None] * xy[tr[2]]
        pz = b0 * zv[tr[0]] + b1 * zv[tr[1]] + b2 * zv[tr[2]]

        zx = np.clip(np.rint((p2[:, 0] - pmin[0]) * pscale).astype(int), 0, 255)
        zy = np.clip(np.rint((p2[:, 1] - pmin[1]) * pscale).astype(int), 0, 255)
        visible = pz >= zmap[zy, zx] - 0.016
        in_pic = (p2[:, 0] >= 1) & (p2[:, 0] < pw - 2) & (p2[:, 1] >= 1) & (p2[:, 1] < ph - 2)
        valid = visible & in_pic & (facing > 0.05)
        if not valid.any():
            continue

        # Smooth 3D face-oval mask (covers full forehead up to hairline, excludes ears & neck)
        p3v = p3[valid]
        oval_3d = np.hypot((p3v[:, 0] - face_cx) / (face_rx * 1.08), (p3v[:, 1] - (face_cy + 0.008)) / (face_ry * 1.12))
        oval_3d_w = np.clip((1.08 - oval_3d) / 0.28, 0.0, 1.0)
        forehead_w = np.clip((forehead_y + 0.026 - p3v[:, 1]) / 0.028, 0.0, 1.0)
        jaw_w = np.clip((p3v[:, 1] - chin_y + 0.014) / 0.026, 0.0, 1.0)
        front_z_w = np.clip((p3v[:, 2] - 0.032) / 0.035, 0.0, 1.0)

        # Photo-space contour mask (only projects pixels inside the user's placed face mask)
        p2v = p2[valid]
        pm_w = photo_mask[p2v[:, 1].astype(int), p2v[:, 0].astype(int)]

        factor = (facing[valid] ** 1.6) * oval_3d_w * pm_w * forehead_w * jaw_w * front_z_w
        keep = factor > 0.015
        if not keep.any():
            continue

        ix, iy = p2v[keep, 0], p2v[keep, 1]
        px, py = ix.astype(int), iy.astype(int)
        dx, dy = (ix - px)[:, None], (iy - py)[:, None]
        rgb = (1 - dy) * ((1 - dx) * pic[py, px] + dx * pic[py, px + 1]) + dy * ((1 - dx) * pic[py + 1, px] + dx * pic[py + 1, px + 1])

        # Soft chroma rejection for non-skin outliers (e.g. green jersey / bright background near jaw edge)
        # Allow dark eyebrows/beard/lips (low luminance) while rejecting saturated green/blue/cyan/white background
        r_c, g_c, b_c = rgb[:, 0], rgb[:, 1], rgb[:, 2]
        green_excess = np.clip((g_c - np.maximum(r_c, b_c) - 8.0) / 18.0, 0.0, 1.0)
        blue_excess = np.clip((b_c - r_c - 15.0) / 22.0, 0.0, 1.0)
        chroma_ok = (1.0 - green_excess) * (1.0 - blue_excess)

        f_keep = factor[keep] * chroma_ok
        good = f_keep > 0.015
        if not good.any():
            continue

        rr, cc = np.nonzero(m)
        yy = rr[valid][keep][good] + y0
        xx = cc[valid][keep][good] + x0
        sums[yy, xx] += rgb[good] * f_keep[good, None]
        weights[yy, xx] += f_keep[good]

        fade = np.minimum.reduce([
            facing[valid][keep],
            np.clip((1.02 - oval_3d[keep]) / 0.38, 0.0, 1.0),
            np.clip((forehead_y + 0.010 - p3v[keep, 1]) / 0.045, 0.0, 1.0),
            np.clip((p3v[keep, 1] - chin_y + 0.012) / 0.045, 0.0, 1.0),
        ])[good] * chroma_ok[good]
        soft_edge[yy, xx] = np.maximum(soft_edge[yy, xx], fade * fade * (3.0 - 2.0 * fade))

    valid_px = weights > 0.015
    if int(valid_px.sum()) < (tw * th) * 0.005:
        raise ValueError("Not enough visible skin projected from the photo. Check the 7 landmark positions.")
    photo_rgb = native_rgba[:, :, :3].astype(np.float32).copy()
    photo_rgb[valid_px] = sums[valid_px] / weights[valid_px, None]

    # Measure YCbCr chroma spread on valid projected skin vs template skin for clean cast removal
    d_ycc_all = _rgb_to_ycbcr(native_rgba[valid_px, :3].astype(np.float32))
    p_ycc_all = _rgb_to_ycbcr(photo_rgb[valid_px])
    donor_std = np.std(d_ycc_all, axis=0).astype(np.float32)
    desired_std = np.std(p_ycc_all, axis=0).astype(np.float32)

    # Gentle detail sharpening on the projected photo so waist-up portraits stay crisp in PES 2013
    sharp_im = Image.fromarray(np.clip(photo_rgb, 0, 255).astype(np.uint8), "RGB").filter(
        ImageFilter.UnsharpMask(radius=1.2, percent=65, threshold=2)
    )
    photo_rgb = np.asarray(sharp_im, np.float32)

    alpha = np.where(valid_px, 0.99 * np.clip(weights / 0.18, 0.0, 1.0), 0.0).astype(np.float32)
    # Keep interior full-opacity and feather only the outer transition smoothly
    alpha_im = Image.fromarray(np.clip(alpha * 255.0, 0, 255).astype(np.uint8), "L")
    alpha = np.minimum(alpha, np.asarray(alpha_im.filter(ImageFilter.GaussianBlur(radius=3)), np.float32) / 255.0)
    edge_im = Image.fromarray(np.clip(soft_edge * 255.0, 0, 255).astype(np.uint8), "L")
    soft_edge = np.asarray(edge_im.filter(ImageFilter.GaussianBlur(radius=4)), np.float32) / 255.0
    # Boost interior edge weight so brows, nose, cheeks and beard render at full likeness
    soft_edge = np.clip(soft_edge * 1.45, 0.0, 1.0)

    return BakedFace(template_bin, meshes, native_rgba, photo_rgb, alpha, soft_edge, donor, desired,
                     warp_fn=warp_fn, xyz_lm=xyz_lm, donor_std=donor_std, desired_std=desired_std)


# ------------------------------------------------------------------ DXT1 (BC1) DDS encoder & WESYS repacker

def _encode_dxt1_level(rgb):
    """Vectorized pure-numpy DXT1 (BC1) block encoder for an H x W x 3 uint8 array."""
    h, w = rgb.shape[:2]
    # Pad to multiple of 4 (important for small mip levels 2x2, 1x1)
    ph = max(4, ((h + 3) // 4) * 4)
    pw = max(4, ((w + 3) // 4) * 4)
    if ph != h or pw != w:
        pad = np.empty((ph, pw, 3), np.uint8)
        pad[:h, :w] = rgb
        if h < ph:
            pad[h:, :w] = rgb[-1:, :]
        if w < pw:
            pad[:, w:] = pad[:, w - 1:w]
        rgb = pad

    bh, bw = ph // 4, pw // 4
    blocks = rgb.reshape(bh, 4, bw, 4, 3).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 3).astype(np.float32)

    # Bounding-box endpoints with inset (fast and clean for skin gradients)
    bmin = blocks.min(axis=1)
    bmax = blocks.max(axis=1)
    inset = (bmax - bmin) / 16.0
    c0_f = np.clip(bmax - inset, 0.0, 255.0)
    c1_f = np.clip(bmin + inset, 0.0, 255.0)

    def to_565(c):
        r = np.clip(np.rint(c[:, 0] * 31.0 / 255.0), 0, 31).astype(np.uint16)
        g = np.clip(np.rint(c[:, 1] * 63.0 / 255.0), 0, 63).astype(np.uint16)
        b = np.clip(np.rint(c[:, 2] * 31.0 / 255.0), 0, 31).astype(np.uint16)
        return (r << 11) | (g << 5) | b

    def from_565(u):
        r = ((u >> 11) & 31).astype(np.float32) * (255.0 / 31.0)
        g = ((u >> 5) & 63).astype(np.float32) * (255.0 / 63.0)
        b = (u & 31).astype(np.float32) * (255.0 / 31.0)
        return np.stack([r, g, b], axis=-1)

    u0 = to_565(c0_f)
    u1 = to_565(c1_f)
    # 4-colour opaque DXT1 requires u0 > u1; swap if u0 < u1, bump if equal
    swap = u0 < u1
    u0, u1 = np.where(swap, u1, u0), np.where(swap, u0, u1)
    eq = u0 == u1
    if eq.any():
        # For constant blocks, keep u0 == u1 (all indices 0)
        pass

    p0 = from_565(u0)
    p1 = from_565(u1)
    p2 = (2.0 * p0 + p1) / 3.0
    p3 = (p0 + 2.0 * p1) / 3.0
    pal = np.stack([p0, p1, p2, p3], axis=1)        # (N, 4, 3)

    # Pick nearest palette entry per texel (N, 16)
    diff = blocks[:, :, None, :] - pal[:, None, :, :]
    idx = np.argmin(np.sum(diff * diff, axis=-1), axis=-1).astype(np.uint32)
    idx[eq] = 0

    # Pack 16 x 2-bit indices into a u32 little-endian per block
    shifts = (np.arange(16, dtype=np.uint32) * 2)[None, :]
    bits = np.bitwise_or.reduce(idx << shifts, axis=1)

    out = np.empty(len(u0), dtype=np.dtype([("c0", "<u2"), ("c1", "<u2"), ("bits", "<u4")]))
    out["c0"] = u0
    out["c1"] = u1
    out["bits"] = bits
    return out.tobytes()


def encode_dds_dxt1(pil_img):
    """Encode PIL Image -> PES 2013 DXT1 DDS bytes with full mipmap chain."""
    im = pil_img.convert("RGB")
    w, h = im.size
    levels = []
    cur = im
    cw, ch = w, h
    while True:
        levels.append(_encode_dxt1_level(np.asarray(cur, np.uint8)))
        if cw == 1 and ch == 1:
            break
        cw, ch = max(1, cw // 2), max(1, ch // 2)
        cur = cur.resize((cw, ch), Image.Resampling.LANCZOS)

    mip_count = len(levels)
    pitch = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * 8
    # Exact PES 2013 DDS header (128 bytes): flags = 0xA1007 (CAPS|HEIGHT|WIDTH|PIXELFORMAT|MIPMAPCOUNT|LINEARSIZE)
    hdr = bytearray(128)
    hdr[0:4] = b"DDS "
    struct.pack_into("<7I", hdr, 4, 124, 0x000A1007, h, w, pitch, 0, mip_count)
    # DDS_PIXELFORMAT at offset 76: size=32, flags=DDPF_FOURCC(0x4), fourCC="DXT1"
    struct.pack_into("<II4s", hdr, 76, 32, 0x4, b"DXT1")
    # dwCaps at offset 108: DDSCAPS_COMPLEX|DDSCAPS_TEXTURE|DDSCAPS_MIPMAP = 0x401008
    struct.pack_into("<I", hdr, 108, 0x00401008)
    return bytes(hdr) + b"".join(levels)


def repack_face_bin(template_bin, new_texture_img, warp_fn=None, shape_fit=0.0):
    """Replace the colour DDS texture (item 2) and optionally warp near/far KTMDL meshes (items 0-1)
    in a PES 2013 face .bin, then repack as compressed WESYS."""
    body, _ = afs.unpack_entry(template_bin)
    c = afs.Container(body)
    if len(c.items) < 3 or c.items[2][1][:4] != b"WE00":
        raise faces13.FaceError("Template is not a valid PES 2013 face .bin")
    if warp_fn is not None and shape_fit > 0.0:
        for idx in (0, 1):
            if idx < len(c.items) and c.items[idx][1][:5] == b"KTMDL":
                c.items[idx][1] = warp_ktmdl(c.items[idx][1], warp_fn, shape_fit)
    old_tex = c.items[2][1]
    # Preserve the template texture dimensions (standard PES 2013 face = 256x512)
    old_im = Image.open(io.BytesIO(old_tex[16:]))
    if new_texture_img.size != old_im.size:
        new_texture_img = new_texture_img.resize(old_im.size, Image.Resampling.LANCZOS)
    dds = encode_dds_dxt1(new_texture_img)
    we00 = b"WE00\x00\x00\x00\xff" + struct.pack("<IHH", len(dds), 0, 0x10) + dds
    c.items[2][1] = we00
    out = afs.pack_entry(c.build(), compressed=True)
    # Sanity round-trip check
    faces13.load(out)
    return out
