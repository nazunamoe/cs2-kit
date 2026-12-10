#!/usr/bin/env python3
"""
하이엔드 커튼월 럭셔리 아파트(디에이치 아너힐즈 등) 전용 4K PBR 아틀라스 & Blender 5.2 3D 엔진.

특징:
  - 저층부(1~5층) 다크 차콜-브론즈 화강석 기단 + 6m 호텔형 필로티/로비(_Gls) + 샴페인 브론즈 캐노피
  - 상층부(6~30층) 아이보리 화이트 입체 그리드 프레임 + 다크 브론즈 아노다이징 커튼월 창호(_Win)
  - 단차 결합형(Type C/E) 2개 동 사이 실제 3D 연결 구조물(코어 브릿지) + 저층 옥상정원(_Gra)
  - Type B 최상층 360° 통유리 스카이라운지(_Gls/_Win) + 전 타입 옥상 플로팅 스카이 프레임
  - KNOWHOW.md 전 규격 준수: 무번호, 1:1 cm FBX, _Emissive 순흑(CS2 기본 주야간 조명), 커스텀 LOD1/LOD2
"""

from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path
from typing import Any

# 4096x4096 Luxury Atlas UV Layout
UV_IVORY_GRID   = (0.004, 0.504, 0.496, 0.996)  # Zone 1: Warm ivory-white architectural GRC/paint grid
UV_DARK_PODIUM  = (0.004, 0.004, 0.496, 0.496)  # Zone 2: Dark charcoal-bronze honed granite podium stone
UV_BRONZE_METAL = (0.504, 0.754, 0.746, 0.996)  # Zone 3: Dark anodized bronze-charcoal aluminum frame/sky-frame
UV_CHAMPAGNE    = (0.754, 0.754, 0.996, 0.996)  # Zone 4: Champagne-bronze luxury lobby trim & canopy
UV_ROOF_DECK    = (0.504, 0.504, 0.746, 0.746)  # Zone 5: Modern flat architectural roof membrane (SnowRemove=0)
UV_TWOTONE_SIDE = (0.754, 0.254, 0.996, 0.746)  # Zone 6: Two-tone dark bronze lower + ivory upper side wall
UV_SKY_DECK     = (0.504, 0.254, 0.746, 0.496)  # Zone 7: Rooftop timber deck & sky-garden planter curb
UV_SOLAR_PANEL  = (0.504, 0.004, 0.746, 0.246)  # Zone 8: Rooftop dark-blue photovoltaic solar panel array
UV_PLINTH_DARK  = (0.754, 0.004, 0.996, 0.246)  # Zone 9: Underground foundation / dark shadow concrete

UV_MAP = {
    "ivory": UV_IVORY_GRID,
    "podium": UV_DARK_PODIUM,
    "bronze": UV_BRONZE_METAL,
    "champagne": UV_CHAMPAGNE,
    "roof": UV_ROOF_DECK,
    "twotone": UV_TWOTONE_SIDE,
    "deck": UV_SKY_DECK,
    "solar": UV_SOLAR_PANEL,
    "plinth": UV_PLINTH_DARK,
}


def generate_atlas_from_spec(spec: dict[str, Any], out_dir: Path) -> None:
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw

    sz = int(spec.get("texture_resolution", 4096))
    rng = np.random.default_rng(int(spec.get("seed", 3001)))
    pal = spec.get("palette", {})
    c_ivory  = tuple(pal.get("ivory", [220, 216, 208]))
    c_podium = tuple(pal.get("podium", [62, 58, 57]))
    c_bronze = tuple(pal.get("bronze", [52, 48, 47]))
    c_champ  = tuple(pal.get("champagne", [148, 128, 108]))

    def uv_px(u0, v0, u1, v1):
        return int(round(u0 * sz)), int(round((1.0 - v1) * sz)), int(round(u1 * sz)), int(round((1.0 - v0) * sz))

    def mnoise(h, w, scales):
        acc = np.zeros((h, w), dtype=np.float32)
        ws = 0.0
        for step, wt in scales:
            g = rng.uniform(-1.0, 1.0, size=(max(2, h // step), max(2, w // step))).astype(np.float32)
            acc += cv2.resize(g, (w, h), interpolation=cv2.INTER_CUBIC) * wt
            ws += wt
        return acc / max(ws, 1e-6)

    albedo = np.full((sz, sz, 3), 210, dtype=np.uint8)
    metallic = np.zeros((sz, sz), dtype=np.uint8)
    coat = np.zeros((sz, sz), dtype=np.uint8)
    roughness = np.full((sz, sz), 185, dtype=np.uint8)
    height = np.full((sz, sz), 128, dtype=np.uint8)
    emissive = np.zeros((sz, sz, 3), dtype=np.uint8)  # Pure black: CS2 native day/night _Win lighting!
    snow_remove = np.full((sz, sz), 255, dtype=np.uint8)
    mask1 = np.zeros((sz, sz), dtype=np.uint8)
    mask2 = np.zeros((sz, sz), dtype=np.uint8)

    def paint_stone(box, rgb, rval, joint_x, joint_y, noise_amp=6.5, metal_v=0):
        x0, y0, x1, y1 = box
        h, w = y1 - y0, x1 - x0
        n = mnoise(h, w, [(6, 0.45), (24, 0.35), (96, 0.20)])
        base = np.empty((h, w, 3), dtype=np.float32)
        for ch in range(3):
            base[:, :, ch] = rgb[ch] + n * noise_amp
        hgt = np.full((h, w), 165.0, dtype=np.float32) + n * 10.0
        # Ashlar / architectural panel joints
        if joint_y > 0:
            for jy in range(joint_y, h, joint_y):
                hgt[jy - 3:jy + 3, :] = 45.0
                base[jy - 2:jy + 2, :] *= 0.80
        if joint_x > 0:
            for jx in range(joint_x, w, joint_x):
                hgt[:, jx - 2:jx + 2] = 55.0
                base[:, jx - 1:jx + 2] *= 0.86
        albedo[y0:y1, x0:x1] = np.clip(base, 28, 235).astype(np.uint8)
        height[y0:y1, x0:x1] = np.clip(hgt, 0, 255).astype(np.uint8)
        roughness[y0:y1, x0:x1] = np.clip(rval + n * 14.0, 50, 235).astype(np.uint8)
        metallic[y0:y1, x0:x1] = metal_v

    # Zone 1: Ivory-Warm-White Architectural Cladding (u:0..0.5, v:0.5..1.0)
    b1 = uv_px(0.0, 0.5, 0.5, 1.0)
    paint_stone(b1, c_ivory, rval=168, joint_x=256, joint_y=256, noise_amp=5.5, metal_v=8)
    mask1[b1[1]:b1[3], b1[0]:b1[2]] = 180

    # Zone 2: Dark Charcoal-Bronze Honed Granite Podium (u:0..0.5, v:0.0..0.5)
    b2 = uv_px(0.0, 0.0, 0.5, 0.5)
    paint_stone(b2, c_podium, rval=128, joint_x=192, joint_y=128, noise_amp=6.0, metal_v=24)
    coat[b2[1]:b2[3], b2[0]:b2[2]] = 65
    mask2[b2[1]:b2[3], b2[0]:b2[2]] = 180

    # Zone 3: Dark Anodized Bronze-Charcoal Aluminum (frames, mullions, floating roof sky-frame)
    b3 = uv_px(0.5, 0.75, 0.75, 1.0)
    paint_stone(b3, c_bronze, rval=78, joint_x=0, joint_y=128, noise_amp=3.5, metal_v=210)
    coat[b3[1]:b3[3], b3[0]:b3[2]] = 120

    # Zone 4: Champagne-Bronze Luxury Lobby Trim & Canopy
    b4 = uv_px(0.75, 0.75, 1.0, 1.0)
    paint_stone(b4, c_champ, rval=86, joint_x=0, joint_y=0, noise_amp=4.0, metal_v=185)
    coat[b4[1]:b4[3], b4[0]:b4[2]] = 110

    # Zone 5: Flat Modern Roof Membrane (SnowRemove=0 -> natural winter snow!)
    b5 = uv_px(0.5, 0.5, 0.75, 0.75)
    paint_stone(b5, (108, 108, 112), rval=210, joint_x=256, joint_y=256, noise_amp=8.0, metal_v=0)
    snow_remove[b5[1]:b5[3], b5[0]:b5[2]] = 0

    # Zone 6: Two-Tone Side Wall (bottom 62% dark bronze stone, top 38% ivory cladding — Type C & E signature!)
    b6 = uv_px(0.75, 0.25, 1.0, 0.75)
    x0, y0, x1, y1 = b6
    split_y = y0 + int((y1 - y0) * 0.38)
    paint_stone((x0, y0, x1, split_y), c_ivory, rval=168, joint_x=128, joint_y=128, noise_amp=5.0, metal_v=8)
    paint_stone((x0, split_y, x1, y1), c_podium, rval=128, joint_x=128, joint_y=128, noise_amp=5.5, metal_v=24)
    # Crisp horizontal bronze divider trim between upper ivory & lower dark stone
    albedo[split_y - 10:split_y + 10, x0:x1] = c_bronze
    height[split_y - 10:split_y + 10, x0:x1] = 215

    # Zone 7: Rooftop Sky-Garden Timber Deck
    b7 = uv_px(0.5, 0.25, 0.75, 0.5)
    paint_stone(b7, (132, 102, 76), rval=172, joint_x=32, joint_y=256, noise_amp=6.0, metal_v=0)
    snow_remove[b7[1]:b7[3], b7[0]:b7[2]] = 0

    # Zone 8: Rooftop Solar Panels
    b8 = uv_px(0.5, 0.0, 0.75, 0.25)
    x0, y0, x1, y1 = b8
    w8, h8 = x1 - x0, y1 - y0
    sa, sh = Image.new("RGB", (w8, h8), (32, 44, 66)), Image.new("L", (w8, h8), 145)
    dsa, dsh = ImageDraw.Draw(sa), ImageDraw.Draw(sh)
    for r in range(4):
        for c in range(6):
            px0, py0, px1, py1 = int(c * w8 / 6), int(r * h8 / 4), int((c + 1) * w8 / 6), int((r + 1) * h8 / 4)
            dsa.rectangle([px0, py0, px1, py1], fill=(30, 42, 64), outline=(175, 180, 188), width=4)
            dsh.rectangle([px0, py0, px1, py1], fill=130, outline=220, width=4)
    albedo[y0:y1, x0:x1], height[y0:y1, x0:x1] = np.asarray(sa, np.uint8), np.asarray(sh, np.uint8)
    metallic[y0:y1, x0:x1], coat[y0:y1, x0:x1], roughness[y0:y1, x0:x1] = 120, 200, 42

    # Zone 9: Dark Concrete Plinth / Underground Foundation
    b9 = uv_px(0.75, 0.0, 1.0, 0.25)
    paint_stone(b9, (48, 46, 48), rval=215, joint_x=0, joint_y=0, noise_amp=5.0, metal_v=0)

    out_dir.mkdir(parents=True, exist_ok=True)
    Image.fromarray(albedo, "RGB").save(out_dir / "albedo.png")
    Image.fromarray(metallic, "L").save(out_dir / "metallic.png")
    Image.fromarray(coat, "L").save(out_dir / "coat.png")
    Image.fromarray(roughness, "L").save(out_dir / "roughness.png")
    Image.fromarray(height, "L").save(out_dir / "height.png")
    Image.fromarray(emissive, "RGB").save(out_dir / "emissive.png")
    Image.fromarray(snow_remove, "L").save(out_dir / "snow_remove.png")
    Image.fromarray(mask1, "L").save(out_dir / "color_mask_1.png")
    Image.fromarray(mask2, "L").save(out_dir / "color_mask_2.png")


def build_blend_from_spec(spec_path: Path, blend_out: Path) -> None:
    import bmesh
    import bpy
    from mathutils import Vector

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    asset_name = spec["asset_name"]

    z_found = float(spec.get("z_foundation", -2.0))
    h_lobby = float(spec.get("h_lobby", 5.6))     # 1F luxury high hotel-style piloti/lobby (6m)
    fl_h    = float(spec.get("floor_h", 2.90))    # Luxury 240mm slab floor-to-floor height
    podium_floors = int(spec.get("podium_floors", 4))  # Floors 1..4 dark charcoal granite podium

    def fl_z(i: int) -> tuple[float, float]:
        if i == 0:
            return 0.0, h_lobby
        z0 = h_lobby + (i - 1) * fl_h
        return z0, z0 + fl_h

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bm_m  = bmesh.new(); uv_m  = bm_m.loops.layers.uv.new("UVMap")
    bm_w  = bmesh.new(); uv_w  = bm_w.loops.layers.uv.new("UVMap")
    bm_g  = bmesh.new(); uv_g  = bm_g.loops.layers.uv.new("UVMap")
    bm_gr = bmesh.new(); uv_gr = bm_gr.loops.layers.uv.new("UVMap")
    bm_l1 = bmesh.new(); uv_l1 = bm_l1.loops.layers.uv.new("UVMap")
    bm_l2 = bmesh.new(); uv_l2 = bm_l2.loops.layers.uv.new("UVMap")

    def add_quad(bm, uvl, p0, p1, p2, p3, uv_r):
        u0, v0, u1, v1 = uv_r
        vs = [bm.verts.new(p) for p in (p0, p1, p2, p3)]
        try:
            f = bm.faces.new(vs)
        except ValueError:
            return
        for lp, uv in zip(f.loops, [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]):
            lp[uvl].uv = uv

    def add_box(bm, uvl, x0, x1, y0, y1, z0, z1, uv_r, fuv=None, skip=None):
        sk, fm = skip or set(), fuv or {}
        v000, v100, v110, v010 = Vector((x0, y0, z0)), Vector((x1, y0, z0)), Vector((x1, y1, z0)), Vector((x0, y1, z0))
        v001, v101, v111, v011 = Vector((x0, y0, z1)), Vector((x1, y0, z1)), Vector((x1, y1, z1)), Vector((x0, y1, z1))
        if "front" not in sk:  add_quad(bm, uvl, v000, v100, v101, v001, fm.get("front", uv_r))
        if "back" not in sk:   add_quad(bm, uvl, v110, v010, v011, v111, fm.get("back", uv_r))
        if "left" not in sk:   add_quad(bm, uvl, v010, v000, v001, v011, fm.get("left", uv_r))
        if "right" not in sk:  add_quad(bm, uvl, v100, v110, v111, v101, fm.get("right", uv_r))
        if "top" not in sk:    add_quad(bm, uvl, v001, v101, v111, v011, fm.get("top", uv_r))
        if "bottom" not in sk: add_quad(bm, uvl, v010, v110, v100, v000, fm.get("bottom", uv_r))

    def add_curtain_bay(axis: str, pos: float, sign: float, a0: float, a1: float, z0: float, z1: float, is_podium: bool, seed: int, panes: int = 2):
        """Sleek Gangnam luxury curtain-wall grid bay: crisp protruding pier/spandrel + recessed bronze frame + _Win glass."""
        wall_uv = UV_DARK_PODIUM if is_podium else UV_IVORY_GRID
        rec = 0.24
        wa0, wa1 = a0 + 0.38, a1 - 0.38
        wz0, wz1 = z0 + 0.42, z1 - 0.34

        def pt(hv, dv, zv):
            return Vector((hv, dv, zv)) if axis == "Y" else Vector((dv, hv, zv))

        def wq(ha0, ha1, za0, za1):
            if ha1 <= ha0 + 1e-4 or za1 <= za0 + 1e-4:
                return
            if (axis == "Y" and sign < 0) or (axis == "X" and sign > 0):
                add_quad(bm_m, uv_m, pt(ha0, pos, za0), pt(ha1, pos, za0), pt(ha1, pos, za1), pt(ha0, pos, za1), wall_uv)
            else:
                add_quad(bm_m, uv_m, pt(ha1, pos, za0), pt(ha0, pos, za0), pt(ha0, pos, za1), pt(ha1, pos, za1), wall_uv)

        wq(a0, a1, z0, wz0); wq(a0, a1, wz1, z1); wq(a0, wa0, wz0, wz1); wq(wa1, a1, wz0, wz1)

        in_p = pos - sign * rec
        d0, d1 = min(pos, in_p), max(pos, in_p)
        def rbox(ha0, ha1, da0, da1, za0, za1, uv_r):
            if axis == "Y":
                add_box(bm_m, uv_m, ha0, ha1, da0, da1, za0, za1, uv_r)
            else:
                add_box(bm_m, uv_m, da0, da1, ha0, ha1, za0, za1, uv_r)

        # Recessed reveals
        rbox(wa0, wa1, d0, d1, wz0, wz0 + 0.05, wall_uv)
        rbox(wa0, wa1, d0, d1, wz1 - 0.05, wz1, wall_uv)
        rbox(wa0, wa0 + 0.05, d0, d1, wz0 + 0.05, wz1 - 0.05, wall_uv)
        rbox(wa1 - 0.05, wa1, d0, d1, wz0 + 0.05, wz1 - 0.05, wall_uv)

        # Sleek dark-bronze anodized curtain-wall frame & vertical mullion + slim safety bar
        f0, f1 = min(in_p, in_p + sign * 0.06), max(in_p, in_p + sign * 0.06)
        rbox(wa0 + 0.05, wa1 - 0.05, f0, f1, wz0 + 0.05, wz0 + 0.11, UV_BRONZE_METAL)
        rbox(wa0 + 0.05, wa1 - 0.05, f0, f1, wz1 - 0.11, wz1 - 0.05, UV_BRONZE_METAL)
        # Sleek horizontal glass-balustrade transom rail (luxury curtain-wall look)
        rbox(wa0 + 0.05, wa1 - 0.05, f0, f1, wz0 + 0.72, wz0 + 0.77, UV_BRONZE_METAL)
        for i in range(1, panes):
            mx = wa0 + 0.05 + (wa1 - wa0 - 0.10) * (i / panes)
            rbox(mx - 0.03, mx + 0.03, f0, f1, wz0 + 0.11, wz1 - 0.11, UV_BRONZE_METAL)

        # Recessed _Win glass pane (5x5 room UV tile for CS2 interior parallax & auto night lighting)
        gy = in_p + sign * 0.015
        rc, rr = seed % 5, (seed // 5) % 5
        ruv = (rc * 0.2 + 0.01, rr * 0.2 + 0.01, (rc + 1) * 0.2 - 0.01, (rr + 1) * 0.2 - 0.01)
        if (axis == "Y" and sign < 0) or (axis == "X" and sign > 0):
            add_quad(bm_w, uv_w, pt(wa0 + 0.05, gy, wz0 + 0.05), pt(wa1 - 0.05, gy, wz0 + 0.05), pt(wa1 - 0.05, gy, wz1 - 0.05), pt(wa0 + 0.05, gy, wz1 - 0.05), ruv)
        else:
            add_quad(bm_w, uv_w, pt(wa1 - 0.05, gy, wz0 + 0.05), pt(wa0 + 0.05, gy, wz0 + 0.05), pt(wa0 + 0.05, gy, wz1 - 0.05), pt(wa1 - 0.05, gy, wz1 - 0.05), ruv)

    # =========================================================================
    # 1. Build Luxury Tower Blocks defined in spec["towers"]
    # =========================================================================
    for t_idx, t in enumerate(spec["towers"]):
        x0, x1 = float(t["x0"]), float(t["x1"])
        y0, y1 = float(t["y0"]), float(t["y1"])
        n_fl = int(t["floors"])
        z_top = fl_z(n_fl - 1)[1]
        z_pod_top = fl_z(min(podium_floors, n_fl) - 1)[1]

        # Underground foundation
        add_box(bm_m, uv_m, x0, x1, y0, y1, z_found, 0.0, UV_PLINTH_DARK)

        # 1F Luxury Hotel-Style Lobby & Piloti Base (Z = 0 .. h_lobby)
        add_box(bm_m, uv_m, x0, x1, y0, y1, 0.0, h_lobby, UV_DARK_PODIUM, skip={"top", "bottom"})
        # Champagne-bronze monumental podium cornice band separating dark podium & ivory upper tower
        add_box(bm_m, uv_m, x0 - 0.14, x1 + 0.14, y0 - 0.14, y1 + 0.14, z_pod_top - 0.18, z_pod_top + 0.12, UV_BRONZE_METAL)

        # Hotel-style recessed glass lobby entrance on front (-Y) or rear (+Y)
        if t.get("entrance_side"):
            es = t["entrance_side"]
            cx_e = (x0 + x1) * 0.5
            if es == "front":
                add_box(bm_m, uv_m, cx_e - 3.2, cx_e + 3.2, y0 - 2.2, y0, h_lobby - 0.8, h_lobby - 0.15, UV_CHAMPAGNE)
                add_box(bm_m, uv_m, cx_e - 3.1, cx_e - 2.5, y0 - 2.1, y0 - 1.5, z_found, h_lobby - 0.8, UV_DARK_PODIUM)
                add_box(bm_m, uv_m, cx_e + 2.5, cx_e + 3.1, y0 - 2.1, y0 - 1.5, z_found, h_lobby - 0.8, UV_DARK_PODIUM)
                add_quad(bm_g, uv_g, Vector((cx_e - 2.4, y0 - 0.06, 0.15)), Vector((cx_e + 2.4, y0 - 0.06, 0.15)), Vector((cx_e + 2.4, y0 - 0.06, h_lobby - 0.9)), Vector((cx_e - 2.4, y0 - 0.06, h_lobby - 0.9)), (0.05, 0.05, 0.95, 0.95))
            elif es == "back":
                add_box(bm_m, uv_m, cx_e - 3.2, cx_e + 3.2, y1, y1 + 2.2, h_lobby - 0.8, h_lobby - 0.15, UV_CHAMPAGNE)
                add_box(bm_m, uv_m, cx_e - 3.1, cx_e - 2.5, y1 + 1.5, y1 + 2.1, z_found, h_lobby - 0.8, UV_DARK_PODIUM)
                add_box(bm_m, uv_m, cx_e + 2.5, cx_e + 3.1, y1 + 1.5, y1 + 2.1, z_found, h_lobby - 0.8, UV_DARK_PODIUM)
                add_quad(bm_g, uv_g, Vector((cx_e + 2.4, y1 + 0.06, 0.15)), Vector((cx_e - 2.4, y1 + 0.06, 0.15)), Vector((cx_e - 2.4, y1 + 0.06, h_lobby - 0.9)), Vector((cx_e + 2.4, y1 + 0.06, h_lobby - 0.9)), (0.05, 0.05, 0.95, 0.95))

        # Floors 2..N Curtain-Wall Facades on each enabled face
        faces = t.get("faces", {"front": "grid", "back": "grid", "left": "twotone", "right": "twotone"})
        bay_w = float(t.get("bay_w", 3.6))

        def build_face(face_key: str):
            mode = faces.get(face_key, "twotone")
            if mode == "none":
                return
            is_y = face_key in ("front", "back")
            pos = y0 if face_key == "front" else (y1 if face_key == "back" else (x0 if face_key == "left" else x1))
            sign = -1.0 if face_key in ("front", "left") else +1.0
            s0, s1 = (x0, x1) if is_y else (y0, y1)

            if mode == "grid":
                n_bays = max(2, int(round((s1 - s0) / bay_w)))
                bw = (s1 - s0) / n_bays
                for fl in range(1, n_fl):
                    za, zb = fl_z(fl)
                    is_pod = (fl < podium_floors)
                    for bi in range(n_bays):
                        add_curtain_bay("Y" if is_y else "X", pos, sign, s0 + bi * bw, s0 + (bi + 1) * bw, za, zb, is_pod, t_idx * 131 + fl * 17 + bi * 7, panes=2)
            else:
                uv_side = UV_MAP.get(mode, UV_TWOTONE_SIDE)
                if is_y:
                    if sign < 0:
                        add_quad(bm_m, uv_m, Vector((x0, pos, h_lobby)), Vector((x1, pos, h_lobby)), Vector((x1, pos, z_top)), Vector((x0, pos, z_top)), uv_side)
                    else:
                        add_quad(bm_m, uv_m, Vector((x1, pos, h_lobby)), Vector((x0, pos, h_lobby)), Vector((x0, pos, z_top)), Vector((x1, pos, z_top)), uv_side)
                else:
                    if sign > 0:
                        add_quad(bm_m, uv_m, Vector((pos, y0, h_lobby)), Vector((pos, y1, h_lobby)), Vector((pos, y1, z_top)), Vector((pos, y0, z_top)), uv_side)
                    else:
                        add_quad(bm_m, uv_m, Vector((pos, y1, h_lobby)), Vector((pos, y0, h_lobby)), Vector((pos, y0, z_top)), Vector((pos, y1, z_top)), uv_side)

        for fk in ("front", "back", "left", "right"):
            build_face(fk)

        # Roof Deck & Parapet
        add_box(bm_m, uv_m, x0, x1, y0, y1, z_top, z_top + 0.35, UV_ROOF_DECK)
        par_h = 1.15
        add_box(bm_m, uv_m, x0, x1, y0, y0 + 0.35, z_top + 0.35, z_top + par_h, UV_IVORY_GRID)
        add_box(bm_m, uv_m, x0, x1, y1 - 0.35, y1, z_top + 0.35, z_top + par_h, UV_IVORY_GRID)
        add_box(bm_m, uv_m, x0, x0 + 0.35, y0 + 0.35, y1 - 0.35, z_top + 0.35, z_top + par_h, UV_IVORY_GRID)
        add_box(bm_m, uv_m, x1 - 0.35, x1, y0 + 0.35, y1 - 0.35, z_top + 0.35, z_top + par_h, UV_IVORY_GRID)

        roof_feature = t.get("roof_feature", "skyframe")  # skyframe | skylounge | garden
        if roof_feature == "skyframe":
            # Iconic THE H floating dark-bronze architectural sky-frame crown!
            sf_z0, sf_z1 = z_top + par_h, z_top + par_h + 3.6
            # Vertical bronze piers + floating top frame beam
            add_box(bm_m, uv_m, x0 + 0.4, x0 + 1.8, y0 + 0.4, y1 - 0.4, sf_z0, sf_z1, UV_BRONZE_METAL)
            add_box(bm_m, uv_m, x1 - 1.8, x1 - 0.4, y0 + 0.4, y1 - 0.4, sf_z0, sf_z1, UV_BRONZE_METAL)
            add_box(bm_m, uv_m, x0 + 0.3, x1 - 0.3, y0 + 0.3, y0 + 1.5, sf_z1 - 1.0, sf_z1 + 0.2, UV_BRONZE_METAL)
            add_box(bm_m, uv_m, x0 + 0.3, x1 - 0.3, y1 - 1.5, y1 - 0.3, sf_z1 - 1.0, sf_z1 + 0.2, UV_BRONZE_METAL)
            # Mechanical penthouse core inside roof
            mx0, mx1 = x0 + (x1 - x0) * 0.28, x1 - (x1 - x0) * 0.28
            my0, my1 = y0 + (y1 - y0) * 0.28, y1 - (y1 - y0) * 0.28
            add_box(bm_m, uv_m, mx0, mx1, my0, my1, z_top + 0.35, sf_z1 - 0.6, UV_DARK_PODIUM, fuv={"top": UV_ROOF_DECK})
            top_z_lod = sf_z1 + 0.2

        elif roof_feature == "skylounge":
            # THE H HONORHILLS SIGNATURE 30F 360-DEGREE PANORAMIC GLASS SKY LOUNGE!
            sl_z0, sl_z1 = z_top + 0.35, z_top + 5.2
            sx0, sx1, sy0, sy1 = x0 + 0.6, x1 - 0.6, y0 + 0.6, y1 - 0.6
            # Cantilevered ivory & bronze luxury sky-lounge roof slab
            add_box(bm_m, uv_m, x0 - 0.2, x1 + 0.2, y0 - 0.2, y1 + 0.2, sl_z1, sl_z1 + 1.1, UV_IVORY_GRID, fuv={"top": UV_ROOF_DECK})
            add_box(bm_m, uv_m, x0 - 0.25, x1 + 0.25, y0 - 0.25, y1 + 0.25, sl_z1 - 0.15, sl_z1 + 0.15, UV_CHAMPAGNE)
            # Dark-bronze perimeter mullions & corner columns around panoramic glass
            for cx_p in (sx0, (sx0 + sx1) * 0.5, sx1 - 0.45):
                add_box(bm_m, uv_m, cx_p, cx_p + 0.45, sy0, sy0 + 0.45, sl_z0, sl_z1, UV_BRONZE_METAL)
                add_box(bm_m, uv_m, cx_p, cx_p + 0.45, sy1 - 0.45, sy1, sl_z0, sl_z1, UV_BRONZE_METAL)
            # Full 360-degree panoramic glazing (_Win so it glows warmly at night in CS2!)
            add_quad(bm_w, uv_w, Vector((sx0 + 0.2, sy0 + 0.1, sl_z0 + 0.4)), Vector((sx1 - 0.2, sy0 + 0.1, sl_z0 + 0.4)), Vector((sx1 - 0.2, sy0 + 0.1, sl_z1 - 0.2)), Vector((sx0 + 0.2, sy0 + 0.1, sl_z1 - 0.2)), (0.05, 0.05, 0.95, 0.95))
            add_quad(bm_w, uv_w, Vector((sx1 - 0.2, sy1 - 0.1, sl_z0 + 0.4)), Vector((sx0 + 0.2, sy1 - 0.1, sl_z0 + 0.4)), Vector((sx0 + 0.2, sy1 - 0.1, sl_z1 - 0.2)), Vector((sx1 - 0.2, sy1 - 0.1, sl_z1 - 0.2)), (0.05, 0.05, 0.95, 0.95))
            add_quad(bm_w, uv_w, Vector((sx1 - 0.1, sy0 + 0.2, sl_z0 + 0.4)), Vector((sx1 - 0.1, sy1 - 0.2, sl_z0 + 0.4)), Vector((sx1 - 0.1, sy1 - 0.2, sl_z1 - 0.2)), Vector((sx1 - 0.1, sy0 + 0.2, sl_z1 - 0.2)), (0.05, 0.05, 0.95, 0.95))
            add_quad(bm_w, uv_w, Vector((sx0 + 0.1, sy1 - 0.2, sl_z0 + 0.4)), Vector((sx0 + 0.1, sy0 + 0.2, sl_z0 + 0.4)), Vector((sx0 + 0.1, sy0 + 0.2, sl_z1 - 0.2)), Vector((sx0 + 0.1, sy1 - 0.2, sl_z1 - 0.2)), (0.05, 0.05, 0.95, 0.95))
            top_z_lod = sl_z1 + 1.1

        elif roof_feature == "garden":
            # Lower stepped tower Rooftop Sky-Garden (timber deck + green grass _Gra + compact pergola!)
            add_box(bm_m, uv_m, x0 + 0.8, x1 - 0.8, y0 + 0.8, y1 - 0.8, z_top + 0.35, z_top + 0.52, UV_SKY_DECK)
            # Lush grass planter bed in _Gra submesh (CS2 terrain-grass shader!)
            gx0, gx1 = x0 + 2.0, x1 - 2.0
            gy0, gy1 = y0 + 2.0, y1 - 2.0
            add_quad(bm_gr, uv_gr, Vector((gx0, gy0, z_top + 0.56)), Vector((gx1, gy0, z_top + 0.56)), Vector((gx1, gy1, z_top + 0.56)), Vector((gx0, gy1, z_top + 0.56)), (0.05, 0.05, 0.95, 0.95))
            # Subtle solar panel bank + bronze pergola frame on roof edge
            add_box(bm_m, uv_m, x0 + 1.2, x0 + 6.0, y1 - 3.6, y1 - 1.2, z_top + 0.55, z_top + 1.0, UV_SOLAR_PANEL)
            top_z_lod = z_top + par_h
        else:
            top_z_lod = z_top + par_h

        # Custom LOD1 & LOD2 (clean podium + ivory upper tower silhouette, UV strictly [0, 1])
        add_box(bm_l1, uv_l1, x0, x1, y0, y1, z_found, z_pod_top, UV_DARK_PODIUM)
        add_box(bm_l1, uv_l1, x0, x1, y0, y1, z_pod_top, top_z_lod, UV_IVORY_GRID, fuv={"top": UV_ROOF_DECK})
        add_box(bm_l2, uv_l2, x0, x1, y0, y1, z_found, z_pod_top, UV_DARK_PODIUM)
        add_box(bm_l2, uv_l2, x0, x1, y0, y1, z_pod_top, top_z_lod, UV_IVORY_GRID, fuv={"top": UV_ROOF_DECK})

    # =========================================================================
    # 2. Build Connecting Structural Core / Bridge Links (spec["connectors"])
    #    Faithfully models the structural link between stepped twin towers (Type C & Type E)!
    # =========================================================================
    for c_idx, c in enumerate(spec.get("connectors", [])):
        cx0, cx1 = float(c["x0"]), float(c["x1"])
        cy0, cy1 = float(c["y0"]), float(c["y1"])
        c_floors = int(c["floors"])
        cz_top = fl_z(c_floors - 1)[1]
        # Solid structural core connecting both wings from foundation up to lower wing roofline
        add_box(bm_m, uv_m, cx0, cx1, cy0, cy1, z_found, h_lobby, UV_DARK_PODIUM)
        add_box(bm_m, uv_m, cx0, cx1, cy0, cy1, cz_top, cz_top + 0.65, UV_BRONZE_METAL, fuv={"top": UV_ROOF_DECK})
        # Glazed dark-bronze stairwell/corridor connector bays on front (-Y) and rear (+Y)
        for fl in range(1, c_floors):
            za, zb = fl_z(fl)
            add_curtain_bay("Y", cy0, -1.0, cx0, cx1, za, zb, True, 900 + c_idx * 40 + fl, panes=2)
            add_curtain_bay("Y", cy1, +1.0, cx0, cx1, za, zb, True, 950 + c_idx * 40 + fl, panes=2)
        # Side return walls
        add_quad(bm_m, uv_m, Vector((cx0, cy1, h_lobby)), Vector((cx0, cy0, h_lobby)), Vector((cx0, cy0, cz_top)), Vector((cx0, cy1, cz_top)), UV_BRONZE_METAL)
        add_quad(bm_m, uv_m, Vector((cx1, cy0, h_lobby)), Vector((cx1, cy1, h_lobby)), Vector((cx1, cy1, cz_top)), Vector((cx1, cy0, cz_top)), UV_BRONZE_METAL)
        # Include connector in LOD1 & LOD2
        add_box(bm_l1, uv_l1, cx0, cx1, cy0, cy1, z_found, cz_top + 0.65, UV_BRONZE_METAL)
        add_box(bm_l2, uv_l2, cx0, cx1, cy0, cy1, z_found, cz_top + 0.65, UV_BRONZE_METAL)

    def finalize(bm, name, main_mat=False):
        if len(bm.verts) == 0:
            bm.free()
            return
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
        me = bpy.data.meshes.new(name)
        bm.to_mesh(me); bm.free()
        obj = bpy.data.objects.new(name, me)
        bpy.context.scene.collection.objects.link(obj)
        if main_mat:
            mat = bpy.data.materials.new(name=f"{asset_name}_Mat")
            if getattr(mat, "node_tree", None) is None:
                mat.use_nodes = True
            me.materials.append(mat)
        me.calc_loop_triangles()
        print(f"[BUILD] {name}: {len(me.vertices):,} verts, {len(me.loop_triangles):,} tris")

    finalize(bm_m, asset_name, main_mat=True)
    finalize(bm_w, f"{asset_name}_Win")
    finalize(bm_g, f"{asset_name}_Gls")
    finalize(bm_gr, f"{asset_name}_Gra")
    finalize(bm_l1, f"{asset_name}_LOD1")
    finalize(bm_l2, f"{asset_name}_LOD2")

    blend_out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_out))


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if len(argv) >= 3 and argv[0] == "atlas":
        generate_atlas_from_spec(json.loads(Path(argv[1]).read_text(encoding="utf-8")), Path(argv[2]))
    elif len(argv) >= 3 and argv[0] == "build":
        build_blend_from_spec(Path(argv[1]), Path(argv[2]))
    else:
        print("Usage: cs2_luxury_kit.py [atlas|build] <spec.json> <out_path>", file=sys.stderr)
        raise SystemExit(1)
