#!/usr/bin/env python3
"""
Paradox Mods (Cities: Skylines II) 긴 설명 마크다운(.md) 자동 생성기 (tools/cs2_paradox_desc.py).

단일 에셋 프로젝트(예: projects/seoul_brick_cafe) 또는 단지형 멀티 에셋 프로젝트(예: projects/theh_honorhills)를
스캔하여 각 에셋의 실제 FBX 정점/트라이앵글 수, 실측 크기(W×D×H m), 대지 셀(Lot), 서브메쉬(_Win/_Gls/_Gra/_LOD1/_LOD2),
텍스처 해상도 및 공통 기술 사양을 자동 추출하고 Paradox Mods 에디터에 바로 붙여넣을 수 있는 긴 설명 .md 파일을 생성합니다.

사용 예:
  python tools/cs2_paradox_desc.py projects/theh_honorhills --title "THE H Honor Hills (디에이치 아너힐즈)"
  python tools/cs2_paradox_desc.py projects/seoul_brick_cafe --lang both --out projects/seoul_brick_cafe/output/PARADOX_MODS_DESC.md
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

from PIL import Image

BLENDER_INSPECT_EXPR = r"""
import bpy, json, sys
from mathutils import Vector

argv = sys.argv
fbx_paths = argv[argv.index("--") + 1:]
out = {}
for p in fbx_paths:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=p)
    meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    verts = sum(len(o.data.vertices) for o in meshes)
    tris = 0
    xs, ys, zs = [], [], []
    for o in meshes:
        o.data.calc_loop_triangles()
        tris += len(o.data.loop_triangles)
        for c in o.bound_box:
            wc = o.matrix_world @ Vector(c)
            xs.append(wc.x); ys.append(wc.y); zs.append(wc.z)
    out[p] = {
        "verts": verts,
        "tris": tris,
        "bbox_min": [round(min(xs), 2), round(min(ys), 2), round(min(zs), 2)] if xs else [0, 0, 0],
        "bbox_max": [round(max(xs), 2), round(max(ys), 2), round(max(zs), 2)] if xs else [0, 0, 0],
    }
print("PDX_JSON_START")
print(json.dumps(out))
print("PDX_JSON_END")
"""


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


def inspect_fbxs(blender_exe: Path, fbxs: list[Path]) -> dict[str, Any]:
    if not fbxs:
        return {}
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tmp:
        tmp.write(BLENDER_INSPECT_EXPR)
        sp = Path(tmp.name)
    try:
        proc = subprocess.run(
            [str(blender_exe), "--background", "--factory-startup", "--python", str(sp), "--", *[str(p) for p in fbxs]],
            capture_output=True, text=True, timeout=180,
        )
        if "PDX_JSON_START" not in proc.stdout:
            return {}
        raw = proc.stdout.split("PDX_JSON_START", 1)[1].split("PDX_JSON_END", 1)[0].strip()
        return json.loads(raw)
    except Exception:
        return {}
    finally:
        sp.unlink(missing_ok=True)


def discover_assets(root: Path) -> list[dict[str, Any]]:
    """Discover single or multi-asset folders inside a project directory."""
    assets: list[dict[str, Any]] = []
    # Case 1: Single asset project (has project.json + export/)
    if (root / "project.json").exists() and (root / "export").is_dir():
        pj = json.loads((root / "project.json").read_text(encoding="utf-8"))
        assets.append({"project_json": pj, "export_dir": root / "export", "folder": root})
        return assets

    # Case 2: Multi-type complex (type_* subdirs with project.json + export/ or output/<AssetName>/)
    pj_by_asset: dict[str, dict[str, Any]] = {}
    for pj_path in sorted(root.glob("*/project.json")):
        try:
            pj = json.loads(pj_path.read_text(encoding="utf-8"))
            if "asset_name" in pj:
                pj_by_asset[pj["asset_name"]] = pj
        except Exception:
            pass

    out_dir = root / "output"
    if out_dir.is_dir():
        for sub in sorted(out_dir.iterdir()):
            if not sub.is_dir() or sub.name in ("previews", "thumbnails"):
                continue
            fbxs = list(sub.glob("*.fbx"))
            if not fbxs:
                continue
            aname = sub.name
            pj = pj_by_asset.get(aname, {"asset_name": aname})
            assets.append({"project_json": pj, "export_dir": sub, "folder": sub})
        if assets:
            return assets

    for sub in sorted(root.iterdir()):
        if sub.is_dir() and (sub / "export").is_dir():
            pj = json.loads((sub / "project.json").read_text(encoding="utf-8")) if (sub / "project.json").exists() else {}
            assets.append({"project_json": pj, "export_dir": sub / "export", "folder": sub})
    return assets


def read_task_summary(root: Path) -> str:
    task_md = root / "TASK.md"
    if not task_md.exists():
        return ""
    lines = task_md.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines:
        s = line.strip()
        if s.startswith("# "):
            return re.sub(r"^#\s*", "", s)
    return ""


def build_markdown(
    title: str,
    subtitle: str,
    records: list[dict[str, Any]],
    lang: str,
    author: str,
) -> str:
    has_win = any(r["has_win"] for r in records)
    has_gls = any(r["has_gls"] for r in records)
    has_gra = any(r["has_gra"] for r in records)
    has_lod = any(r["has_lod2"] for r in records)
    max_tex = max((r["tex_size"] for r in records), default=4096)

    parts: list[str] = []
    if lang in ("ko", "both"):
        parts.append(f"# {title}\n")
        if subtitle:
            parts.append(f"> {subtitle}\n")
        parts.append("## 개요 (Overview)\n")
        parts.append(
            f"본 에셋 팩은 실제 한국 현대 건축물을 **1:1 실측 미터(m) 스케일**로 정밀 재현한 "
            f"**Cities: Skylines II** 고밀도 건축 에셋(**총 {len(records)}종**)입니다.\n"
        )
        parts.append("## 주요 특징\n")
        parts.append("- **1:1 실측 비례 & 경사지 대응:** 실제 층고와 입면 비례를 그대로 반영했으며, 지하 `-2.0m` 기초 연장으로 경사진 지형에서도 건물이 뜨지 않습니다.")
        parts.append(f"- **{max_tex}×{max_tex} PBR 텍스처:** 외장재 재질감(BaseColor, MaskMap, OpenGL Normal, ControlMask)을 정밀하게 분리했습니다.")
        if has_win:
            parts.append("- **CS2 네이티브 주·야간 창호 조명 (`_Win`):** 인위적인 상시 발광 없이 게임 내 시간대·세대 입주 상태에 따라 실내 패럴랙스 룸과 야간 조명이 자연스럽게 점등됩니다.")
        if has_gls:
            parts.append("- **반사·투명 유리 디테일 (`_Gls`):** 1층 로비·스카이브리지·스카이라운지 등에 반사 유리 서브메쉬를 적용했습니다.")
        if has_gra:
            parts.append("- **옥상 조경 잔디 투영 (`_Gra`):** 옥상 스카이가든 영역에 CS2 네이티브 잔디 셰이더가 적용됩니다.")
        if has_lod:
            parts.append("- **최적화된 커스텀 LOD1 / LOD2:** 원거리 렌더링 부하를 줄이기 위해 1K 전용 LOD2 텍스처 및 LOD1 텍스처 공유(`settings.json`)를 지원합니다.")
        parts.append("")
        parts.append("## 포함 에셋 목록\n")
        parts.append("| 에셋명 (`AssetName`) | 대지 크기 (Cells) | 실측 크기 (`W × D × H`) | 메인 버텍스 / 트라이앵글 | LOD2 트라이앵글 | 서브메쉬 |")
        parts.append("| :--- | :---: | :---: | :---: | :---: | :--- |")
        for r in records:
            subs = ", ".join(r["submeshes"]) if r["submeshes"] else "-"
            parts.append(
                f"| `{r['asset_name']}` | {r['lot_str']} | {r['dim_str']} | "
                f"{r['main_verts']:,} / {r['main_tris']:,} | {r['lod2_tris']:,} | {subs} |"
            )
        parts.append("")
        parts.append("## 설치 및 참고 사항\n")
        parts.append("- 각 에셋은 독립적인 건물(`Ploppable` / `Zoned` 임포트용)로 제공되며, CS2 Asset Importer 규격을 100% 준수합니다.")
        if author:
            parts.append(f"- **제작:** {author}")
        parts.append("")

    if lang in ("en", "both"):
        if lang == "both":
            parts.append("---\n")
        else:
            parts.append(f"# {title}\n")
        parts.append("## English Description\n")
        parts.append(
            f"High-detail Korean architectural asset pack (**{len(records)} building variants**) "
            f"modeled to **1:1 real-world meter scale** for **Cities: Skylines II**.\n"
        )
        parts.append("### Key Features\n")
        parts.append("- **1:1 Real-World Scale & Terrain Foundation:** Accurate facade proportions with `-2.0m` underground foundation extension for sloped terrain.")
        parts.append(f"- **{max_tex}px PBR Material Atlas:** Clean world-scale stone/metal cladding with calibrated Normal, MaskMap, and ControlMask maps.")
        if has_win:
            parts.append("- **Native Day/Night Windows (`_Win`):** Uses CS2's built-in interior parallax & dynamic night lighting (zero daytime emissive glow).")
        if has_gls:
            parts.append("- **Reflective Architectural Glazing (`_Gls`):** Dedicated glass submesh for lobbies, sky-bridges, and glass railings.")
        if has_gra:
            parts.append("- **Rooftop Sky-Garden (`_Gra`):** Native CS2 terrain-grass projection on rooftop planter beds.")
        if has_lod:
            parts.append("- **Custom LOD1 & LOD2 Optimization:** Lightweight distant LODs with 1024px LOD2 textures and `settings.json` texture sharing.")
        parts.append("")
        parts.append("### Included Buildings\n")
        parts.append("| Asset Name | Lot (Cells) | Dimensions (`W × D × H`) | Main Verts / Tris | LOD2 Tris | Submeshes |")
        parts.append("| :--- | :---: | :---: | :---: | :---: | :--- |")
        for r in records:
            subs = ", ".join(r["submeshes"]) if r["submeshes"] else "-"
            parts.append(
                f"| `{r['asset_name']}` | {r['lot_str']} | {r['dim_str']} | "
                f"{r['main_verts']:,} / {r['main_tris']:,} | {r['lod2_tris']:,} | {subs} |"
            )
        parts.append("")
        if author:
            parts.append(f"- **Author:** {author}\n")

    return "\n".join(parts)


def main() -> int:
    ap = argparse.ArgumentParser(description="Paradox Mods 긴 설명 마크다운(.md) 자동 생성기")
    ap.add_argument("target", help="프로젝트 루트(예: projects/theh_honorhills) 또는 단일 에셋 폴더")
    ap.add_argument("--title", help="모드 제목 (미지정 시 TASK.md 또는 폴더명 사용)")
    ap.add_argument("--subtitle", default="", help="한 줄 부제목")
    ap.add_argument("--author", default="nazunamoe", help="제작자 표기")
    ap.add_argument("--lang", choices=["ko", "en", "both"], default="both", help="설명 언어 (기본 both)")
    ap.add_argument("--out", help="출력 .md 경로 (기본: <target>/output/PARADOX_MODS_DESC.md)")
    ap.add_argument("--blender", help="blender.exe 경로")
    args = ap.parse_args()

    root = Path(args.target).resolve()
    assets = discover_assets(root)
    if not assets:
        print(f"[ERR] 에셋을 찾을 수 없습니다: {root}")
        return 1

    blender_exe = find_blender(args.blender)
    all_fbxs: list[Path] = []
    for a in assets:
        ed = a["export_dir"]
        aname = a["project_json"].get("asset_name") or ed.name
        for suf in ("", "_LOD2"):
            fp = ed / f"{aname}{suf}.fbx"
            if fp.exists():
                all_fbxs.append(fp)

    fbx_stats = inspect_fbxs(blender_exe, all_fbxs) if blender_exe else {}
    records: list[dict[str, Any]] = []
    for a in assets:
        pj = a["project_json"]
        ed = a["export_dir"]
        aname = pj.get("asset_name") or ed.name
        main_p = ed / f"{aname}.fbx"
        lod2_p = ed / f"{aname}_LOD2.fbx"
        st = fbx_stats.get(str(main_p), {})
        l2 = fbx_stats.get(str(lod2_p), {})
        bmin = st.get("bbox_min", [0, 0, 0])
        bmax = st.get("bbox_max", [0, 0, 0])
        dx = round(bmax[0] - bmin[0], 1)
        dy = round(bmax[1] - bmin[1], 1)
        dz = round(bmax[2] - bmin[2], 1)
        dim_str = f"{dx:.1f} × {dy:.1f} × {dz:.1f} m" if dx > 0 else "-"

        lc = pj.get("lot_cells")
        if lc:
            lot_str = f"{lc['width']}×{lc['depth']}"
        elif dx > 0:
            lot_str = f"{max(1, int((dx + 7.9) // 8))}×{max(1, int((dy + 7.9) // 8))}"
        else:
            lot_str = "-"

        tex_size = int(pj.get("texture_resolution", 0))
        bc = ed / f"{aname}_BaseColor.png"
        if not tex_size and bc.exists():
            with Image.open(bc) as im:
                tex_size = im.size[0]

        subs = [s for s in ("_Win", "_Gls", "_Gra", "_LOD1", "_LOD2") if (ed / f"{aname}{s}.fbx").exists()]
        records.append({
            "asset_name": aname,
            "lot_str": lot_str,
            "dim_str": dim_str,
            "main_verts": st.get("verts", 0),
            "main_tris": st.get("tris", 0),
            "lod2_tris": l2.get("tris", 0),
            "tex_size": tex_size or 4096,
            "submeshes": subs,
            "has_win": "_Win" in subs,
            "has_gls": "_Gls" in subs,
            "has_gra": "_Gra" in subs,
            "has_lod2": "_LOD2" in subs,
        })

    title = args.title or read_task_summary(root) or root.name
    md = build_markdown(title, args.subtitle, records, args.lang, args.author)
    out_path = Path(args.out).resolve() if args.out else ((root / "output" / "PARADOX_MODS_DESC.md") if (root / "output").is_dir() else (root / "PARADOX_MODS_DESC.md"))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md, encoding="utf-8")
    print(f"[OK] Paradox Mods 설명서 생성 완료 ({len(records)}개 에셋) -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
