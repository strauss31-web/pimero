"""Morph guiado por puntos de correspondencia (deformación TPS) + mezcla de campos de distancia."""
import numpy as np, json, os
from PIL import Image
from scipy import ndimage
from scipy.interpolate import RBFInterpolator

HOLD = 112; N = int(os.environ.get("NMORPH", 28)); OUT = "morph"; os.makedirs(OUT, exist_ok=True)
PUR = np.array([0x5B, 0x24, 0x7A], np.uint8)
H, W = 1080, 1920

S = np.asarray(Image.open(f"b_rgba/{HOLD:04d}.png"))[..., 3] > 128
S = ndimage.binary_fill_holes(S)
ys, xs = np.nonzero(S); sx0, sx1, sy0, sy1 = xs.min(), xs.max(), ys.min(), ys.max(); scx, scy = xs.mean(), ys.mean()

lg = np.asarray(Image.open("logo_dove_full.png")); T0 = lg[..., 3] > 0; lh, lw = T0.shape
scale = float(os.environ.get("MSCALE", 0.98)) * (sx1 - sx0) / lw
tw, th = int(lw * scale), int(lh * scale)
Tm = np.asarray(Image.fromarray((T0 * 255).astype(np.uint8)).resize((tw, th), Image.LANCZOS)) > 128
ox = int(scx - tw / 2 + float(os.environ.get("MDX", 0))); oy = int(scy - th / 2 + float(os.environ.get("MDY", 0)))
T = np.zeros_like(S); T[oy:oy+th, ox:ox+tw] = Tm
# versión sólida del logo: cuerpo y ala superior como polígonos (coords del png del logo) + trazos originales
from PIL import ImageDraw
BODY = [(255,52),(285,62),(305,100),(290,120),(280,140),(262,170),(232,200),(192,222),(120,232),(80,230),(110,215),(150,196),(176,160),(178,120),(205,80),(230,60)]
WING = [(10,15),(60,20),(120,45),(178,118),(150,112),(90,88),(40,62),(5,36)]
_pm = Image.new("L", (W, H), 0); _d = ImageDraw.Draw(_pm)
for poly in (BODY, WING): _d.polygon([(ox + u*scale, oy + v*scale) for u, v in poly], fill=255)
T_solid = (np.asarray(_pm) > 0) | T
T_solid = ndimage.binary_closing(T_solid, structure=np.ones((5,5)))
Image.fromarray((T_solid*255).astype(np.uint8)).crop((400,0,1550,900)).save(f"{OUT}/t_solid.png")
def L(u, v): return (ox + u * scale, oy + v * scale)   # coords del png del logo -> frame

# correspondencias (x, y) real -> logo
P_real = np.array([
    (1335, 440),  # punta del pico
    (1280, 350),  # alto de la cabeza
    (1050, 420),  # base del ala / espalda
    (580, 60),    # punta ala lejana
    (1210, 215),  # punta ala cercana
    (800, 560),   # borde inferior del ala
    (660, 840),   # punta de la cola
    (980, 720),   # vientre / patas
    (1220, 560),  # pecho
    (1460, 480),  # punta de la rama
    (1180, 470),  # garganta
], float)
P_logo = np.array([L(*p) for p in [
    (305, 100), (255, 55), (178, 118), (10, 15), (225, 62), (20, 115), (80, 230), (210, 222), (283, 135), (355, 55), (262, 112)]], float)
# anclas fijas en los bordes para contener la deformación
anch = np.array([(x, y) for x in (0, 960, 1919) for y in (0, 540, 1079) if not (x == 960 and y == 540)], float)

def warp(mask, P_from, P_to):
    """Devuelve la máscara deformada: píxeles de salida en P_to muestrean la entrada en P_from."""
    src = np.vstack([P_to, anch]); dst = np.vstack([P_from, anch])
    rbf = RBFInterpolator(src, dst, kernel='thin_plate_spline', smoothing=1.0)
    step = 6
    gy, gx = np.mgrid[0:H:step, 0:W:step]
    q = np.stack([gx.ravel(), gy.ravel()], 1).astype(float)
    m = rbf(q).reshape(gy.shape + (2,))
    mx = ndimage.zoom(m[..., 0], step, order=1)[:H, :W]; my = ndimage.zoom(m[..., 1], step, order=1)[:H, :W]
    return ndimage.map_coordinates(mask.astype(np.float32), [my, mx], order=1, mode='constant', cval=0.0)

def sdf(m):
    b = m > 0.5
    return ndimage.distance_transform_edt(~b) - ndimage.distance_transform_edt(b)
def ease(t): return t*t*(3-2*t)

SPLIT = 0.58
dTs = ndimage.gaussian_filter(sdf(T_solid), 1.5); dT = ndimage.gaussian_filter(sdf(T), 1.0)
for i in range(N + 1):
    u = i / N
    if u <= SPLIT:
        t = ease(u / SPLIT)
        K = (1 - t) * P_real + t * P_logo
        wS = warp(S, P_real, K)
        wT = warp(T_solid, P_logo, K)
        d = (1 - t) * ndimage.gaussian_filter(sdf(wS), 1.5) + t * ndimage.gaussian_filter(sdf(wT), 1.5)
        sig = 4.0 * (t * (1 - t))
        if sig > 0.3: d = ndimage.gaussian_filter(d, sig)
    else:
        t = ease((u - SPLIT) / (1 - SPLIT))
        d = (1 - t) * dTs + t * dT
    a = np.clip(0.5 - d / 2.0, 0, 1)
    rgba = np.dstack([np.broadcast_to(PUR, a.shape + (3,)), (a * 255).astype(np.uint8)])
    Image.fromarray(rgba, "RGBA").save(f"{OUT}/m_{i:03d}.png")

meta = dict(hold=HOLD, n=N, src_center=[float(scx), float(scy)], logo_box=[ox, oy, ox + tw, oy + th],
            logo_center=[ox + tw / 2, oy + th / 2], logo_w_px=tw, logo_h_px=th, scale=float(scale))
json.dump(meta, open(f"{OUT}/meta.json", "w")); print(meta)
idx = [0, 5, 10, 14, 17, 19, 21, 24, N]
sheet = Image.new("RGB", (400 * 5, 300 * 2), (200, 180, 220))
for j, i in enumerate(idx):
    im = Image.open(f"{OUT}/m_{i:03d}.png").crop((400, 0, 1550, 900)).convert("RGBA")
    bg = Image.new("RGBA", im.size, (225, 210, 235, 255)); bg.alpha_composite(im); bg = bg.convert("RGB"); bg.thumbnail((400, 300))
    sheet.paste(bg, ((j % 5) * 400, (j // 5) * 300))
sheet.save(f"{OUT}/sheet.jpg")
