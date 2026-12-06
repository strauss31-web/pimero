# Cierre PAZ 4K: toma de Katana escalada con Topaz -> colores planos de marca + hashtag Inter redibujado en 3840x2160
import numpy as np, os
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage
SRC, OUT = "f", "o"; os.makedirs(OUT, exist_ok=True)
P = np.array([91, 37, 120], np.float32); W = np.array([255, 255, 255], np.float32)
font = ImageFont.truetype("/usr/share/fonts/opentype/inter/InterDisplay-SemiBoldItalic.otf", 96)
ease = lambda t: 1 - (1 - min(max(t, 0), 1)) ** 3
ss = lambda x, a, b: (lambda t: t * t * (3 - 2 * t))(np.clip((x - a) / (b - a), 0, 1))
X0, X1, Y0, Y1 = 1290 - 30, 2548 + 30, 1904 - 22, 2060 + 22      # banda del hashtag original
def flat(A):
    """Dentro de la tarjeta: cada pixel pasa a morado de marca, blanco puro o su mezcla (bordes)."""
    m = (A[..., 0] < 140) & (A[..., 2] > A[..., 1] + 30) & (A[..., 2] < 180)
    if m.sum() < 20000: return A
    Pm = np.median(A[m][::50], 0)
    reg = ndimage.binary_fill_holes(ndimage.binary_closing(m[::4, ::4], iterations=3))
    lb, n = ndimage.label(reg)
    if n > 1: reg = lb == 1 + np.argmax(ndimage.sum(reg, lb, range(1, n + 1)))
    inner = np.kron(ndimage.binary_erosion(reg, iterations=2), np.ones((4, 4), bool))[:A.shape[0], :A.shape[1]]
    full = np.kron(ndimage.binary_dilation(reg, iterations=3), np.ones((4, 4), bool))[:A.shape[0], :A.shape[1]]
    v = W - Pm; d = A - Pm
    w = (d @ v) / (v @ v); off = np.linalg.norm(d - w[..., None] * v, axis=2)
    ws = ss(w, 0.12, 0.88)
    snap = P * (1 - ws[..., None]) + W * ws[..., None]
    k = (inner & (off < 30))[..., None]
    out = np.where(k, snap, A)
    ring = full & ~inner                                  # borde de la tarjeta contra el lila: solo corrige el tono
    Lm = np.median(A[~full][::200], 0); u = Pm - Lm
    a = np.clip(((A - Lm) @ u) / (u @ u), 0, 1)
    out = np.where(ring[..., None], A + a[..., None] * (P - Pm), out)
    return out
hold = None
for i in range(1, 97):
    if i >= 76 and hold is not None:
        hold.save(f"{OUT}/{i:03d}.png"); continue
    if i >= 76:
        A = np.mean([np.array(Image.open(f"{SRC}/{j:03d}.png").convert("RGB"), np.float32) for j in range(78, 97, 3)], 0)
    else:
        A = np.array(Image.open(f"{SRC}/{i:03d}.png").convert("RGB"), np.float32)
    if i >= 47: A = flat(A)
    if i >= 60:
        L = A[Y0:Y1, X0 - 16:X0].mean(1, keepdims=True); R = A[Y0:Y1, X1:X1 + 16].mean(1, keepdims=True)
        w = np.linspace(0, 1, X1 - X0)[None, :, None]; A[Y0:Y1, X0:X1] = L * (1 - w) + R * w
    im = Image.fromarray(np.clip(A + 0.5, 0, 255).astype(np.uint8))
    t = ease((i - 66) / 8.0)
    if t > 0:
        ov = Image.new("RGBA", im.size, (0, 0, 0, 0)); dr = ImageDraw.Draw(ov); txt = "#MéxicoExigePaz"
        tw = dr.textlength(txt, font=font); bb = font.getbbox(txt); th = bb[3] - bb[1]
        y = 1982 - th // 2 - bb[1] - 16 + int(24 * (1 - t)); c = (91, 37, 120, int(255 * t))
        dr.text((1920 - tw / 2, y), txt, font=font, fill=c)
        uw = tw * 1.12 * t; uy = y + bb[3] + 24; dr.rounded_rectangle((1920 - uw / 2, uy, 1920 + uw / 2, uy + 6), radius=3, fill=c)
        im = Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")
    im.save(f"{OUT}/{i:03d}.png")
    if i >= 76: hold = im
print("ok")
