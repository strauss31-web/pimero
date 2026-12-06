import numpy as np, json, math
from PIL import Image
from scipy import ndimage
tr=json.load(open("track_b.json"))
for t in tr:
    i=t["f"]; n=f"{i:04d}.png"
    s=np.asarray(Image.open(f"b_src/{n}").convert("RGB")).astype(np.int16)
    b=np.asarray(Image.open(f"b_nobg/{n}").convert("RGB")).astype(np.int16)
    diff=np.abs(s-b).max(axis=2); fg=(diff<40)&(b.mean(axis=2)>25)
    fg=ndimage.binary_opening(fg,iterations=1); fg_raw=fg.copy(); fg=ndimage.binary_closing(fg,iterations=3); fg=ndimage.binary_fill_holes(fg)
    lab,nl=ndimage.label(fg)
    if nl>1:
        sizes=ndimage.sum(fg,lab,range(1,nl+1)); keep=[k+1 for k,sz in enumerate(sizes) if sz>=60]; fg=np.isin(lab,keep)
    # --- rama: clave por color en la zona del pico ---
    # --- patas: clave directa contra el fondo gris del clip (garras completas, sin relleno entre dedos) ---
    r,g,bb=s[...,0],s[...,1],s[...,2]; mx=s.max(axis=2); mn=s.min(axis=2)
    kx,ky=t["x1"],t["cy"]
    near=ndimage.binary_dilation(fg,iterations=14)
    pink=(r>g+18)&(r>bb+4)&(r>50)&(g<bb+10)&near
    pink[max(int(ky)-300,0):int(ky)+220, max(int(t["cx"])+40,0):]=False      # fuera pico, ojo y rama
    lab,nl=ndimage.label(ndimage.binary_closing(pink,iterations=2))
    if nl:
        sizes=ndimage.sum(pink,lab,range(1,nl+1)); big=[k+1 for k,sz in enumerate(sizes) if sz>=15]
        if big:
            cms=ndimage.center_of_mass(pink,lab,big); top=big[int(np.argmax([sizes[k-1] for k in big]))]; c0=cms[big.index(top)]
            big=[k for k,c in zip(big,cms) if math.hypot(c[0]-c0[0],c[1]-c0[1])<90]
        pk=np.isin(lab,big)
        if pk.any():
            ys,xs=np.nonzero(pk); y0,y1,x0,x1=max(ys.min()-34,0),min(ys.max()+34,1080),max(xs.min()-34,0),min(xs.max()+34,1920)
            sl=(slice(y0,y1),slice(x0,x1)); S=s[sl]; F=fg[sl]; FR=fg_raw[sl]
            far=~ndimage.binary_dilation(F,iterations=10)
            if far.sum()>50:
                bg=np.median(S[far],axis=0); L=S.mean(axis=2); bgL=bg.mean()
                d=np.abs(S-bg).max(axis=2)
                R,G,B=S[...,0],S[...,1],S[...,2]
                core=((R>G+12)&(R>B+3)&(G<B+10))|(L<bgL-40)                      # piel rosada o garra oscura
                dp=((R>G+9)&(R>B+2)&(L<bgL-10))|(L<bgL-40)                   # más oscuro que el fondo o rosado: nunca halo claro
                zone=ndimage.binary_dilation(core&ndimage.binary_dilation(pk[sl],iterations=30),iterations=9)
                fluff=ndimage.binary_erosion(F,iterations=6)                    # interior seguro del matte anterior (plumón donde nace la pata)
                new=np.where(zone,dp|fluff,F)
                new=np.where(zone,ndimage.binary_opening(new,iterations=1)|(dp&core)|fluff,F)
                holes=ndimage.binary_fill_holes(new)&~new; hl,hn=ndimage.label(holes)
                if hn:
                    hs=ndimage.sum(holes,hl,range(1,hn+1)); new=new|(np.isin(hl,[k+1 for k,v in enumerate(hs) if v<=14])&zone)
                lb,n2=ndimage.label(new)
                if n2>1:
                    sz=ndimage.sum(new,lb,range(1,n2+1)); new=np.isin(lb,[k+1 for k,v in enumerate(sz) if v>=30])
                fg[sl]=np.where(zone,new,F)
    mx=s.max(axis=2); mn=s.min(axis=2)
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
