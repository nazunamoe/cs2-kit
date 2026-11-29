from pathlib import Path
import json, hashlib
from functools import lru_cache
import cv2
import numpy as np
from PIL import Image,ImageDraw


def file_key(path):
    path = Path(path).resolve()
    stat = path.stat()
    return str(path), stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=8)
def load_mesh(path, modified, size):
    data = json.loads(Path(path).read_text())
    points = np.asarray([face[0] for face in data], dtype=float)
    uv = np.asarray([face[1] for face in data], dtype=np.float32)
    normals = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
    return points, uv, normals


@lru_cache(maxsize=8)
def load_texture(path, modified, size):
    with Image.open(path) as image:
        return np.asarray(image.convert('RGB'))


def render(root, out, name, az, el, center, scale, width=340, height=490, legacy_order=False, night=False):
    vertices, texture_uv, normals = load_mesh(*file_key(root/'Preview'/f'{name}.json'))
    tex=load_texture(*file_key(out/f'{name}_BaseColor.png'))
    if night:
        estimate=root/'Preview'/f'{name}_NightEstimate.png'
        glow=load_texture(*file_key(estimate if estimate.exists() else out/f'{name}_Emissive.png')).astype(float)
        tex=np.clip(tex*.16+glow,0,255).astype(np.uint8)
    a,e=np.radians([az,el])
    right=np.array([np.cos(a),np.sin(a),0])
    forward=np.array([np.sin(a)*np.cos(e),-np.cos(a)*np.cos(e),np.sin(e)])
    up=np.cross(forward,right)
    frame=np.full((height,width,3),([18,24,34] if night else [231,235,236]),np.uint8)
    depth=np.full((height,width),-np.inf)
    points = vertices - center
    projected = np.stack((width/2 + points@right*scale, height/2 - points@up*scale), axis=-1).astype(np.float32)
    visible = (normals@forward > 0) & (np.linalg.norm(normals, axis=1) > 1e-12)
    visible &= (projected[:, :, 0].max(axis=1) >= 0) & (projected[:, :, 0].min(axis=1) < width)
    visible &= (projected[:, :, 1].max(axis=1) >= 0) & (projected[:, :, 1].min(axis=1) < height)
    indices = np.flatnonzero(visible)
    if legacy_order:
        indices = indices[np.argsort(vertices[indices].mean(axis=1)@forward, kind='stable')]
    for index in indices:
        p, norm, dst = points[index], normals[index], projected[index]
        x,y,w,h=cv2.boundingRect(dst)
        X=min(width,x+w);Y=min(height,y+h)
        x=max(x,0);y=max(y,0);w=X-x;h=Y-y
        if w<1 or h<1:continue
        src=texture_uv[index].copy()
        src[:,1]=1-src[:,1]
        src*=np.array([tex.shape[1]-1, tex.shape[0]-1], dtype=np.float32)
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


def validate_outputs(root,out,record=True):
    hashes={}
    files = sorted(path for path in out.iterdir() if path.is_file())
    if not files:
        raise ValueError(f'Empty asset folder: {out}')
    asset = out.name
    expected = {f'{asset}{level}{ending}' for level in ('', '_LOD1', '_LOD2')
                for ending in ('.fbx', '_BaseColor.png', '_ControlMask.png', '_MaskMap.png', '_Normal.png', '_Emissive.png')}
    missing = expected - {path.name for path in files}
    if missing:
        raise ValueError('Missing exported files: ' + ', '.join(sorted(missing)))
    glazing = {f'{asset}{level}_Win.fbx' for level in ('', '_LOD1', '_LOD2')}
    if glazing & {path.name for path in files} and not glazing <= {path.name for path in files}:
        raise ValueError('Incomplete window LOD exports')
    for path in files:
        if path.suffix=='.png':
            with Image.open(path) as im:
                im.load()
                n=512 if '_LOD2' in path.name else 1024 if '_LOD1' in path.name else 2048
                if im.size != (n,n):
                    raise ValueError(f'Unexpected texture dimensions: {path.name} {im.size}')
                if 'MaskMap' in path.name and im.mode != 'RGBA':
                    raise ValueError(f'MaskMap must contain alpha: {path.name}')
        hashes[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
    manifest = root/'Documentation'/'sha256.json'
    if record:
        manifest.write_text(json.dumps(hashes,indent=2))
    elif not manifest.exists() or json.loads(manifest.read_text()) != hashes:
        raise ValueError('Exported files differ from Documentation/sha256.json')

