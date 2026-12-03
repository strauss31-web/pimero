"""Matte v4: parte del matte v3 (b_rgba_v3) y lo afina: orilla suave en toda la paloma y rama recortada por diferencia contra el fondo gris."""
import numpy as np, json, os, sys
from PIL import Image
from scipy import ndimage
SRC, OLD, OUT = "b_src", "b_rgba_v3", os.environ.get("MOUT", "b_rgba")
os.makedirs(OUT, exist_ok=True)
tr = json.load(open("track_b.json"))
only = [int(x) for x in sys.argv[1:]]
def sstep(x): x = np.clip(x, 0, 1); return x * x * (3 - 2 * x)
for t in tr:
    i = t["f"]; n = f"{i:04d}.png"
    if only and i not in only: continue
    s = np.asarray(Image.open(f"{SRC}/{n}").convert("RGB")).astype(np.float32)
    A0 = np.asarray(Image.open(f"{OLD}/{n}"))[..., 3] > 127
    H, W = A0.shape
    # fondo estimado: desenfoque normalizado de lo que seguro no es paloma
    free = (~ndimage.binary_dilation(A0, iterations=22)).astype(np.float32)
    den = np.maximum(ndimage.gaussian_filter(free, 35), 1e-4)
    bg = np.dstack([ndimage.gaussian_filter(s[..., c] * free, 35) / den for c in range(3)])
    d = np.abs(s - bg).max(axis=2)
    r, g, b = s[..., 0], s[..., 1], s[..., 2]; mx = s.max(axis=2); mn = s.min(axis=2)
    sat = (mx - mn) / np.maximum(mx, 1); val = mx / 255.0
    roi = np.zeros_like(A0); roi[max(int(t["cy"]) - 260, 0):int(t["cy"]) + 200, max(int(t["cx"]) + 60, 0):min(int(t["x1"]) + 90, W - 1)] = True
    leaf = roi & (((g > r + 6) & (g > b + 6)) | ((val < 0.62) & (sat > 0.10))) & (val < 0.86) & (d > 12)
    core = ndimage.binary_dilation(ndimage.binary_opening(A0, iterations=30), iterations=3)   # cuerpo macizo: ahi nunca hay rama
    leaf &= ~core
    lab, nl = ndimage.label(ndimage.binary_dilation(leaf, iterations=2))
    if nl:
        sz = ndimage.sum(leaf, lab, range(1, nl + 1)); leaf = leaf & np.isin(lab, [k + 1 for k, v in enumerate(sz) if v >= 40])
    Z = ndimage.binary_dilation(leaf, iterations=7) & roi & ~core
    # rama: solo hojas y tallo (mas oscuros que el fondo). La ramita palida de la punta se va.
    dk = bg.mean(axis=2) - s.mean(axis=2)
    lm = ndimage.binary_fill_holes(Z & (dk > 30))
    l2, n2 = ndimage.label(lm)
    if n2:
        sz = ndimage.sum(lm, l2, range(1, n2 + 1)); lm = np.isin(l2, [k + 1 for k, v in enumerate(sz) if v >= 60])
    op = ndimage.binary_opening(lm, structure=np.ones((3, 3)), iterations=2)
    lm = (lm & ndimage.binary_dilation(op, iterations=2)) | (lm & (dk > 62))          # lo fino solo se queda si es tallo oscuro
    lm = (ndimage.gaussian_filter(lm.astype(np.float32), 1.6) > 0.5) | (lm & (dk > 62) & ~ndimage.binary_dilation(op, iterations=3))   # borde de hoja liso, tallo intacto
    l2, n2 = ndimage.label(lm)
    if n2:
        sz = ndimage.sum(lm, l2, range(1, n2 + 1)); lm = np.isin(l2, [k + 1 for k, v in enumerate(sz) if v >= 60])
    key = sstep((ndimage.gaussian_filter(lm.astype(np.float32), 1.1) - 0.30) / 0.50)
    # cuerpo: matte anterior sin la rama gorda, orilla metida 1 px y suavizada
    body = A0 & ~ndimage.binary_dilation(Z, iterations=2)
    body = ndimage.binary_opening(body, iterations=2)
    lb, nb = ndimage.label(body)
    if nb > 1:
        sz = ndimage.sum(body, lb, range(1, nb + 1)); body = np.isin(lb, [k + 1 for k, v in enumerate(sz) if v >= 400])
    body = body | (A0 & ~Z & ndimage.binary_dilation(body, iterations=3)) | core
    body = ndimage.binary_fill_holes(body)
    ab = ndimage.gaussian_filter(body.astype(np.float32), 1.7); ab = sstep((ab - 0.36) / 0.56)
    a = np.maximum(ab, key)
    # union pico-rama: dentro de Z, lo que era paloma en el matte anterior y no es fondo se conserva
    nearb = ndimage.binary_dilation(body, iterations=12)
    a = np.maximum(a, np.where(Z & A0 & nearb, sstep((d - 8.0) / 20.0), 0.0))
    # costuras y huequitos (brillos de hoja del color del fondo): se cierran solo donde el matte anterior ya decia paloma
    closed = ndimage.binary_closing(a > 0.5, structure=np.ones((3, 3)), iterations=3) & A0 & (nearb | lm)
    a = np.maximum(a, sstep((ndimage.gaussian_filter(closed.astype(np.float32), 1.2) - 0.36) / 0.56))
    a = ndimage.gaussian_filter(a, 0.6)
    rgb = np.clip(s, 0, 255).astype(np.uint8)
    opaque = a > 0.96; soft = (a > 0) & ~opaque
    if soft.any() and opaque.any():
        idx = ndimage.distance_transform_edt(~opaque, return_indices=True, return_distances=False)
        rgb = np.where(soft[..., None], rgb[idx[0], idx[1]], rgb)
    Image.fromarray(np.dstack([rgb, (a * 255).astype(np.uint8)]), "RGBA").save(f"{OUT}/{n}")
print("ok")
