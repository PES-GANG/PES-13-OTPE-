"""Local photo -> PES 2013 kit texture (1024x512) generator for PES 13: OTPE.

Takes a flat front jersey photo (e.g. saved or copied from Football Kit Archive) and projects it directly onto the
verified PES 2013 UV layout (kit13 / assets.T) 100% locally on the user's PC:
- Background removal: uses existing alpha when present, optional rembg (GPU/ONNX) if installed, or fast border
  flood-fill + largest-component mask in NumPy.
- Automatic garment segmentation: splits the jersey mask into torso, left/right sleeves and collar strip.
- Direct UV projection: maps the real front photo (keeping stripes, gradients, crest, brand and sponsors intact)
  onto x=29..357, synthesizes a clean sponsor-free back (x=357..605 + 0..29) matching the shirt pattern, rectifies
  both sleeves onto x=629..1024 (short + long sleeve extension), and paints coordinated shorts, socks, collar and
  captain armband.
- Batch folder matcher: maps a folder of photos (e.g. Cobreloa_home.png, Cobreloa_away.png, Cobreloa_gk.png) to
  teams in EDIT.bin and installs kit.png + numbers.png + font.png + config.txt into GDB\\uni via kitmaker.install.
"""

import os
import re
import unicodedata
import urllib.parse
from collections import deque

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import assets, kit13, kitmaker

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")

_SLOT_PATTERNS = (
    ("gb", re.compile(r"(?:^|[\s_\-.])(gb|gk2|gk[\s_\-]?2|arquero[\s_\-]?2|portero[\s_\-]?2|goalkeeper[\s_\-]?2)(?:$|[\s_\-.])", re.I)),
    ("ga", re.compile(r"(?:^|[\s_\-.])(ga|gk1?|goalkeeper|arquero|portero|golero)(?:$|[\s_\-.])", re.I)),
    ("pb", re.compile(r"(?:^|[\s_\-.])(pb|away|visita|visitante|alternativ[ao]|suplente|2nd|second|third|tercera)(?:$|[\s_\-.])", re.I)),
    ("pa", re.compile(r"(?:^|[\s_\-.])(pa|home|local|titular|1st|first|principal)(?:$|[\s_\-.])", re.I)),
)


def fka_search_url(team_name):
    """Football Kit Archive search URL for a club (opens in the user's browser)."""
    q = (team_name or "").strip()
    if not q:
        return "https://www.footballkitarchive.com/"
    return "https://www.footballkitarchive.com/search/?q=" + urllib.parse.quote_plus(q)


def has_rembg():
    try:
        import rembg  # noqa: F401
        return True
    except ImportError:
        return False


# ------------------------------------------------------------------ background removal & mask

def _largest_component(mask):
    """Keeps only the largest 4-connected foreground region (drops corner badges/watermarks)."""
    h, w = mask.shape
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return mask
    visited = np.zeros((h, w), dtype=bool)
    best_pixels = []
    # Sample seed grid so we find all significant components quickly
    step = max(1, min(h, w) // 80)
    for sy in range(0, h, step):
        for sx in range(0, w, step):
            if not mask[sy, sx] or visited[sy, sx]:
                continue
            q = deque([(sy, sx)])
            visited[sy, sx] = True
            comp = []
            while q:
                y, x = q.popleft()
                comp.append((y, x))
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not visited[ny, nx]:
                        visited[ny, nx] = True
                        q.append((ny, nx))
            if len(comp) > len(best_pixels):
                best_pixels = comp
    if not best_pixels:
        return mask
    out = np.zeros((h, w), dtype=bool)
    by, bx = zip(*best_pixels)
    out[by, bx] = True
    return out


def remove_background(im, use_rembg=True, tol=None):
    """Returns (RGBA image with clean alpha, bool foreground mask)."""
    rgba = im.convert("RGBA")
    # Limit working size for speed while keeping plenty of detail for 1024x512
    if max(rgba.size) > 1000:
        rgba.thumbnail((1000, 1000), Image.LANCZOS)
    arr = np.asarray(rgba, dtype=np.uint8)
    h, w = arr.shape[:2]

    # 1. Already transparent?
    border_a = np.concatenate([arr[0, :, 3], arr[-1, :, 3], arr[:, 0, 3], arr[:, -1, 3]])
    if np.mean(border_a < 24) > 0.25:
        mask = _largest_component(arr[..., 3] >= 24)
        out = arr.copy()
        out[~mask, 3] = 0
        return Image.fromarray(out, "RGBA"), mask

    # 2. Optional local rembg (uses RTX GPU if onnxruntime-gpu is installed)
    if use_rembg and has_rembg():
        try:
            import rembg
            cut = rembg.remove(rgba).convert("RGBA")
            carr = np.asarray(cut, dtype=np.uint8)
            mask = _largest_component(carr[..., 3] >= 32)
            if mask.sum() > h * w * 0.05:
                carr[~mask, 3] = 0
                return Image.fromarray(carr, "RGBA"), mask
        except Exception:
            pass

    # 3. Fast border flood-fill with tight adaptive tolerance (protects white stripes on light-grey FKA cards)
    rgb = arr[..., :3].astype(np.int16)
    corners = np.array([rgb[0, 0], rgb[0, w - 1], rgb[h - 1, 0], rgb[h - 1, w - 1]])
    border_rgb = np.concatenate([rgb[0, :], rgb[-1, :], rgb[:, 0], rgb[:, -1]], axis=0)
    bg = corners[0]
    best_cnt = -1
    for c in corners:
        cnt = int(np.sum(np.max(np.abs(border_rgb - c), axis=1) <= 14))
        if cnt > best_cnt:
            best_cnt = cnt
            bg = c
    if tol is None:
        inliers = border_rgb[np.max(np.abs(border_rgb - bg), axis=1) <= 20]
        b_std = float(np.std(inliers)) if len(inliers) > 0 else 4.0
        tol = int(max(6, min(14, round(b_std * 2.5 + 5))))

    diff = np.max(np.abs(rgb - bg), axis=2) <= tol
    bg_mask = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        if diff[0, x] and not bg_mask[0, x]:
            bg_mask[0, x] = True
            q.append((0, x))
        if diff[h - 1, x] and not bg_mask[h - 1, x]:
            bg_mask[h - 1, x] = True
            q.append((h - 1, x))
    for y in range(h):
        if diff[y, 0] and not bg_mask[y, 0]:
            bg_mask[y, 0] = True
            q.append((y, 0))
        if diff[y, w - 1] and not bg_mask[y, w - 1]:
            bg_mask[y, w - 1] = True
            q.append((y, w - 1))
    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and diff[ny, nx] and not bg_mask[ny, nx]:
                bg_mask[ny, nx] = True
                q.append((ny, nx))

    fg = _largest_component(~bg_mask)
    if fg.sum() < h * w * 0.05:
        fg = np.ones((h, w), dtype=bool)
    out = arr.copy()
    out[~fg, 3] = 0
    return Image.fromarray(out, "RGBA"), fg


# ------------------------------------------------------------------ colour extraction

def dominant_colours(rgb_pixels, k=3):
    """Returns up to k dominant RGB tuples sorted by pixel share (using fast 5-bit quantized bins)."""
    if len(rgb_pixels) == 0:
        return [(220, 220, 220), (30, 30, 30), (200, 40, 40)]
    q = (rgb_pixels >> 4).astype(np.int32)
    keys = (q[:, 0] << 8) | (q[:, 1] << 4) | q[:, 2]
    uniq, counts = np.unique(keys, return_counts=True)
    order = np.argsort(-counts)
    chosen = []
    for idx in order:
        key = int(uniq[idx])
        c = np.array([((key >> 8) & 15) * 16 + 8, ((key >> 4) & 15) * 16 + 8, (key & 15) * 16 + 8], dtype=np.int32)
        if all(np.linalg.norm(c - np.array(prev)) >= 48 for prev in chosen):
            # Refine to mean of pixels in this bin
            m = keys == key
            mean = np.round(rgb_pixels[m].mean(axis=0)).astype(int)
            chosen.append((int(mean[0]), int(mean[1]), int(mean[2])))
            if len(chosen) >= k:
                break
    while len(chosen) < k:
        chosen.append(chosen[-1] if chosen else (220, 220, 220))
    return chosen


def _mode_colour(rgb_pixels, fallback=(255, 255, 255)):
    if len(rgb_pixels) == 0:
        return fallback
    return dominant_colours(rgb_pixels, k=1)[0]


# ------------------------------------------------------------------ garment segmentation & UV projection

def _detect_torso_bounds(mask):
    """Finds (x0_t, x1_t, x_mid) of the shirt torso from the lower half of the cropped jersey mask."""
    h, w = mask.shape
    y_a, y_b = int(h * 0.56), int(h * 0.88)
    lefts, rights = [], []
    for y in range(y_a, max(y_a + 1, y_b)):
        xs = np.nonzero(mask[y])[0]
        if len(xs) >= max(8, int(w * 0.2)):
            lefts.append(int(xs[0]))
            rights.append(int(xs[-1]))
    if not lefts:
        return int(w * 0.22), int(w * 0.78), w // 2
    x0 = int(np.median(lefts))
    x1 = int(np.median(rights))
    # Guard against very narrow/wide detections
    tw = x1 - x0
    if tw < w * 0.28:
        x0, x1 = int(w * 0.24), int(w * 0.76)
    elif tw > w * 0.92:
        x0, x1 = int(w * 0.14), int(w * 0.86)
    return x0, x1, (x0 + x1) // 2


def _project_torso_front(rgb, mask, x0_t, x1_t, out_w=328, out_h=275):
    """Maps the front torso of the photo cleanly onto (out_w x out_h) without background gaps at the armholes."""
    h, w = mask.shape
    out = np.zeros((out_h, out_w, 3), dtype=np.uint8)
    ys_src = np.linspace(0, h - 1, out_h)

    # First pass: determine per-row valid horizontal span inside [x0_t, x1_t]
    spans = []
    for sy in ys_src:
        yi = int(round(sy))
        row_xs = np.nonzero(mask[yi, x0_t:x1_t + 1])[0]
        if len(row_xs) >= max(12, int((x1_t - x0_t) * 0.35)):
            spans.append((x0_t + int(row_xs[0]), x0_t + int(row_xs[-1])))
        else:
            spans.append(None)

    # Fill top/bottom missing rows from nearest valid row (collar neckline cutout)
    valid_idx = [i for i, s in enumerate(spans) if s is not None]
    if not valid_idx:
        crop = Image.fromarray(rgb[:, x0_t:x1_t + 1]).resize((out_w, out_h), Image.LANCZOS)
        return np.asarray(crop, dtype=np.uint8)

    first_valid = valid_idx[0]
    last_valid = valid_idx[-1]
    for oy in range(out_h):
        if oy < first_valid:
            sy_use = int(round(ys_src[first_valid]))
            lx, rx = spans[first_valid]
        elif oy > last_valid:
            sy_use = int(round(ys_src[last_valid]))
            lx, rx = spans[last_valid]
        else:
            sy_use = int(round(ys_src[oy]))
            if spans[oy] is None:
                # Neckline cutout in top center: use full torso span and fill cutout with shoulder pixels
                lx, rx = x0_t, x1_t
            else:
                lx, rx = spans[oy]

        # Avoid neck hole in the top 20% of the shirt by filling transparent center pixels from nearest opaque edge
        xs_sample = np.linspace(lx, rx, out_w)
        xi = np.clip(np.round(xs_sample).astype(int), 0, w - 1)
        row_rgb = rgb[sy_use, xi].copy()
        row_ok = mask[sy_use, xi]
        if not np.all(row_ok):
            ok_idx = np.nonzero(row_ok)[0]
            if len(ok_idx) > 0:
                bad_idx = np.nonzero(~row_ok)[0]
                nearest = ok_idx[np.argmin(np.abs(ok_idx[:, None] - bad_idx[None, :]), axis=0)]
                row_rgb[bad_idx] = row_rgb[nearest]
            elif oy > 0:
                row_rgb = out[oy - 1]
        out[oy] = row_rgb
    return out


def _synthesize_back(front_rgb, back_w=277, out_h=275):
    """Synthesizes a clean sponsor-free back texture matching the shirt's stripes/halves/solid pattern."""
    # Sample clean horizontal stripe profile from lower torso (72%-90%) and upper chest (8%-18%),
    # skipping the central sponsor area (28%-70%).
    lower = front_rgb[int(out_h * 0.74):int(out_h * 0.90), :, :]
    upper = front_rgb[int(out_h * 0.08):int(out_h * 0.16), :, :]
    # Median across rows preserves vertical stripes/halves while removing small logos/wrinkles
    col_lower = np.median(lower, axis=0)
    col_upper = np.median(upper, axis=0)

    # Check if the shirt has horizontal hoops using only the side strips (outside the central sponsor zone)
    side_l = front_rgb[:, 8:max(16, front_rgb.shape[1] // 6)]
    side_r = front_rgb[:, min(front_rgb.shape[1] - 16, 5 * front_rgb.shape[1] // 6):front_rgb.shape[1] - 8]
    sides = np.concatenate([side_l, side_r], axis=1)
    v_std = float(np.mean(np.std(sides, axis=0)))
    h_std = float(np.mean(np.std(col_lower, axis=0)))

    if v_std > h_std * 1.5 and v_std > 28.0:
        row_profile = np.median(sides, axis=1).astype(np.uint8)
        back = np.repeat(row_profile[:, None, :], back_w, axis=1)
    else:
        # Solid, vertical stripes, or halves: use clean lower torso column profile resized to back_w
        profile = col_lower.astype(np.uint8)
        if h_std < 18.0:
            # Mostly solid colour: use uniform dominant colour so the back is ultra-clean
            solid = _mode_colour(lower.reshape(-1, 3))
            back = np.full((out_h, back_w, 3), solid, dtype=np.uint8)
        else:
            strip = Image.fromarray(profile[None, :, :]).resize((back_w, 1), Image.LANCZOS)
            back = np.repeat(np.asarray(strip, dtype=np.uint8), out_h, axis=0)
            # Keep shoulder top clean
            top_strip = Image.fromarray(col_upper.astype(np.uint8)[None, :, :]).resize((back_w, 1), Image.LANCZOS)
            top_rgb = np.asarray(top_strip, dtype=np.uint8)
            blend_h = min(22, out_h // 10)
            for y in range(blend_h):
                a = 1.0 - y / float(blend_h)
                back[y] = np.clip(back[y] * (1.0 - a * 0.5) + top_rgb[0] * (a * 0.5), 0, 255).astype(np.uint8)
    return back


def _extract_sleeve(rgb, mask, side, x0_t, x1_t, fallback_rgb, accent_rgb):
    """Extracts a sleeve ('right' = left side of photo, 'left' = right side of photo) onto 395x184.

    In PES 2013 UV (kit13 / assets.T):
    - x grows from wrist (0, i.e. texture x=629) -> short-sleeve cuff (234, x=863) -> shoulder (395, x=1024).
    - Short sleeve uses x=234..395 (161 px); long sleeve extends x=0..234 with cuff at x=0..29.
    """
    out_w, out_h = 395, 184
    h, w = mask.shape
    if side == "right":
        sx0, sx1 = 0, max(1, x0_t + int((x1_t - x0_t) * 0.06))
    else:
        sx0, sx1 = min(w - 1, x1_t - int((x1_t - x0_t) * 0.06)), w

    smask = mask[:int(h * 0.65), sx0:sx1]
    ys, xs = np.nonzero(smask)
    if len(ys) < 120:
        # No clear sleeve visible: solid fallback sleeve with accent cuff
        sl = np.full((out_h, out_w, 3), fallback_rgb, dtype=np.uint8)
        sl[:, 234:252] = accent_rgb
        sl[:, 0:26] = accent_rgb
        return sl

    srgb = rgb[:int(h * 0.65), sx0:sx1]
    # Measure sleeve orientation from shoulder end to cuff end
    pts = np.stack([xs.astype(np.float32), ys.astype(np.float32)], axis=1)
    mean = pts.mean(axis=0)
    centered = pts - mean
    cov = np.cov(centered.T)
    eigvals, eigvecs = np.linalg.eigh(cov)
    axis = eigvecs[:, 1]  # principal axis along the sleeve
    # Orient axis from cuff -> shoulder (for photo-left sleeve, shoulder is +x; for photo-right sleeve, shoulder is -x)
    if side == "right" and axis[0] < 0:
        axis = -axis
    if side == "left" and axis[0] > 0:
        axis = -axis
    perp = np.array([-axis[1], axis[0]], dtype=np.float32)

    proj_a = centered @ axis
    proj_p = centered @ perp
    a_min, a_max = np.percentile(proj_a, [3, 97])
    p_min, p_max = np.percentile(proj_p, [12, 88])

    # Sample the short sleeve into 161 (along arm: cuff->shoulder) x out_h (around arm)
    short_w = 161
    # Map y around arm using mirrored wrap so top and bottom meet seamlessly
    u = np.linspace(a_min, a_max, short_w)
    v_half = np.linspace(p_min, p_max, out_h // 2)
    v = np.concatenate([v_half, v_half[::-1]])
    uu, vv = np.meshgrid(u, v)
    gx = np.clip(np.round(mean[0] + uu * axis[0] + vv * perp[0]).astype(int), 0, srgb.shape[1] - 1)
    gy = np.clip(np.round(mean[1] + uu * axis[1] + vv * perp[1]).astype(int), 0, srgb.shape[0] - 1)

    short_rgb = srgb[gy, gx].copy()
    short_ok = smask[gy, gx]
    sleeve_mode = _mode_colour(srgb[smask], fallback=fallback_rgb)
    short_rgb[~short_ok] = sleeve_mode

    # Build full 395px sleeve: [0..234 long-sleeve forearm + cuff] + [234..395 short sleeve]
    full = np.full((out_h, out_w, 3), sleeve_mode, dtype=np.uint8)
    full[:, 234:] = short_rgb
    # Extend cuff colour from short sleeve's cuff edge (first 16px) to long-sleeve wrist (x=0..26)
    cuff_col = _mode_colour(short_rgb[:, :16].reshape(-1, 3), fallback=accent_rgb)
    full[:, :26] = cuff_col
    return full


def _detect_collar_colour(rgb, mask, x0_t, x1_t, fallback):
    """Samples the collar trim around the top-center neckline by colour mode."""
    h, w = mask.shape
    cx = (x0_t + x1_t) // 2
    half = max(10, int((x1_t - x0_t) * 0.22))
    x_a, x_b = max(0, cx - half), min(w, cx + half)
    # Find the first opaque pixels per column in the neckline region
    samples = []
    for x in range(x_a, x_b):
        ys = np.nonzero(mask[:int(h * 0.30), x])[0]
        if len(ys) > 0:
            y0 = int(ys[0])
            y1 = min(h, y0 + max(4, int(h * 0.035)))
            samples.append(rgb[y0:y1, x])
    if not samples:
        return fallback
    pts = np.concatenate(samples, axis=0)
    return _mode_colour(pts, fallback=fallback)


def photo_to_kit(im, shorts_rgb=None, socks_rgb=None, trim_rgb=None, emblem=None, use_rembg=True):
    """Converts a front jersey photo into a 1024x512 RGBA PES 2013 kit texture + detected colours dict.

    Returns (kit_rgba_image, info_dict) where info_dict has primary, secondary, collar, shorts, socks RGBs.
    """
    cut, mask = remove_background(im, use_rembg=use_rembg)
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        raise ValueError("Could not detect a jersey in this image.")
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1

    arr = np.asarray(cut, dtype=np.uint8)[y0:y1, x0:x1]
    rgb = arr[..., :3]
    cmask = mask[y0:y1, x0:x1]

    x0_t, x1_t, _ = _detect_torso_bounds(cmask)
    dom = dominant_colours(rgb[cmask], k=3)
    primary, secondary, third = dom[0], dom[1], dom[2]
    collar = trim_rgb or _detect_collar_colour(rgb, cmask, x0_t, x1_t, primary)

    # Smart defaults for shorts & socks if not overridden
    if shorts_rgb is None:
        # Use primary if dark/saturated, or secondary if primary is very light
        shorts_rgb = primary
    if socks_rgb is None:
        socks_rgb = primary

    # 1. Front torso (328x275 -> x=29..357, y=0..275)
    front = _project_torso_front(rgb, cmask, x0_t, x1_t, out_w=328, out_h=275)
    # 2. Clean sponsor-free back (277x275 -> x=357..605 [248px] + x=0..29 [29px])
    back = _synthesize_back(front, back_w=277, out_h=275)

    # Assemble 1024x512 canvas
    canvas = np.zeros((kit13.H, kit13.W, 4), dtype=np.uint8)
    canvas[..., 3] = 255

    # Torso wrap
    canvas[0:275, 29:357, :3] = front
    canvas[0:275, 357:605, :3] = back[:, :248]
    canvas[0:275, 0:29, :3] = back[:, 248:277]

    # Soften the two side seams (x=29 and x=357) over +/-4 px
    for seam in (29, 357):
        left_c = canvas[0:275, seam - 4:seam, :3].astype(np.float32)
        right_c = canvas[0:275, seam:seam + 4, :3].astype(np.float32)
        mid = 0.5 * (left_c[:, -1:] + right_c[:, :1])
        for k in range(4):
            w_b = (k + 1) / 5.0
            canvas[0:275, seam - 4 + k, :3] = np.clip(left_c[:, k] * (1 - w_b * 0.5) + mid[:, 0] * (w_b * 0.5), 0, 255)
            canvas[0:275, seam + 3 - k, :3] = np.clip(right_c[:, 3 - k] * (1 - w_b * 0.5) + mid[:, 0] * (w_b * 0.5), 0, 255)

    # 3. Collar strip (605..629, 0..286)
    cx0, cy0, cx1, cy1 = assets.T["collar_strip"]
    canvas[cy0:cy1, cx0:cx1, :3] = collar
    canvas[286:512, 605:629, :3] = shorts_rgb

    # 4. Captain armband (the two verified boxes)
    for ax0, ay0, ax1, ay1 in assets.T["armbands"]:
        canvas[ay0:ay1, ax0:ax1, :3] = assets.ARMBAND

    # 5. Sleeves (629..1024: right y=0..184, left y=184..373)
    sl_r = _extract_sleeve(rgb, cmask, "right", x0_t, x1_t, primary, secondary)
    sl_l = _extract_sleeve(rgb, cmask, "left", x0_t, x1_t, primary, secondary)
    canvas[0:184, 629:1024, :3] = sl_r
    canvas[184:368, 629:1024, :3] = sl_l
    canvas[368:373, 629:1024, :3] = sl_l[-1:]

    # 6. Shorts (0..605, 275..512) with subtle waistband + side accent stripes
    canvas[275:512, 0:605, :3] = shorts_rgb
    waist = tuple(max(0, int(c * 0.85)) for c in shorts_rgb)
    canvas[286:301, 0:605, :3] = waist
    # Side accent stripes (x~55 and x~330 per doc 18) if secondary differs from shorts
    if np.linalg.norm(np.array(secondary) - np.array(shorts_rgb)) > 35:
        canvas[301:498, 52:59, :3] = secondary
        canvas[301:498, 327:334, :3] = secondary
        canvas[494:500, 0:605, :3] = secondary

    # 7. Socks (629..1024, 373..512) with matching top band
    canvas[373:512, 629:1024, :3] = socks_rgb
    sock_band = secondary if np.linalg.norm(np.array(secondary) - np.array(socks_rgb)) > 35 else collar
    canvas[378:396, 629:1024, :3] = sock_band

    kit_im = Image.fromarray(canvas, "RGBA")

    # Optional club emblem stamped onto shorts right leg (x~95, y~468 per doc 18)
    if emblem is not None:
        emb = emblem.convert("RGBA")
        emb.thumbnail((34, 34), Image.LANCZOS)
        kit_im.alpha_composite(emb, (95 - emb.width // 2, 466 - emb.height // 2))

    info = {
        "primary": primary,
        "secondary": secondary,
        "third": third,
        "collar": collar,
        "shorts": shorts_rgb,
        "socks": socks_rgb,
    }
    return kit_im, info


# ------------------------------------------------------------------ batch folder matching & install

def _norm(text):
    s = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def detect_slot(filename):
    """Detects pa/pb/ga/gb from a filename (defaults to 'pa')."""
    base = os.path.splitext(os.path.basename(filename))[0]
    for code, pat in _SLOT_PATTERNS:
        if pat.search(base):
            return code
    return "pa"


def match_team(text, teams):
    """Matches a filename or folder name against [(team_id, team_name), ...]. Returns (id, name) or None."""
    n = _norm(text)
    if not n:
        return None
    # Strip slot keywords from candidate
    clean = re.sub(r"\b(pa|pb|ga|gb|home|away|local|visita|visitante|titular|suplente|alternativa|alternativo|gk1?|gk2|arquero1?|arquero2|portero|goalkeeper|kit|camiseta|1st|2nd|3rd|third|2024|2025|2026|2027)\b", "", n)
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        return None

    best, best_score = None, 0.0
    c_tokens = set(clean.split())
    for tid, tname in teams:
        tn = _norm(tname)
        if not tn:
            continue
        if clean == tn or tn in clean or clean in tn:
            score = 100.0 + min(len(clean), len(tn))
        else:
            t_tokens = set(tn.split()) - {"de", "del", "la", "cd", "csd", "club", "deportes", "deportivo", "fc", "cf"}
            c_clean = c_tokens - {"de", "del", "la", "cd", "csd", "club", "deportes", "deportivo", "fc", "cf"}
            if not t_tokens or not c_clean:
                continue
            inter = len(t_tokens & c_clean)
            if inter == 0:
                continue
            score = 50.0 * inter / max(len(t_tokens), len(c_clean)) + inter
        if score > best_score:
            best_score = score
            best = (tid, tname)
    return best if best_score >= 25.0 else None


def scan_batch_folder(folder, teams):
    """Scans folder (and 1 level of subfolders) for kit photos and matches them to teams and slots.

    Returns list of dicts: {"path", "team_id", "team_name", "slot"}.
    """
    jobs = []
    for root, dirs, files in os.walk(folder):
        rel = os.path.relpath(root, folder)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if depth > 1:
            dirs[:] = []
            continue
        folder_hint = "" if rel == "." else os.path.basename(root)
        for fn in sorted(files):
            if os.path.splitext(fn)[1].lower() not in IMAGE_EXTS:
                continue
            full = os.path.join(root, fn)
            stem = os.path.splitext(fn)[0]
            slot = detect_slot(fn)
            hit = match_team(stem, teams) or (match_team(folder_hint, teams) if folder_hint else None)
            if hit:
                jobs.append({"path": full, "team_id": hit[0], "team_name": hit[1], "slot": slot})
    return jobs


def batch_install(jobs, uni, font_path=None, use_rembg=True, progress=None):
    """Generates and installs all matched jobs into kitserver GDB\\uni. Returns (installed_count, errors)."""
    done, errors = 0, []
    for i, job in enumerate(jobs):
        if progress:
            progress(i, len(jobs), job)
        try:
            with Image.open(job["path"]) as src:
                kit_im, info = photo_to_kit(src, use_rembg=use_rembg)
            numbers, font = kitmaker.plain_set(info["primary"], info["shorts"], font_path=font_path)
            vals = kitmaker.colour_keys(kit_im)
            vals["description"] = '"%s (%s)"' % (job["team_name"].replace('"', "'"), job["slot"].upper())
            kitmaker.install(uni, job["team_id"], job["team_name"], job["slot"], kit_im, vals, numbers, font)
            done += 1
        except Exception as e:
            errors.append((job["path"], str(e)))
    return done, errors
