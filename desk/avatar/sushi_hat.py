"""AI Tatsuki's hat: a cute salmon nigiri, modelled in Blender by script.

  blender -b --python desk/avatar/sushi_hat.py -- <out folder>

Writes <out>/sushi_hat.blend, sushi_hat.glb (to put on the VRM's head later) and sushi_hat.png (a preview render).
Sizes are in metres; the bottom of the rice sits at z = 0 and the hat faces -Y (the way a Blender/VRM character faces).
The salmon's texture is drawn here (no outside images), so the hat exports with its colours.
"""
import math
import os
import random
import sys

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = os.path.abspath(argv[0] if argv else os.path.join(os.getcwd(), "hat-out"))
os.makedirs(OUT, exist_ok=True)
random.seed(7)

RICE = (0.19, 0.115, 0.055)   # width (x), depth (y), height (z)
SALMON_LEN, SALMON_W, SALMON_T = 0.235, 0.13, 0.016


def srgb(h):
    """'#rrggbb' -> linear RGBA, the way Blender stores colours."""
    out = []
    for i in (1, 3, 5):
        c = int(h[i:i + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return (*out, 1.0)


def material(name, color, rough=0.55, image=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = srgb(color)
    bsdf.inputs["Roughness"].default_value = rough
    if image is not None:
        tex = m.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = image
        m.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return m


def apply_all(obj):
    bpy.context.view_layer.objects.active = obj
    for mod in list(obj.modifiers):
        bpy.ops.object.modifier_apply(modifier=mod.name)


def shade_smooth(obj):
    for p in obj.data.polygons:
        p.use_smooth = True


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# ---------- rice: a soft, slightly lumpy block ----------
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, RICE[2] / 2))
rice = bpy.context.object
rice.name = "Rice"
rice.scale = RICE
bpy.ops.object.transform_apply(scale=True)
bev = rice.modifiers.new("round", "BEVEL")
bev.width, bev.segments, bev.limit_method = 0.026, 8, "NONE"
sub = rice.modifiers.new("smooth", "SUBSURF")
sub.levels = 2
apply_all(rice)
tex = bpy.data.textures.new("lumps", "CLOUDS")
tex.noise_scale = 0.018
disp = rice.modifiers.new("lumps", "DISPLACE")
disp.texture, disp.strength, disp.mid_level = tex, 0.004, 0.5
apply_all(rice)
shade_smooth(rice)
rice.data.materials.append(material("Rice", "#fbf7ee", 0.8))

# ---------- rice grains on the sides and front ----------
grains = []
for _ in range(300):
    ang = random.uniform(0, 2 * math.pi)
    z = random.uniform(0.006, RICE[2] * 0.82)
    d = Vector((math.cos(ang) * RICE[0], math.sin(ang) * RICE[1], 0)).normalized()
    origin = Vector((d.x * 0.4, d.y * 0.4, z))
    hit, loc, normal, _i = rice.ray_cast(origin, -d)
    if not hit:
        continue
    bpy.ops.mesh.primitive_uv_sphere_add(segments=10, ring_count=6, radius=1, location=loc + normal * 0.0008)
    g = bpy.context.object
    g.scale = (0.0058, 0.003, 0.003)
    g.rotation_euler = (random.uniform(0, 3.14), random.uniform(0, 3.14), random.uniform(0, 3.14))
    grains.append(g)
bpy.ops.object.select_all(action="DESELECT")
for g in grains:
    g.select_set(True)
bpy.context.view_layer.objects.active = grains[0]
bpy.ops.object.join()
grain = bpy.context.object
grain.name = "RiceGrains"
bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
shade_smooth(grain)
grain.data.materials.append(material("Grain", "#ffffff", 0.6))

# ---------- the salmon's texture: orange with pale fat stripes ----------
W, H = 512, 256
img = bpy.data.images.new("SalmonTex", W, H)
base, fat, deep = srgb("#ff7a45"), srgb("#ffd9c2"), srgb("#f0602e")
px = []
for y in range(H):
    v = y / H
    for x in range(W):
        u = x / W
        t = (u * 7.0 + v * 2.2 + 0.08 * math.sin(v * 9 + u * 3)) % 1.0
        if t < 0.13:
            c = fat
        elif t < 0.2:
            k = (t - 0.13) / 0.07
            c = tuple(fat[i] * (1 - k) + base[i] * k for i in range(4))
        else:
            k = min(1.0, abs(v - 0.5) * 1.6)
            c = tuple(base[i] * (1 - k * 0.25) + deep[i] * k * 0.25 for i in range(4))
        px.extend(c)
img.pixels = px
img.filepath_raw = os.path.join(OUT, "salmon.png")
img.file_format = "PNG"
img.save()

# ---------- the salmon slice, draped over the rice ----------
bpy.ops.mesh.primitive_grid_add(x_subdivisions=32, y_subdivisions=14, size=1, calc_uvs=True)
salmon = bpy.context.object
salmon.name = "Salmon"
top = RICE[2] + 0.004
for vtx in salmon.data.vertices:
    x, y = vtx.co.x * SALMON_LEN, vtx.co.y * SALMON_W
    # it rests on the rice and droops past its ends; a little rounded across, the tail end a little thinner
    over = max(0.0, abs(x) - RICE[0] / 2 + 0.01)
    z = top - min(0.03, 3.2 * over ** 1.7) - 1.2 * y * y
    taper = 1.0 - 0.18 * max(0.0, x / (SALMON_LEN / 2))
    vtx.co = Vector((x, y * taper, z))
sol = salmon.modifiers.new("thick", "SOLIDIFY")
sol.thickness, sol.offset = SALMON_T, 1.0
bev2 = salmon.modifiers.new("soft", "BEVEL")
bev2.width, bev2.segments, bev2.limit_method = 0.004, 3, "NONE"
apply_all(salmon)
shade_smooth(salmon)
salmon.data.materials.append(material("Salmon", "#ff7a45", 0.28, img))

# ---------- a cute face on the front of the rice ----------
face_y = -RICE[1] / 2 - 0.002
parts = []


def blob(loc, scale, mat_name, color, rough=0.3):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=10, radius=1, location=loc)
    o = bpy.context.object
    o.scale = scale
    o.data.materials.append(bpy.data.materials.get(mat_name) or material(mat_name, color, rough))
    shade_smooth(o)
    parts.append(o)
    return o


ez = RICE[2] * 0.55
for sx in (-1, 1):
    blob((sx * 0.03, face_y, ez), (0.0085, 0.004, 0.011), "Eye", "#2b1a17", 0.15)
    blob((sx * 0.028, face_y - 0.0035, ez + 0.004), (0.003, 0.0015, 0.003), "EyeShine", "#ffffff", 0.1)
    blob((sx * 0.052, face_y, ez - 0.012), (0.011, 0.002, 0.006), "Cheek", "#ff9db0", 0.6)
crv = bpy.data.curves.new("Smile", "CURVE")
crv.dimensions = "3D"
crv.bevel_depth = 0.0016
spl = crv.splines.new("POLY")
arc = [(math.cos(a) * 0.009, face_y - 0.001, ez - 0.008 - math.sin(a) * 0.006) for a in [math.radians(200 + i * 14) for i in range(11)]]
spl.points.add(len(arc) - 1)
for pt, (x, y, z) in zip(spl.points, arc):
    pt.co = (x, y, z, 1)
mouth = bpy.data.objects.new("Smile", crv)
bpy.context.collection.objects.link(mouth)
bpy.ops.object.select_all(action="DESELECT")
mouth.select_set(True)
bpy.context.view_layer.objects.active = mouth
bpy.ops.object.convert(target="MESH")
mouth = bpy.context.object
mouth.data.materials.append(bpy.data.materials["Eye"])
parts.append(mouth)

# ---------- one object to export, origin at the bottom centre ----------
bpy.ops.object.select_all(action="DESELECT")
for o in [rice, grain, salmon] + parts:
    o.select_set(True)
bpy.context.view_layer.objects.active = rice
bpy.ops.object.join()
hat = bpy.context.object
hat.name = "SushiHat"
bpy.context.scene.cursor.location = (0, 0, 0)
bpy.ops.object.origin_set(type="ORIGIN_CURSOR")

# ---------- preview: soft light, anime-like outline ----------
bpy.ops.object.camera_add(location=(0.26, -0.42, 0.22))
cam = bpy.context.object
direction = Vector((0, 0, 0.035)) - cam.location
cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
cam.data.lens = 70
scene.camera = cam
bpy.ops.object.light_add(type="AREA", location=(0.3, -0.3, 0.5))
key = bpy.context.object
key.data.energy, key.data.size = 60, 0.6
key.rotation_euler = (Vector((0, 0, 0)) - key.location).to_track_quat("-Z", "Y").to_euler()
bpy.ops.object.light_add(type="AREA", location=(-0.4, -0.1, 0.3))
fill = bpy.context.object
fill.data.energy, fill.data.size = 25, 0.8
fill.rotation_euler = (Vector((0, 0, 0)) - fill.location).to_track_quat("-Z", "Y").to_euler()
world = bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs["Color"].default_value = srgb("#2a2c33")
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.6
for engine in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT"):
    try:
        scene.render.engine = engine
        break
    except TypeError:
        continue
scene.render.resolution_x = scene.render.resolution_y = 900
scene.render.film_transparent = False
scene.render.use_freestyle = False
scene.render.line_thickness = 1.4
scene.view_settings.view_transform = "Standard"
scene.render.filepath = os.path.join(OUT, "sushi_hat.png")
bpy.ops.render.render(write_still=True)

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "sushi_hat.blend"))
bpy.ops.object.select_all(action="DESELECT")
hat.select_set(True)
bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, "sushi_hat.glb"), export_format="GLB", use_selection=True)
print("SUSHI_HAT_DONE", OUT)
