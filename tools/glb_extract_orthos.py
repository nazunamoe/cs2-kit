#!/usr/bin/env python3
"""
Blender 5.2 기반 .glb 3D 단지 모델 자동 정렬·6면 정사영 시트·벽체 좌표 추출 도구.

기능:
  1) --list-clusters : .glb 안의 건물 메쉬들을 공간 인접성 기준으로 자동 클러스터링해
                       각 동/결합동의 바운딩 박스(m)와 메쉬 ID 목록을 출력
  2) --groups        : 지정한 메쉬 그룹들을 주벽체 각도 기준 X/Y 축으로 자동 정렬하고
                       6면 정사영 + 3/4 아이소 통합 시트(*_6view_ref.png),
                       정확한 벽체/옥상 좌표(*_geom.json), 정렬된 *_aligned.blend 를 일괄 생성

사용 예:
  # 1) 단지 내 메쉬 클러스터 목록 확인
  python tools/glb_extract_orthos.py projects/my_apt/model/3dview_png.glb --list-clusters

  # 2) 원하는 타입들의 6면 정사영 + 좌표 일괄 추출
  python tools/glb_extract_orthos.py projects/my_apt/model/3dview_png.glb \
    --out projects/my_apt/refs \
    --groups "type_a=764576;type_b=764580;type_c=764596+764597"
"""

from __future__ import annotations

import argparse
import json
import math
import os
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


def find_blender(explicit: str | None = None) -> Path:
    if explicit:
        p = Path(explicit)
        if p.exists():
            return p
    in_path = shutil.which("blender")
    if in_path:
        return Path(in_path)
    bf = Path(r"C:\Program Files\Blender Foundation")
    if bf.exists():
        cands = sorted(bf.glob("Blender*/blender.exe"), reverse=True)
        if cands:
            return cands[0]
    raise FileNotFoundError("blender.exe 를 찾을 수 없습니다.")


def parse_groups(raw: str) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for item in raw.split(";"):
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            raise ValueError(f"--groups 형식 오류 (예: type_a=764576;type_c=764596+764597): {item}")
        tag, names_str = item.split("=", 1)
        names = [n.strip() for n in names_str.split("+") if n.strip()]
        if names:
            groups[tag.strip()] = names
    return groups


def stitch_sheet(out_dir: Path, tag: str, mesh_names: list[str]) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    geom = json.loads((out_dir / f"{tag}_geom.json").read_text(encoding="utf-8"))
    sz = geom["size"]
    title = f"{tag.upper()} ({'+'.join(mesh_names)})  W={sz['w']:.1f}m x D={sz['d']:.1f}m x H={sz['h']:.1f}m"
    views = [
        ("01_front_ortho.png", "1. FRONT (-Y looking +Y)"),
        ("02_back_ortho.png",  "2. BACK (+Y looking -Y)"),
        ("03_right_ortho.png", "3. RIGHT (+X looking -X)"),
        ("04_left_ortho.png",  "4. LEFT (-X looking +X)"),
        ("05_top_ortho.png",   "5. TOP (+Z looking -Z)"),
        ("06_hero_iso.png",    "6. HERO 3/4 ISO"),
    ]
    tw, th, pad, hdr = 800, 800, 16, 48
    sheet = Image.new("RGB", (tw * 3 + pad * 4, th * 2 + pad * 3 + hdr), (28, 32, 38))
    draw = ImageDraw.Draw(sheet)
    malgun = Path(r"C:\Windows\Fonts\malgunbd.ttf")
    font = ImageFont.truetype(str(malgun), 24) if malgun.exists() else ImageFont.load_default()
    font_sm = ImageFont.truetype(str(malgun), 18) if malgun.exists() else font

    draw.text((pad, 10), title, fill=(240, 245, 255), font=font)
    for idx, (fname, label) in enumerate(views):
        col, row = idx % 3, idx // 3
        x0 = pad + col * (tw + pad)
        y0 = hdr + pad + row * (th + pad)
        im = Image.open(out_dir / fname).convert("RGB").resize((tw, th), Image.LANCZOS)
        sheet.paste(im, (x0, y0))
        draw.rectangle([x0, y0, x0 + 340, y0 + 32], fill=(20, 24, 30))
        draw.text((x0 + 8, y0 + 4), label, fill=(255, 235, 160), font=font_sm)

    out_path = out_dir / f"{tag}_6view_ref.png"
    sheet.save(out_path)
    return out_path


# =============================================================================
# Blender Worker Mode
# =============================================================================
def run_in_blender(args: argparse.Namespace) -> int:
    import bpy
    from mathutils import Matrix, Vector

    glb_path = str(Path(args.glb).resolve())

    def world_bbox(objs):
        xs, ys, zs = [], [], []
        for obj in objs:
            mw = obj.matrix_world
            for v in obj.data.vertices:
                p = mw @ v.co
                xs.append(p.x); ys.append(p.y); zs.append(p.z)
        return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))

    def find_dominant_angle(objs):
        bins: dict[float, float] = {}
        for obj in objs:
            mesh = obj.data
            mw = obj.matrix_world
            nmat = mw.to_3x3().inverted_safe().transposed()
            for poly in mesh.polygons:
                n = (nmat @ poly.normal).normalized()
                if abs(n.z) < 0.25 and poly.area > 1.0:
                    ang = math.atan2(n.y, n.x) % (math.pi / 2.0)
                    deg = round(math.degrees(ang) * 2.0) / 2.0
                    if deg >= 90.0:
                        deg = 0.0
                    bins[deg] = bins.get(deg, 0.0) + poly.area
        return math.radians(max(bins, key=bins.get)) if bins else 0.0

    def analyze_geometry(objs):
        walls, roofs = [], []
        for obj in objs:
            mesh = obj.data
            mw = obj.matrix_world
            nmat = mw.to_3x3().inverted_safe().transposed()
            v_buckets, h_buckets = {}, {}
            for poly in mesh.polygons:
                if poly.area < 0.5:
                    continue
                n = (nmat @ poly.normal).normalized()
                pts = [mw @ mesh.vertices[vi].co for vi in poly.vertices]
                if abs(n.z) < 0.25:
                    nx, ny = round(n.x, 1), round(n.y, 1)
                    c = sum(pts, Vector()) / len(pts)
                    d = round(c.x * nx + c.y * ny, 1)
                    b = v_buckets.setdefault((obj.name, nx, ny, d), {"area": 0.0, "xs": [], "ys": [], "zs": []})
                    b["area"] += poly.area
                    for p in pts:
                        b["xs"].append(p.x); b["ys"].append(p.y); b["zs"].append(p.z)
                elif n.z > 0.8:
                    zk = round(sum(p.z for p in pts) / len(pts), 1)
                    b = h_buckets.setdefault((obj.name, zk), {"area": 0.0, "xs": [], "ys": []})
                    b["area"] += poly.area
                    for p in pts:
                        b["xs"].append(p.x); b["ys"].append(p.y)
            for (oname, nx, ny, d), b in v_buckets.items():
                if b["area"] >= 15.0:
                    walls.append({
                        "obj": oname, "nx": nx, "ny": ny, "d": d, "area": round(b["area"], 1),
                        "x": [round(min(b["xs"]), 2), round(max(b["xs"]), 2)],
                        "y": [round(min(b["ys"]), 2), round(max(b["ys"]), 2)],
                        "z": [round(min(b["zs"]), 2), round(max(b["zs"]), 2)],
                    })
            for (oname, zk), b in h_buckets.items():
                if b["area"] >= 4.0:
                    roofs.append({
                        "obj": oname, "z": zk, "area": round(b["area"], 1),
                        "x": [round(min(b["xs"]), 2), round(max(b["xs"]), 2)],
                        "y": [round(min(b["ys"]), 2), round(max(b["ys"]), 2)],
                    })
        walls.sort(key=lambda r: -r["area"])
        roofs.sort(key=lambda r: (-r["z"], -r["area"]))
        return {"walls": walls[:80], "roofs": roofs[:40]}

    if args.list_clusters:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=glb_path)
        items = []
        for obj in bpy.data.objects:
            if obj.type != "MESH" or not obj.data.vertices:
                continue
            x0, x1, y0, y1, z0, z1 = world_bbox([obj])
            w, d, h = x1 - x0, y1 - y0, z1 - z0
            # Filter out tiny street furniture and giant ground slabs
            if h >= args.min_height and max(w, d) < 180.0:
                items.append({"name": obj.name, "bbox": (x0, x1, y0, y1, z0, z1), "w": w, "d": d, "h": h})

        # Connected-component clustering within args.cluster_gap meters in XY
        gap = args.cluster_gap
        parent = list(range(len(items)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for i in range(len(items)):
            ax0, ax1, ay0, ay1, _, _ = items[i]["bbox"]
            for j in range(i + 1, len(items)):
                bx0, bx1, by0, by1, _, _ = items[j]["bbox"]
                dx = max(0.0, max(ax0 - bx1, bx0 - ax1))
                dy = max(0.0, max(ay0 - by1, by0 - ay1))
                if math.hypot(dx, dy) <= gap:
                    parent[find(i)] = find(j)

        clusters: dict[int, list[dict]] = {}
        for i, it in enumerate(items):
            clusters.setdefault(find(i), []).append(it)

        sorted_c = sorted(clusters.values(), key=lambda c: -max(x["h"] for x in c))
        print(f"[CLUSTERS] 총 {len(sorted_c)}개 건물 클러스터 (높이 >= {args.min_height}m, 인접 간격 <= {gap}m):")
        for idx, grp in enumerate(sorted_c, 1):
            names = "+".join(x["name"] for x in sorted(grp, key=lambda m: -m["h"]))
            gx0 = min(x["bbox"][0] for x in grp); gx1 = max(x["bbox"][1] for x in grp)
            gy0 = min(x["bbox"][2] for x in grp); gy1 = max(x["bbox"][3] for x in grp)
            gz0 = min(x["bbox"][4] for x in grp); gz1 = max(x["bbox"][5] for x in grp)
            print(f"  #{idx:02d}  [{names}]  count={len(grp)}  bbox={gx1-gx0:.1f}x{gy1-gy0:.1f}x{gz1-gz0:.1f}m")
        return 0

    groups = parse_groups(args.groups)
    out_root = Path(args.out).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    for tag, mesh_names in groups.items():
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=glb_path)
        keep, to_del = [], []
        for obj in list(bpy.data.objects):
            if obj.type == "MESH" and obj.name in mesh_names:
                keep.append(obj)
            else:
                to_del.append(obj)
        if not keep:
            print(f"[WARN] 그룹 {tag}의 메쉬 {mesh_names}를 찾지 못했습니다.", file=sys.stderr)
            continue

        for obj in keep:
            mw = obj.matrix_world.copy()
            obj.parent = None
            obj.matrix_world = mw
        for obj in to_del:
            bpy.data.objects.remove(obj, do_unlink=True)

        for mat in bpy.data.materials:
            nt = getattr(mat, "node_tree", None)
            if nt:
                for node in nt.nodes:
                    if node.type == "BSDF_PRINCIPLED":
                        node.inputs["Roughness"].default_value = 0.75

        ang = find_dominant_angle(keep)
        x0, x1, y0, y1, z0, z1 = world_bbox(keep)
        cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
        rot_m = Matrix.Rotation(-ang, 4, "Z")
        for obj in keep:
            obj.matrix_world = rot_m @ Matrix.Translation((-cx, -cy, -z0)) @ obj.matrix_world

        x0, x1, y0, y1, z0, z1 = world_bbox(keep)
        if (y1 - y0) > (x1 - x0) + 1.0:
            rot90 = Matrix.Rotation(math.pi / 2.0, 4, "Z")
            for obj in keep:
                obj.matrix_world = rot90 @ obj.matrix_world

        x0, x1, y0, y1, z0, z1 = world_bbox(keep)
        cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
        for obj in keep:
            obj.matrix_world = Matrix.Translation((-cx, -cy, -z0)) @ obj.matrix_world
            bpy.context.view_layer.objects.active = obj
            obj.select_set(True)
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        for obj in keep:
            obj.select_set(False)

        x0, x1, y0, y1, z0, z1 = world_bbox(keep)
        w, d, h = x1 - x0, y1 - y0, z1 - z0
        out_dir = out_root / f"{tag}_analysis"
        out_dir.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(out_dir / f"{tag}_aligned.blend"))

        geom = analyze_geometry(keep)
        geom["bbox"] = {"x": [round(x0, 2), round(x1, 2)], "y": [round(y0, 2), round(y1, 2)], "z": [round(z0, 2), round(z1, 2)]}
        geom["size"] = {"w": round(w, 2), "d": round(d, 2), "h": round(h, 2)}
        geom["per_obj"] = {}
        for obj in keep:
            bx0, bx1, by0, by1, bz0, bz1 = world_bbox([obj])
            geom["per_obj"][obj.name] = {
                "x": [round(bx0, 2), round(bx1, 2)], "y": [round(by0, 2), round(by1, 2)], "z": [round(bz0, 2), round(bz1, 2)],
                "w": round(bx1 - bx0, 2), "d": round(by1 - by0, 2), "h": round(bz1 - bz0, 2),
            }
        (out_dir / f"{tag}_geom.json").write_text(json.dumps(geom, indent=2), encoding="utf-8")

        scene = bpy.context.scene
        scene.render.engine = "BLENDER_EEVEE"
        scene.render.resolution_x = args.res
        scene.render.resolution_y = args.res
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.view_settings.view_transform = "Standard"
        scene.view_settings.exposure = 0.0

        world = bpy.data.worlds.new("RefWorld")
        scene.world = world
        if getattr(world, "node_tree", None) is None:
            world.use_nodes = True
        bg = world.node_tree.nodes.get("Background")
        if bg:
            bg.inputs[0].default_value = (0.78, 0.85, 0.94, 1.0)
            bg.inputs[1].default_value = 0.75

        for lname, rot, energy in [
            ("SunKey", (math.radians(42), math.radians(15), math.radians(-35)), 2.2),
            ("SunFill", (math.radians(55), math.radians(-10), math.radians(145)), 1.3),
        ]:
            ld = bpy.data.lights.new(lname, type="SUN")
            ld.energy = energy
            lo = bpy.data.objects.new(lname, ld)
            scene.collection.objects.link(lo)
            lo.rotation_euler = rot

        cam_data = bpy.data.cameras.new("RefCam")
        cam = bpy.data.objects.new("RefCam", cam_data)
        scene.collection.objects.link(cam)
        scene.camera = cam

        cz = h * 0.5
        dist = max(w, d, h) * 2.0
        ortho_side = max(w, d, h) * 1.15
        ortho_top = max(w, d) * 1.25
        views = [
            ("01_front_ortho.png", "ORTHO", ortho_side, (0, -dist, cz), (0, 0, cz)),
            ("02_back_ortho.png",  "ORTHO", ortho_side, (0, dist, cz), (0, 0, cz)),
            ("03_right_ortho.png", "ORTHO", ortho_side, (dist, 0, cz), (0, 0, cz)),
            ("04_left_ortho.png",  "ORTHO", ortho_side, (-dist, 0, cz), (0, 0, cz)),
            ("05_top_ortho.png",   "ORTHO", ortho_top,  (0, -0.01, h + dist), (0, 0, cz)),
            ("06_hero_iso.png",    "PERSP", 50.0,       (dist * 0.72, -dist * 0.85, h * 0.85), (0, 0, cz * 0.92)),
        ]
        for fname, ctype, scale_or_lens, eye, tgt in views:
            cam_data.type = ctype
            if ctype == "ORTHO":
                cam_data.ortho_scale = scale_or_lens
            else:
                cam_data.lens = scale_or_lens
            cam_data.clip_start = 0.5
            cam_data.clip_end = 2000.0
            cam.location = Vector(eye)
            cam.rotation_euler = (Vector(tgt) - Vector(eye)).to_track_quat("-Z", "Y").to_euler()
            scene.render.filepath = str(out_dir / fname)
            bpy.ops.render.render(write_still=True)

        print(f"[EXTRACTED] {tag} ({'+'.join(mesh_names)}): {w:.1f}x{d:.1f}x{h:.1f}m -> {out_dir}")
    return 0


def parse_cli(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=".glb 3D 단지 모델 6면 정사영 & 벽체 좌표 자동 추출 도구")
    p.add_argument("glb", help="입력 .glb 파일 경로 (KTX2가 포함된 경우 먼저 glb_ktx2_unpack.py 실행)")
    p.add_argument("--list-clusters", action="store_true", help="건물 메쉬 클러스터 목록만 조회")
    p.add_argument("--min-height", type=float, default=12.0, help="클러스터 조회 최소 건물 높이(m, 기본 12)")
    p.add_argument("--cluster-gap", type=float, default=5.0, help="동일 결합동 클러스터로 묶을 XY 간격(m, 기본 5)")
    p.add_argument("--groups", default="", help="추출 그룹 지정 (예: 'type_a=764576;type_c=764596+764597')")
    p.add_argument("--out", default="refs", help="출력 루트 디렉터리")
    p.add_argument("--res", type=int, default=960, help="개별 정사영 렌더 해상도(px, 기본 960)")
    p.add_argument("--blender", help="blender.exe 경로")
    return p.parse_args(argv)


def main() -> int:
    if is_inside_blender():
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
        return run_in_blender(parse_cli(argv))

    args = parse_cli(sys.argv[1:])
    if not args.list_clusters and not args.groups:
        print("[ERROR] --list-clusters 또는 --groups 중 하나를 지정하세요.", file=sys.stderr)
        return 1

    blender = str(find_blender(args.blender))
    cmd = [
        blender, "--background", "--python-exit-code", "1",
        "--python", str(Path(__file__).resolve()), "--",
        str(Path(args.glb).resolve()),
        "--min-height", str(args.min_height),
        "--cluster-gap", str(args.cluster_gap),
        "--out", str(Path(args.out).resolve()),
        "--res", str(args.res),
    ]
    if args.list_clusters:
        cmd.append("--list-clusters")
    if args.groups:
        cmd.extend(["--groups", args.groups])

    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in proc.stdout.splitlines():
        if any(line.strip().startswith(k) for k in ("[CLUSTERS]", "#", "[EXTRACTED]", "[WARN]", "[ERROR]")):
            print(line)
    if proc.returncode != 0:
        print(proc.stdout[-2000:], file=sys.stderr)
        print(proc.stderr[-2000:], file=sys.stderr)
        return proc.returncode

    if args.groups:
        out_root = Path(args.out).resolve()
        for tag, mesh_names in parse_groups(args.groups).items():
            out_dir = out_root / f"{tag}_analysis"
            if (out_dir / f"{tag}_geom.json").exists():
                sheet = stitch_sheet(out_dir, tag, mesh_names)
                print(f"[OK] 6면 정사영 시트 저장: {sheet}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
