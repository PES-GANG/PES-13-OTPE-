"""PES 13 OTPE kit studio, run inside Blender 4.x/5.x:  blender --factory-startup --python blender_addon.py -- kit.png

A player's kit built on the real 1024x512 PES 2013 layout (kit13.REGIONS), so what is painted on the 3D model
lands on the kit.png itself. The mesh is only a stand-in for the game's: use it to place colours and logos.
"""

import math
import os
import sys

import bmesh
import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ImportHelper
from mathutils import Euler

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kitmesh                                                             # noqa: E402

W, H = 1024.0, 512.0
IMAGE = [None]


def _uv(x, y):
    return (x / W, 1.0 - y / H)


def grid(bm, uvl, xyz, uvs):
    verts = [[bm.verts.new(p) for p in row] for row in xyz]
    for r in range(len(verts) - 1):
        for c in range(len(verts[r]) - 1):
            f = bm.faces.new((verts[r][c], verts[r][c + 1], verts[r + 1][c + 1], verts[r + 1][c]))
            f.smooth = True
            for loop, uv in zip(f.loops, (uvs[r][c], uvs[r][c + 1], uvs[r + 1][c + 1], uvs[r + 1][c])):
                loop[uvl].uv = uv


def new_object(name, grids, material):
    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("UVMap")
    for xyz, uvs in grids:
        grid(bm, uvl, xyz, [[_uv(*p) for p in row] for row in uvs])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.data.materials.append(material)
    return obj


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
    objs = [new_object(name, kitmesh.grids(build), mat) for name, build in kitmesh.PARTS]
    skin = bpy.data.materials.new("Skin")
    skin.diffuse_color = (0.12, 0.13, 0.16, 1.0)
    new_object("Body", kitmesh.grids(kitmesh.body), skin).hide_select = True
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
