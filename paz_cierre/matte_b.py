import numpy as np, json, os
from PIL import Image
from scipy import ndimage
track=[]
for i in range(1,122):
    n=f"{i:04d}.png"
    s=np.asarray(Image.open(f"b_src/{n}").convert("RGB")).astype(np.int16)
    b=np.asarray(Image.open(f"b_nobg/{n}").convert("RGB")).astype(np.int16)
    diff=np.abs(s-b).max(axis=2)             # big where background was blacked out
    fg=(diff<40).astype(np.float32)            # foreground = unchanged pixels
    # kill stray bg pixels that happen to be near black in source
    lum=b.mean(axis=2)
    fg*= (lum>25)
    fg=ndimage.binary_opening(fg>0.5,iterations=1)
    fg=ndimage.binary_closing(fg,iterations=3)
    fg=ndimage.binary_fill_holes(fg)
    lab,nl=ndimage.label(fg)
    if nl>1:
        sizes=ndimage.sum(fg,lab,range(1,nl+1)); keep=[i+1 for i,s_ in enumerate(sizes) if s_>=60]; fg=np.isin(lab,keep)
    a=ndimage.gaussian_filter(fg.astype(np.float32),1.2)
    a=np.clip((a-0.2)/0.6,0,1)
    rgba=np.dstack([np.clip(s,0,255).astype(np.uint8),(a*255).astype(np.uint8)])
    Image.fromarray(rgba,"RGBA").save(f"b_rgba/{n}")
    ys,xs=np.nonzero(fg)
    if len(xs):
        track.append(dict(f=i,cx=float(xs.mean()),cy=float(ys.mean()),x0=int(xs.min()),x1=int(xs.max()),y0=int(ys.min()),y1=int(ys.max())))
    else: track.append(dict(f=i,cx=None))
json.dump(track,open("track_b.json","w"))
print(track[0],track[40],track[80],track[120],sep="\n")
