"""PES 13 OTPE kit studio, run inside Blender 4.x/5.x:  blender --factory-startup --python blender_addon.py -- kit.png

A player's kit built on the real 1024x512 PES 2013 layout (kit13.REGIONS), so what is painted on the 3D model
lands on the kit.png itself. The mesh is only a stand-in for the game's: use it to place colours and logos.
"""

import math
import sys

import bmesh
import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Euler

W, H = 1024.0, 512.0
IMAGE = [None]


def _uv(x, y):
    return (x / W, 1.0 - y / H)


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


def grid(bm, uvl, xyz, uvs):
    verts = [[bm.verts.new(p) for p in row] for row in xyz]
    for r in range(len(verts) - 1):
        for c in range(len(verts[r]) - 1):
            f = bm.faces.new((verts[r][c], verts[r][c + 1], verts[r + 1][c + 1], verts[r + 1][c]))
            f.smooth = True
            for loop, uv in zip(f.loops, (uvs[r][c], uvs[r][c + 1], uvs[r + 1][c + 1], uvs[r + 1][c])):
                loop[uvl].uv = uv


def new_object(name, build, material):
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    build(bm, uvl)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(material)
    return obj


def point(angle, rx, ry, z, cx=0.0):
    t = math.radians(angle)
    return (cx + rx * math.sin(t), -ry * math.cos(t), z)


def shirt(bm, uvl):
    # (texture y, height, half width, half depth)
    rows = ((0, 1.560, 0.075, 0.070), (22, 1.515, 0.180, 0.105), (55, 1.455, 0.222, 0.122),
            (100, 1.370, 0.205, 0.130), (170, 1.200, 0.180, 0.115), (230, 1.060, 0.188, 0.120),
            (274, 0.960, 0.196, 0.126))
    us = sorted(set(list(range(0, 606, 11)) + [29, 195, 357, 493, 605]))
    grid(bm, uvl, [[point(wrap_angle(u), rx, ry, z) for u in us] for y, z, rx, ry in rows],
         [[_uv(u, y) for u in us] for y, z, rx, ry in rows])


def collar(bm, uvl):
    n = 48
    rows = ((605, 1.560, 0.076, 0.071), (629, 1.585, 0.072, 0.068))
    grid(bm, uvl, [[point(360.0 * i / n, rx, ry, z) for i in range(n + 1)] for x, z, rx, ry in rows],
         [[_uv(x, 286.0 * i / n) for i in range(n + 1)] for x, z, rx, ry in rows])


def _sleeve(sign, y0, y1, sleeve_x0):
    def build(bm, uvl):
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
                row_uv.append(_uv(x, y0 + (y1 - y0) * t))
            xyz.append(row)
            uvs.append(row_uv)
        grid(bm, uvl, xyz, uvs)
    return build


def shorts(bm, uvl):
    us = sorted(set(list(range(0, 606, 11)) + [29, 195, 357, 493, 605]))
    rows = ((286, 0.985, 0.200, 0.130), (330, 0.915, 0.208, 0.138), (375, 0.845, 0.206, 0.132))
    grid(bm, uvl, [[point(wrap_angle(u), rx, ry, z) for u in us] for y, z, rx, ry in rows],
         [[_uv(u, y) for u in us] for y, z, rx, ry in rows])
    legs = ((375, 0.845, 0.100, 0.106, 0.132), (440, 0.710, 0.115, 0.100, 0.112), (498, 0.590, 0.122, 0.092, 0.100))
    # each leg takes half of the wrap: right leg back(493..605) + right side + front(0..195); left leg 195..493
    for sign, spans in ((-1.0, ((493, 605), (0, 195))), (1.0, ((195, 493),))):
        for u0, u1 in spans:
            cols = sorted(set([u0, u1] + [u for u in range(u0, u1, 11)]))
            xyz, uvs = [], []
            for y, z, cx, rx, ry in legs:
                xyz.append([point(wrap_angle(u), rx, ry, z, sign * cx) for u in cols])
                uvs.append([_uv(u, y) for u in cols])
            grid(bm, uvl, xyz, uvs)
        # inner thigh: the front and back centre columns stretched
        for u, a0 in ((195, 0.0), (493, 180.0)):
            step = (-1.0 if sign > 0 else 1.0) * (1.0 if u == 195 else -1.0)
            angles = [a0 + step * 90.0 * i / 8.0 for i in range(9)]
            grid(bm, uvl, [[point(a, rx, ry, z, sign * cx) for a in angles] for y, z, cx, rx, ry in legs],
                 [[_uv(u, y) for a in angles] for y, z, cx, rx, ry in legs])


def _sock(sign, x0, x1):
    def build(bm, uvl):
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
                row_uv.append(_uv(x0 + (x1 - x0) * t, y))
            xyz.append(row)
            uvs.append(row_uv)
        grid(bm, uvl, xyz, uvs)
    return build


def mannequin():
    mat = bpy.data.materials.new("Skin")
    mat.diffuse_color = (0.12, 0.13, 0.16, 1.0)
    parts = []

    def tube(p0, p1, r0, r1):
        def build(bm, uvl):
            n = 20
            grid(bm, uvl, [[(p[0] + r * math.cos(2 * math.pi * i / n), p[1] + r * math.sin(2 * math.pi * i / n), p[2])
                            for i in range(n + 1)] for p, r in ((p0, r0), (p1, r1))],
                 [[(0, 0)] * (n + 1)] * 2)
        o = new_object("Body", build, mat)
        o.hide_select = True
        parts.append(o)

    tube((0, 0, 1.54), (0, 0, 1.66), 0.052, 0.052)
    tube((0, 0, 1.66), (0, 0, 1.74), 0.065, 0.095)
    tube((0, 0, 1.74), (0, 0, 1.84), 0.095, 0.02)
    for s in (-1, 1):
        tube((s * 0.33, 0, 1.29), (s * 0.55, 0, 1.02), 0.04, 0.028)
        tube((s * 0.122, 0, 0.60), (s * 0.122, 0, 0.46), 0.062, 0.055)
        tube((s * 0.122, -0.03, 0.07), (s * 0.122, -0.04, 0.0), 0.06, 0.07)


# ------------------------------------------------------------------ operators and panel
class OTPE_OT_Save(bpy.types.Operator):
    bl_idname = "otpe.save"
    bl_label = "Save to OTPE"

    def execute(self, context):
        IMAGE[0].save()
        self.report({"INFO"}, "Saved: OTPE reloads the kit by itself.")
        return {"FINISHED"}


class OTPE_OT_View(bpy.types.Operator):
    bl_idname = "otpe.view"
    bl_label = "View"
    side: StringProperty(default="front")

    def execute(self, context):
        turn = {"front": 0.0, "back": 180.0, "left": 90.0, "right": -90.0}[self.side]
        for area in context.screen.areas:
            if area.type == "VIEW_3D":
                frame(area, turn)
        return {"FINISHED"}


class OTPE_OT_Stamp(bpy.types.Operator, ImportHelper):
    bl_idname = "otpe.stamp"
    bl_label = "Load logo (PNG)"
    filter_glob: StringProperty(default="*.png;*.webp;*.jpg", options={"HIDDEN"})

    def execute(self, context):
        tex = bpy.data.textures.new("Logo", type="IMAGE")
        tex.image = bpy.data.images.load(self.filepath, check_existing=True)
        brush = context.tool_settings.image_paint.brush
        brush.texture_slot.texture = tex
        brush.texture_slot.map_mode = "STENCIL"
        brush.color = (1.0, 1.0, 1.0)
        brush.strength = 1.0
        return {"FINISHED"}


class OTPE_OT_NoStamp(bpy.types.Operator):
    bl_idname = "otpe.no_stamp"
    bl_label = "Normal brush"

    def execute(self, context):
        slot = context.tool_settings.image_paint.brush.texture_slot
        slot.texture = None
        slot.map_mode = "TILED"
        return {"FINISHED"}


class OTPE_PT_Panel(bpy.types.Panel):
    bl_label = "PES 13 OTPE kit studio"
    bl_idname = "OTPE_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "OTPE"

    def draw(self, context):
        layout = self.layout
        row = layout.row(align=True)
        for side in ("front", "back", "left", "right"):
            row.operator("otpe.view", text=side.title()).side = side
        ts = context.tool_settings.image_paint
        brush = ts.brush
        if brush is not None:
            ups = getattr(ts, "unified_paint_settings", None) or getattr(context.tool_settings,
                                                                         "unified_paint_settings", None)
            owner = ups if ups is not None and getattr(ups, "use_unified_color", False) else brush
            box = layout.box()
            box.label(text="Brush")
            box.prop(owner, "color", text="")
            box.prop(brush, "size")
            box.prop(brush, "strength")
        box = layout.box()
        box.label(text="Logos")
        box.operator("otpe.stamp")
        box.operator("otpe.no_stamp")
        box.label(text="Right drag: move; Shift: size")
        row = layout.row()
        row.scale_y = 1.8
        row.operator("otpe.save", icon="FILE_TICK")


CLASSES = (OTPE_OT_Save, OTPE_OT_View, OTPE_OT_Stamp, OTPE_OT_NoStamp, OTPE_PT_Panel)


def frame(area, turn):
    r3d = area.spaces.active.region_3d
    r3d.view_perspective = "PERSP"
    r3d.view_location = (0.0, 0.0, 0.92)
    r3d.view_distance = 3.0
    r3d.view_rotation = Euler((math.radians(86.0), 0.0, math.radians(turn)), "XYZ").to_quaternion()


def build_scene(path):
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    img = bpy.data.images.load(path)
    IMAGE[0] = img
    mat = bpy.data.materials.new("Kit")
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = img
    nodes.active = tex                                        # what Texture Paint paints on
    mat.node_tree.links.new(tex.outputs["Color"], nodes.get("Principled BSDF").inputs["Base Color"])
    objs = [new_object("Shirt", shirt, mat), new_object("Collar", collar, mat),
            new_object("Sleeve right", _sleeve(-1.0, 0, 184, 863), mat),
            new_object("Sleeve left", _sleeve(1.0, 184, 372, 863), mat),
            new_object("Shorts", shorts, mat),
            new_object("Sock right", _sock(-1.0, 629, 829), mat),
            new_object("Sock left", _sock(1.0, 829, 1024), mat)]
    mannequin()
    # one object, so the whole kit is painted without changing the selection
    for ob in bpy.data.objects:
        ob.select_set(ob in objs)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    objs[0].name = "Kit"
    return objs[0], img


def setup_window(tries=[0]):
    """Switches to Texture Paint and prepares both editors (runs from a timer, after the window exists)."""
    win = bpy.context.window_manager.windows[0]
    ws = bpy.data.workspaces.get("Texture Paint")
    if ws is not None and win.workspace != ws and tries[0] < 20:
        win.workspace = ws
        tries[0] += 1
        return 0.2
    kit = bpy.data.objects["Kit"]
    win.view_layer.objects.active = kit
    kit.select_set(True)
    for area in win.screen.areas:
        region = next((r for r in area.regions if r.type == "WINDOW"), None)
        if area.type == "IMAGE_EDITOR":
            area.spaces.active.image = IMAGE[0]
            area.spaces.active.mode = "PAINT"
            with bpy.context.temp_override(window=win, area=area, region=region):
                bpy.ops.image.view_all(fit_view=True)
        elif area.type == "VIEW_3D":
            space = area.spaces.active
            space.shading.type = "SOLID"
            space.shading.light = "STUDIO"
            space.shading.color_type = "TEXTURE"
            space.show_region_ui = True
            frame(area, 0.0)
            for r in area.regions:                            # open the OTPE tab (Blender 4.2+)
                if r.type == "UI":
                    try:
                        r.active_panel_category = "OTPE"
                    except (AttributeError, TypeError, ValueError):
                        pass
            try:
                with bpy.context.temp_override(window=win, area=area, region=region):
                    if kit.mode != "TEXTURE_PAINT":
                        bpy.ops.object.mode_set(mode="TEXTURE_PAINT")
            except RuntimeError as exc:
                print("texture paint:", exc)
    paint = bpy.context.scene.tool_settings.image_paint
    paint.mode = "IMAGE"
    paint.canvas = IMAGE[0]
    return None


def main(path):
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.context.preferences.view.show_splash = False
    build_scene(path)
    if not bpy.app.background:
        bpy.app.timers.register(setup_window, first_interval=0.3)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1])
