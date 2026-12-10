#!/usr/bin/env python3
"""
토큰 절약형 1-커맨드 CS2 에셋 원스톱 빌드 파이프라인.

단 한 번의 명령으로:
  1) 4K PBR 아틀라스 생성 또는 단지 공유 아틀라스 동기화 (--shared-textures)
  2) CS2 5종 PNG 패킹 + LOD2 1K 다운스케일 + settings.json (cs2_textures.py)
  3) Blender 5.2 3D 메쉬 + 커스텀 LOD1/LOD2 생성 (--python-exit-code 1 적용!)
     - kit="arch_dsl" (추천! 비반복 고밀도 건축 선언형 DSL — cs2_arch_dsl.py)
     - kit="apt"      (한국 전통 복도식/판상형 아파트 — cs2_apt_kit.py)
     - kit="luxury"   (레거시 럭셔리 킷 — cs2_luxury_kit.py)
  4) CS2 1:1 cm 스케일 FBX 내보내기 (cs2_blender_export.py)
  5) CS2 규격 자동 검증 (cs2_validate.py)
  6) CYCLES 8방향 미리보기 렌더링 (cs2_render_qa.py --eight-dir --engine CYCLES)
  7) 프로젝트 output/<AssetName>/ 및 output/previews/ 최종 정리
까지 모두 실행하고 핵심 요약만 간결하게 출력합니다.

사용 예:
  # 첫 동(Type A): 4K 아틀라스 신규 생성 + 풀 파이프라인
  python tools/cs2_pipeline.py projects/my_complex/type_a/spec.json --eight-dir

  # 나머지 동(Type B~E): Type A의 4K PBR 아틀라스 공유(재패킹 생략, 3배 빠름!)
  python tools/cs2_pipeline.py projects/my_complex/type_b/spec.json \
    --shared-textures projects/my_complex/type_a/export --eight-dir
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent

KIT_SCRIPTS = {
    "apt": "cs2_apt_kit.py",
    "luxury": "cs2_luxury_kit.py",
    "arch_dsl": "cs2_arch_dsl.py",
}

TEX_SUFFIXES = (
    "_BaseColor.png",
    "_ControlMask.png",
    "_MaskMap.png",
    "_Normal.png",
    "_Emissive.png",
    "_LOD2_BaseColor.png",
    "_LOD2_ControlMask.png",
    "_LOD2_MaskMap.png",
    "_LOD2_Normal.png",
    "_LOD2_Emissive.png",
)


def find_blender() -> Path:
    in_path = shutil.which("blender")
    if in_path:
        return Path(in_path)
    bf = Path(r"C:\Program Files\Blender Foundation")
    cands = sorted(bf.glob("Blender*/blender.exe"), reverse=True)
    if cands:
        return cands[0]
    raise FileNotFoundError("blender.exe 를 찾을 수 없습니다.")


def run_quiet(cmd: list[str], step_name: str, keep_prefixes: tuple[str, ...] = ()) -> list[str]:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        print(f"[FAIL] {step_name} 실패 (exit={proc.returncode})", file=sys.stderr)
        print(proc.stdout[-2000:], file=sys.stderr)
        print(proc.stderr[-2000:], file=sys.stderr)
        raise SystemExit(proc.returncode)
    kept = []
    if keep_prefixes:
        for line in proc.stdout.splitlines():
            s = line.strip()
            if any(s.startswith(p) for p in keep_prefixes):
                kept.append(s)
    return kept


def sync_shared_textures(src_dir: Path, exp_dir: Path, asset_name: str) -> None:
    """Copy & rename 10 already-packed CS2 4K+LOD2 PNGs from a sibling type + generate settings.json."""
    base_cands = sorted(src_dir.glob("*_BaseColor.png"))
    base_cands = [p for p in base_cands if "_LOD" not in p.name]
    if not base_cands:
        raise FileNotFoundError(f"공유 텍스처 원본 폴더에 *_BaseColor.png 가 없습니다: {src_dir}")
    src_asset = base_cands[0].name.replace("_BaseColor.png", "")
    for sfx in TEX_SUFFIXES:
        src_file = src_dir / f"{src_asset}{sfx}"
        if src_file.exists():
            shutil.copy2(src_file, exp_dir / f"{asset_name}{sfx}")
        elif "_LOD2_" not in sfx:
            raise FileNotFoundError(f"필수 텍스처 누락: {src_file}")
    settings = {
        "sharedAssets": {
            f"{asset_name}_LOD1_BaseColor.png": f"{asset_name}_BaseColor.png",
            f"{asset_name}_LOD1_ControlMask.png": f"{asset_name}_ControlMask.png",
            f"{asset_name}_LOD1_MaskMap.png": f"{asset_name}_MaskMap.png",
            f"{asset_name}_LOD1_Normal.png": f"{asset_name}_Normal.png",
            f"{asset_name}_LOD1_Emissive.png": f"{asset_name}_Emissive.png",
        }
    }
    (exp_dir / "settings.json").write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="1-커맨드 CS2 에셋 원스톱 빌드 파이프라인")
    parser.add_argument("spec", help="건물 JSON 설계서 경로 (예: projects/my_complex/type_a/spec.json)")
    parser.add_argument("--eight-dir", action="store_true", help="8방향 프리뷰 시트 렌더링 포함")
    parser.add_argument("--samples", type=int, default=24, help="프리뷰 Cycles 샘플 수 (기본 24)")
    parser.add_argument("--res", default="840x720", help="프리뷰 해상도 WxH (기본 840x720)")
    parser.add_argument("--engine", default="CYCLES", choices=["CYCLES", "BLENDER_EEVEE"], help="프리뷰 렌더 엔진 (기본 CYCLES)")
    parser.add_argument("--kit", choices=["apt", "luxury", "arch_dsl"], help="사용할 건축 엔진 (미지정 시 spec.json의 kit 필드, 기본 apt)")
    parser.add_argument("--shared-textures", help="이미 패킹된 다른 동의 export/ 폴더에서 4K+LOD2 텍스처를 공유 동기화 (패킹 생략)")
    args = parser.parse_args()

    spec_path = Path(args.spec).resolve()
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    kit_name = args.kit or spec.get("kit", "apt")
    kit_script = TOOLS_DIR / KIT_SCRIPTS[kit_name]
    asset_name = spec["asset_name"]
    tex_size = int(spec.get("texture_resolution", 4096))

    type_dir = spec_path.parent
    project_root = Path(spec["project_root"]).resolve() if "project_root" in spec else type_dir.parent
    tex_dir = type_dir / "textures"
    blend_path = type_dir / "blend" / f"{asset_name}.blend"
    exp_dir = type_dir / "export"
    out_asset_dir = project_root / "output" / asset_name
    out_prev_dir = project_root / "output" / "previews"

    for d in (tex_dir, blend_path.parent, type_dir / "renders"):
        d.mkdir(parents=True, exist_ok=True)

    # Clean stale FBX/textures in export/ so leftover submeshes never linger
    if exp_dir.exists():
        shutil.rmtree(exp_dir)
    exp_dir.mkdir(parents=True, exist_ok=True)

    # Sync lightweight project.json for tools compatibility
    manifest = {
        "project_name": spec.get("project_name", type_dir.name),
        "asset_name": asset_name,
        "category": spec.get("category", "residential_high"),
        "lot_cells": spec.get("lot_cells", {"width": 4, "depth": 3}),
        "lot_meters": {
            "width": int(spec.get("lot_cells", {}).get("width", 4)) * 8,
            "depth": int(spec.get("lot_cells", {}).get("depth", 3)) * 8,
        },
        "texture_resolution": tex_size,
    }
    (type_dir / "project.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    blender = str(find_blender())

    # 1 & 2. Atlas + 5-PNG Packing OR Shared Texture Sync
    shared_src = args.shared_textures or spec.get("shared_textures_from")
    if shared_src:
        src_p = Path(shared_src)
        if not src_p.is_absolute():
            cwd_p = src_p.resolve()
            src_p = cwd_p if cwd_p.exists() else (type_dir / src_p).resolve()
        sync_shared_textures(src_p, exp_dir, asset_name)
    else:
        run_quiet([sys.executable, str(kit_script), "atlas", str(spec_path), str(tex_dir)], "Atlas 생성")
        run_quiet([
            sys.executable, str(TOOLS_DIR / "cs2_textures.py"), "pack",
            "--asset-name", asset_name, "--from-dir", str(tex_dir), "--out-dir", str(exp_dir),
            "--size", str(tex_size), "--normal-strength", "3.2", "--clamp-albedo",
        ], "CS2 5종 텍스처 패킹")
        run_quiet([
            sys.executable, str(TOOLS_DIR / "cs2_textures.py"), "downscale-lod",
            str(exp_dir), asset_name, "--size", "1024", "--lod-suffix", "LOD2", "--share-lod1",
        ], "LOD2 다운스케일 & settings.json")

    # 3. Blender 3D Build (strict --python-exit-code 1!)
    build_lines = run_quiet(
        [blender, "--background", "--python-exit-code", "1", "--python", str(kit_script), "--", "build", str(spec_path), str(blend_path)],
        "Blender 3D 빌드",
        keep_prefixes=("[BUILD]",),
    )

    # 4. CS2 1:1 cm FBX Export
    run_quiet([sys.executable, str(TOOLS_DIR / "cs2_blender_export.py"), str(type_dir)], "FBX 내보내기")

    # 5. Validate
    val_lines = run_quiet(
        [sys.executable, str(TOOLS_DIR / "cs2_validate.py"), str(type_dir)],
        "CS2 규격 검증",
        keep_prefixes=("결과 요약:", "[OK]   " + asset_name + ".fbx"),
    )

    # 6. Optional 8-dir preview (default CYCLES 840x720 for consistent rich AO & glass tone)
    prev_out = None
    if args.eight_dir:
        run_quiet([
            sys.executable, str(TOOLS_DIR / "cs2_render_qa.py"), str(type_dir),
            "--eight-dir", "--engine", args.engine, "--samples", str(args.samples), "--res", args.res,
        ], "8방향 프리뷰 렌더링")
        out_prev_dir.mkdir(parents=True, exist_ok=True)
        prev_src = type_dir / "renders" / "preview_8dir.png"
        prev_out = out_prev_dir / f"{asset_name}_preview_8dir.png"
        if prev_src.exists():
            shutil.copy2(prev_src, prev_out)

    # 7. Publish to project output/<AssetName>/
    if out_asset_dir.exists():
        shutil.rmtree(out_asset_dir)
    out_asset_dir.mkdir(parents=True, exist_ok=True)
    for f in exp_dir.iterdir():
        if f.is_file():
            shutil.copy2(f, out_asset_dir / f.name)

    # Crisp concise summary (minimal tokens!)
    print(f"[DONE] {asset_name} 원스톱 빌드 완료 (kit={kit_name})")
    for line in build_lines:
        print(f"  {line}")
    for line in val_lines:
        print(f"  {line}")
    print(f"  Output  : {out_asset_dir}")
    if prev_out:
        print(f"  Preview : {prev_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
