"""Cierre PAZ: paloma real + estelas moradas + letras 3D + logo. Blender 5.x (bpy)."""
import bpy, json, math, sys, os
from mathutils import Vector
from scipy.ndimage import gaussian_filter1d
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FPS, NF = 24, 121
W, H = 1920, 1080
PURPLE = (0.118, 0.022, 0.172, 1)      # ~ #5B247A en lineal
PURPLE_GLOW = (0.30, 0.04, 0.62, 1)
GREEN = (0.05, 0.20, 0.04, 1)

def px(x, y):  # píxel -> mundo (plano 16x9 en y=0)
    return (x - 960) / 120.0, (540 - y) / 120.0

# ---------- escena ----------
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "CYCLES"; sc.render.compositor_device = "CPU"
sc.cycles.device = 'CPU'
sc.cycles.samples = int(os.environ.get("SAMPLES", 48))
sc.cycles.use_denoising = True
try: sc.cycles.denoiser = 'OPENIMAGEDENOISE'
except Exception: pass
sc.render.fps = FPS
sc.frame_start, sc.frame_end = 1, NF
scale = float(os.environ.get("RES", 1.0))
sc.render.resolution_x, sc.render.resolution_y = int(W*scale), int(H*scale)
sc.render.film_transparent = False
sc.render.image_settings.file_format = 'PNG'
sc.view_settings.view_transform = 'Standard'

# cámara: a 22.22 u. el plano y=0 mide exactamente 16x9
cam_d = bpy.data.cameras.new("cam"); cam_d.lens = 50; cam_d.sensor_width = 36; cam_d.sensor_fit = 'HORIZONTAL'
cam_d.dof.use_dof = True; cam_d.dof.focus_distance = 22.222; cam_d.dof.aperture_fstop = 1.6
cam = bpy.data.objects.new("cam", cam_d); sc.collection.objects.link(cam)
cam.location = (0, -22.222, 0); cam.rotation_euler = (math.radians(90), 0, 0)
sc.camera = cam

# luces
sun_d = bpy.data.lights.new("sun", 'SUN'); sun_d.energy = 3.0; sun_d.color = (1, 0.97, 0.93)
sun = bpy.data.objects.new("sun", sun_d); sc.collection.objects.link(sun)
sun.rotation_euler = (math.radians(55), math.radians(-20), math.radians(-30))
ar_d = bpy.data.lights.new("rim", 'AREA'); ar_d.energy = 700; ar_d.color = (0.75, 0.45, 1.0); ar_d.size = 8
ar = bpy.data.objects.new("rim", ar_d); sc.collection.objects.link(ar)
ar.location = (8, 6, 5); ar.rotation_euler = (math.radians(-60), math.radians(40), 0)
wd = bpy.data.worlds.new("w"); sc.world = wd; wd.use_nodes = True
wd.node_tree.nodes["Background"].inputs[0].default_value = (0.9, 0.86, 0.95, 1)
wd.node_tree.nodes["Background"].inputs[1].default_value = 0.6

# ---------- helpers de material ----------
def emissive_image_mat(name, img_path, seq=False, fade_name=None):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    em = nt.nodes.new("ShaderNodeEmission"); em.inputs[1].default_value = 1.0
    tex = nt.nodes.new("ShaderNodeTexImage")
    img = bpy.data.images.load(img_path); tex.image = img
    if seq:
        img.source = 'SEQUENCE'; tex.image_user.frame_duration = NF
        tex.image_user.frame_start = 1; tex.image_user.use_auto_refresh = True
    nt.links.new(tex.outputs[0], em.inputs[0])
    nt.links.new(tr.outputs[0], mix.inputs[1]); nt.links.new(em.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])
    if fade_name:
        fade = nt.nodes.new("ShaderNodeValue"); fade.name = fade_name; fade.label = fade_name
        mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'
        nt.links.new(tex.outputs[1], mul.inputs[0]); nt.links.new(fade.outputs[0], mul.inputs[1])
        nt.links.new(mul.outputs[0], mix.inputs[0])
    else:
        nt.links.new(tex.outputs[1], mix.inputs[0])
    return m

def solid_mat(name, col, rough=0.35, emit=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = col; p.inputs["Roughness"].default_value = rough
    if emit:
        p.inputs["Emission Color"].default_value = col; p.inputs["Emission Strength"].default_value = emit
    return m

def glow_mat(name, col, strength):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial"); em = nt.nodes.new("ShaderNodeEmission")
    em.inputs[0].default_value = col; em.inputs[1].default_value = strength
    nt.links.new(em.outputs[0], out.inputs[0]); return m

def plane(name, w, h, loc, mat):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(-w/2,0,-h/2),(w/2,0,-h/2),(w/2,0,h/2),(-w/2,0,h/2)], [], [(0,1,2,3)])
    uv = me.uv_layers.new();
    for i,(u,v) in enumerate([(0,0),(1,0),(1,1),(0,1)]): uv.data[i].uv = (u,v)
    ob = bpy.data.objects.new(name, me); ob.location = loc; sc.collection.objects.link(ob)
    ob.data.materials.append(mat); ob.visible_shadow = False
    return ob

# ---------- fondo con degradado ----------
bgm = bpy.data.materials.new("bg"); bgm.use_nodes = True; nt = bgm.node_tree; nt.nodes.clear()
out = nt.nodes.new("ShaderNodeOutputMaterial"); em = nt.nodes.new("ShaderNodeEmission"); em.inputs[1].default_value = 1.0
tc = nt.nodes.new("ShaderNodeTexCoord"); g1 = nt.nodes.new("ShaderNodeTexGradient"); g1.gradient_type = 'LINEAR'
mp = nt.nodes.new("ShaderNodeMapping"); mp.inputs[2].default_value = (0, math.radians(90), 0)  # vertical (x'=z)
nt.links.new(tc.outputs["Generated"], mp.inputs[0]); nt.links.new(mp.outputs[0], g1.inputs[0])
ramp = nt.nodes.new("ShaderNodeValToRGB"); ramp.color_ramp.elements[0].color = (0.50, 0.37, 0.72, 1)  # abajo lavanda
ramp.color_ramp.elements[1].color = (0.90, 0.86, 0.95, 1)  # arriba crema
nt.links.new(g1.outputs[0], ramp.inputs[0])
# halo morado radial
g2 = nt.nodes.new("ShaderNodeTexGradient"); g2.gradient_type = 'SPHERICAL'
mp2 = nt.nodes.new("ShaderNodeMapping"); mp2.inputs[1].default_value = (-0.5, 0, -0.42); mp2.inputs[3].default_value = (1.0, 1.6, 1)
nt.links.new(tc.outputs["Generated"], mp2.inputs[0]); nt.links.new(mp2.outputs[0], g2.inputs[0])
mixc = nt.nodes.new("ShaderNodeMix"); mixc.data_type = 'RGBA'; mixc.blend_type = 'MIX'
mixc.inputs[7].default_value = (0.55, 0.32, 0.78, 1)
pw = nt.nodes.new("ShaderNodeMath"); pw.operation = 'MULTIPLY'; pw.inputs[1].default_value = 0.55
nt.links.new(g2.outputs[0], pw.inputs[0]); nt.links.new(pw.outputs[0], mixc.inputs[0])
nt.links.new(ramp.outputs[0], mixc.inputs[6]); nt.links.new(mixc.outputs[2], em.inputs[0]); nt.links.new(em.outputs[0], out.inputs[0])
plane("bg", 140, 80, (0, 46, 0), bgm)

# ---------- tracking ----------
tr = json.load(open(os.path.join(HERE, "track.json")))
def smooth(k): return gaussian_filter1d(np.array([t[k] for t in tr], float), 3.0 if k in ("tx","ty","bx","by","kx","ky") else 2.0)
cx, cy, x0, x1, y0, y1, tx, ty, bx, by, kx, ky = (smooth(k) for k in ("cx","cy","x0","x1","y0","y1","tx","ty","bx","by","kx","ky"))

# ---------- paloma real ----------
dove_m = emissive_image_mat("dove", os.path.join(HERE, "fr_rgba", "0001.png"), seq=True, fade_name="fade")
dove = plane("dove", 16, 9, (0, 0, 0), dove_m)
fade = dove_m.node_tree.nodes["fade"].outputs[0]
fade.default_value = 1.0; fade.keyframe_insert("default_value", frame=74)
fade.default_value = 0.0; fade.keyframe_insert("default_value", frame=96)

# ---------- paloma logo (morph) ----------
DW, DH = 4.8, 4.8*250/371
logo_m = emissive_image_mat("logo_dove", os.path.join(HERE, "logo_dove.png"), fade_name="fade")
ld = plane("logo_dove", DW, DH, (0, -0.2, 1.9), logo_m)
lf = logo_m.node_tree.nodes["fade"].outputs[0]
lf.default_value = 0.0; lf.keyframe_insert("default_value", frame=76)
lf.default_value = 1.0; lf.keyframe_insert("default_value", frame=98)
sx, sz = px(cx[73], cy[73])
ld.location = (sx, -0.2, sz); ld.scale = (0.95, 1, 0.95); ld.keyframe_insert("location", frame=74); ld.keyframe_insert("scale", frame=74)
ld.location = (0, -0.2, 1.9); ld.scale = (1, 1, 1); ld.keyframe_insert("location", frame=100); ld.keyframe_insert("scale", frame=100)

# ---------- estelas ----------
def trail(name, pts, depth):
    cu = bpy.data.curves.new(name, 'CURVE'); cu.dimensions = '3D'; cu.fill_mode = 'FULL'
    cu.bevel_depth = depth; cu.bevel_resolution = 4; cu.use_fill_caps = True
    cu.bevel_factor_mapping_start = cu.bevel_factor_mapping_end = 'SEGMENTS'
    sp = cu.splines.new('BEZIER'); sp.bezier_points.add(len(pts)-1)
    for i, (bp, p) in enumerate(zip(sp.bezier_points, pts)):
        bp.co = p; bp.handle_left_type = bp.handle_right_type = 'AUTO'; bp.radius = 0.25 + 0.75*(i/len(pts))**1.5
    ob = bpy.data.objects.new(name, cu); sc.collection.objects.link(ob)
    ob.data.materials.append(glow_mat(name+"_m", PURPLE_GLOW, 1.7)); ob.visible_shadow = False
    return ob, cu

PRE = 45   # puntos de barrido previo desde fuera de cuadro
def tip_track(xs, ys, phase, amp):
    pts = []
    tx0, tz0 = px(xs[0], ys[0])
    for i in range(PRE):
        t = i / PRE
        x = -12 + (tx0 + 12) * t
        z = tz0 + math.sin(t*math.pi*2.2 + phase) * amp * (1-t) + (1-t)*1.2*(1 if amp>0 else -1)
        pts.append((x, 0.25, z))
    for f in range(NF):
        x, z = px(xs[f], ys[f]); pts.append((x, 0.25, z))
    return pts
tipA = tip_track(tx + 10, ty + 12, 0.0, 1.4)      # punta de ala superior
tipB = tip_track(bx, by - 15, 1.5, -1.1)     # ala/cola inferior
total = PRE + NF
for name, pts, d in (("trailA", tipA, 0.15), ("trailB", tipB, 0.12)):
    ob, cu = trail(name, pts, d)
    for f in range(1, NF+1):
        end = (PRE + f) / total
        start = max(0.0, (f - 26) / (NF - 26)) ** 1.4 * (PRE + f) / total
        if f >= 96: start = end
        cu.bevel_factor_end = end; cu.bevel_factor_start = min(start, end)
        cu.keyframe_insert("bevel_factor_end", frame=f); cu.keyframe_insert("bevel_factor_start", frame=f)

# ---------- rama de olivo ----------
branch = bpy.data.objects.new("branch_root", None); sc.collection.objects.link(branch); branch.scale = (0.8, 0.8, 0.8)
stem_cu = bpy.data.curves.new("stem", 'CURVE'); stem_cu.dimensions = '3D'; stem_cu.bevel_depth = 0.022; stem_cu.fill_mode = 'FULL'
sp = stem_cu.splines.new('BEZIER'); sp.bezier_points.add(2)
for bp, p in zip(sp.bezier_points, [(0,0,0),(0.7,0,0.35),(1.5,0,0.95)]):
    bp.co = p; bp.handle_left_type = bp.handle_right_type = 'AUTO'
stem = bpy.data.objects.new("stem", stem_cu); sc.collection.objects.link(stem); stem.parent = branch
gm = solid_mat("green", GREEN, 0.5); stem.data.materials.append(solid_mat("stem_m", (0.25,0.16,0.05,1), 0.6))
for i, (t, side) in enumerate([(0.25,1),(0.45,-1),(0.65,1),(0.85,-1),(1.0,0)]):
    bpy.ops.mesh.primitive_circle_add(vertices=20, radius=1, fill_type='NGON')
    leaf = bpy.context.object; leaf.name = f"leaf{i}"; leaf.parent = branch
    x = 1.5*t; z = 0.95*(t**1.1)
    leaf.scale = (0.30, 0.1, 0.11); leaf.location = (x + 0.12*side, 0, z + 0.2*side if side else z+0.15)
    leaf.rotation_euler = (math.radians(90), math.radians(35*side + 30), 0)
    leaf.data.materials.append(gm)
beak_x, beak_y = kx - 12, ky
for f in range(1, NF+1):
    if f <= 74:
        bx, bz = px(beak_x[f-1], beak_y[f-1])
    else:
        t = min(1, (f-74)/26); t = t*t*(3-2*t)
        ax, az = px(beak_x[73], beak_y[73]); tx, tz = (0 + 0.33*DW, 1.9 + 0.14*DH)
        bx, bz = ax + (tx-ax)*t, az + (tz-az)*t
    branch.location = (bx, -0.5, bz); branch.keyframe_insert("location", frame=f)

# ---------- letras PAZ ----------
font = bpy.data.fonts.load("/usr/share/fonts/opentype/inter/InterDisplay-Black.otf")
font_i = bpy.data.fonts.load("/usr/share/fonts/opentype/inter/InterDisplay-SemiBoldItalic.otf")
letter_m = solid_mat("purple", PURPLE, 0.3)
def text_obj(name, body, fnt, size, extrude, mat):
    tc = bpy.data.curves.new(name, 'FONT'); tc.body = body; tc.font = fnt; tc.size = size
    tc.extrude = extrude; tc.bevel_depth = 0.015 if extrude else 0; tc.align_x = 'CENTER'; tc.align_y = 'CENTER'
    ob = bpy.data.objects.new(name, tc); sc.collection.objects.link(ob); ob.data.materials.append(mat)
    ob.rotation_euler = (math.radians(90), 0, 0); return ob
letters = []
for i, ch in enumerate("PAZ"):
    letters.append(text_obj("L"+ch, ch, font, 2.9, 0.28, letter_m))
bpy.context.view_layer.update()
widths = [l.dimensions.x for l in letters]; gap = 0.22
tot = sum(widths) + gap*2; xpos = -tot/2
for i, l in enumerate(letters):
    fx = xpos + widths[i]/2; xpos += widths[i] + gap
    f0 = 58 + i*7; f1 = f0 + 40
    l.hide_render = True; l.keyframe_insert("hide_render", frame=1); l.keyframe_insert("hide_render", frame=f0-1)
    l.hide_render = False; l.keyframe_insert("hide_render", frame=f0)
    l.location = (fx*2.2 + (i-1)*1.5, 34, -4.5 + (i-1)*0.8); l.rotation_euler = (math.radians(90), math.radians(-35), math.radians(70 - i*35))
    l.keyframe_insert("location", frame=f0); l.keyframe_insert("rotation_euler", frame=f0)
    l.location = (fx, 0.1, -1.35); l.rotation_euler = (math.radians(90), 0, 0)
    l.keyframe_insert("location", frame=f1); l.keyframe_insert("rotation_euler", frame=f1)
    for fc in l.animation_data.action.fcurves if hasattr(l.animation_data.action, "fcurves") else []:
        for kp in fc.keyframe_points: kp.interpolation = 'BEZIER'; kp.easing = 'EASE_OUT'

# ---------- hashtag ----------
tag_m = solid_mat("tag", PURPLE, 0.4)
tag = text_obj("tag", "#MéxicoExigePaz", font_i, 0.62, 0.0, tag_m)
tag.location = (0, -0.1, -3.45); tag.keyframe_insert("location", frame=104)
tag.location = (0, -0.1, -3.15); tag.keyframe_insert("location", frame=116)
tag.scale = (0, 0, 0); tag.keyframe_insert("scale", frame=103)
tag.scale = (1, 1, 1); tag.keyframe_insert("scale", frame=104)
# subrayado
ucu = bpy.data.curves.new("under", 'CURVE'); ucu.dimensions = '3D'; ucu.bevel_depth = 0.03; ucu.fill_mode = 'FULL'
ucu.bevel_factor_mapping_end = 'SPLINE'
usp = ucu.splines.new('BEZIER'); usp.bezier_points.add(2)
for bp, p in zip(usp.bezier_points, [(-2.6,-0.1,-3.62),(0,-0.1,-3.55),(2.6,-0.1,-3.64)]):
    bp.co = p; bp.handle_left_type = bp.handle_right_type = 'AUTO'
under = bpy.data.objects.new("under", ucu); sc.collection.objects.link(under); under.data.materials.append(tag_m)
ucu.bevel_factor_end = 0; ucu.keyframe_insert("bevel_factor_end", frame=106)
ucu.bevel_factor_end = 1; ucu.keyframe_insert("bevel_factor_end", frame=118)

# ---------- compositor: bloom ----------
sc.use_nodes = True
try:
    ct = bpy.data.node_groups.new("comp", 'CompositorNodeTree'); sc.compositing_node_group = ct
    ct.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
    rl = ct.nodes.new("CompositorNodeRLayers"); comp = ct.nodes.new("NodeGroupOutput")
    gl = ct.nodes.new("CompositorNodeGlare"); gl.inputs["Type"].default_value = 'Bloom'
    for attr in ("compositor_device",):
        if hasattr(sc.render, attr): setattr(sc.render, attr, 'CPU')
    for k, v in (("Threshold", 1.05), ("Size", 0.5), ("Strength", 0.3), ("Mix", 0.0)):
        if k in gl.inputs: gl.inputs[k].default_value = v
    for attr, v in (("threshold", 1.2), ("size", 7), ("mix", 0.0)):
        if hasattr(gl, attr): setattr(gl, attr, v)
    ct.links.new(rl.outputs[0], gl.inputs[0]); ct.links.new(gl.outputs[0], comp.inputs[0])
except Exception as e:
    print("compositor:", e)

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "paz_cierre.blend"))

# ---------- render ----------
mode = sys.argv[-1] if len(sys.argv) > 1 else "stills"
outdir = os.path.join(HERE, "render"); os.makedirs(outdir, exist_ok=True)
if mode == "stills":
    for f in (30, 62, 85, 118):
        sc.frame_set(f); sc.render.filepath = os.path.join(outdir, f"still_{f:03d}.png")
        bpy.ops.render.render(write_still=True)
else:
    sc.render.filepath = os.path.join(outdir, "f_")
    bpy.ops.render.render(animation=True)
print("DONE")
