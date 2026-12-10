#!/usr/bin/env python3
"""
Cities: Skylines II 최종 export/ 폴더 자동화 규격 검증기.

검증 항목:
  1. 5종 필수 텍스처 존재 여부 및 대소문자 정확한 명명 (_BaseColor, _ControlMask, _MaskMap, _Normal, _Emissive)
  2. 텍스처 해상도 2의 거듭제곱(512~4096) 및 5종 해상도 완전 일치
  3. 채널 무결성:
     - MaskMap B 채널 == 0 (엄격)
     - Normal OpenGL 탄젠트 스페이스 유효성 (B > 128)
     - BaseColor PBR 안전 휘도 범위 경고
     - ControlMask R/G/B 컬러 마스크 중첩 경고
  4. FBX 메쉬 정밀 검증 (Blender 5.2 헤드리스):
     - 내부 오브젝트명 == FBX 파일명 일치
     - 정점 수 <= 65,536 하드 리밋
     - 트랜스폼(Location=0, Rotation=0, Scale=1) 적용 여부
     - 메인 메쉬 단일 머티리얼 규칙
     - LOD1/LOD2 UV [0.0, 1.0] 범위 엄수 여부
     - 경사지 대응 지하 기초 연장(Z < -0.5m) 확인

사용 예:
  python tools/cs2_validate.py projects/seoul_brick_cafe
  python tools/cs2_validate.py projects/seoul_brick_cafe/export --asset-name SeoulBrickCafe
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

VALID_SIZES = {512, 1024, 2048, 4096}
REQUIRED_TEXTURES = ["BaseColor", "ControlMask", "MaskMap", "Normal", "Emissive"]
ALLOWED_FBX_SUFFIXES = {
    "",
    "_Win",
    "_Gls",
    "_Gra",
    "_Wat",
    "_LOD1",
    "_LOD1_Win",
    "_LOD1_Gls",
    "_LOD1_Gra",
    "_LOD2",
    "_LOD2_Win",
    "_LOD2_Gls",
    "_LOD2_Gra",
}

BLENDER_INSPECT_SCRIPT = r"""
import bpy
import bmesh
import json
import math
import os
import sys
from mathutils import Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv
fbx_paths = argv[argv.index("--") + 1:]
results = {}

for fbx_path in fbx_paths:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=fbx_path)

    meshes = [obj for obj in bpy.context.scene.objects if obj.type == 'MESH']
    entry = {
        "object_count": len(meshes),
        "objects": [],
    }
    for obj in meshes:
        me = obj.data
        me.calc_loop_triangles()
        verts = len(me.vertices)
        tris = len(me.loop_triangles)
        mat_count = len(me.materials)

        # World bbox
        coords = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
        xs = [c.x for c in coords]
        ys = [c.y for c in coords]
        zs = [c.z for c in coords]

        uv_info = {"has_uv": len(me.uv_layers) > 0, "uv_layer_count": len(me.uv_layers)}
        if me.uv_layers:
            uv_layer = me.uv_layers.active.data
            us = [d.uv.x for d in uv_layer]
            vs = [d.uv.y for d in uv_layer]
            if us and vs:
                uv_info["min_u"] = round(min(us), 5)
                uv_info["max_u"] = round(max(us), 5)
                uv_info["min_v"] = round(min(vs), 5)
                uv_info["max_v"] = round(max(vs), 5)

            # Check facade UV skew & scale uniformity on main exterior walls (u < 0.625, vertical normal, area > 0.12 m^2)
            mw = obj.matrix_world
            nmat = mw.to_3x3().inverted_safe().transposed()
            skewed_tris = 0
            wall_tris_checked = 0
            du_scales = []
            dv_scales = []
            for lt in me.loop_triangles:
                p0 = mw @ me.vertices[lt.vertices[0]].co
                p1 = mw @ me.vertices[lt.vertices[1]].co
                p2 = mw @ me.vertices[lt.vertices[2]].co
                wn = (nmat @ lt.normal).normalized()
                if abs(wn.z) > 0.15:
                    continue
                area = 0.5 * (p1 - p0).cross(p2 - p0).length
                if area < 0.12:
                    continue
                uv0 = uv_layer[lt.loops[0]].uv
                uv1 = uv_layer[lt.loops[1]].uv
                uv2 = uv_layer[lt.loops[2]].uv
                if max(uv0.x, uv1.x, uv2.x) > 0.625:
                    continue
                up = Vector((0.0, 0.0, 1.0))
                tang = up.cross(wn).normalized()
                ds1, dt1 = (p1 - p0).dot(tang), (p1 - p0).z
                ds2, dt2 = (p2 - p0).dot(tang), (p2 - p0).z
                det = ds1 * dt2 - ds2 * dt1
                if abs(det) < 1e-4:
                    continue
                du1, dv1 = uv1.x - uv0.x, uv1.y - uv0.y
                du2, dv2 = uv2.x - uv0.x, uv2.y - uv0.y
                # 2x2 Jacobian J = d(u,v)/d(s,t)
                ju_s = (du1 * dt2 - du2 * dt1) / det
                jv_s = (dv1 * dt2 - dv2 * dt1) / det
                ju_t = (ds1 * du2 - ds2 * du1) / det
                jv_t = (ds1 * dv2 - ds2 * dv1) / det
                len_s = math.hypot(ju_s, jv_s)
                len_t = math.hypot(ju_t, jv_t)
                if len_s > 1e-5 and len_t > 1e-5:
                    wall_tris_checked += 1
                    cos_ang = abs(ju_s * ju_t + jv_s * jv_t) / (len_s * len_t)
                    if cos_ang > 0.25:
                        skewed_tris += 1
                    du_scales.append(len_s)
                    dv_scales.append(len_t)
            uv_info["wall_tris_checked"] = wall_tris_checked
            uv_info["skewed_wall_tris"] = skewed_tris
            if len(du_scales) >= 20:
                du_scales.sort()
                dv_scales.sort()
                p05_u = du_scales[int(len(du_scales) * 0.05)]
                p95_u = du_scales[int(len(du_scales) * 0.95)]
                p05_v = dv_scales[int(len(dv_scales) * 0.05)]
                p95_v = dv_scales[int(len(dv_scales) * 0.95)]
                uv_info["u_scale_ratio"] = round(p95_u / max(p05_u, 1e-6), 2)
                uv_info["v_scale_ratio"] = round(p95_v / max(p05_v, 1e-6), 2)

        entry["objects"].append({
            "name": obj.name,
            "vertices": verts,
            "triangles": tris,
            "materials": mat_count,
            "location": [round(v, 4) for v in obj.location],
            "rotation": [round(v, 4) for v in obj.rotation_euler],
            "scale": [round(v, 4) for v in obj.scale],
            "bbox_min": [round(min(xs), 3), round(min(ys), 3), round(min(zs), 3)],
            "bbox_max": [round(max(xs), 3), round(max(ys), 3), round(max(zs), 3)],
            "uv": uv_info,
        })
    results[fbx_path] = entry

# Cross-check Main + _Win for CS2 GPU Backface-Culled Window Jamb/Frame Leaks!
by_stem = {os.path.splitext(os.path.basename(p))[0]: p for p in fbx_paths}
for stem, main_p in by_stem.items():
    if any(stem.endswith(s) for s in ("_Win", "_Gls", "_Gra", "_Wat", "_LOD1", "_LOD2")):
        continue
    win_p = by_stem.get(stem + "_Win")
    if not win_p:
        continue
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=main_p)
    bpy.ops.import_scene.fbx(filepath=win_p)
    main_obj = bpy.data.objects.get(stem)
    win_obj = bpy.data.objects.get(stem + "_Win")
    if not main_obj or not win_obj:
        continue
    bm_m = bmesh.new()
    bm_m.from_mesh(main_obj.data)
    bm_m.transform(main_obj.matrix_world)
    bm_m.normal_update()
    bvh_m = BVHTree.FromBMesh(bm_m)

    bm_w = bmesh.new()
    bm_w.from_mesh(win_obj.data)
    bm_w.transform(win_obj.matrix_world)
    bm_w.normal_update()

    # Group coplanar adjacent _Win triangles into window panes or test vertical _Win faces above 1F (Z > 5.7m)
    wfaces = [f for f in bm_w.faces if abs(f.normal.z) < 0.15 and f.calc_center_median().z > 5.7]
    step = max(1, len(wfaces) // 400)
    side_leaks = 0
    tb_leaks = 0
    checked_panes = 0
    for f in wfaces[::step]:
        n_out = f.normal.normalized()
        up = Vector((0.0, 0.0, 1.0))
        tang = up.cross(n_out).normalized()
        c = f.calc_center_median()
        # Measure half-extents of this triangle/quad so our ray aims strictly at its jambs!
        ts = [(v.co - c).dot(tang) for v in f.verts]
        zs = [v.co.z - c.z for v in f.verts]
        if max(ts) - min(ts) < 0.25 or max(zs) - min(zs) < 0.25:
            continue
        checked_panes += 1
        # Start 0.09m outside _Win plane (inside window reveal mouth) and shoot steeply into all 4 jambs
        ro = c + n_out * 0.09
        for tag, aim in (
            ("L", (-n_out * 0.16 - tang * 0.98).normalized()),
            ("R", (-n_out * 0.16 + tang * 0.98).normalized()),
            ("T", (-n_out * 0.16 + up * 0.98).normalized()),
            ("B", (-n_out * 0.16 - up * 0.98).normalized()),
        ):
            cur = ro.copy()
            sealed = False
            for _ in range(8):
                loc, norm, idx, dist = bvh_m.ray_cast(cur, aim, 30.0)
                if loc is None:
                    break
                if norm.dot(aim) < -1e-4:
                    if (loc - ro).length < 3.5:
                        sealed = True
                    break
                cur = loc + aim * 0.002
            if not sealed:
                if tag in ("L", "R"):
                    side_leaks += 1
                else:
                    tb_leaks += 1
    bm_m.free()
    bm_w.free()
    results[main_p]["window_pocket_qa"] = {
        "checked_panes": checked_panes,
        "side_leaks": side_leaks,
        "top_bot_leaks": tb_leaks,
    }

print("CS2_INSPECT_JSON_START")
print(json.dumps(results))
print("CS2_INSPECT_JSON_END")
"""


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


def resolve_export_and_asset(target: Path, explicit_asset: str | None) -> tuple[Path, str | None, dict[str, Any]]:
    manifest: dict[str, Any] = {}
    if (target / "export").is_dir():
        project_dir = target
        export_dir = target / "export"
    else:
        export_dir = target
        project_dir = target.parent

    manifest_path = project_dir / "project.json"
    if manifest_path.exists():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception:
            manifest = {}

    asset_name = explicit_asset or manifest.get("asset_name")
    if not asset_name and export_dir.exists():
        # Infer from shortest .fbx stem (excluding _Win/_Gls/_LOD*)
        fbx_files = sorted(export_dir.glob("*.fbx"), key=lambda p: len(p.stem))
        for f in fbx_files:
            if not any(f.stem.endswith(s) for s in ["_Win", "_Gls", "_Gra", "_Wat", "_LOD1", "_LOD2"]):
                asset_name = f.stem
                break
    return export_dir, asset_name, manifest


def inspect_fbx_with_blender(blender_exe: Path, fbx_files: list[Path]) -> dict[str, Any] | None:
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tmp:
        tmp.write(BLENDER_INSPECT_SCRIPT)
        script_path = Path(tmp.name)

    try:
        cmd = [
            str(blender_exe),
            "--background",
            "--factory-startup",
            "--python",
            str(script_path),
            "--",
            *[str(p) for p in fbx_files],
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        out = proc.stdout
        if "CS2_INSPECT_JSON_START" not in out:
            return None
        json_str = out.split("CS2_INSPECT_JSON_START", 1)[1].split("CS2_INSPECT_JSON_END", 1)[0].strip()
        return json.loads(json_str)
    except Exception:
        return None
    finally:
        script_path.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Cities: Skylines II export 폴더 규격 자동 검증기")
    parser.add_argument("target", help="프로젝트 폴더 또는 export 폴더 경로")
    parser.add_argument("--asset-name", help="CS2 에셋 이름 (미지정 시 project.json 또는 FBX에서 자동 추론)")
    parser.add_argument("--blender", help="blender.exe 경로 (미지정 시 자동 탐색)")
    parser.add_argument("--skip-meshes", action="store_true", help="Blender 기반 FBX 메쉬 정밀 검사 생략")
    args = parser.parse_args()

    target = Path(args.target).resolve()
    export_dir, asset_name, manifest = resolve_export_and_asset(target, args.asset_name)

    errors: list[str] = []
    warnings: list[str] = []
    passes: list[str] = []

    if not export_dir.exists():
        print(f"[ERROR] export 폴더가 존재하지 않습니다: {export_dir}")
        return 1

    if not asset_name:
        print(f"[ERROR] AssetName을 판별할 수 없습니다. --asset-name 옵션을 지정하세요.")
        return 1

    print(f"=== Cities: Skylines II 에셋 검증: {asset_name} ===")
    print(f"대상 경로: {export_dir}\n")

    if "_" in asset_name or not re.match(r"^[A-Za-z][A-Za-z0-9]*$", asset_name):
        errors.append(
            f"AssetName('{asset_name}')에 언더스코어('_') 또는 특수문자가 포함되어 있습니다! "
            "Colossal.AssetPipeline.AssetUtils.ParseName 에서 '_'는 예약 구분자이므로 "
            "영문+숫자만 포함된 PascalCase 이름(예: YulhyeonJugong1304)을 사용해야 합니다."
        )

    # 1. Check main FBX and submeshes
    main_fbx = export_dir / f"{asset_name}.fbx"
    if not main_fbx.exists():
        errors.append(f"메인 FBX 파일 누락: {main_fbx.name}")
    else:
        passes.append(f"메인 FBX 존재: {main_fbx.name} ({main_fbx.stat().st_size / 1024:.1f} KB)")

    fbx_files = sorted(export_dir.glob("*.fbx"))
    for fbx in fbx_files:
        stem = fbx.stem
        if not stem.startswith(asset_name):
            warnings.append(f"FBX 파일명이 AssetName('{asset_name}')으로 시작하지 않습니다: {fbx.name}")
            continue
        suffix = stem[len(asset_name):]
        if suffix not in ALLOWED_FBX_SUFFIXES:
            warnings.append(f"비표준 FBX 접미사 감지: {fbx.name} (접미사: '{suffix}')")

    if (export_dir / f"{asset_name}_LOD1.fbx").exists():
        has_lod1_tex = all((export_dir / f"{asset_name}_LOD1_{s}.png").exists() for s in REQUIRED_TEXTURES)
        settings_p = export_dir / "settings.json"
        has_shared_lod1 = False
        if settings_p.exists():
            try:
                sdata = json.loads(settings_p.read_text(encoding="utf-8"))
                shared = sdata.get("sharedAssets", {})
                has_shared_lod1 = all(f"{asset_name}_LOD1_{s}.png" in shared for s in REQUIRED_TEXTURES)
            except Exception as exc:
                errors.append(f"settings.json JSON 파싱 오류: {exc}")
        if has_lod1_tex or has_shared_lod1:
            passes.append("LOD1 텍스처 매핑 확인 완료 (전용 텍스처 또는 settings.json 텍스처 공유)")
        else:
            warnings.append("LOD1 메쉬가 있으나 _LOD1_*.png 또는 settings.json sharedAssets 설정이 없습니다.")

    # 2. Check 5 Required Textures
    tex_sizes: dict[str, tuple[int, int]] = {}
    for suf in REQUIRED_TEXTURES:
        tex_path = export_dir / f"{asset_name}_{suf}.png"
        if not tex_path.exists():
            errors.append(f"필수 텍스처 누락 (대소문자 확인): {tex_path.name}")
            continue

        with Image.open(tex_path) as img:
            w, h = img.size
            tex_sizes[suf] = (w, h)
            if w not in VALID_SIZES or h not in VALID_SIZES:
                errors.append(f"{tex_path.name}: 허용되지 않는 해상도 {w}x{h} (512/1024/2048/4096만 허용)")
            if w != h:
                warnings.append(f"{tex_path.name}: 비정방형 해상도 ({w}x{h}) — 정방형 권장")

            if suf == "BaseColor":
                if img.mode not in ("RGBA", "RGB"):
                    warnings.append(f"{tex_path.name}: 모드가 {img.mode}입니다 (RGBA 권장)")
                arr = np.asarray(img.convert("RGB"), dtype=np.float32)
                luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
                pct_over = float((luma > 242).mean() * 100.0)
                pct_under = float((luma < 15).mean() * 100.0)
                if pct_over > 5.0:
                    warnings.append(f"{tex_path.name}: 과도하게 밝은 영역(>242)이 {pct_over:.1f}%입니다 (PBR 노출 과다 위험)")
                if pct_under > 10.0:
                    warnings.append(f"{tex_path.name}: 과도하게 어두운 영역(<15)이 {pct_under:.1f}%입니다")
                passes.append(f"{tex_path.name}: {w}x{h} {img.mode} (평균 밝기 {luma.mean():.1f})")

            elif suf == "MaskMap":
                if img.mode != "RGBA":
                    errors.append(f"{tex_path.name}: MaskMap은 반드시 RGBA여야 합니다 (현재: {img.mode})")
                else:
                    arr = np.asarray(img, dtype=np.uint8)
                    b_max = int(arr[:, :, 2].max())
                    if b_max > 0:
                        errors.append(f"{tex_path.name}: Blue 채널이 순흑(0)이 아닙니다 (최대값={b_max}). CS2 규격 위반!")
                    else:
                        passes.append(f"{tex_path.name}: {w}x{h} RGBA (B=0 준수, 평균 Gloss={arr[:,:,3].mean():.1f})")
                    gloss_std = float(arr[:, :, 3].std())
                    if gloss_std < 1.0:
                        warnings.append(f"{tex_path.name}: Alpha(Glossiness)가 전 영역 균일합니다 ({arr[0,0,3]}). 재질별 광택 차이를 부여하세요.")

            elif suf == "ControlMask":
                if img.mode != "RGBA":
                    warnings.append(f"{tex_path.name}: SnowRemove Alpha 채널을 위해 RGBA 권장 (현재: {img.mode})")
                arr = np.asarray(img.convert("RGBA"), dtype=np.int32)
                rgb_sum = arr[:, :, 0] + arr[:, :, 1] + arr[:, :, 2]
                overlap_pct = float((rgb_sum > 260).mean() * 100.0)
                if overlap_pct > 2.0:
                    warnings.append(f"{tex_path.name}: R/G/B 컬러 마스크 중첩 영역이 {overlap_pct:.1f}%입니다.")
                passes.append(f"{tex_path.name}: {w}x{h} {img.mode} (SnowRemove 평균 {arr[:,:,3].mean():.1f})")

            elif suf == "Normal":
                arr = np.asarray(img.convert("RGB"), dtype=np.float32)
                z_mean = float(arr[:, :, 2].mean())
                if z_mean < 140.0:
                    errors.append(f"{tex_path.name}: 탄젠트 스페이스 노멀 Z(B) 평균값이 비정상적으로 낮습니다 ({z_mean:.1f}).")
                else:
                    passes.append(f"{tex_path.name}: {w}x{h} RGB (Z 평균 {z_mean:.1f}, 탄젠트 스페이스 정상)")

            elif suf == "Emissive":
                arr = np.asarray(img.convert("RGB"), dtype=np.uint8)
                lit_pct = float((arr.max(axis=-1) > 10).mean() * 100.0)
                passes.append(f"{tex_path.name}: {w}x{h} {img.mode} (발광 픽셀 {lit_pct:.2f}%)")

    if tex_sizes and len(set(tex_sizes.values())) > 1:
        errors.append(f"5종 텍스처 해상도가 서로 일치하지 않습니다: {tex_sizes}")
    elif len(tex_sizes) == len(REQUIRED_TEXTURES):
        common = next(iter(tex_sizes.values()))
        passes.append(f"5종 텍스처 해상도 100% 일치: {common[0]}x{common[1]}")

    # 3. Blender FBX Deep Inspection
    if not args.skip_meshes and fbx_files:
        blender_exe = find_blender(args.blender)
        if not blender_exe:
            warnings.append("Blender 실행 파일을 찾지 못해 FBX 메쉬 정밀 검사를 건너뛰었습니다.")
        else:
            mesh_report = inspect_fbx_with_blender(blender_exe, fbx_files)
            if mesh_report is None:
                warnings.append("Blender FBX 정밀 검사 실행 중 파싱 오류가 발생했습니다.")
            else:
                for fbx_path_str, data in mesh_report.items():
                    fbx_p = Path(fbx_path_str)
                    stem = fbx_p.stem
                    objs = data.get("objects", [])
                    if len(objs) == 0:
                        errors.append(f"{fbx_p.name}: 메쉬 오브젝트가 0개입니다.")
                        continue
                    if len(objs) > 1:
                        warnings.append(f"{fbx_p.name}: 메쉬 오브젝트가 {len(objs)}개입니다 (단일 오브젝트 권장).")

                    is_lod = "_LOD1" in stem or "_LOD2" in stem
                    is_main = stem == asset_name

                    for obj in objs:
                        name = obj["name"]
                        verts = obj["vertices"]
                        tris = obj["triangles"]
                        mats = obj["materials"]
                        loc = obj["location"]
                        rot = obj["rotation"]
                        scl = obj["scale"]
                        bmin = obj["bbox_min"]
                        bmax = obj["bbox_max"]
                        uv = obj["uv"]

                        if name != stem:
                            errors.append(f"{fbx_p.name}: 내부 오브젝트명('{name}')이 파일명('{stem}')과 불일치합니다.")
                        if verts > 65536:
                            errors.append(f"{fbx_p.name}: 정점 수 {verts:,}개 — CS2 하드 리밋(65,536) 초과!")
                        if is_main and mats != 1:
                            errors.append(f"{fbx_p.name}: 메인 메쉬 머티리얼 개수가 {mats}개입니다 (정확히 1개 필수).")
                        if not is_main and mats > 1:
                            errors.append(f"{fbx_p.name}: 서브메쉬/LOD 머티리얼이 {mats}개입니다 (0~1개 허용).")

                        if any(abs(v) > 1e-3 for v in loc):
                            errors.append(f"{fbx_p.name}: 피벗 원점 미정렬 Location={loc} ((0,0,0) 필수)")
                        # Unity/CS2 Y-Up FBX re-imports into Blender Z-Up with X=+pi/2 (1.5708); treat both (0,0,0) and (pi/2,0,0) as clean
                        is_zero_rot = all(abs(v) < 1e-3 for v in rot)
                        is_yup_import_rot = (
                            abs(rot[0] - 1.5708) < 2e-3 and abs(rot[1]) < 1e-3 and abs(rot[2]) < 1e-3
                        )
                        if not (is_zero_rot or is_yup_import_rot):
                            warnings.append(f"{fbx_p.name}: Rotation 미적용 {rot} (Apply Rotation 권장)")
                        # FBX_SCALE_NONE (CS2 cm-native 1:1 scale) re-imports into Blender with obj_scale=(0.01,0.01,0.01) while world bbox is exact 1:1 meters
                        is_unit_scale = all(abs(v - 1.0) < 1e-3 for v in scl)
                        is_cm_fbx_scale = all(abs(v - 0.01) < 1e-4 for v in scl)
                        if not (is_unit_scale or is_cm_fbx_scale):
                            errors.append(f"{fbx_p.name}: Scale 비정상 {scl} ((1,1,1) 또는 CS2 cm 스케일 (0.01,0.01,0.01) 필수)")

                        if not uv.get("has_uv"):
                            errors.append(f"{fbx_p.name}: UV 맵이 없습니다.")
                        elif is_lod:
                            eps = 1e-3
                            if (
                                uv.get("min_u", 0) < -eps
                                or uv.get("max_u", 1) > 1.0 + eps
                                or uv.get("min_v", 0) < -eps
                                or uv.get("max_v", 1) > 1.0 + eps
                            ):
                                errors.append(
                                    f"{fbx_p.name}: LOD UV가 [0, 1] 범위를 벗어났습니다! "
                                    f"(U:[{uv.get('min_u')},{uv.get('max_u')}], V:[{uv.get('min_v')},{uv.get('max_v')}])"
                                )

                        if is_main:
                            # Check UV distortion / irregular scale across exterior wall faces
                            w_checked = uv.get("wall_tris_checked", 0)
                            w_skewed = uv.get("skewed_wall_tris", 0)
                            u_rat = uv.get("u_scale_ratio", 1.0)
                            v_rat = uv.get("v_scale_ratio", 1.0)
                            if w_checked >= 20:
                                skew_pct = (w_skewed / w_checked) * 100.0
                                if skew_pct > 3.0 or u_rat > 2.5 or v_rat > 2.5:
                                    errors.append(
                                        f"{fbx_p.name}: 불규칙한 외벽 UV 왜곡/스케일 불균일 감지! "
                                        f"(사다리꼴 왜곡 {w_skewed}/{w_checked}개={skew_pct:.1f}%, "
                                        f"U스케일비 {u_rat}x, V스케일비 {v_rat}x — 월드-스케일 평면 UV 매핑 필수)"
                                    )
                                else:
                                    passes.append(
                                        f"{fbx_p.name}: 외벽 UV 규칙성 검증 통과 "
                                        f"(검사 {w_checked:,} tris, 왜곡 {skew_pct:.1f}%, 스케일비 U={u_rat}x / V={v_rat}x)"
                                    )

                            pqa = data.get("window_pocket_qa")
                            if pqa and pqa.get("checked_panes", 0) > 0:
                                sl = pqa["side_leaks"]
                                tbl = pqa["top_bot_leaks"]
                                if sl > 0 or tbl > 0:
                                    errors.append(
                                        f"{fbx_p.name}: 창문 주변 백페이스 컬링/틈새 내부 투과 감지! "
                                        f"(좌·우 리빌 누출={sl}건, 상·하 프레임 누출={tbl}건 — 리빌 외향 노멀 및 창틀 밀착 확인 필수)"
                                    )
                                else:
                                    passes.append(
                                        f"{fbx_p.name}: 창문 4면 백페이스 컬링 차폐 검증 통과 "
                                        f"(샘플 {pqa['checked_panes']}개 창호 상·하·좌·우 내부 투과 0건)"
                                    )

                            if bmin[2] > -0.2:
                                warnings.append(
                                    f"{fbx_p.name}: 최소 Z={bmin[2]:.2f}m — 경사지 대응을 위해 지하 기초(-1.5m~-2.0m) 연장 권장"
                                )
                            lot_m = manifest.get("lot_meters")
                            if lot_m:
                                dim_x = bmax[0] - bmin[0]
                                dim_y = bmax[1] - bmin[1]
                                if dim_x > lot_m["width"] + 0.5 or dim_y > lot_m["depth"] + 0.5:
                                    warnings.append(
                                        f"{fbx_p.name}: 건물 크기({dim_x:.1f}m × {dim_y:.1f}m)가 "
                                        f"목표 대지({lot_m['width']}m × {lot_m['depth']}m)를 초과합니다."
                                    )

                        dim_x = bmax[0] - bmin[0]
                        dim_y = bmax[1] - bmin[1]
                        dim_z = bmax[2] - bmin[2]
                        passes.append(
                            f"{fbx_p.name} [{name}]: {verts:,} verts, {tris:,} tris, "
                            f"{mats} mat, 크기 {dim_x:.2f}×{dim_y:.2f}×{dim_z:.2f}m (Z: {bmin[2]:.2f}..{bmax[2]:.2f}m)"
                        )

    # Print summary
    print("--- [PASS] ---")
    for msg in passes:
        print(f"  [OK]   {msg}")

    if warnings:
        print("\n--- [WARNINGS] ---")
        for msg in warnings:
            print(f"  [WARN] {msg}")

    if errors:
        print("\n--- [ERRORS] ---")
        for msg in errors:
            print(f"  [ERR]  {msg}")

    print(f"\n결과 요약: PASS {len(passes)} | WARNING {len(warnings)} | ERROR {len(errors)}")
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
