"""Render a VRM's face and upper body to PNG, to look at a model without opening Blender's window.

  blender -b --python desk/avatar/preview_vrm.py -- <model.vrm> <out.png> [front|side]
"""
import math
import os
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
src, out = os.path.abspath(argv[0]), os.path.abspath(argv[1])
view = argv[2] if len(argv) > 2 else "front"

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.preferences.addon_enable(module="bl_ext.user_default.vrm")
bpy.ops.import_scene.vrm(filepath=src)
scene = bpy.context.scene

arm = next(o for o in scene.objects if o.type == "ARMATURE")
head = next((b for b in arm.data.bones if b.name.lower() in ("head", "j_bip_c_head")), None)
hz = (arm.matrix_world @ head.head_local).z if head else 1.45
target = Vector((0, 0, hz + 0.02))
dist = 0.85
pos = Vector((0, -dist, hz)) if view == "front" else Vector((dist * 0.75, -dist * 0.65, hz + 0.05))
bpy.ops.object.camera_add(location=pos)
cam = bpy.context.object
cam.rotation_euler = (target - pos).to_track_quat("-Z", "Y").to_euler()
cam.data.lens = 50
scene.camera = cam
bpy.ops.object.light_add(type="SUN", location=(1, -2, 3))
bpy.context.object.data.energy = 3.0
bpy.context.object.rotation_euler = (math.radians(50), 0, math.radians(20))
world = bpy.data.worlds.new("W")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.05, 0.06, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 1.0
for engine in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
    try:
        scene.render.engine = engine
        break
    except TypeError:
        continue
scene.view_settings.view_transform = "Standard"
scene.render.resolution_x, scene.render.resolution_y = 700, 800
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
print("PREVIEW_DONE", out, "head z", round(hz, 3))
