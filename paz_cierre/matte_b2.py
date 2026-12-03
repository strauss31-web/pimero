import numpy as np, json
from PIL import Image
from scipy import ndimage
tr=json.load(open("track_b.json"))
for t in tr:
    i=t["f"]; n=f"{i:04d}.png"
    s=np.asarray(Image.open(f"b_src/{n}").convert("RGB")).astype(np.int16)
    b=np.asarray(Image.open(f"b_nobg/{n}").convert("RGB")).astype(np.int16)
    diff=np.abs(s-b).max(axis=2); fg=(diff<40)&(b.mean(axis=2)>25)
    fg=ndimage.binary_opening(fg,iterations=1); fg=ndimage.binary_closing(fg,iterations=3); fg=ndimage.binary_fill_holes(fg)
    lab,nl=ndimage.label(fg)
    if nl>1:
        sizes=ndimage.sum(fg,lab,range(1,nl+1)); keep=[k+1 for k,sz in enumerate(sizes) if sz>=60]; fg=np.isin(lab,keep)
    # --- rama: clave por color en la zona del pico ---
    r,g,bb=s[...,0],s[...,1],s[...,2]; mx=s.max(axis=2); mn=s.min(axis=2)
    sat=(mx-mn)/np.maximum(mx,1); val=mx/255.0
    kx,ky=t["x1"],t["cy"]
    roi=np.zeros_like(fg); x0=max(int(t["cx"])+60,0); roi[max(int(ky)-260,0):int(ky)+200, x0:min(int(kx)+80,1919)]=True
    greenish=(g>r+8)&(g>bb+8)
    darkish=(val<0.6)&(sat>0.10)
    branch=roi&(greenish|darkish)&~(val>0.85)
    branch=ndimage.binary_closing(branch,iterations=2); branch=ndimage.binary_dilation(branch,iterations=1)
    lab2,nl2=ndimage.label(branch)
    if nl2>1:
        sizes=ndimage.sum(branch,lab2,range(1,nl2+1)); keep=[k+1 for k,sz in enumerate(sizes) if sz>=25]; branch=np.isin(lab2,keep)
    fg=fg|branch
    a=ndimage.gaussian_filter(fg.astype(np.float32),1.0); a=np.clip((a-0.25)/0.5,0,1)
    # --- descontaminar borde: color del píxel opaco más cercano en los semitransparentes ---
    rgb=np.clip(s,0,255).astype(np.uint8)
    opaque=a>0.95; soft=(a>0)&~opaque
    if soft.any():
        idx=ndimage.distance_transform_edt(~opaque,return_indices=True,return_distances=False)
        near=rgb[idx[0],idx[1]]; rgb=np.where(soft[...,None],near,rgb)
    Image.fromarray(np.dstack([rgb,(a*255).astype(np.uint8)]),"RGBA").save(f"b_rgba/{n}")
print("ok")
