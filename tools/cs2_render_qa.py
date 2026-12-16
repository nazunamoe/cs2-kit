#!/usr/bin/env python3
"""
Blender 5.2 헤드리스 다각도·주간·야간·옥상 QA 프리뷰 렌더러.

export/ 폴더의 최종 FBX + CS2 5종 PBR 텍스처(_BaseColor, _MaskMap, _Normal, _Emissive)를
실제 물리 셰이더로 자동 연결해 렌더링하고, 2x3 통합 검수 시트(qa_sheet.png)를 생성합니다.

사용 예:
  python tools/cs2_render_qa.py projects/seoul_brick_cafe
  python tools/cs2_render_qa.py projects/seoul_brick_cafe --samples 48 --res 1280x720
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path


def is_inside_blender() -> bool:
    try:
        import bpy  # noqa: F401
        return True
    except ImportError:
        return False


def find_blender(explicit: str | None = None) -> Path | None:
    if explicit:
        p = Path(explicit)
        return p if p.exists() else None
    in_path = shutil.which("blender")
    if in_path:
        return Path(in_path)
    bf_dir = Path(r"C:\Program Files\Blender Foundation")
    if bf_dir.exists():
        candidates = sorted(bf_dir.glob("Blender*/blender.exe"), reverse=True)
        if candidates:
            return candidates[0]
    return None


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="CS2 건물 에셋 다각도/주간/야간 QA 렌더러")
    parser.add_argument("project_dir", help="프로젝트 디렉터리 (예: projects/seoul_brick_cafe)")
    parser.add_argument("--asset-name", help="CS2 AssetName (미지정 시 project.json에서 읽음)")
    parser.add_argument("--samples", type=int, default=32, help="Cycles 렌더 샘플 수 (기본 32)")
    parser.add_argument("--res", default="1024x768", help="개별 뷰 해상도 WxH (기본 1024x768)")
    parser.add_argument("--engine", default="CYCLES", choices=["CYCLES", "BLENDER_EEVEE"], help="렌더 엔진 (기본 CYCLES)")
    parser.add_argument("--eight-dir", action="store_true", help="8방향(45도 간격) 미리보기 이미지 및 preview_8dir.png 생성")
    parser.add_argument("--blender", help="blender.exe 경로")
    return parser.parse_args(argv)


def compose_qa_sheet(
    render_dir: Path,
    shot_specs: list[tuple[str, str]],
    out_filename: str = "qa_sheet.png",
    cols: int = 3,
) -> None:
    from PIL import Image, ImageDraw, ImageFont

    loaded = []
    for fname, title in shot_specs:
        p = render_dir / fname
        if p.exists():
            loaded.append((title, Image.open(p).convert("RGB")))
    if not loaded:
        return

    w, h = loaded[0][1].size
    rows = math.ceil(len(loaded) / cols)
    pad = 16
    bar_h = 34
    canvas = Image.new("RGB", (cols * (w + pad) + pad, rows * (h + bar_h + pad) + pad), (20, 22, 26))
    draw = ImageDraw.Draw(canvas)
    malgun = Path(r"C:\Windows\Fonts\malgunbd.ttf")
    font = ImageFont.truetype(str(malgun), size=18) if malgun.exists() else ImageFont.load_default()

    for idx, (title, img) in enumerate(loaded):
        r = idx // cols
        c = idx % cols
        x0 = pad + c * (w + pad)
        y0 = pad + r * (h + bar_h + pad)
        draw.rectangle([x0, y0, x0 + w, y0 + bar_h], fill=(35, 39, 48))
        draw.text((x0 + 10, y0 + 6), title, fill=(240, 242, 248), font=font)
        canvas.paste(img, (x0, y0 + bar_h))

    out_path = render_dir / out_filename
    canvas.save(out_path, format="PNG")
    print(f"[OK] 통합 프리뷰 시트 생성 완료: {out_path}")


def run_blender_qa(args: argparse.Namespace) -> int:
    import bpy
    from mathutils import Vector

    project_dir = Path(args.project_dir).resolve()
    manifest_path = project_dir / "project.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    asset_name = args.asset_name or manifest.get("asset_name")
    if not asset_name:
        print("[ERROR] AssetName을 알 수 없습니다. --asset-name 을 지정하세요.", file=sys.stderr)
        return 1

    export_dir = project_dir / "export"
    render_dir = project_dir / "renders"
    render_dir.mkdir(parents=True, exist_ok=True)

    main_fbx = export_dir / f"{asset_name}.fbx"
    if not main_fbx.exists():
        print(f"[ERROR] 메인 FBX를 찾을 수 없습니다: {main_fbx}", file=sys.stderr)
        return 1

    res_w, res_h = (int(v) for v in args.res.lower().split("x"))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = args.engine
    scene.render.resolution_x = res_w
    scene.render.resolution_y = res_h
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "AgX"

    if args.engine == "CYCLES":
        scene.cycles.device = "CPU"
        scene.cycles.samples = args.samples
        scene.cycles.use_denoising = True
        scene.cycles.max_bounces = 6

    # Import main FBX + primary submeshes (_Win, _Gls, _Gra)
    imported_objs = []
    for suf in ["", "_Win", "_Gls", "_Gra"]:
        fbx_p = export_dir / f"{asset_name}{suf}.fbx"
        if not fbx_p.exists():
            continue
        before = set(bpy.context.scene.objects)
        bpy.ops.import_scene.fbx(filepath=str(fbx_p))
        after = set(bpy.context.scene.objects)
        new_objs = [o for o in (after - before) if o.type == "MESH"]
        for o in new_objs:
            o["cs2_suffix"] = suf
            imported_objs.append(o)

    if not imported_objs:
        print("[ERROR] 임포트된 메쉬가 없습니다.", file=sys.stderr)
        return 1

    def ensure_nodes(datablock) -> None:
        if getattr(datablock, "node_tree", None) is None:
            datablock.use_nodes = True

    # Build CS2 PBR Material for Main Mesh
    def build_cs2_main_material() -> bpy.types.Material:
        mat = bpy.data.materials.new(name=f"{asset_name}_CS2_Preview")
        ensure_nodes(mat)
        nt = mat.node_tree
        nt.nodes.clear()

        out = nt.nodes.new("ShaderNodeOutputMaterial")
        out.location = (600, 0)
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (250, 0)
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

        base_p = export_dir / f"{asset_name}_BaseColor.png"
        mask_p = export_dir / f"{asset_name}_MaskMap.png"
        norm_p = export_dir / f"{asset_name}_Normal.png"
        emis_p = export_dir / f"{asset_name}_Emissive.png"

        if base_p.exists():
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = bpy.data.images.load(str(base_p))
            tex.image.colorspace_settings.name = "sRGB"
            tex.location = (-350, 300)
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
            nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])

        if mask_p.exists():
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = bpy.data.images.load(str(mask_p))
            tex.image.colorspace_settings.name = "Non-Color"
            tex.location = (-550, 0)

            sep = nt.nodes.new("ShaderNodeSeparateColor")
            sep.location = (-250, 60)
            nt.links.new(tex.outputs["Color"], sep.inputs["Color"])
            nt.links.new(sep.outputs["Red"], bsdf.inputs["Metallic"])
            if "Coat Weight" in bsdf.inputs:
                nt.links.new(sep.outputs["Green"], bsdf.inputs["Coat Weight"])

            inv = nt.nodes.new("ShaderNodeMath")
            inv.operation = "SUBTRACT"
            inv.inputs[0].default_value = 1.0
            inv.location = (-250, -120)
            nt.links.new(tex.outputs["Alpha"], inv.inputs[1])
            nt.links.new(inv.outputs["Value"], bsdf.inputs["Roughness"])

        if norm_p.exists():
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = bpy.data.images.load(str(norm_p))
            tex.image.colorspace_settings.name = "Non-Color"
            tex.location = (-550, -320)

            nrm = nt.nodes.new("ShaderNodeNormalMap")
            nrm.location = (-180, -320)
            nt.links.new(tex.outputs["Color"], nrm.inputs["Color"])
            nt.links.new(nrm.outputs["Normal"], bsdf.inputs["Normal"])

        if emis_p.exists():
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = bpy.data.images.load(str(emis_p))
            tex.image.colorspace_settings.name = "sRGB"
            tex.location = (-350, -560)
            nt.links.new(tex.outputs["Color"], bsdf.inputs["Emission Color"])
            bsdf.inputs["Emission Strength"].default_value = 0.0  # Updated for night shot
            bsdf.name = "CS2_Main_BSDF"

        return mat

    def build_window_material() -> bpy.types.Material:
        mat = bpy.data.materials.new(name="CS2_Win_Preview")
        ensure_nodes(mat)
        nt = mat.node_tree
        bsdf = nt.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (0.04, 0.08, 0.13, 1.0)
        bsdf.inputs["Metallic"].default_value = 0.25
        bsdf.inputs["Roughness"].default_value = 0.06
        if "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 1.0

        # Procedural per-room randomized CS2 night lighting (aligned to 5x5 room UV tiles, whole windows lit/unlit)
        tex_coord = nt.nodes.new("ShaderNodeTexCoord")
        tex_coord.location = (-750, -180)
        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.feature = "F1"
        vor.inputs["Scale"].default_value = 5.0
        vor.inputs["Randomness"].default_value = 0.0
        vor.location = (-520, -180)
        nt.links.new(tex_coord.outputs["UV"], vor.inputs["Vector"])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.location = (-280, -180)
        ramp.color_ramp.interpolation = "CONSTANT"
        ramp.color_ramp.elements[0].position = 0.0
        ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
        ramp.color_ramp.elements[1].position = 0.42
        ramp.color_ramp.elements[1].color = (1.0, 0.78, 0.44, 1.0)
        e2 = ramp.color_ramp.elements.new(0.76)
        e2.color = (0.86, 0.91, 1.0, 1.0)
        nt.links.new(vor.outputs["Color"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Emission Color"])

        bsdf.inputs["Emission Strength"].default_value = 0.0
        return mat

    def build_glass_material() -> bpy.types.Material:
        mat = bpy.data.materials.new(name="CS2_Gls_Preview")
        ensure_nodes(mat)
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (0.48, 0.66, 0.76, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.04
        bsdf.inputs["Alpha"].default_value = 0.38
        if "Coat Weight" in bsdf.inputs:
            bsdf.inputs["Coat Weight"].default_value = 1.0
        bsdf.inputs["IOR"].default_value = 1.05
        return mat

    def build_grass_material() -> bpy.types.Material:
        mat = bpy.data.materials.new(name="CS2_Gra_Preview")
        ensure_nodes(mat)
        bsdf = mat.node_tree.nodes.get("Principled BSDF")
        bsdf.inputs["Base Color"].default_value = (0.14, 0.28, 0.09, 1.0)
        bsdf.inputs["Roughness"].default_value = 0.85
        return mat

    main_mat = build_cs2_main_material()
    win_mat = build_window_material()
    gls_mat = build_glass_material()
    gra_mat = build_grass_material()

    for obj in imported_objs:
        suf = obj.get("cs2_suffix", "")
        obj.data.materials.clear()
        if suf == "":
            obj.data.materials.append(main_mat)
        elif suf == "_Win":
            obj.data.materials.append(win_mat)
        elif suf == "_Gls":
            obj.data.materials.append(gls_mat)
        elif suf == "_Gra":
            obj.data.materials.append(gra_mat)

    # Compute above-ground bounding box for framing
    all_pts = []
    for obj in imported_objs:
        for corner in obj.bound_box:
            all_pts.append(obj.matrix_world @ Vector(corner))
    min_x = min(p.x for p in all_pts)
    max_x = max(p.x for p in all_pts)
    min_y = min(p.y for p in all_pts)
    max_y = max(p.y for p in all_pts)
    max_z = max(p.z for p in all_pts)
    min_z_vis = 0.0

    center = Vector(((min_x + max_x) * 0.5, (min_y + max_y) * 0.5, (min_z_vis + max_z) * 0.5))
    size_x = max(2.0, max_x - min_x)
    size_y = max(2.0, max_y - min_y)
    size_z = max(2.0, max_z - min_z_vis)
    radius = math.sqrt((size_x * 0.5) ** 2 + (size_y * 0.5) ** 2 + (size_z * 0.5) ** 2)

    # Ground plane (at Z = 0.0, covering foundation cleanly)
    bpy.ops.mesh.primitive_plane_add(size=max(size_x, size_y) * 8.0, location=(center.x, center.y, 0.0))
    ground = bpy.context.active_object
    g_mat = bpy.data.materials.new(name="QA_Ground")
    ensure_nodes(g_mat)
    g_bsdf = g_mat.node_tree.nodes.get("Principled BSDF")
    g_bsdf.inputs["Base Color"].default_value = (0.18, 0.19, 0.20, 1.0)
    g_bsdf.inputs["Roughness"].default_value = 0.9
    ground.data.materials.append(g_mat)

    # World + Sun Lighting
    world = bpy.data.worlds.new("QA_World")
    scene.world = world
    ensure_nodes(world)
    w_nt = world.node_tree
    w_nt.nodes.clear()
    w_out = w_nt.nodes.new("ShaderNodeOutputWorld")
    w_bg = w_nt.nodes.new("ShaderNodeBackground")
    w_nt.links.new(w_bg.outputs["Background"], w_out.inputs["Surface"])

    sun_data = bpy.data.lights.new("QA_Sun", type="SUN")
    sun_data.energy = 3.5
    sun_data.angle = math.radians(1.5)
    sun_obj = bpy.data.objects.new("QA_Sun", sun_data)
    scene.collection.objects.link(sun_obj)
    sun_obj.rotation_euler = (math.radians(52), math.radians(15), math.radians(-35))

    def set_lighting(night: bool) -> None:
        main_bsdf = main_mat.node_tree.nodes.get("CS2_Main_BSDF") or main_mat.node_tree.nodes.get("Principled BSDF")
        win_bsdf = win_mat.node_tree.nodes.get("Principled BSDF")
        if night:
            w_bg.inputs["Color"].default_value = (0.012, 0.018, 0.038, 1.0)
            w_bg.inputs["Strength"].default_value = 0.45
            sun_data.energy = 0.15
            sun_data.color = (0.45, 0.60, 1.0)
            if main_bsdf:
                main_bsdf.inputs["Emission Strength"].default_value = 4.5
            if win_bsdf:
                win_bsdf.inputs["Emission Strength"].default_value = 1.6
        else:
            w_bg.inputs["Color"].default_value = (0.45, 0.62, 0.85, 1.0)
            w_bg.inputs["Strength"].default_value = 0.95
            sun_data.energy = 3.8
            sun_data.color = (1.0, 0.96, 0.90)
            if main_bsdf:
                main_bsdf.inputs["Emission Strength"].default_value = 0.0
            if win_bsdf:
                win_bsdf.inputs["Emission Strength"].default_value = 0.0

    # Camera setup
    cam_data = bpy.data.cameras.new("QA_Camera")
    cam_data.lens = 42.0
    cam_data.clip_end = 5000.0
    cam_obj = bpy.data.objects.new("QA_Camera", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    def point_camera(azim_deg: float, elev_deg: float, dist_mul: float = 2.65) -> None:
        az = math.radians(azim_deg)
        el = math.radians(elev_deg)
        dist = radius * dist_mul
        # az=0 -> looking from -Y toward +Y (building front)
        dx = math.sin(az) * math.cos(el) * dist
        dy = -math.cos(az) * math.cos(el) * dist
        dz = math.sin(el) * dist
        pos = center + Vector((dx, dy, dz))
        pos.z = max(1.6, pos.z)
        cam_obj.location = pos
        direction = center - pos
        cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()

    if args.eight_dir:
        shots = [
            ("dir_01_front_000.png",       "01. Front (0 deg)",         0.0,   16.0, 3.05, False),
            ("dir_02_front_right_045.png", "02. Front-Right (45 deg)", 45.0,   18.0, 3.12, False),
            ("dir_03_right_090.png",       "03. Right (90 deg)",       90.0,   16.0, 3.05, False),
            ("dir_04_rear_right_135.png",  "04. Rear-Right (135 deg)",135.0,   18.0, 3.12, False),
            ("dir_05_rear_180.png",        "05. Rear (180 deg)",      180.0,   16.0, 3.05, False),
            ("dir_06_rear_left_225.png",   "06. Rear-Left (225 deg)", 225.0,   18.0, 3.12, False),
            ("dir_07_left_270.png",        "07. Left (270 deg)",      270.0,   16.0, 3.05, False),
            ("dir_08_front_left_315.png",  "08. Front-Left (315 deg)",315.0,   18.0, 3.12, False),
        ]
    else:
        shots = [
            ("01_front_day.png", "Front Elevation (Day)", 0.0, 10.0, 3.05, False),
            ("02_iso_front_right_day.png", "Hero 3/4 Front-Right (Day)", 38.0, 24.0, 3.15, False),
            ("03_iso_front_left_day.png", "Hero 3/4 Front-Left (Day)", -38.0, 24.0, 3.15, False),
            ("04_back_iso_day.png", "Rear 3/4 View (Day)", 145.0, 25.0, 3.15, False),
            ("05_roof_top_day.png", "Roof & Massing Inspection", 25.0, 68.0, 3.25, False),
            ("06_hero_night.png", "Hero 3/4 Night (Emissive/Win)", 35.0, 20.0, 3.10, True),
        ]

    for fname, title, az, el, dmul, is_night in shots:
        set_lighting(is_night)
        point_camera(az, el, dmul)
        scene.render.filepath = str(render_dir / fname)
        bpy.ops.render.render(write_still=True)
        print(f"[OK] 렌더링 완료: {fname} ({title})")

    return 0


def main() -> int:
    if is_inside_blender():
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
        args = parse_args(argv)
        return run_blender_qa(args)

    args = parse_args(sys.argv[1:])
    blender_exe = find_blender(args.blender)
    if not blender_exe:
        print("오류: Blender 실행 파일을 찾을 수 없습니다. --blender 옵션을 지정하세요.", file=sys.stderr)
        return 1

    cmd = [
        str(blender_exe),
        "--background",
        "--python",
        str(Path(__file__).resolve()),
        "--",
        *sys.argv[1:],
    ]
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        return proc.returncode

    render_dir = Path(args.project_dir).resolve() / "renders"
    if args.eight_dir:
        shot_specs = [
            ("dir_01_front_000.png",       "01. Front (0°) — 전면"),
            ("dir_02_front_right_045.png", "02. Front-Right (45°) — 전면 우측"),
            ("dir_03_right_090.png",       "03. Right (90°) — 우측면"),
            ("dir_04_rear_right_135.png",  "04. Rear-Right (135°) — 후면 우측"),
            ("dir_05_rear_180.png",        "05. Rear (180°) — 배면"),
            ("dir_06_rear_left_225.png",   "06. Rear-Left (225°) — 후면 좌측"),
            ("dir_07_left_270.png",        "07. Left (270°) — 좌측면"),
            ("dir_08_front_left_315.png",  "08. Front-Left (315°) — 전면 좌측"),
        ]
        compose_qa_sheet(render_dir, shot_specs, out_filename="preview_8dir.png", cols=4)
    else:
        shot_specs = [
            ("01_front_day.png", "01. Front Elevation (Day)"),
            ("02_iso_front_right_day.png", "02. Hero 3/4 Front-Right (Day)"),
            ("03_iso_front_left_day.png", "03. Hero 3/4 Front-Left (Day)"),
            ("04_back_iso_day.png", "04. Rear 3/4 View (Day)"),
            ("05_roof_top_day.png", "05. Roof & Massing Inspection"),
            ("06_hero_night.png", "06. Hero 3/4 Night (Emissive/Win)"),
        ]
        compose_qa_sheet(render_dir, shot_specs, out_filename="qa_sheet.png", cols=3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
