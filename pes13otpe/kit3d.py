"""3D preview of a kit without a GPU library: the surfaces of kitmesh are sampled into dense points once, and each
view rotates them and paints them back to front (numpy)."""

import math

import numpy as np

from . import kitmesh

SKIN = (70, 74, 86)
BACKGROUND = (58, 62, 70)


def _sample(xyz, uvs, step):
    """Points, texture pixels and normals of one grid, about `step` metres apart."""
    p, t = np.array(xyz, np.float32), np.array(uvs, np.float32)
    for r in range(len(p) - 1):
        for c in range(len(p[0]) - 1):
            q = (p[r, c], p[r, c + 1], p[r + 1, c], p[r + 1, c + 1])
            n = np.cross(q[3] - q[0], q[2] - q[1])
            length = np.linalg.norm(n)
            if length < 1e-12:
                continue
            nu = int(max(np.linalg.norm(q[1] - q[0]), np.linalg.norm(q[3] - q[2])) / step) + 2
            nv = int(max(np.linalg.norm(q[2] - q[0]), np.linalg.norm(q[3] - q[1])) / step) + 2
            u = np.linspace(0, 1, nu, dtype=np.float32)[None, :, None]
            v = np.linspace(0, 1, nv, dtype=np.float32)[:, None, None]
            w = ((1 - u) * (1 - v), u * (1 - v), (1 - u) * v, u * v)
            pts = sum(wi * qi for wi, qi in zip(w, q)).reshape(-1, 3)
            tex = sum(wi * ti for wi, ti in zip(w, (t[r, c], t[r, c + 1], t[r + 1, c], t[r + 1, c + 1])))
            yield pts, tex.reshape(-1, 2), np.broadcast_to(n / length, pts.shape)


class Model:
    def __init__(self, step=0.0024):
        parts = []
        for build, textured in [(b, True) for _, b in kitmesh.PARTS] + [(kitmesh.body, False)]:
            for xyz, uvs in kitmesh.grids(build):
                for pts, tex, nrm in _sample(xyz, uvs, step):
                    parts.append((pts, tex, nrm, np.full(len(pts), textured)))
        self.points, tex, self.normals, self.textured = (np.concatenate(a) for a in zip(*parts))
        self.u = np.clip(tex[:, 0], 0, 1023).astype(np.int32)
        self.v = np.clip(tex[:, 1], 0, 511).astype(np.int32)

    def render(self, kit, yaw, width, height):
        """kit: 1024x512 image; yaw in degrees (0 = front, 180 = back). Returns an (height, width, 3) array."""
        tex = np.asarray(kit.convert("RGB"), np.uint8)
        a = math.radians(yaw)
        c, s = math.cos(a), math.sin(a)
        x, y, z = self.points[:, 0], self.points[:, 1], self.points[:, 2]
        rx, depth = c * x - s * y, s * x + c * y
        scale = min(height / 1.92, width / 1.18)
        px = np.clip((rx * scale + width / 2.0).astype(np.int32), 0, width - 1)
        py = np.clip((height / 2.0 - (z - 0.92) * scale).astype(np.int32), 0, height - 1)
        order = np.argsort(-depth, kind="stable")          # far first: the near points are written last
        colour = np.empty((len(order), 3), np.float32)
        colour[:] = SKIN
        colour[self.textured] = tex[self.v[self.textured], self.u[self.textured]]
        facing = np.abs(s * self.normals[:, 0] + c * self.normals[:, 1])
        colour *= (0.55 + 0.45 * facing)[:, None]
        out = np.empty((height, width, 3), np.uint8)
        out[:] = BACKGROUND
        out[py[order], px[order]] = colour[order].astype(np.uint8)
        return out
