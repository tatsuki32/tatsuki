"""Build AI Tatsuki's 3D model (VRM) from a VRoid base model and the salmon sushi hat.

  blender -b --python desk/avatar/build_tatsuki.py -- <base.vrm> <sushi_hat.blend> <out.vrm>

The base is one of VRoid's own sample models that VRoid released under CC0 ("Sakurada Fumiriya": modification,
use as another character and commercial use allowed, per the model's embedded licence). What changes:
  - hair (and eyebrows) recoloured to Tatsuki's red; eyes to dark brown; clothes to black, like his black turtleneck
  - the sushi hat sits on the head, weighted 100% to the head bone so it moves with it
  - the model's name becomes "AI Tatsuki"
Textures are recoloured in HSV with numpy (Blender's own Python), saved and packed again so the exported VRM carries them.
"""
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Euler, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
BASE, HAT, OUT = (os.path.abspath(a) for a in argv[:3])
WORK = os.path.join(os.path.dirname(OUT), "textures")
os.makedirs(WORK, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.preferences.addon_enable(module="bl_ext.user_default.vrm")
bpy.ops.import_scene.vrm(filepath=BASE)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")


# ---------- recolouring ----------
def rgb_to_hsv(rgb):
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx, mn = rgb.max(-1), rgb.min(-1)
    d = mx - mn
    h = np.zeros_like(mx)
    m = d > 1e-6
    rm = m & (mx == r)
    gm = m & (mx == g) & ~rm
    bm = m & ~rm & ~gm
    h[rm] = ((g - b)[rm] / d[rm]) % 6
    h[gm] = (b - r)[gm] / d[gm] + 2
    h[bm] = (r - g)[bm] / d[bm] + 4
    h = h / 6.0
    s = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0)
    return np.stack([h, s, mx], -1)


def hsv_to_rgb(hsv):
    h, s, v = hsv[..., 0] * 6, hsv[..., 1], hsv[..., 2]
    i = np.floor(h).astype(int) % 6
    f = h - np.floor(h)
    p, q, t = v * (1 - s), v * (1 - s * f), v * (1 - s * (1 - f))
    out = np.zeros(hsv.shape)
    for k, (a, b, c) in enumerate([(v, t, p), (q, v, p), (p, v, t), (p, q, v), (t, p, v), (v, p, q)]):
        sel = i == k
        out[..., 0][sel], out[..., 1][sel], out[..., 2][sel] = a[sel], b[sel], c[sel]
    return out


def recolor(image, fn):
    w, h = image.size
    px = np.empty(w * h * 4, dtype=np.float32)
    image.pixels.foreach_get(px)
    px = px.reshape(-1, 4)
    hsv = rgb_to_hsv(px[:, :3].astype(np.float64))
    px[:, :3] = np.clip(hsv_to_rgb(fn(hsv)), 0, 1)
    image.pixels.foreach_set(px.ravel())
    image.update()
    path = os.path.join(WORK, image.name + ".png")
    image.filepath_raw = path
    image.file_format = "PNG"
    image.save()
    # the exporter writes an image's packed bytes, which are still the original: load the saved file as a new image,
    # point every user (shader nodes and the MToon settings) at it, and pack that
    new = bpy.data.images.load(path)
    new.colorspace_settings.name = image.colorspace_settings.name
    old_name = image.name
    image.user_remap(new)
    bpy.data.images.remove(image)
    new.name = old_name
    new.pack()


def to_red(hsv):  # Tatsuki's dyed red: a little crimson, strong but not neon
    hsv[..., 0] = 0.995
    hsv[..., 1] = np.clip(0.55 + hsv[..., 1] * 0.5, 0, 0.92)
    hsv[..., 2] = np.clip(hsv[..., 2] * 0.92, 0, 1)
    return hsv


def to_brow(hsv):
    hsv[..., 0] = 0.995
    hsv[..., 1] = np.clip(hsv[..., 1] * 0.6 + 0.45, 0, 0.9)
    hsv[..., 2] = hsv[..., 2] * 0.6
    return hsv


def to_brown(hsv):  # dark brown eyes
    hsv[..., 0] = 0.055
    hsv[..., 1] = np.clip(hsv[..., 1] * 0.75, 0, 0.8)
    hsv[..., 2] = hsv[..., 2] * 0.62
    return hsv


def to_black(hsv):  # a soft black cloth that still shows folds
    hsv[..., 1] = hsv[..., 1] * 0.08
    hsv[..., 2] = 0.06 + hsv[..., 2] * 0.22
    return hsv


done = set()
for mat in bpy.data.materials:
    n = mat.name
    if not mat.node_tree or n.startswith("MToon Outline"):
        continue
    fn = None
    if "_HAIR" in n:
        fn = to_red
    elif "FaceBrow" in n:
        fn = to_brow
    elif "EyeIris" in n:
        fn = to_brown
    elif "Tops" in n or "Bottoms" in n or "Accessory" in n:
        fn = to_black
    if not fn:
        continue
    for node in mat.node_tree.nodes:
        img = node.image if node.type == "TEX_IMAGE" else None
        if img and img.name not in done and not img.name.startswith(("Shader_", "Matcap")) and not any(k in img.name for k in ("_nml", "_spe", "_out")):
            name = img.name
            recolor(img, fn)
            done.add(name)
print("RECOLORED", sorted(done))

# MToon shade/rim colours that tint the recoloured parts
for mat in bpy.data.materials:
    ext = getattr(mat, "vrm_addon_extension", None)
    mt = getattr(ext, "mtoon1", None) if ext else None
    if not mt or not mat.name or mat.name.startswith("MToon Outline"):
        continue
    try:
        if "_HAIR" in mat.name:
            mt.extensions.vrmc_materials_mtoon.shade_color_factor = (0.62, 0.16, 0.17)
        elif "Tops" in mat.name or "Bottoms" in mat.name:
            mt.extensions.vrmc_materials_mtoon.shade_color_factor = (0.55, 0.55, 0.6)
    except AttributeError:
        pass

# ---------- the sushi hat on the head ----------
with bpy.data.libraries.load(HAT) as (src, dst):
    dst.objects = ["SushiHat"]
hat = dst.objects[0]
bpy.context.collection.objects.link(hat)
head = arm.data.bones["J_Bip_C_Head"]
hair = bpy.data.objects.get("Hair001")
top = max((hair.matrix_world @ Vector(c)).z for c in hair.bound_box) if hair else (arm.matrix_world @ head.tail_local).z + 0.12
hx = (arm.matrix_world @ head.head_local)
hat.scale = (1.12, 1.12, 1.12)
hat.rotation_euler = Euler((math.radians(-7), 0, math.radians(4)))
hat.location = (hx.x, hx.y + 0.004, top - float(os.environ.get("HAT_DROP", "0.072")))  # deeper for flatter hair
bpy.context.view_layer.objects.active = hat
bpy.ops.object.select_all(action="DESELECT")
hat.select_set(True)
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
vg = hat.vertex_groups.new(name="J_Bip_C_Head")
vg.add(list(range(len(hat.data.vertices))), 1.0, "REPLACE")
mod = hat.modifiers.new("Armature", "ARMATURE")
mod.object = arm
hat.parent = arm
hat.matrix_parent_inverse = arm.matrix_world.inverted()  # keep it where it is; the armature only moves it with the head

# the hat's materials become MToon like the rest, so the exporter treats them the same way (its plain-glTF path fails on Blender 5.3)
for slot in hat.material_slots:
    m = slot.material
    if not m or not m.use_nodes:
        continue
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    col = tuple(bsdf.inputs["Base Color"].default_value) if bsdf else (1, 1, 1, 1)
    tex = next((n.image for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and n.image), None)
    mt = m.vrm_addon_extension.mtoon1
    mt.enabled = True
    mt.pbr_metallic_roughness.base_color_factor = col if not tex else (1, 1, 1, 1)
    if tex:
        tex.pack()
        mt.pbr_metallic_roughness.base_color_texture.index.source = tex
    mt.extensions.vrmc_materials_mtoon.shade_color_factor = tuple(c * 0.82 for c in (col[:3] if not tex else (1.0, 0.62, 0.5)))

# ---------- name ----------
try:
    meta = arm.data.vrm_addon_extension.vrm0.meta
    meta.title = "AI Tatsuki"
    meta.version = "1"
except AttributeError:
    pass

bpy.ops.object.select_all(action="DESELECT")
bpy.ops.export_scene.vrm(filepath=OUT)
bpy.ops.wm.save_as_mainfile(filepath=os.path.splitext(OUT)[0] + ".blend")
print("TATSUKI_DONE", OUT)
