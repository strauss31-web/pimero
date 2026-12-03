"""Cierre PAZ v3 (morph real): paloma real + estela luminosa + letras 3D desde el fondo + morph natural. Blender 5.x (bpy)."""
import bpy, json, math, sys, os
from scipy.ndimage import gaussian_filter1d
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CLIP = os.environ.get("CLIP", "fr_rgba")          # carpeta de PNG RGBA
TRACK = os.environ.get("TRACK", "track.json")
FPS, NF = 24, 196
CLIP_LEN = 112
W, H = 1920, 1080
PURPLE = (0.118, 0.022, 0.172, 1)
PURPLE_GLOW = (0.24, 0.06, 0.42, 1)   # morado de marca, luminoso pero sin virar a rosa

def px(x, y): return (x - 960) / 120.0, (540 - y) / 120.0
def ease(t): t = min(max(t, 0), 1); return t*t*(3-2*t)

# ---------- escena ----------
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = 'CYCLES'; sc.render.compositor_device = 'CPU'
sc.cycles.samples = int(os.environ.get("SAMPLES", 48))
if os.environ.get("DEVICE", "CPU") == "GPU":
    cp = bpy.context.preferences.addons['cycles'].preferences
    for ctype in ('OPTIX', 'CUDA'):
        try:
            cp.compute_device_type = ctype; cp.get_devices()
            for d in cp.devices: d.use = (d.type != 'CPU')
            if any(d.use for d in cp.devices): print("GPU:", ctype, [d.name for d in cp.devices if d.use]); break
        except Exception as e: print("no", ctype, e)
    sc.cycles.device = 'GPU'
else:
    sc.cycles.device = 'CPU'
sc.cycles.use_denoising = True; sc.cycles.transparent_max_bounces = 64; sc.cycles.max_bounces = 6
try: sc.cycles.denoiser = 'OPENIMAGEDENOISE'
except Exception: pass
sc.render.fps = FPS; sc.frame_start, sc.frame_end = 1, NF
scale = float(os.environ.get("RES", 1.0))
sc.render.resolution_x, sc.render.resolution_y = int(W*scale), int(H*scale)
sc.render.image_settings.file_format = 'PNG'
sc.view_settings.view_transform = 'Standard'

# cámara: a 22.222 u. el plano y=0 mide 16x9. Leve dolly lateral para que se lea la profundidad.
cam_d = bpy.data.cameras.new("cam"); cam_d.lens = 50; cam_d.sensor_width = 36; cam_d.sensor_fit = 'HORIZONTAL'
cam_d.dof.use_dof = True; cam_d.dof.focus_distance = 22.222; cam_d.dof.aperture_fstop = 1.4
cam = bpy.data.objects.new("cam", cam_d); sc.collection.objects.link(cam); sc.camera = cam
cam.rotation_euler = (math.radians(90), 0, 0)
cam.location = (-1.6, -22.222, 0.5); cam.keyframe_insert("location", frame=1)
cam.location = (0, -22.222, 0); cam.keyframe_insert("location", frame=156)
tgt = bpy.data.objects.new("cam_tgt", None); sc.collection.objects.link(tgt); tgt.location = (0, 0, 0)
c = cam.constraints.new('TRACK_TO'); c.target = tgt; c.track_axis = 'TRACK_NEGATIVE_Z'; c.up_axis = 'UP_Y'

# luces
def light(name, kind, energy, col, loc, rot, size=None):
    d = bpy.data.lights.new(name, kind); d.energy = energy; d.color = col
    if size: d.size = size
    o = bpy.data.objects.new(name, d); sc.collection.objects.link(o); o.location = loc; o.rotation_euler = [math.radians(a) for a in rot]
    return o
light("key", 'AREA', 2500, (1, 0.96, 0.92), (-9, -10, 9), (50, -35, -20), 6)
light("fill", 'AREA', 600, (0.85, 0.75, 1.0), (10, -8, -2), (80, 45, 0), 10)
light("rim", 'AREA', 1800, (0.8, 0.5, 1.0), (6, 8, 6), (-55, 30, 0), 6)
light("front", 'AREA', 1500, (1, 0.98, 1.0), (0, -20, 2.5), (83, 0, 0), 16)
light("top", 'AREA', 900, (1, 0.95, 1.0), (-2, -6, 9), (35, -8, 0), 8)
wd = bpy.data.worlds.new("w"); sc.world = wd; wd.use_nodes = True
wd.node_tree.nodes["Background"].inputs[0].default_value = (0.85, 0.8, 0.95, 1); wd.node_tree.nodes["Background"].inputs[1].default_value = 0.5

# ---------- materiales ----------
def new_mat(name):
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; nt.nodes.clear(); return m, nt
def value_node(nt, name):
    v = nt.nodes.new("ShaderNodeValue"); v.name = v.label = name; return v
def plane(name, w, h, loc, mat, y=0):
    me = bpy.data.meshes.new(name)
    me.from_pydata([(-w/2,0,-h/2),(w/2,0,-h/2),(w/2,0,h/2),(-w/2,0,h/2)], [], [(0,1,2,3)])
    uv = me.uv_layers.new()
    for i,(u,v) in enumerate([(0,0),(1,0),(1,1),(0,1)]): uv.data[i].uv = (u,v)
    ob = bpy.data.objects.new(name, me); ob.location = loc; sc.collection.objects.link(ob)
    ob.data.materials.append(mat); ob.visible_shadow = False; return ob

# fondo degradado + halo
bgm, nt = new_mat("bg")
out = nt.nodes.new("ShaderNodeOutputMaterial"); em = nt.nodes.new("ShaderNodeEmission"); em.inputs[1].default_value = 1.0
tc = nt.nodes.new("ShaderNodeTexCoord"); mp = nt.nodes.new("ShaderNodeMapping"); mp.inputs[2].default_value = (0, math.radians(90), 0)
g1 = nt.nodes.new("ShaderNodeTexGradient"); nt.links.new(tc.outputs["Generated"], mp.inputs[0]); nt.links.new(mp.outputs[0], g1.inputs[0])
ramp = nt.nodes.new("ShaderNodeValToRGB"); ramp.color_ramp.elements[0].color = (0.33, 0.20, 0.55, 1); ramp.color_ramp.elements[0].position = 0.0
ramp.color_ramp.elements[1].color = (0.93, 0.90, 0.97, 1); ramp.color_ramp.elements[1].position = 0.85
e = ramp.color_ramp.elements.new(0.45); e.color = (0.68, 0.56, 0.84, 1)
nt.links.new(g1.outputs[0], ramp.inputs[0])
g2 = nt.nodes.new("ShaderNodeTexGradient"); g2.gradient_type = 'SPHERICAL'
mp2 = nt.nodes.new("ShaderNodeMapping"); mp2.inputs[1].default_value = (-0.5, 0, -0.5); mp2.inputs[3].default_value = (1.0, 1, 1.5)
nt.links.new(tc.outputs["Generated"], mp2.inputs[0]); nt.links.new(mp2.outputs[0], g2.inputs[0])
pw = nt.nodes.new("ShaderNodeMath"); pw.operation = 'POWER'; pw.inputs[1].default_value = 2.0
mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'; mul.inputs[1].default_value = 0.5
nt.links.new(g2.outputs[0], pw.inputs[0]); nt.links.new(pw.outputs[0], mul.inputs[0])
mixc = nt.nodes.new("ShaderNodeMix"); mixc.data_type = 'RGBA'; mixc.inputs[7].default_value = (0.95, 0.90, 1.0, 1)
nt.links.new(mul.outputs[0], mixc.inputs[0]); nt.links.new(ramp.outputs[0], mixc.inputs[6]); nt.links.new(mixc.outputs[2], em.inputs[0])
nt.links.new(em.outputs[0], out.inputs[0])
plane("bg", 160, 90, (0, 50, 0), bgm)

# ---------- tracking ----------
tr = json.load(open(os.path.join(HERE, TRACK)))
def smooth(k, s): return gaussian_filter1d(np.array([t[k] for t in tr], float), s)
cx, cy = smooth("cx", 2), smooth("cy", 2)
x0, x1, y0, y1 = (smooth(k, 2) for k in ("x0","x1","y0","y1"))
tx, ty, bx, by = (smooth(k, 3.5) for k in ("tx","ty","bx","by"))

# ---------- paloma real: tinte morado + fundido ----------
dm, nt = new_mat("dove")
out = nt.nodes.new("ShaderNodeOutputMaterial"); mix = nt.nodes.new("ShaderNodeMixShader"); trn = nt.nodes.new("ShaderNodeBsdfTransparent")
em = nt.nodes.new("ShaderNodeEmission"); em.inputs[1].default_value = 1.0
tex = nt.nodes.new("ShaderNodeTexImage"); img = bpy.data.images.load(os.path.join(HERE, CLIP, "0001.png")); tex.image = img
img.source = 'SEQUENCE'; tex.image_user.frame_duration = CLIP_LEN; tex.image_user.frame_start = 1; tex.image_user.use_auto_refresh = True
tint = nt.nodes.new("ShaderNodeMix"); tint.data_type = 'RGBA'; tint.inputs[7].default_value = PURPLE
tv = value_node(nt, "tint"); gam = nt.nodes.new("ShaderNodeGamma"); gam.inputs[1].default_value = 0.72
bc = nt.nodes.new("ShaderNodeBrightContrast"); bc.inputs[1].default_value = 0.10; bc.inputs[2].default_value = 0.06
nt.links.new(tex.outputs[0], gam.inputs[0]); nt.links.new(gam.outputs[0], bc.inputs[0])
nt.links.new(tv.outputs[0], tint.inputs[0]); nt.links.new(bc.outputs[0], tint.inputs[6])
nt.links.new(tint.outputs[2], em.inputs[0])
fv = value_node(nt, "fade"); am = nt.nodes.new("ShaderNodeMath"); am.operation = 'MULTIPLY'
nt.links.new(tex.outputs[1], am.inputs[0]); nt.links.new(fv.outputs[0], am.inputs[1]); nt.links.new(am.outputs[0], mix.inputs[0])
nt.links.new(trn.outputs[0], mix.inputs[1]); nt.links.new(em.outputs[0], mix.inputs[2]); nt.links.new(mix.outputs[0], out.inputs[0])
dove = plane("dove", 16, 9, (0, 0, 0), dm)
for f, v in ((98, 0.0), (112, 1.0)): tv.outputs[0].default_value = v; tv.outputs[0].keyframe_insert("default_value", frame=f)
for f, v in ((112, 1.0), (113, 0.0)): fv.outputs[0].default_value = v; fv.outputs[0].keyframe_insert("default_value", frame=f)

# ---------- morph (secuencia generada por morph2.py) ----------
meta = json.load(open(os.path.join(HERE, "morph", "meta.json")))
NM = meta["n"]; MSTART = 112
mm, nt = new_mat("morph")
out = nt.nodes.new("ShaderNodeOutputMaterial"); mix = nt.nodes.new("ShaderNodeMixShader"); trn = nt.nodes.new("ShaderNodeBsdfTransparent")
em = nt.nodes.new("ShaderNodeEmission"); em.inputs[1].default_value = 1.0
tex = nt.nodes.new("ShaderNodeTexImage"); mimg = bpy.data.images.load(os.path.join(HERE, "morph", "m_000.png")); tex.image = mimg; tex.interpolation = "Cubic"
mimg.source = 'SEQUENCE'; tex.image_user.frame_duration = NM + 1; tex.image_user.frame_start = MSTART; tex.image_user.frame_offset = -1; tex.image_user.use_auto_refresh = True
MORPH_NT = nt
mf = value_node(nt, "fade"); am = nt.nodes.new("ShaderNodeMath"); am.operation = 'MULTIPLY'
nt.links.new(tex.outputs[1], am.inputs[0]); nt.links.new(mf.outputs[0], am.inputs[1]); nt.links.new(am.outputs[0], mix.inputs[0])
nt.links.new(trn.outputs[0], mix.inputs[1]); nt.links.new(em.outputs[0], mix.inputs[2]); nt.links.new(mix.outputs[0], out.inputs[0])
for f, v in ((MSTART - 1, 0.0), (MSTART, 1.0)): mf.outputs[0].default_value = v; mf.outputs[0].keyframe_insert("default_value", frame=f)
# plano 16x9 con el origen en el centro del logo dentro del morph (para mover/escalar con pivote)
pcx, pcz = px(*meta["logo_center"])
me = bpy.data.meshes.new("morph")
me.from_pydata([(-8-pcx,0,-4.5-pcz),(8-pcx,0,-4.5-pcz),(8-pcx,0,4.5-pcz),(-8-pcx,0,4.5-pcz)], [], [(0,1,2,3)])
uv = me.uv_layers.new()
for i,(u,v) in enumerate([(0,0),(1,0),(1,1),(0,1)]): uv.data[i].uv = (u,v)
ld = bpy.data.objects.new("morph", me); sc.collection.objects.link(ld); ld.data.materials.append(mm); ld.visible_shadow = False
DW = 5.0; s_final = DW / (meta["logo_w_px"] / 120.0)
ld.location = (pcx, -0.2, pcz); ld.scale = (1, 1, 1); ld.keyframe_insert("location", frame=136); ld.keyframe_insert("scale", frame=136)
ld.location = (0, -0.2, 1.75); ld.scale = (s_final, 1, s_final); ld.keyframe_insert("location", frame=154); ld.keyframe_insert("scale", frame=154)

# ---------- estela ----------
PRE = 40
def path_from(xs, ys, phase, amp):
    pts, frames = [], []
    x_first, z_first = px(xs[0], ys[0])
    for i in range(PRE):
        t = i / PRE
        xx = -13 + (x_first + 13) * (t**0.85)
        zz = z_first + (1-t)**1.2 * (2.8 * (1 if amp > 0 else -1)) + math.sin(t*math.pi*1.2 + phase) * amp * (1-t)
        pts.append((xx, zz)); frames.append(1 - (PRE - i))
    for f in range(NF):
        k = min(f, len(xs) - 1)
        pts.append(px(xs[k], ys[k])); frames.append(f + 1)
    return pts, frames

def wake_mesh(name, pts, frames, width, y, brush=0.9):
    verts, faces, age, vpos = [], [], [], []
    n = len(pts)
    sp = np.array([math.hypot(pts[min(i+1,n-1)][0]-pts[max(i-1,0)][0], pts[min(i+1,n-1)][1]-pts[max(i-1,0)][1]) for i in range(n)])
    sp = gaussian_filter1d(sp, 2.0); sp = sp / (np.percentile(sp[PRE:], 90) + 1e-6)
    bw = (1 - brush) + brush * np.clip(sp, 0.5, 1.3)      # ancho relativo por velocidad del ala
    DX = gaussian_filter1d(np.array([pts[min(i+1,n-1)][0]-pts[max(i-1,0)][0] for i in range(n)]), 3.0)
    DZ = gaussian_filter1d(np.array([pts[min(i+1,n-1)][1]-pts[max(i-1,0)][1] for i in range(n)]), 3.0)
    # radio de curvatura: el ancho nunca supera el radio del giro (sin abanicos ni rayas en los quiebres del aleteo)
    th = np.unwrap(np.arctan2(DZ, DX)); dth = np.abs(np.gradient(th)); ds = np.hypot(DX, DZ) / 2 + 1e-6
    wmax = gaussian_filter1d(np.minimum(1.6 * ds / (dth + 1e-4), 99.0), 2.0)
    for i, (x, z) in enumerate(pts):
        dx, dz = float(DX[i]), float(DZ[i]); L = math.hypot(dx, dz) or 1e-6
        nx, nz = -dz/L, dx/L
        w = width * (0.55 + 0.45 * min(1, i / PRE)) * float(bw[i])
        w = min(w, float(wmax[i]))
        verts += [(x - nx*w/2, y, z - nz*w/2), (x + nx*w/2, y, z + nz*w/2)]
        age += [frames[i], frames[i]]; vpos += [0.0, 1.0]
        if i: faces.append((2*i-2, 2*i-1, 2*i+1, 2*i))
    me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces)
    at = me.attributes.new("age", 'FLOAT', 'POINT'); at.data.foreach_set("value", age)
    av = me.attributes.new("v", 'FLOAT', 'POINT'); av.data.foreach_set("value", vpos)
    ob = bpy.data.objects.new(name, me); sc.collection.objects.link(ob); ob.visible_shadow = False
    for p in me.polygons: p.use_smooth = True
    return ob

def wake_mat(name, strength, life, gain, col=None):
    m, nt = new_mat(name)
    out = nt.nodes.new("ShaderNodeOutputMaterial"); mix = nt.nodes.new("ShaderNodeMixShader"); trn = nt.nodes.new("ShaderNodeBsdfTransparent")
    em = nt.nodes.new("ShaderNodeEmission"); em.inputs[0].default_value = col or PURPLE_GLOW; em.inputs[1].default_value = strength
    age = nt.nodes.new("ShaderNodeAttribute"); age.attribute_name = "age"
    vv = nt.nodes.new("ShaderNodeAttribute"); vv.attribute_name = "v"
    fr = value_node(nt, "frame")
    # edad = frame actual - frame en que la paloma pasó por ahí
    sub = nt.nodes.new("ShaderNodeMath"); sub.operation = 'SUBTRACT'; nt.links.new(fr.outputs[0], sub.inputs[0]); nt.links.new(age.outputs["Fac"], sub.inputs[1])
    # visible solo si edad >= 0 y se apaga en `life` frames
    tail = nt.nodes.new("ShaderNodeMapRange"); tail.inputs[1].default_value = 0; tail.inputs[2].default_value = life; tail.inputs[3].default_value = 1; tail.inputs[4].default_value = 0
    nt.links.new(sub.outputs[0], tail.inputs[0])
    head = nt.nodes.new("ShaderNodeMapRange"); head.inputs[1].default_value = 0; head.inputs[2].default_value = 6; head.inputs[3].default_value = 0; head.inputs[4].default_value = 1; nt.links.new(sub.outputs[0], head.inputs[0])
    tp = nt.nodes.new("ShaderNodeMath"); tp.operation = 'POWER'; tp.inputs[1].default_value = 1.2; nt.links.new(tail.outputs[0], tp.inputs[0])
    # borde suave transversal
    ev = nt.nodes.new("ShaderNodeMath"); ev.operation = 'MULTIPLY_ADD'; ev.inputs[1].default_value = 2.0; ev.inputs[2].default_value = -1.0; nt.links.new(vv.outputs["Fac"], ev.inputs[0])
    ea = nt.nodes.new("ShaderNodeMath"); ea.operation = 'ABSOLUTE'; nt.links.new(ev.outputs[0], ea.inputs[0])
    ep = nt.nodes.new("ShaderNodeMath"); ep.operation = 'MULTIPLY'; nt.links.new(ea.outputs[0], ep.inputs[0]); nt.links.new(ea.outputs[0], ep.inputs[1])
    en = nt.nodes.new("ShaderNodeMath"); en.operation = 'MULTIPLY'; en.inputs[1].default_value = -4.5; nt.links.new(ep.outputs[0], en.inputs[0])
    e1 = nt.nodes.new("ShaderNodeMath"); e1.operation = 'EXPONENT'; nt.links.new(en.outputs[0], e1.inputs[0])
    # apagado global (durante el morph)
    gv = value_node(nt, "global")
    m1 = nt.nodes.new("ShaderNodeMath"); m1.operation = 'MULTIPLY'; nt.links.new(tp.outputs[0], m1.inputs[0]); nt.links.new(head.outputs[0], m1.inputs[1])
    m2 = nt.nodes.new("ShaderNodeMath"); m2.operation = 'MULTIPLY'; nt.links.new(m1.outputs[0], m2.inputs[0]); nt.links.new(e1.outputs[0], m2.inputs[1])
    m3 = nt.nodes.new("ShaderNodeMath"); m3.operation = 'MULTIPLY'; nt.links.new(m2.outputs[0], m3.inputs[0]); nt.links.new(gv.outputs[0], m3.inputs[1])
    nz = nt.nodes.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 0.9; nz.inputs["Detail"].default_value = 2
    nm = nt.nodes.new("ShaderNodeMapRange"); nm.inputs[1].default_value = 0.3; nm.inputs[2].default_value = 0.7; nm.inputs[3].default_value = 0.7; nm.inputs[4].default_value = 1.1
    nt.links.new(nz.outputs["Fac"], nm.inputs[0])
    m3b = nt.nodes.new("ShaderNodeMath"); m3b.operation = 'MULTIPLY'; nt.links.new(m3.outputs[0], m3b.inputs[0]); nt.links.new(nm.outputs[0], m3b.inputs[1])
    m4 = nt.nodes.new("ShaderNodeMath"); m4.operation = 'MULTIPLY'; m4.inputs[1].default_value = gain; nt.links.new(m3b.outputs[0], m4.inputs[0])
    nt.links.new(m4.outputs[0], mix.inputs[0]); nt.links.new(trn.outputs[0], mix.inputs[1]); nt.links.new(em.outputs[0], mix.inputs[2]); nt.links.new(mix.outputs[0], out.inputs[0])
    for f in range(1, NF+1):
        fr.outputs[0].default_value = f; fr.outputs[0].keyframe_insert("default_value", frame=f)
    for f, v in ((1, 1.0), (116, 1.0), (150, 0.0)): gv.outputs[0].default_value = v; gv.outputs[0].keyframe_insert("default_value", frame=f)
    m.blend_method = 'BLEND'
    return m

pA, fA = path_from(tx + 15, ty + 25, 0.0, 1.2)
pB, fB = path_from(bx + 10, by - 25, 1.8, -1.0)
pC, fC = path_from(cx - 60, cy, 0.9, 0.5)
GLOW_CORE = (0.30, 0.08, 0.50, 1)
wake_mesh("wakeA_core", pA, fA, 0.55, 0.3).data.materials.append(wake_mat("wA1", 1.0, 260, 1.0, GLOW_CORE))
wake_mesh("wakeA_mid", pA, fA, 1.7, 0.32).data.materials.append(wake_mat("wA1b", 1.0, 260, 1.0))
wake_mesh("wakeA_soft", pA, fA, 2.6, 0.35).data.materials.append(wake_mat("wA2", 1.0, 260, 0.65))
wake_mesh("wakeB_core", pB, fB, 0.52, 0.3).data.materials.append(wake_mat("wB1", 1.0, 260, 1.0, GLOW_CORE))
wake_mesh("wakeB_mid", pB, fB, 1.6, 0.32).data.materials.append(wake_mat("wB1b", 1.0, 260, 1.0))
wake_mesh("wakeB_soft", pB, fB, 2.4, 0.35).data.materials.append(wake_mat("wB2", 1.0, 260, 0.65))
wake_mesh("wakeC_soft", pC, fC, 2.8, 0.4).data.materials.append(wake_mat("wC", 1.0, 260, 0.4))
import random; random.seed(7)
for j in range(5):
    for tag, (xs_, ys_, ph, am) in (("A", (tx + 15, ty + 25, 0.0, 1.2)), ("B", (bx + 10, by - 25, 1.8, -1.0))):
        off = (j - 2) * 0.22
        p, fr_ = path_from(xs_ + off*60, ys_ + random.uniform(-40, 40), ph + j*0.7, am * random.uniform(0.6, 1.3))
        wake_mesh(f"fiber{tag}{j}", p, fr_, 0.12 + 0.04*j, 0.28).data.materials.append(wake_mat(f"f{tag}{j}", 1.0, 200 + 12*j, 0.95, GLOW_CORE))

# ---------- tarjeta morada del logo (crece al final e invierte a blanco lo que cubre) ----------
CARD_W, CARD_H, CARD_R, CARD_Z = 7.14, 6.63, 0.077, 0.37     # proporciones del logo oficial (ancho 1178 / paloma 825 * 5)
def rounded_rect(name, r, n=64):
    pts = []
    for cx_, cz_, a0 in ((0.5-r, 0.5-r, 0), (-0.5+r, 0.5-r, 90), (-0.5+r, -0.5+r, 180), (0.5-r, -0.5+r, 270)):
        for k in range(n+1):
            a = math.radians(a0 + 90*k/n); pts.append((cx_ + r*math.cos(a), 0, cz_ + r*math.sin(a)))
    me = bpy.data.meshes.new(name); me.from_pydata(pts, [], [tuple(range(len(pts)))])
    ob = bpy.data.objects.new(name, me); sc.collection.objects.link(ob); ob.visible_shadow = False; return ob
card = rounded_rect("card", CARD_R / (CARD_W/CARD_H) if False else CARD_R)
cm, nt = new_mat("card"); out = nt.nodes.new("ShaderNodeOutputMaterial"); em = nt.nodes.new("ShaderNodeEmission")
em.inputs[0].default_value = PURPLE; em.inputs[1].default_value = 1.0; nt.links.new(em.outputs[0], out.inputs[0]); card.data.materials.append(cm)
card.location = (0, -0.1, CARD_Z)
CARD_F0, CARD_F1 = 174, 186
card.scale = (0.001, 1, 0.001); card.keyframe_insert("scale", frame=CARD_F0)
card.scale = (CARD_W, 1, CARD_H); card.keyframe_insert("scale", frame=CARD_F1)
card.hide_render = True; card.keyframe_insert("hide_render", frame=1); card.keyframe_insert("hide_render", frame=CARD_F0-1)
card.hide_render = False; card.keyframe_insert("hide_render", frame=CARD_F0)
def inside_card(nt):
    """Socket 0..1: 1 donde el punto queda dentro de la tarjeta (coords de objeto de la tarjeta)."""
    tc = nt.nodes.new("ShaderNodeTexCoord"); tc.object = card
    sep = nt.nodes.new("ShaderNodeSeparateXYZ"); nt.links.new(tc.outputs["Object"], sep.inputs[0])
    def lt_half(sock):
        ab = nt.nodes.new("ShaderNodeMath"); ab.operation = 'ABSOLUTE'; nt.links.new(sock, ab.inputs[0])
        lt = nt.nodes.new("ShaderNodeMath"); lt.operation = 'LESS_THAN'; lt.inputs[1].default_value = 0.5; nt.links.new(ab.outputs[0], lt.inputs[0]); return lt.outputs[0]
    mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'
    nt.links.new(lt_half(sep.outputs["X"]), mul.inputs[0]); nt.links.new(lt_half(sep.outputs["Z"]), mul.inputs[1]); return mul.outputs[0]
def purple_or_white(nt):
    mx = nt.nodes.new("ShaderNodeMix"); mx.data_type = 'RGBA'; mx.inputs[6].default_value = PURPLE; mx.inputs[7].default_value = (1, 1, 1, 1)
    nt.links.new(inside_card(nt), mx.inputs[0]); return mx.outputs[2]

nt = MORPH_NT; nt.links.new(purple_or_white(nt), [n for n in nt.nodes if n.type == "EMISSION"][0].inputs[0])

# ---------- letras PAZ desde el fondo ----------
font = bpy.data.fonts.load(os.path.join(os.environ.get("FONTDIR", "/usr/share/fonts/opentype/inter"), "InterDisplay-Black.otf"))
font_i = bpy.data.fonts.load(os.path.join(os.environ.get("FONTDIR", "/usr/share/fonts/opentype/inter"), "InterDisplay-SemiBoldItalic.otf"))
def solid(name, col, rough):
    m = bpy.data.materials.new(name); m.use_nodes = True; p = m.node_tree.nodes["Principled BSDF"]
    p.inputs["Base Color"].default_value = col; p.inputs["Roughness"].default_value = rough; return m
letter_m = solid("purple", PURPLE, 0.38)
nt = letter_m.node_tree; nt.links.new(purple_or_white(nt), nt.nodes["Principled BSDF"].inputs["Base Color"])
def text_obj(name, body, fnt, size, extrude, mat):
    tc = bpy.data.curves.new(name, 'FONT'); tc.body = body; tc.font = fnt; tc.size = size
    tc.extrude = extrude; tc.bevel_depth = 0.02 if extrude else 0; tc.bevel_resolution = 3; tc.align_x = 'CENTER'; tc.align_y = 'CENTER'
    ob = bpy.data.objects.new(name, tc); sc.collection.objects.link(ob); ob.data.materials.append(mat)
    ob.rotation_euler = (math.radians(90), 0, 0); return ob
LJ = json.load(open(os.path.join(HERE, "letters.json")))
DW = 4.55; PAZ_W = DW * 1085 / 825.0                 # ancho de PAZ relativo a la paloma, como en el logo
K = PAZ_W / (LJ["boxes"][2][1] - LJ["boxes"][0][0])  # unidades por píxel del recorte
allx0, allx1 = LJ["boxes"][0][0], LJ["boxes"][2][1]; midx = (allx0 + allx1) / 2
ally0, ally1 = min(b[2] for b in LJ["boxes"]), max(b[3] for b in LJ["boxes"]); midy = (ally0 + ally1) / 2
def letter_obj(name, paths, box, extrude, mat):
    cu = bpy.data.curves.new(name, 'CURVE'); cu.dimensions = '2D'; cu.fill_mode = 'BOTH'
    cu.extrude = extrude; cu.bevel_depth = 0.05; cu.bevel_resolution = 10; cu.resolution_u = 48
    cx_, cy_ = (box[0] + box[1]) / 2, midy
    def P(p): return ((p[0] - cx_) * K, (cy_ - p[1]) * K, 0)
    for pts in paths:
        spl = cu.splines.new('BEZIER'); spl.bezier_points.add(len(pts) - 1); spl.use_cyclic_u = True
        for bp, p in zip(spl.bezier_points, pts):
            bp.co = P(p["co"])
            bp.handle_left_type = bp.handle_right_type = 'FREE'
            bp.handle_left = P(p["hl"]) if p["hl"] else bp.co
            bp.handle_right = P(p["hr"]) if p["hr"] else bp.co
    ob = bpy.data.objects.new(name, cu); sc.collection.objects.link(ob); ob.data.materials.append(mat)
    ob.rotation_euler = (math.radians(90), 0, 0); return ob
letters = [letter_obj("L"+ch, LJ["letters"][ch], LJ["boxes"][i], 0.75, letter_m) for i, ch in enumerate("PAZ")]
for _l in letters: _l.parent = cam; _l.rotation_euler = (0, 0, 0)
bpy.context.view_layer.update()
centers = [((b[0] + b[1]) / 2 - midx) * K for b in LJ["boxes"]]
FINAL_Z = -1.60
LET_Y = -0.6   # las letras viven DELANTE de la paloma, la estela y el morph: nunca quedan tapadas
Z_APP = -3.42  # altura aparente: tercio inferior, con aire respecto al borde y a la paloma
for i, l in enumerate(letters):
    fx = centers[i]
    f_start, f_end = 8, 168            # las tres letras crecen juntas: la palabra nunca se ve escalonada
    f_grow = 144
    Y0, Y1 = 42.0, 30.0          # "distancia virtual": solo define la escala aparente
    for f in range(f_start, f_end+1):
        t = (f - f_start) / (f_end - f_start)
        if f < f_grow:
            u = (f - f_start) / (f_grow - f_start); yv = Y0 + (Y1 - Y0) * u
            sa = 22.222 / (22.222 + yv); z = Z_APP; x = fx * sa * 1.12
        else:
            u = ease((f - f_grow) / (f_end - f_grow)); yv = Y1 + (0.1 - Y1) * u
            sa = 22.222 / (22.222 + yv); z = Z_APP * (1 - u) + FINAL_Z * u; x = fx * sa * (1.12 * (1 - u) + u / 0.9955)
        s_real = sa * (22.222 + LET_Y) / 22.222
        # hijas de la cámara: la palabra queda derecha y estable en cuadro aunque la cámara se mueva
        kx = (22.222 + LET_Y) / 22.222
        l.location = (x * kx, z * kx, -(22.222 + LET_Y))
        l.scale = (s_real, s_real, s_real)
        l.rotation_euler = (0, 0, 0)
        l.keyframe_insert("location", frame=f); l.keyframe_insert("scale", frame=f); l.keyframe_insert("rotation_euler", frame=f)
    l.hide_render = True; l.keyframe_insert("hide_render", frame=1); l.keyframe_insert("hide_render", frame=f_start-1)
    l.hide_render = False; l.keyframe_insert("hide_render", frame=f_start)

# ---------- hashtag ----------
tag_m = solid("tag", PURPLE, 0.4)
tag = text_obj("tag", "#MéxicoExigePaz", font_i, 0.62, 0.0, tag_m)
tag.location = (0, -0.1, -3.85); tag.keyframe_insert("location", frame=187)
tag.location = (0, -0.1, -3.55); tag.keyframe_insert("location", frame=196)
tag.scale = (0, 0, 0); tag.keyframe_insert("scale", frame=186); tag.scale = (1, 1, 1); tag.keyframe_insert("scale", frame=187)
ucu = bpy.data.curves.new("under", 'CURVE'); ucu.dimensions = '3D'; ucu.bevel_depth = 0.03; ucu.fill_mode = 'FULL'; ucu.bevel_factor_mapping_end = 'SPLINE'
usp = ucu.splines.new('BEZIER'); usp.bezier_points.add(2)
for bp, p in zip(usp.bezier_points, [(-2.6,-0.1,-4.02),(0,-0.1,-3.95),(2.6,-0.1,-4.04)]):
    bp.co = p; bp.handle_left_type = bp.handle_right_type = 'AUTO'
under = bpy.data.objects.new("under", ucu); sc.collection.objects.link(under); under.data.materials.append(tag_m)
ucu.bevel_factor_end = 0; ucu.keyframe_insert("bevel_factor_end", frame=188); ucu.bevel_factor_end = 1; ucu.keyframe_insert("bevel_factor_end", frame=196)

# ---------- compositor: bloom ----------
ct = bpy.data.node_groups.new("comp", 'CompositorNodeTree'); sc.compositing_node_group = ct
ct.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
rl = ct.nodes.new("CompositorNodeRLayers"); go = ct.nodes.new("NodeGroupOutput")
gl = ct.nodes.new("CompositorNodeGlare"); gl.inputs["Type"].default_value = 'Bloom'
for k, v in (("Threshold", 1.0), ("Size", 0.6), ("Strength", 0.45)): gl.inputs[k].default_value = v
ct.links.new(rl.outputs[0], gl.inputs[0]); ct.links.new(gl.outputs[0], go.inputs[0])
# el bloom se apaga antes del logo final: orillas limpias sobre la tarjeta morada
_st = gl.inputs["Strength"]
for _f, _v in ((1, 0.45), (166, 0.45), (174, 0.0)):
    _st.default_value = _v; _st.keyframe_insert("default_value", frame=_f)


if os.environ.get("NOFX"): sc.compositing_node_group = None; sc.cycles.use_denoising = False
iso = os.environ.get("ISOLATE")
if iso:
    sc.render.film_transparent = True; sc.compositing_node_group = None; sc.cycles.use_denoising = False
    for ob in sc.objects:
        if ob.type in ('CAMERA', 'LIGHT', 'EMPTY'): continue
        is_letter = ob.name in ("LP", "LA", "LZ")
        hide = (not is_letter) if iso == "letters" else (is_letter or ob.name == "bg")
        if hide: ob.animation_data_clear(); ob.hide_render = True

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(HERE, "paz_cierre_v3.blend"))

mode = os.environ.get("MODE", sys.argv[-1] if len(sys.argv) > 1 else "stills")
outdir = os.path.join(HERE, os.environ.get("OUT", "render_v3")); os.makedirs(outdir, exist_ok=True)
if mode == "stills":
    for f in [int(x) for x in os.environ.get("FRAMES", "60,110,118,126,134,150").split(",")]:
        sc.frame_set(f); sc.render.filepath = os.path.join(outdir, f"still_{f:03d}.png"); bpy.ops.render.render(write_still=True)
else:
    sc.frame_start = int(os.environ.get("START", 1)); sc.frame_end = int(os.environ.get("END", NF)); sc.render.filepath = os.path.join(outdir, "f_"); bpy.ops.render.render(animation=True)
print("DONE")
