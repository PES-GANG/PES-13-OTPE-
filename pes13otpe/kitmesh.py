"""The 3D shape of a PES 2013 kit on its 1024x512 texture layout (kit13.REGIONS). Pure Python: used by the Blender
script and by the 3D preview. Every part is a list of grids (positions in metres, texture pixels); front is -y.
The shape is a stand-in for the game's model; sleeve and sock orientation are assumed.
"""

import math


def _lerp(x, pts):
    if x <= pts[0][0]:
        return pts[0][1]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / float(x1 - x0)
    return pts[-1][1]


# Body angle (0 = front, 90 = player's left, 180 = back) of each column of the torso/shorts wrap (period 605 px).
_WRAP = ((29, -90.0), (195, 0.0), (357, 90.0), (493, 180.0), (634, 270.0))


def wrap_angle(u):
    return _lerp(u, _WRAP) if u >= 29 else _lerp(u + 605, _WRAP) - 360.0


def point(angle, rx, ry, z, cx=0.0):
    t = math.radians(angle)
    return (cx + rx * math.sin(t), -ry * math.cos(t), z)


def shirt(grid):
    # (texture y, height, half width, half depth)
    rows = ((0, 1.560, 0.075, 0.070), (22, 1.515, 0.180, 0.105), (55, 1.455, 0.222, 0.122),
            (100, 1.370, 0.205, 0.130), (170, 1.200, 0.180, 0.115), (230, 1.060, 0.188, 0.120),
            (274, 0.960, 0.196, 0.126))
    us = sorted(set(list(range(0, 606, 11)) + [29, 195, 357, 493, 605]))
    grid([[point(wrap_angle(u), rx, ry, z) for u in us] for y, z, rx, ry in rows],
         [[_px(u, y) for u in us] for y, z, rx, ry in rows])


def collar(grid):
    n = 48
    rows = ((605, 1.560, 0.076, 0.071), (629, 1.585, 0.072, 0.068))
    grid([[point(360.0 * i / n, rx, ry, z) for i in range(n + 1)] for x, z, rx, ry in rows],
         [[_px(x, 286.0 * i / n) for i in range(n + 1)] for x, z, rx, ry in rows])


def _sleeve(sign, y0, y1, sleeve_x0):
    def build(grid):
        # (texture x, distance along the arm, radius); x 1024 = shoulder, 863 = short cuff, 629 = wrist
        steps = [(1024, 0.0, 0.082), (975, 0.07, 0.074), (920, 0.15, 0.064), (863, 0.23, 0.056)]
        if sleeve_x0 < 863:
            steps += [(770, 0.37, 0.047), (700, 0.47, 0.040), (629, 0.57, 0.034)]
        a = math.radians(50.0)
        dx, dz = sign * math.cos(a), -math.sin(a)            # direction of the arm
        ux, uz = sign * math.sin(a), math.cos(a)             # "up" of the arm
        n = 32
        xyz, uvs = [], []
        for x, s, r in steps:
            cx, cz = sign * 0.185 + dx * s, 1.452 + dz * s
            row, row_uv = [], []
            for i in range(n + 1):
                t = i / float(n)
                phi = (t - 0.5) * 2.0 * math.pi               # the middle of the strip is on top of the arm
                up = math.cos(phi) * r
                row.append((cx + ux * up, -sign * math.sin(phi) * r, cz + uz * up))
                row_uv.append(_px(x, y0 + (y1 - y0) * t))
            xyz.append(row)
            uvs.append(row_uv)
        grid(xyz, uvs)
    return build


def shorts(grid):
    us = sorted(set(list(range(0, 606, 11)) + [29, 195, 357, 493, 605]))
    rows = ((286, 0.985, 0.200, 0.130), (330, 0.915, 0.208, 0.138), (375, 0.845, 0.206, 0.132))
    grid([[point(wrap_angle(u), rx, ry, z) for u in us] for y, z, rx, ry in rows],
         [[_px(u, y) for u in us] for y, z, rx, ry in rows])
    legs = ((375, 0.845, 0.100, 0.106, 0.132), (440, 0.710, 0.115, 0.100, 0.112), (498, 0.590, 0.122, 0.092, 0.100))
    # each leg takes half of the wrap: right leg back(493..605) + right side + front(0..195); left leg 195..493
    for sign, spans in ((-1.0, ((493, 605), (0, 195))), (1.0, ((195, 493),))):
        for u0, u1 in spans:
            cols = sorted(set([u0, u1] + [u for u in range(u0, u1, 11)]))
            xyz, uvs = [], []
            for y, z, cx, rx, ry in legs:
                xyz.append([point(wrap_angle(u), rx, ry, z, sign * cx) for u in cols])
                uvs.append([_px(u, y) for u in cols])
            grid(xyz, uvs)
        # inner thigh: the front and back centre columns stretched
        for u, a0 in ((195, 0.0), (493, 180.0)):
            step = (-1.0 if sign > 0 else 1.0) * (1.0 if u == 195 else -1.0)
            angles = [a0 + step * 90.0 * i / 8.0 for i in range(9)]
            grid([[point(a, rx, ry, z, sign * cx) for a in angles] for y, z, cx, rx, ry in legs],
                 [[_px(u, y) for a in angles] for y, z, cx, rx, ry in legs])


def _sock(sign, x0, x1):
    def build(grid):
        rows = ((373, 0.470, 0.062, 0.066), (400, 0.420, 0.066, 0.072), (450, 0.270, 0.054, 0.058),
                (490, 0.130, 0.043, 0.047), (512, 0.070, 0.046, 0.062))
        n = 32
        xyz, uvs = [], []
        for y, z, rx, ry in rows:
            row, row_uv = [], []
            for i in range(n + 1):
                t = i / float(n)
                angle = (t - 0.25) * 360.0                    # front of the sock a quarter into its half
                if sign < 0:
                    angle = -angle                            # the right sock is mirrored in the texture
                row.append(point(angle, rx, ry, z, sign * 0.122))
                row_uv.append(_px(x0 + (x1 - x0) * t, y))
            xyz.append(row)
            uvs.append(row_uv)
        grid(xyz, uvs)
    return build


def body(grid):
    """The mannequin (no texture)."""
    n = 20

    def tube(p0, p1, r0, r1):
        grid([[(p[0] + r * math.cos(2 * math.pi * i / n), p[1] + r * math.sin(2 * math.pi * i / n), p[2])
               for i in range(n + 1)] for p, r in ((p0, r0), (p1, r1))], [[(0, 0)] * (n + 1)] * 2)

    tube((0, 0, 1.54), (0, 0, 1.66), 0.052, 0.052)
    tube((0, 0, 1.66), (0, 0, 1.74), 0.065, 0.095)
    tube((0, 0, 1.74), (0, 0, 1.84), 0.095, 0.02)
    for s in (-1, 1):
        tube((s * 0.33, 0, 1.29), (s * 0.55, 0, 1.02), 0.04, 0.028)
        tube((s * 0.122, 0, 0.60), (s * 0.122, 0, 0.46), 0.062, 0.055)
        tube((s * 0.122, -0.03, 0.07), (s * 0.122, -0.04, 0.0), 0.06, 0.07)


def _px(x, y):
    return (x, y)


# name -> builder(grid)
PARTS = (("Shirt", shirt), ("Collar", collar), ("Sleeve right", _sleeve(-1.0, 0, 184, 863)),
         ("Sleeve left", _sleeve(1.0, 184, 372, 863)), ("Shorts", shorts), ("Sock right", _sock(-1.0, 629, 829)),
         ("Sock left", _sock(1.0, 829, 1024)))


def grids(builder):
    out = []
    builder(lambda xyz, uvs: out.append((xyz, uvs)))
    return out
