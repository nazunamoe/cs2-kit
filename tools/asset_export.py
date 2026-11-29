import bpy, json
import os
import tempfile
from pathlib import Path
from math import isfinite
from io_scene_fbx import parse_fbx

def read_fbx(path):
    tree,version=parse_fbx.parse(str(path))
    def child(node,key):
        return next(k for k in node.elems if k.id==key)
    geo=child(child(tree,b'Objects'),b'Geometry')
    raw=list(child(geo,b'Vertices').props[0])
    assert raw and len(raw) % 3 == 0 and all(map(isfinite, raw)), path
    bounds=[[min(raw[k::3]),max(raw[k::3])] for k in range(3)]
    ix=list(child(geo,b'PolygonVertexIndex').props[0])
    assert ix and len(ix) % 3 == 0, path
    assert all((n<0)==(i%3==2) and 0<=(~n if n<0 else n)<len(raw)//3 for i,n in enumerate(ix))
    norms=child(child(geo,b'LayerElementNormal'),b'Normals').props[0]
    assert all(map(isfinite,norms))
    layer=child(geo,b'LayerElementUV')
    coords=list(child(layer,b'UV').props[0])
    assert coords and len(coords) % 2 == 0 and all(map(isfinite, coords)), path
    ui=list(child(layer,b'UVIndex').props[0])
    assert len(ui)==len(ix) and all(0<=n<len(coords)//2 for n in ui)
    triangles=[]
    for i in range(0,len(ix),3):
        pts=[];uv=[]
        for j in range(i,i+3):
            k=(~ix[j] if ix[j]<0 else ix[j])*3
            x,y,z=raw[k:k+3]
            pts.append([x/100,-z/100,y/100])
            uv.append(coords[2*ui[j]:2*ui[j]+2])
        triangles.append([pts,uv])
    return triangles, dict(triangles=len(triangles), boundsCm=bounds, fbxVersion=version)


def export(root, asset, height_m, emission=False):
    out=root/'Deliverables'/'CS2Import'/asset
    report={}
    for level in range(3):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.context.preferences.filepaths.save_version=0
        name=asset+('' if not level else f'_LOD{level}')
        faces=json.loads((root/'Source'/f'{name}.json').read_text())
        mesh=bpy.data.meshes.new(name)
        vertices=[p for points,uv in faces for p in points]
        mesh.from_pydata(vertices,[],[(4*i,4*i+1,4*i+2,4*i+3) for i in range(len(faces))])
        mesh.update()
        layer=mesh.uv_layers.new()
        for i,(points,uv) in enumerate(faces):
            for j,coord in enumerate(uv):
                layer.data[4*i+j].uv=coord
        obj=bpy.data.objects.new(name,mesh)
        bpy.context.collection.objects.link(obj)
        mat=bpy.data.materials.new(name)
        mat.use_nodes=True
        tex=mat.node_tree.nodes.new('ShaderNodeTexImage')
        tex.image=bpy.data.images.load(str(out/f'{name}_BaseColor.png'))
        mat.node_tree.links.new(tex.outputs['Color'],mat.node_tree.nodes.get('Principled BSDF').inputs['Base Color'])
        if emission:
            glow=mat.node_tree.nodes.new('ShaderNodeTexImage')
            glow.image=bpy.data.images.load(str(out/f'{name}_Emissive.png'))
            shader=mat.node_tree.nodes.get('Principled BSDF')
            mat.node_tree.links.new(glow.outputs['Color'],shader.inputs['Emission Color'])
            shader.inputs['Emission Strength'].default_value=1
        obj.data.materials.append(mat)
        if level==0:
            bpy.context.view_layer.objects.active=obj
            obj.select_set(True)
            for area in bpy.context.screen.areas:
                if area.type=='VIEW_3D':
                    view=area.spaces.active
                    view.region_3d.view_distance=110
                    view.region_3d.view_location=(0,0,35)
                    view.shading.color_type='TEXTURE'
            # Save alongside the target, then replace it only after Blender succeeds.
            for image in bpy.data.images:
                if image.source == 'FILE':
                    image.filepath = bpy.path.relpath(image.filepath, start=str(root/'Source'))
            handle, temporary = tempfile.mkstemp(suffix='.blend', dir=root/'Source')
            os.close(handle)
            Path(temporary).unlink()
            try:
                bpy.ops.wm.save_as_mainfile(filepath=temporary, relative_remap=False)
                os.replace(temporary, root/'Source'/f'{name}.blend')
            finally:
                Path(temporary).unlink(missing_ok=True)
        path=out/f'{name}.fbx'
        bpy.ops.export_scene.fbx(filepath=str(path),global_scale=1,apply_unit_scale=False,
            bake_space_transform=True,axis_forward='-Z',axis_up='Y',use_triangles=True,
            path_mode='STRIP',add_leaf_bones=False)
        triangles, metrics = read_fbx(path)
        low, high = metrics["boundsCm"][1]
        assert abs(high - height_m * 100) < .1 and abs(low) < .01, metrics
        (root/'Preview'/f'{name}.json').write_text(json.dumps(triangles))
        report[name] = metrics
    (root/'Documentation'/'offline.json').write_text(json.dumps(report,indent=2))
    return report


