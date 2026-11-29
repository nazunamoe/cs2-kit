from pathlib import Path
import json, hashlib
import cv2
import numpy as np
from PIL import Image,ImageDraw
def render(root, out, name, az, el, center, scale, width=340, height=490, legacy_order=False, night=False):
    data=json.loads((root/'Preview'/f'{name}.json').read_text())
    tex=np.array(Image.open(out/f'{name}_BaseColor.png'))
    if night:
        estimate=root/'Preview'/f'{name}_NightEstimate.png'
        glow=np.asarray(Image.open(estimate if estimate.exists() else out/f'{name}_Emissive.png')).astype(float)
        tex=np.clip(tex*.16+glow,0,255).astype(np.uint8)
    a,e=np.radians([az,el])
    right=np.array([np.cos(a),np.sin(a),0])
    forward=np.array([np.sin(a)*np.cos(e),-np.cos(a)*np.cos(e),np.sin(e)])
    up=np.cross(forward,right)
    frame=np.full((height,width,3),([18,24,34] if night else [231,235,236]),np.uint8)
    depth=np.full((height,width),-np.inf)
    if legacy_order:
        data=sorted(data,key=lambda f:np.mean(f[0],axis=0)@forward)
    for xyz,uv in data:
        p=np.asarray(xyz)-center
        norm=np.cross(p[1]-p[0],p[2]-p[0])
        if norm@forward<=0:continue
        dst=np.float32(np.column_stack([width/2+p@right*scale,height/2-p@up*scale]))
        x,y,w,h=cv2.boundingRect(dst)
        X=min(width,x+w);Y=min(height,y+h)
        x=max(x,0);y=max(y,0);w=X-x;h=Y-y
        if w<1 or h<1:continue
        src=np.float32(uv)
        src[:,1]=1-src[:,1]
        src*=tex.shape[0]-1
        local=dst-[x,y]
        affine=cv2.getAffineTransform(src,np.float32(local))
        patch=cv2.warpAffine(tex,affine,(w,h),borderMode=cv2.BORDER_REPLICATE)
        shade=.85+.15*np.dot(norm/np.linalg.norm(norm),[.4,-.5,.7])
        mask=cv2.fillConvexPoly(np.zeros((h,w),np.uint8),np.int32(local.round()),1).astype(bool)
        if not legacy_order:
            plane=np.column_stack([local,np.ones(3)])
            if abs(np.linalg.det(plane))<1e-5:continue
            dx,dy,d0=np.linalg.solve(plane,p@forward)
            distance=d0+np.arange(w)*dx+np.arange(h)[:,None]*dy
            buffer=depth[y:Y,x:X]
            mask &= distance>=buffer
            buffer[mask]=distance[mask]
        frame[y:Y,x:X][mask]=patch[mask]*shade
    return Image.fromarray(frame)

def preview(root, asset, sheet_name, center, scale, detail_views=(), legacy_order=False):
    out=root/'Deliverables'/'CS2Import'/asset
    sheet=Image.new('RGB',(340*4,520*2),'white')
    draw=ImageDraw.Draw(sheet)
    views=[(0,0,0,'Front'),(0,180,0,'Rear'),(0,90,0,'Right'),(0,-90,0,'Left'),
           (0,24,17,'Main'),(1,24,17,'LOD1'),(2,24,17,'LOD2'),(0,0,89,'Roof')]
    for i,(level,a,e,label) in enumerate(views):
        name=asset+('' if not level else f'_LOD{level}')
        x=i%4*340;y=i//4*520
        sheet.paste(render(root,out,name,a,e,center,scale,legacy_order=legacy_order),(x,y))
        draw.text((x+10,y+495),label,fill='black')
    sheet.save(root/'Preview'/sheet_name)
    if detail_views:
        details=Image.new('RGB',(1280,500))
        for i,(az,center) in enumerate(detail_views):
            details.paste(render(root,out,asset,az,12,center,65,640,500),(640*i,0))
        details.save(root/'Preview'/'Front-Rear-Windows.png')
    validate_outputs(root,out)


def validate_outputs(root,out):
    hashes={}
    for path in sorted(out.iterdir()):
        if path.suffix=='.png':
            with Image.open(path) as im:
                im.load()
                n=512 if '_LOD2' in path.name else 1024 if '_LOD1' in path.name else 2048
                assert im.size==(n,n)
                if 'MaskMap' in path.name:assert im.mode=='RGBA'
        hashes[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
    (root/'Documentation'/'sha256.json').write_text(json.dumps(hashes,indent=2))

