"""Morph v5 (las puntas del trazo tambien nacen redondas). Base v4 (todo redondeado, sin esquinas ni puntas). Base v3: silueta real -> silueta completa del logo (TPS guiado) -> vaciado progresivo hasta el trazo del logo."""
import numpy as np, json, os
from PIL import Image, ImageDraw
from scipy import ndimage
from scipy.interpolate import RBFInterpolator

HOLD = 112; N = int(os.environ.get("NMORPH", 36)); OUT = os.environ.get("MOUT", "morph"); os.makedirs(OUT, exist_ok=True)
PUR = np.array([0x5B, 0x24, 0x7A], np.uint8); H, W = 1080, 1920

S = np.asarray(Image.open(f"b_rgba/{HOLD:04d}.png"))[..., 3] > 128
S = ndimage.binary_fill_holes(S)
ys, xs = np.nonzero(S); sx0, sx1 = xs.min(), xs.max(); scx, scy = xs.mean(), ys.mean()

lg = np.asarray(Image.open("logo_hi.png")); lh, lw = lg.shape[:2]
pu, pv = lw / 371.0, lh / 250.0   # los polígonos están en coords del logo viejo (371x250)
scale = 0.98 * (sx1 - sx0) / lw; tw, th = int(lw * scale), int(lh * scale)
# trazo del logo con bordes suaves (sin escalones del png original)
Tg = np.asarray(Image.fromarray(lg[..., 3]).resize((tw, th), Image.LANCZOS)).astype(float)
Tg = ndimage.gaussian_filter(Tg, 0.6); Tm = Tg > 127
ox = int(scx - tw / 2); oy = int(scy - th / 2)
T = np.zeros_like(S); T[oy:oy+th, ox:ox+tw] = Tm

# silueta completa del logo: polígonos (coords del png) + trazo
BODY = [(255,52),(285,62),(305,100),(290,120),(280,140),(262,170),(232,200),(192,222),(120,232),(80,230),(110,215),(150,196),(176,160),(178,120),(205,80),(230,60)]
WING = [(10,15),(60,20),(120,45),(178,118),(150,112),(90,88),(40,62),(5,36)]
LOWER = [(18,112),(40,118),(80,135),(120,160),(150,190),(165,198),(176,160),(178,118),(120,108),(60,104),(30,100)]
_pm = Image.new("L", (W, H), 0); _d = ImageDraw.Draw(_pm)
for poly in (BODY, WING, LOWER): _d.polygon([(ox + u*pu*scale, oy + v*pv*scale) for u, v in poly], fill=255)
T_full = (np.asarray(_pm) > 0) | T
T_full = ndimage.binary_closing(T_full, structure=np.ones((7,7))); T_full = ndimage.binary_fill_holes(T_full)
# forma base orgánica: redondeo fuerte de la silueta (sin facetas de polígono); la rama se conserva fina
_bxl = int(ox + 296 * pu * scale)
_thin = T.copy(); _thin[:, :_bxl] = False
T_full = (ndimage.gaussian_filter(T_full.astype(np.float32), 20.0) > 0.5) | _thin
T_full = ndimage.gaussian_filter(T_full.astype(float), 2.0) > 0.5
Image.fromarray((T_full*255).astype(np.uint8)).crop((400,0,1550,900)).save(f"{OUT}/t_full.png")
T_fullR = (ndimage.gaussian_filter(T_full.astype(np.float32), 22.0) > 0.5)
def L(u, v): return (ox + u * pu * scale, oy + v * pv * scale)

P_real = np.array([(1335,440),(1280,350),(1050,420),(580,60),(1210,215),(800,560),(660,840),(980,720),(1220,560),(1460,480),(1180,470)], float)
P_logo = np.array([L(*p) for p in [(305,100),(255,55),(178,118),(10,15),(225,62),(20,115),(80,230),(210,222),(283,135),(355,55),(262,112)]], float)
anch = np.array([(x, y) for x in (0, 960, 1919) for y in (0, 540, 1079) if not (x == 960 and y == 540)], float)

def warp(mask, P_from, P_to):
    src = np.vstack([P_to, anch]); dst = np.vstack([P_from, anch])
    rbf = RBFInterpolator(src, dst, kernel='thin_plate_spline', smoothing=1.0)
    step = 6; gy, gx = np.mgrid[0:H:step, 0:W:step]
    m = rbf(np.stack([gx.ravel(), gy.ravel()], 1).astype(float)).reshape(gy.shape + (2,))
    mx = ndimage.zoom(m[..., 0], step, order=1)[:H, :W]; my = ndimage.zoom(m[..., 1], step, order=1)[:H, :W]
    return ndimage.map_coordinates(mask.astype(np.float32), [my, mx], order=1, mode='constant', cval=0.0)

def sdf(m):
    b = m > 0.5
    return ndimage.distance_transform_edt(~b) - ndimage.distance_transform_edt(b)
def ease(t): return t*t*(3-2*t)

SPLIT = 0.5
RND = 22.0
def rnd(mask, sig):
    """Redondea esquinas y puntas: desenfoca la máscara y vuelve a umbralizar."""
    if sig < 0.4: return mask > 0.5
    return ndimage.gaussian_filter((mask > 0.5).astype(np.float32), sig) > 0.5
def thin(mask, r=9):
    """Partes finas (rama, hojas) que el redondeo se comería."""
    m = mask > 0.5; return m & ~ndimage.binary_dilation(ndimage.binary_opening(m, iterations=r), iterations=3)
BX = None
# campo para el vaciado: distancia de cada píxel interior al trazo
D = ndimage.distance_transform_edt(~T); Dmax = D[T_full].max()
sdfT = sdf(T)
sdfTF = sdf(T_full)
for i in range(N + 1):
    u = i / N
    if u <= SPLIT:
        t = ease(u / SPLIT); K = (1 - t) * P_real + t * P_logo
        wS = warp(S, P_real, K); wT = warp(T_full, P_logo, K)
        d = (1 - t) * ndimage.gaussian_filter(sdf(wS), 1.5) + t * ndimage.gaussian_filter(sdf(wT), 1.5)
        sig = 5.0 * (t * (1 - t))
        if sig > 0.3: d = ndimage.gaussian_filter(d, sig)
        m = d < 0
        bx = K[0][0] - 25                      # a la derecha del pico vive la rama: se conserva fina
        keep = thin(m); keep[:, :int(bx)] = False
        m = rnd(m, RND * min(1.0, t / 0.2) ** 0.7) | keep
        lb, nl = ndimage.label(m)
        if nl > 1:
            sz = ndimage.sum(m, lb, range(1, nl + 1)); m = lb == (int(np.argmax(sz)) + 1)   # sin motas sueltas
        d = ndimage.gaussian_filter(sdf(m), 1.2)
    else:
        t = ease((u - SPLIT) / (1 - SPLIT)); R = Dmax * (1 - t) ** 1.15
        gdil = 13.0 * min(1.0, t / 0.3)        # la base crece un poco para abrazar las puntas del trazo (ala, cola)
        Bt = ndimage.gaussian_filter((sdfTF < gdil).astype(np.float32), 22.0) > 0.5
        M = Bt & (D <= R)                 # base muy redonda: misma forma con la que termina la primera mitad
        sg = RND * (1 - t) ** 0.8              # huecos y uniones siempre redondos; al final queda el trazo exacto
        bxl = int(P_logo[0][0] - 25); keep = thin(T_full); keep[:, :bxl] = False
        # el trazo entra "abierto": sin puntas ni picos; las puntas del logo crecen redondas y solo al final quedan exactas
        ro = 34.0 * (1 - t) ** 1.3
        To = (ndimage.distance_transform_edt(~(sdfT < -ro)) <= ro) if ro > 0.5 else T
        kr = rnd(keep, 6.0 * (1 - t) ** 0.7)
        M = rnd(M, sg) | To
        if sg > 0.4: M = rnd(M, min(sg, 2.5)) | To
        sp = 7.0 * (1 - t) ** 0.35              # pulido de orillas: fuera bultos y muescas chicas
        if sp > 0.4: M = rnd(M, sp) | rnd(To, min(sp, 3.0))
        M = M | kr
        if t < 0.97:
            lb, nl = ndimage.label(M)
            if nl > 1:
                sz = ndimage.sum(M, lb, range(1, nl + 1)); M = np.isin(lb, 1 + np.nonzero(sz >= 900)[0])   # sin motas sueltas
        else: M = M | T
        d = ndimage.gaussian_filter(sdf(M), 1.0)
    a = np.clip(0.5 - d / 2.0, 0, 1)
    Image.fromarray(np.dstack([np.broadcast_to(PUR, a.shape + (3,)), (a * 255).astype(np.uint8)]), "RGBA").save(f"{OUT}/m_{i:03d}.png")

meta = dict(hold=HOLD, n=N, src_center=[float(scx), float(scy)], logo_box=[ox, oy, ox + tw, oy + th],
            logo_center=[ox + tw / 2, oy + th / 2], logo_w_px=tw, logo_h_px=th, scale=float(scale))
json.dump(meta, open(f"{OUT}/meta.json", "w")); print(meta)
cols = 8; w, h = 330, 250
sheet = Image.new("RGB", (cols*w, ((N+1+cols-1)//cols)*h), (225,210,235))
for i in range(N+1):
    im = Image.open(f"{OUT}/m_{i:03d}.png").crop((430,60,1530,900)).convert("RGBA")
    bg = Image.new("RGBA", im.size, (225,210,235,255)); bg.alpha_composite(im); bg = bg.convert("RGB").resize((w,h), Image.LANCZOS)
    sheet.paste(bg, ((i%cols)*w, (i//cols)*h))
sheet.save(f"{OUT}/sheet_all.jpg", quality=90)
