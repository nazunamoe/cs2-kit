#!/usr/bin/env python3
"""
Blender 5.2 헤드리스 Cities: Skylines II 규격 메쉬 정규화, 자동 LOD 생성 및 FBX 내보내기 도구.

일반 Python으로 실행하면 로컬 Blender 5.2를 자동 탐색하여 헤드리스로 실행합니다.

사용 예:
  python tools/cs2_blender_export.py projects/seoul_brick_cafe --auto-lods
  python tools/cs2_blender_export.py --blend path/to/Building.blend --asset-name Building --out-dir path/to/export
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ALLOWED_SUFFIXES = [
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
]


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
    parser = argparse.ArgumentParser(description="CS2 규격 Blender -> FBX 내보내기 도구")
    parser.add_argument("project_dir", nargs="?", help="프로젝트 디렉터리 (선택)")
    parser.add_argument("--blend", help="입력 .blend 파일 경로")
    parser.add_argument("--asset-name", help="CS2 AssetName")
    parser.add_argument("--out-dir", help="FBX 출력 폴더 (기본: <project_dir>/export)")
    parser.add_argument("--blender", help="blender.exe 경로 (미지정 시 자동 탐색)")
    parser.add_argument("--auto-lods", action="store_true", help="_LOD1/_LOD2가 없으면 Decimate + 0~1 UV로 자동 생성")
    parser.add_argument("--lod1-ratio", type=float, default=0.25, help="자동 LOD1 Decimate 비율 (기본 0.25)")
    parser.add_argument("--lod2-ratio", type=float, default=0.06, help="자동 LOD2 Decimate 비율 (기본 0.06)")
    parser.add_argument("--keep-submesh-materials", action="store_true", help="서브메쉬 머티리얼 유지 (기본: CS2 규격에 맞춰 제거)")
    return parser.parse_args(argv)


def resolve_paths(args: argparse.Namespace) -> tuple[Path, str, Path]:
    manifest: dict = {}
    project_dir = Path(args.project_dir).resolve() if args.project_dir else None
    if project_dir and (project_dir / "project.json").exists():
        manifest = json.loads((project_dir / "project.json").read_text(encoding="utf-8"))

    asset_name = args.asset_name or manifest.get("asset_name")
    blend_path = Path(args.blend).resolve() if args.blend else None
    if blend_path is None and project_dir and asset_name:
        blend_path = project_dir / "blend" / f"{asset_name}.blend"
    if blend_path is None:
        raise ValueError("입력 .blend 파일을 지정하거나 project_dir(with project.json)를 제공하세요.")
    if not asset_name:
        asset_name = blend_path.stem

    out_dir = Path(args.out_dir).resolve() if args.out_dir else (
        project_dir / "export" if project_dir else blend_path.parent / "export"
    )
    return blend_path, asset_name, out_dir


def run_blender_export(args: argparse.Namespace) -> int:
    import bmesh
    import bpy

    blend_path, asset_name, out_dir = resolve_paths(args)
    if not blend_path.exists():
        print(f"[ERROR] .blend 파일을 찾을 수 없습니다: {blend_path}", file=sys.stderr)
        return 1

    out_dir.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=str(blend_path))

    # Map existing mesh objects by exact name
    mesh_map = {obj.name: obj for obj in bpy.context.scene.objects if obj.type == "MESH"}
    if asset_name not in mesh_map:
        print(
            f"[ERROR] .blend 파일 내에 메인 메쉬 오브젝트 '{asset_name}'가 없습니다. "
            f"(발견된 메쉬: {sorted(mesh_map.keys())})",
            file=sys.stderr,
        )
        return 1

    def ensure_single_object_mode() -> None:
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.select_all(action="DESELECT")

    def pack_uvs_into_01(obj) -> None:
        """LOD 메쉬의 모든 UV를 반드시 [0.01, 0.99] 범위 내부에 겹침 없이 패킹합니다."""
        ensure_single_object_mode()
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj

        me = obj.data
        if not me.uv_layers:
            me.uv_layers.new(name="UVMap")

        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=1.15192, island_margin=0.02, scale_to_bounds=True)
        bpy.ops.object.mode_set(mode="OBJECT")

        # Clamp strictly within [0.005, 0.995] for safety
        uv_layer = me.uv_layers.active.data
        for loop_uv in uv_layer:
            loop_uv.uv.x = max(0.005, min(0.995, loop_uv.uv.x))
            loop_uv.uv.y = max(0.005, min(0.995, loop_uv.uv.y))

    def create_auto_lod(src_obj, lod_name: str, ratio: float):
        ensure_single_object_mode()
        dup = src_obj.copy()
        dup.data = src_obj.data.copy()
        dup.name = lod_name
        dup.data.name = lod_name
        bpy.context.scene.collection.objects.link(dup)

        dup.select_set(True)
        bpy.context.view_layer.objects.active = dup

        # Apply existing modifiers first
        for mod in list(dup.modifiers):
            try:
                bpy.ops.object.modifier_apply(modifier=mod.name)
            except Exception:
                pass

        # Clean merge-by-distance + planar/collapse decimate
        bm = bmesh.new()
        bm.from_mesh(dup.data)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.01)
        bm.to_mesh(dup.data)
        bm.free()

        dec = dup.modifiers.new(name="CS2_LOD_Decimate", type="DECIMATE")
        dec.decimate_type = "COLLAPSE"
        dec.ratio = max(0.01, min(0.95, ratio))
        dec.use_collapse_triangulate = True
        bpy.ops.object.modifier_apply(modifier=dec.name)

        pack_uvs_into_01(dup)
        return dup

    if args.auto_lods:
        main_obj = mesh_map[asset_name]
        lod1_name = f"{asset_name}_LOD1"
        lod2_name = f"{asset_name}_LOD2"
        if lod1_name not in mesh_map:
            mesh_map[lod1_name] = create_auto_lod(main_obj, lod1_name, args.lod1_ratio)
            print(f"[INFO] 자동 생성됨: {lod1_name} (ratio={args.lod1_ratio})")
        if lod2_name not in mesh_map:
            mesh_map[lod2_name] = create_auto_lod(main_obj, lod2_name, args.lod2_ratio)
            print(f"[INFO] 자동 생성됨: {lod2_name} (ratio={args.lod2_ratio})")

    exported_count = 0
    for suffix in ALLOWED_SUFFIXES:
        target_name = f"{asset_name}{suffix}"
        if target_name not in mesh_map:
            continue

        obj = mesh_map[target_name]
        ensure_single_object_mode()
        obj.hide_viewport = False
        obj.hide_set(False)
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj

        # Apply all modifiers cleanly
        for mod in list(obj.modifiers):
            try:
                bpy.ops.object.modifier_apply(modifier=mod.name)
            except Exception as exc:
                print(f"[WARN] {target_name} 모디파이어 적용 실패({mod.name}): {exc}")

        # Apply Location, Rotation, Scale so origin is exactly (0,0,0) and scale is (1,1,1)
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

        # Ensure mesh datablock name matches object name
        obj.data.name = target_name

        # Material rules
        is_main = suffix == ""
        if is_main:
            if len(obj.data.materials) == 0:
                mat = bpy.data.materials.new(name=f"{asset_name}_Mat")
                if getattr(mat, "node_tree", None) is None:
                    mat.use_nodes = True
                obj.data.materials.append(mat)
            elif len(obj.data.materials) > 1:
                # Consolidate to first material slot
                first_mat = obj.data.materials[0]
                obj.data.materials.clear()
                obj.data.materials.append(first_mat)
                print(f"[WARN] {target_name}: 다중 머티리얼을 단일 머티리얼('{first_mat.name}')로 통합했습니다.")
        else:
            if not args.keep_submesh_materials and len(obj.data.materials) > 0:
                obj.data.materials.clear()

        # Check vertex budget
        obj.data.calc_loop_triangles()
        v_count = len(obj.data.vertices)
        t_count = len(obj.data.loop_triangles)
        if v_count > 65536:
            print(f"[ERROR] {target_name}: 정점 수 {v_count:,}개 > 65,536 하드 리밋 초과!", file=sys.stderr)
            return 1

        fbx_out = out_dir / f"{target_name}.fbx"
        bpy.ops.export_scene.fbx(
            filepath=str(fbx_out),
            use_selection=True,
            object_types={"MESH"},
            use_mesh_modifiers=True,
            mesh_smooth_type="FACE",
            use_triangles=True,
            use_tspace=True,
            apply_unit_scale=True,
            apply_scale_options="FBX_SCALE_NONE",
            use_space_transform=True,
            bake_space_transform=True,
            axis_forward="-Z",
            axis_up="Y",
            bake_anim=False,
            path_mode="AUTO",
            embed_textures=False,
        )
        print(f"[OK] 내보내기 완료: {fbx_out.name} ({v_count:,} verts, {t_count:,} tris)")
        exported_count += 1

    print(f"\n[DONE] 총 {exported_count}개 FBX 파일 내보내기 완료 -> {out_dir}")
    return 0


def main() -> int:
    if is_inside_blender():
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
        args = parse_args(argv)
        return run_blender_export(args)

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
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
