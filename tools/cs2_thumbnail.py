#!/usr/bin/env python3
"""
CS2 인게임 썸네일 아이콘 (256x256 RGBA PNG) 자동 제작기 (tools/cs2_thumbnail.py).

export/ 폴더의 최종 FBX + PBR 텍스처를 Blender 5.2 CYCLES 로 512x512 투명 배경(또는 스튜디오 카드 배경)
3/4 히어로 뷰로 렌더링한 뒤, 건물 바운딩 박스에 맞춰 여백을 정밀 크롭·중앙 정렬하고 256x256 LANCZOS로 리사이즈합니다.
기존 렌더 이미지가 있을 경우 --from-render 로 즉시 256x256 썸네일 추출도 지원하며,
단지형 프로젝트 루트(--batch)를 지정하면 모든 에셋의 썸네일을 일괄 생성합니다.

사용 예:
  python tools/cs2_thumbnail.py projects/seoul_brick_cafe
  python tools/cs2_thumbnail.py projects/theh_honorhills --batch --bg transparent
  python tools/cs2_thumbnail.py projects/theh_honorhills --batch --bg card --out-dir projects/theh_honorhills/output/thumbnails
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
    bf = Path(r"C:\Program Files\Blender Foundation")
    if bf.exists():
        cands = sorted(bf.glob("Blender*/blender.exe"), reverse=True)
        if cands:
            return cands[0]
    return None


def finalize_256(src_png: Path, out_png: Path, bg_mode: str, size: int = 256, fill_ratio: float = 0.84) -> None:
    from PIL import Image, ImageDraw

    im = Image.open(src_png).convert("RGBA")
    alpha = im.getchannel("A")
    bbox = alpha.getbbox()
    if bbox:
        im = im.crop(bbox)
    w, h = im.size
    target_box = int(round(size * fill_ratio))
    scale = min(target_box / max(w, 1), target_box / max(h, 1))
    nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
    fg = im.resize((nw, nh), Image.Resampling.LANCZOS)

    if bg_mode == "card":
        canvas = Image.new("RGBA", (size, size), (28, 36, 48, 255))
        draw = ImageDraw.Draw(canvas)
        for y in range(size):
            t = y / max(size - 1, 1)
            r = int(48 + (24 - 48) * t)
            g = int(66 + (32 - 66) * t)
            b = int(90 + (44 - 90) * t)
            draw.line([(0, y), (size, y)], fill=(r, g, b, 255))
    else:
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    px = (size - nw) // 2
    py = (size - nh) // 2 + int(round(size * 0.02))
    py = max(0, min(size - nh, py))
    canvas.alpha_composite(fg, (px, py))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png, format="PNG")


def blender_render_icon(export_dir: Path, asset_name: str, raw_png: Path, samples: int = 24, angle_deg: float = 38.0) -> None:
    import bpy
    from mathutils import Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 6
    scene.render.resolution_x = 512
    scene.render.resolution_y = 512
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "AgX"

    # Studio sky + key/fill sun lighting for crisp 256x256 icon readability
    world = bpy.data.worlds.new("ThumbWorld")
    scene.world = world
    world.use_nodes = True
    wnt = world.node_tree
    bg = wnt.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.72, 0.80, 0.90, 1.0)
        bg.inputs["Strength"].default_value = 1.15

    sun_data = bpy.data.lights.new("ThumbSun", type="SUN")
    sun_data.energy = 3.6
    sun_data.angle = math.radians(2.0)
    sun_obj = bpy.data.objects.new("ThumbSun", sun_data)
    scene.collection.objects.link(sun_obj)
    sun_obj.rotation_euler = (math.radians(52), math.radians(15), math.radians(-35))

    # Import main FBX + submeshes (_Win, _Gls, _Gra)
    objs = []
    for suf in ("", "_Win", "_Gls", "_Gra"):
        fp = export_dir / f"{asset_name}{suf}.fbx"
        if not fp.exists():
            continue
        before = set(scene.objects)
        bpy.ops.import_scene.fbx(filepath=str(fp))
        for o in set(scene.objects) - before:
            if o.type == "MESH":
                o["cs2_suffix"] = suf
                objs.append(o)

    # Main PBR material
    mat_main = bpy.data.materials.new(name=f"{asset_name}_ThumbMat")
    mat_main.use_nodes = True
    nt = mat_main.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    base_p = export_dir / f"{asset_name}_BaseColor.png"
    mask_p = export_dir / f"{asset_name}_MaskMap.png"
    norm_p = export_dir / f"{asset_name}_Normal.png"
    if base_p.exists():
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(str(base_p))
        t.image.colorspace_settings.name = "sRGB"
        nt.links.new(t.outputs["Color"], bsdf.inputs["Base Color"])
    if mask_p.exists():
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(str(mask_p))
        t.image.colorspace_settings.name = "Non-Color"
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(t.outputs["Color"], sep.inputs["Color"])
        nt.links.new(sep.outputs["Red"], bsdf.inputs["Metallic"])
        inv = nt.nodes.new("ShaderNodeMath")
        inv.operation = "SUBTRACT"
        inv.inputs[0].default_value = 1.0
        nt.links.new(t.outputs["Alpha"], inv.inputs[1])
        nt.links.new(inv.outputs["Value"], bsdf.inputs["Roughness"])
    if norm_p.exists():
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = bpy.data.images.load(str(norm_p))
        t.image.colorspace_settings.name = "Non-Color"
        nrm = nt.nodes.new("ShaderNodeNormalMap")
        nt.links.new(t.outputs["Color"], nrm.inputs["Color"])
        nt.links.new(nrm.outputs["Normal"], bsdf.inputs["Normal"])

    def simple_mat(name: str, rgba, metal=0.0, rough=0.1, alpha=1.0):
        m = bpy.data.materials.new(name=name)
        m.use_nodes = True
        b = m.node_tree.nodes.get("Principled BSDF")
        b.inputs["Base Color"].default_value = rgba
        b.inputs["Metallic"].default_value = metal
        b.inputs["Roughness"].default_value = rough
        b.inputs["Alpha"].default_value = alpha
        return m

    mat_win = simple_mat("ThumbWin", (0.04, 0.08, 0.14, 1.0), metal=0.25, rough=0.06)
    mat_gls = simple_mat("ThumbGls", (0.18, 0.30, 0.42, 1.0), metal=0.10, rough=0.04, alpha=0.45)
    mat_gra = simple_mat("ThumbGra", (0.14, 0.32, 0.12, 1.0), metal=0.0, rough=0.88)

    mat_by_suf = {"": mat_main, "_Win": mat_win, "_Gls": mat_gls, "_Gra": mat_gra}
    for o in objs:
        o.data.materials.clear()
        o.data.materials.append(mat_by_suf.get(o.get("cs2_suffix", ""), mat_main))

    main_objs = [o for o in objs if o.get("cs2_suffix", "") == ""] or objs
    xs, ys, zs = [], [], []
    for o in main_objs:
        for c in o.bound_box:
            wc = o.matrix_world @ Vector(c)
            xs.append(wc.x); ys.append(wc.y); zs.append(wc.z)
    bmin = Vector((min(xs), min(ys), max(0.0, min(zs))))
    bmax = Vector((max(xs), max(ys), max(zs)))
    center = Vector(((bmin.x + bmax.x) * 0.5, (bmin.y + bmax.y) * 0.5, (bmin.z + bmax.z) * 0.52))
    span = max(bmax.x - bmin.x, bmax.y - bmin.y, bmax.z - bmin.z, 6.0)

    cam_data = bpy.data.cameras.new("ThumbCam")
    cam_data.lens = 52.0
    cam_data.clip_end = 5000.0
    cam_obj = bpy.data.objects.new("ThumbCam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    az = math.radians(angle_deg)
    el = math.radians(17.0)
    dist = span * 1.95
    cam_obj.location = center + Vector((
        math.sin(az) * math.cos(el) * dist,
        -math.cos(az) * math.cos(el) * dist,
        math.sin(el) * dist,
    ))
    cam_obj.rotation_euler = (center - cam_obj.location).to_track_quat("-Z", "Y").to_euler()

    raw_png.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(raw_png)
    bpy.ops.render.render(write_still=True)


def run_single(
    target_dir: Path,
    out_png: Path | None,
    bg_mode: str,
    samples: int,
    size: int,
    angle_deg: float,
    blender_exe: Path,
) -> bool:
    export_dir = (target_dir / "export") if (target_dir / "export").is_dir() else target_dir
    pj = (target_dir / "project.json") if (target_dir / "project.json").exists() else (export_dir.parent / "project.json")
    asset_name = ""
    if pj.exists():
        asset_name = json.loads(pj.read_text(encoding="utf-8")).get("asset_name", "")
    if not asset_name:
        fbxs = sorted(export_dir.glob("*.fbx"), key=lambda p: len(p.stem))
        for f in fbxs:
            if not any(f.stem.endswith(s) for s in ("_Win", "_Gls", "_Gra", "_LOD1", "_LOD2")):
                asset_name = f.stem
                break
    if not asset_name:
        print(f"[ERR] AssetName을 찾을 수 없습니다: {target_dir}")
        return False

    final_out = out_png or (export_dir / f"{asset_name}_Thumbnail.png")
    raw_png = final_out.parent / f"._{asset_name}_thumb_raw.png"
    cmd = [
        str(blender_exe), "--background", "--factory-startup", "--python-exit-code", "1",
        "--python", str(Path(__file__).resolve()), "--",
        "--internal-render", str(export_dir), asset_name, str(raw_png), str(samples), str(angle_deg),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if r.returncode != 0 or not raw_png.exists():
        print(f"[ERR] 썸네일 렌더 실패 ({asset_name}): {r.stderr[-800:]}")
        return False

    finalize_256(raw_png, final_out, bg_mode, size=size)
    raw_png.unlink(missing_ok=True)
    print(f"[OK] {size}x{size} 인게임 썸네일 생성 완료 -> {final_out}")
    return True


def main() -> int:
    if is_inside_blender() and "--internal-render" in sys.argv:
        idx = sys.argv.index("--internal-render")
        export_dir = Path(sys.argv[idx + 1])
        asset_name = sys.argv[idx + 2]
        raw_png = Path(sys.argv[idx + 3])
        samples = int(sys.argv[idx + 4])
        angle_deg = float(sys.argv[idx + 5])
        blender_render_icon(export_dir, asset_name, raw_png, samples=samples, angle_deg=angle_deg)
        return 0

    ap = argparse.ArgumentParser(description="CS2 인게임 256x256 썸네일 아이콘 제작기")
    ap.add_argument("target", help="프로젝트/에셋 폴더 또는 --batch 시 단지 루트 폴더")
    ap.add_argument("--batch", action="store_true", help="output/<AssetName> 또는 type_* 하위 에셋 일괄 생성")
    ap.add_argument("--from-render", help="기존 렌더 PNG를 즉시 256x256 정방형으로 크롭/리사이즈")
    ap.add_argument("--bg", choices=["transparent", "card"], default="transparent", help="배경 모드 (기본 transparent)")
    ap.add_argument("--size", type=int, default=256, help="출력 크기 (기본 256)")
    ap.add_argument("--samples", type=int, default=24, help="Cycles 샘플 수 (기본 24)")
    ap.add_argument("--angle", type=float, default=38.0, help="카메라 방위각(도, 기본 38)")
    ap.add_argument("--out", help="단일 출력 PNG 경로")
    ap.add_argument("--out-dir", help="--batch 시 추가 수집 폴더 (예: output/thumbnails)")
    ap.add_argument("--blender", help="blender.exe 경로")
    args = ap.parse_args()

    target = Path(args.target).resolve()
    if args.from_render:
        out_p = Path(args.out).resolve() if args.out else (target / "Thumbnail_256.png")
        finalize_256(Path(args.from_render).resolve(), out_p, args.bg, size=args.size)
        print(f"[OK] {args.size}x{args.size} 썸네일 변환 완료 -> {out_p}")
        return 0

    blender_exe = find_blender(args.blender)
    if not blender_exe:
        print("[ERR] Blender 실행 파일을 찾을 수 없습니다.")
        return 1

    if not args.batch:
        ok = run_single(target, Path(args.out).resolve() if args.out else None, args.bg, args.samples, args.size, args.angle, blender_exe)
        return 0 if ok else 1

    out_collect = Path(args.out_dir).resolve() if args.out_dir else (target / "output" / "thumbnails")
    targets: list[tuple[Path, str]] = []
    if (target / "output").is_dir():
        for sub in sorted((target / "output").iterdir()):
            if sub.is_dir() and sub.name not in ("previews", "thumbnails") and list(sub.glob("*.fbx")):
                targets.append((sub, sub.name))
    if not targets:
        for sub in sorted(target.iterdir()):
            if sub.is_dir() and (sub / "export").is_dir():
                targets.append((sub, sub.name))
    if not targets:
        print(f"[ERR] 일괄 처리할 에셋을 찾을 수 없습니다: {target}")
        return 1

    out_collect.mkdir(parents=True, exist_ok=True)
    for tdir, aname in targets:
        dest = tdir / f"{aname}_Thumbnail.png"
        if not run_single(tdir, dest, args.bg, args.samples, args.size, args.angle, blender_exe):
            return 1
        shutil.copy2(dest, out_collect / f"{aname}_256.png")
    print(f"[DONE] 총 {len(targets)}개 256x256 썸네일 생성 완료 -> {out_collect}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
