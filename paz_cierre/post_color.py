# Idea 2: el mundo empieza gris y la paloma lo va tinendo a su paso; al llegar, el color lo cubre todo.
# Uso: python3 post_color.py track_b.json carpeta prefijo(f_|still_) digitos
import sys, json, math, os, numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter, gaussian_filter1d, zoom
TRACK, DIR, PRE, ND = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
LAST = 118                       # desde aqui todo es color
GW, GH = 320, 180
tr = json.load(open(TRACK))
CX = gaussian_filter1d(np.array([t["cx"] for t in tr], float), 3); CY = gaussian_filter1d(np.array([t["cy"] for t in tr], float), 3)
CX = (CX - 960) / 120.0; CZ = (540 - CY) / 120.0
gx, gz = np.meshgrid((np.arange(GW) + 0.5) / GW * 16 - 8, 4.5 - (np.arange(GH) + 0.5) / GH * 9)
rng = np.random.default_rng(5); nz = gaussian_filter(rng.standard_normal((GH, GW)), 9); nz = nz / np.abs(nz).max()
def ease(t): t = min(max(t, 0.0), 1.0); return t * t * (3 - 2 * t)
def mask(f):
    D = np.full((GH, GW), 1e9)
    for s in range(-30, min(f, len(CX)) + 1, 2):
        if s < 1: x, z = CX[0] + (CX[3] - CX[0]) / 3 * (s - 1), CZ[0]
        else: x, z = CX[s - 1], CZ[s - 1]
        D = np.minimum(D, np.hypot(gx - x, gz - z) - (3.3 + 0.03 * (f - s)))
    k = min(f, len(CX)) - 1
    D = np.minimum(D, np.hypot(gx - CX[k], gz - CZ[k]) - (3.3 + 17.0 * ease((f - 90) / 24.0) ** 1.6))   # la llegada: la onda de color
    return np.clip(0.5 - (D + 0.55 * nz) / 1.1, 0, 1)
for name in sorted(os.listdir(DIR)):
    if not (name.startswith(PRE) and name.endswith(".png")): continue
    f = int(name[len(PRE):len(PRE) + ND])
    if f >= LAST: continue
    im = Image.open(os.path.join(DIR, name)).convert("RGB"); a = np.asarray(im).astype(np.float32)
    H, W = a.shape[:2]
    m = mask(f); m = m * m * (3 - 2 * m)
    m = np.clip(zoom(m, (H / GH, W / GW), order=1), 0, 1)[..., None]
    lum = (a @ np.array([0.299, 0.587, 0.114], np.float32))[..., None]
    grey = np.clip((lum - 128) * 1.05 + 128 - 26, 0, 255) * np.array([0.985, 0.99, 1.02], np.float32)   # gris frio, un poco mas oscuro
    out = grey * (1 - m) + a * m
    Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(os.path.join(DIR, name))
print("COLORDONE")
