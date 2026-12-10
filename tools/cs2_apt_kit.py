#!/usr/bin/env python3
"""
토큰 절약형 데이터 기반(JSON Blueprint) 초고퀄리티 한국 아파트 4K PBR 아틀라스 & 3D 메쉬 엔진.

매 건물마다 수백 줄의 파이썬 코드를 새로 작성하는 대신, 40~70줄짜리 JSON 설계서(spec.json)만으로:
  1. 4096x4096 CS2 PBR 아틀라스 소스 생성 (무번호 음각 측벽, 수직 플루팅, 적벽돌, 경사지붕, 태양광, 타공 실외기, 순흑 Emissive)
  2. Blender 5.2 초고퀄리티 3D 메쉬 생성 (단차/요철/절곡/ㄱ자 윙, 리세스 창호, 3D 난간, 캔틸레버 실외기, 1층 필로티,
     돌출 계단실 코어, 3단 계단식 옥탑, 적갈색 박공지붕 + 태양광 패널, _Win, _Gls, 커스텀 _LOD1 & _LOD2)
을 일괄 수행합니다.
"""

from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path
from typing import Any

# =============================================================================
# Shared 4096x4096 Atlas UV Layout (identical across all blueprint-generated assets)
# =============================================================================
UV_GABLE_FULL   = (0.003, 0.003, 0.247, 0.997)  # Zone 1: Embossed concrete gable (+ optional 1F brick)
UV_FRONT_FLUTE  = (0.254, 0.504, 0.496, 0.996)  # Zone 2: Primary light vertical fluted concrete
UV_ACCENT_FLUTE = (0.254, 0.004, 0.496, 0.496)  # Zone 3: Core/Setback accent fluted concrete (taupe/plum)
UV_REAR_MID     = (0.504, 0.504, 0.746, 0.996)  # Zone 4: Secondary mid-tone rear wall
UV_ROOF_TERRA   = (0.504, 0.004, 0.746, 0.496)  # Zone 5: Terracotta standing-seam pitched roof
UV_BRICK        = (0.754, 0.754, 0.996, 0.996)  # Zone 6: Red-brown clay brick
UV_SOLAR_PANEL  = (0.754, 0.629, 0.871, 0.746)  # Zone 7: Rooftop photovoltaic solar panel array
UV_CANOPY_DARK  = (0.879, 0.629, 0.996, 0.746)  # Zone 8: Dark bronze entrance canopy (numberless)
UV_WHITE_METAL  = (0.754, 0.504, 0.871, 0.621)  # Zone 9: White PVC window frame & balcony railing
UV_PERFORATED   = (0.879, 0.504, 0.996, 0.621)  # Zone 10: Perforated white metal AC cage / 1F screen
UV_AC_FRONT     = (0.754, 0.379, 0.871, 0.496)  # Zone 11: AC outdoor unit fan grille
UV_PLINTH_SOLID = (0.879, 0.379, 0.996, 0.496)  # Zone 12: Dark concrete plinth / basement
UV_COPING_GRAY  = (0.879, 0.254, 0.996, 0.371)  # Zone 14: Roof concrete coping & vents
UV_STAINLESS    = (0.754, 0.129, 0.871, 0.246)  # Zone 15: Brushed stainless steel
UV_DARK_TRIM    = (0.879, 0.129, 0.996, 0.246)  # Zone 16A: Dark anodized aluminum

UV_BY_NAME = {
    "gable": UV_GABLE_FULL,
    "front": UV_FRONT_FLUTE,
    "accent": UV_ACCENT_FLUTE,
    "rear": UV_REAR_MID,
    "roof": UV_ROOF_TERRA,
    "brick": UV_BRICK,
    "solar": UV_SOLAR_PANEL,
    "canopy": UV_CANOPY_DARK,
    "white": UV_WHITE_METAL,
    "perforated": UV_PERFORATED,
    "plinth": UV_PLINTH_SOLID,
    "coping": UV_COPING_GRAY,
    "stainless": UV_STAINLESS,
    "dark": UV_DARK_TRIM,
}


# =============================================================================
# PART 1: Data-Driven 4096x4096 PBR Atlas Generator (runs in host Python)
# =============================================================================
def generate_atlas_from_spec(spec: dict[str, Any], out_dir: Path) -> None:
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw

    sz = int(spec.get("texture_resolution", 4096))
    seed = int(spec.get("seed", 2026))
    rng = np.random.default_rng(seed)
    pal = spec.get("palette", {})
    c_primary = tuple(pal.get("primary", [216, 214, 218]))
    c_rear    = tuple(pal.get("rear", [158, 152, 162]))
    c_accent  = tuple(pal.get("accent", [140, 118, 112]))
    c_roof    = tuple(pal.get("roof", [136, 90, 74]))
    c_canopy  = tuple(pal.get("canopy", [68, 60, 58]))
    gable_brick = bool(spec.get("gable_brick_base", True))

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

    def make_brick(h, w, rows, cols):
        alb = np.full((h, w, 3), (130.0, 120.0, 112.0), dtype=np.float32)
        hgt = np.full((h, w), 65.0, dtype=np.float32)
        rgh = np.full((h, w), 230.0, dtype=np.float32)
        bh, bw = h / rows, w / cols
        mh, mw = max(2, int(bh * 0.14)), max(2, int(bw * 0.055))
        gr = mnoise(h, w, [(4, 0.5), (16, 0.35), (64, 0.15)])
        for r in range(rows):
            y0, y1 = int(r * bh) + mh // 2, int((r + 1) * bh) - (mh - mh // 2)
            if y1 <= y0:
                continue
            off = 0.5 if r % 2 else 0.0
            for c in range(-1, cols + 1):
                x0, x1 = max(0, int((c + off) * bw) + mw // 2), min(w, int((c + 1 + off) * bw) - (mw - mw // 2))
                if x1 <= x0:
                    continue
                t = rng.uniform(-16.0, 16.0)
                alb[y0:y1, x0:x1, 0] = np.clip(144.0 + t + rng.uniform(-8, 10), 95, 185)
                alb[y0:y1, x0:x1, 1] = np.clip(90.0 + t * 0.72, 58, 125)
                alb[y0:y1, x0:x1, 2] = np.clip(67.0 + t * 0.58, 42, 98)
                hgt[y0:y1, x0:x1] = rng.uniform(188.0, 218.0)
                rgh[y0:y1, x0:x1] = rng.uniform(195.0, 222.0)
        for ch in range(3):
            alb[:, :, ch] += gr * 10.0
        hgt += gr * 14.0
        return np.clip(alb, 25, 240).astype(np.uint8), np.clip(rgh, 140, 245).astype(np.uint8), np.clip(hgt, 0, 255).astype(np.uint8)

    albedo = np.full((sz, sz, 3), 210, dtype=np.uint8)
    metallic = np.zeros((sz, sz), dtype=np.uint8)
    coat = np.zeros((sz, sz), dtype=np.uint8)
    roughness = np.full((sz, sz), 198, dtype=np.uint8)
    height = np.full((sz, sz), 128, dtype=np.uint8)
    emissive = np.zeros((sz, sz, 3), dtype=np.uint8)  # Pure black: CS2 native day/night _Win lighting!
    snow_remove = np.full((sz, sz), 255, dtype=np.uint8)
    mask1 = np.zeros((sz, sz), dtype=np.uint8)
    mask2 = np.zeros((sz, sz), dtype=np.uint8)

    def paint_conc(box, rgb, rval=200):
        x0, y0, x1, y1 = box
        h, w = y1 - y0, x1 - x0
        n = mnoise(h, w, [(6, 0.45), (24, 0.35), (96, 0.20)])
        base = np.empty((h, w, 3), dtype=np.float32)
        for ch in range(3):
            base[:, :, ch] = rgb[ch] + n * 7.5
        albedo[y0:y1, x0:x1] = np.clip(base, 30, 235).astype(np.uint8)
        roughness[y0:y1, x0:x1] = np.clip(rval + n * 15.0, 140, 240).astype(np.uint8)
        height[y0:y1, x0:x1] = np.clip(138.0 + n * 9.0, 0, 255).astype(np.uint8)

    # Zone 1: Numberless Embossed Gable Wall (+ optional 1F Brick Plinth)
    b1 = uv_px(0.00, 0.00, 0.25, 1.00)
    x0, y0, x1, y1 = b1
    paint_conc(b1, (c_primary[0] - 4, c_primary[1] - 4, c_primary[2] - 3), 204)
    mask1[y0:y1, x0:x1] = 180
    bot_lim = (y1 - y0) - 40
    if gable_brick:
        bh_px = int((y1 - y0) * 0.072)
        by0 = y1 - bh_px
        albedo[by0:y1, x0:x1], roughness[by0:y1, x0:x1], height[by0:y1, x0:x1] = make_brick(bh_px, x1 - x0, 26, 22)
        mask1[by0:y1, x0:x1] = 0
        albedo[by0 - 22:by0, x0:x1] = (220, 218, 220)
        height[by0 - 22:by0, x0:x1] = 228
        bot_lim = by0 - y0 - 40

    ph_img, pa_img = Image.fromarray(height[y0:y1, x0:x1], "L"), Image.fromarray(albedo[y0:y1, x0:x1], "RGB")
    dh, da = ImageDraw.Draw(ph_img), ImageDraw.Draw(pa_img)
    w1 = x1 - x0
    n_fl = 19
    fl_px = (bot_lim - 90) / n_fl
    for fi in range(n_fl):
        fy0, fy1 = int(bot_lim - (fi + 1) * fl_px), int(bot_lim - fi * fl_px)
        fh, my = fy1 - fy0, int((fy1 - fy0) * 0.08)
        for cx0, cx1 in [(int(w1 * 0.06), int(w1 * 0.28)), (int(w1 * 0.72), int(w1 * 0.94))]:
            dh.rectangle([cx0, fy0 + my, cx1, fy1 - my], outline=26, width=6)
            da.rectangle([cx0, fy0 + my, cx1, fy1 - my], outline=(168, 166, 172), width=4)
            mx, myc = (cx0 + cx1) // 2, (fy0 + fy1) // 2
            ms = int(min(cx1 - cx0, fh) * 0.14)
            dh.rectangle([mx - ms, myc - ms, mx + ms, myc + ms], outline=30, width=5)
            da.rectangle([mx - ms, myc - ms, mx + ms, myc + ms], outline=(172, 170, 176), width=3)
        for cx0, cx1 in [(int(w1 * 0.31), int(w1 * 0.42)), (int(w1 * 0.445), int(w1 * 0.555)), (int(w1 * 0.58), int(w1 * 0.69))]:
            for bi in range(3):
                by = fy0 + int(fh * (0.24 + bi * 0.25))
                dh.line([(cx0, by), (cx1, by)], fill=30, width=5)
                da.line([(cx0, by), (cx1, by)], fill=(170, 168, 174), width=3)
    height[y0:y1, x0:x1], albedo[y0:y1, x0:x1] = np.asarray(ph_img, np.uint8), np.asarray(pa_img, np.uint8)

    # Zone 2: Front Fluted Concrete
    b2 = uv_px(0.25, 0.50, 0.50, 1.00)
    x0, y0, x1, y1 = b2
    paint_conc(b2, c_primary, 198)
    mask1[y0:y1, x0:x1] = 200
    fh2, fa2 = Image.fromarray(height[y0:y1, x0:x1], "L"), Image.fromarray(albedo[y0:y1, x0:x1], "RGB")
    dh2, da2 = ImageDraw.Draw(fh2), ImageDraw.Draw(fa2)
    w2, h2 = x1 - x0, y1 - y0
    for b in range(4):
        bt, bb = b * (h2 // 4), (b + 1) * (h2 // 4)
        for dx in range(20, w2 - 20, 40):
            dh2.line([(dx, bt + 14), (dx + 22, bt + 14)], fill=48, width=5)
            da2.line([(dx, bt + 14), (dx + 22, bt + 14)], fill=(max(30, c_primary[0] - 30), max(30, c_primary[1] - 30), max(30, c_primary[2] - 28)), width=3)
        for gx in range(32, w2 - 32, 28):
            dh2.line([(gx, bt + 42), (gx, bb - 22)], fill=62, width=5)
            da2.line([(gx, bt + 42), (gx, bb - 22)], fill=(max(30, c_primary[0] - 16), max(30, c_primary[1] - 16), max(30, c_primary[2] - 14)), width=3)
    height[y0:y1, x0:x1], albedo[y0:y1, x0:x1] = np.asarray(fh2, np.uint8), np.asarray(fa2, np.uint8)

    # Zone 3: Accent Fluted Concrete
    b3 = uv_px(0.25, 0.00, 0.50, 0.50)
    x0, y0, x1, y1 = b3
    paint_conc(b3, c_accent, 202)
    mask2[y0:y1, x0:x1] = 200
    fh3, fa3 = Image.fromarray(height[y0:y1, x0:x1], "L"), Image.fromarray(albedo[y0:y1, x0:x1], "RGB")
    dh3, da3 = ImageDraw.Draw(fh3), ImageDraw.Draw(fa3)
    w3, h3 = x1 - x0, y1 - y0
    for b in range(4):
        bt, bb = b * (h3 // 4), (b + 1) * (h3 // 4)
        dh3.line([(0, bt + 10), (w3, bt + 10)], fill=45, width=6)
        for gx in range(28, w3 - 28, 28):
            dh3.line([(gx, bt + 32), (gx, bb - 18)], fill=62, width=5)
            da3.line([(gx, bt + 32), (gx, bb - 18)], fill=(max(30, c_accent[0] - 16), max(30, c_accent[1] - 14), max(30, c_accent[2] - 14)), width=3)
    height[y0:y1, x0:x1], albedo[y0:y1, x0:x1] = np.asarray(fh3, np.uint8), np.asarray(fa3, np.uint8)

    # Zone 4: Rear Mid-Tone Concrete
    b4 = uv_px(0.50, 0.50, 0.75, 1.00)
    paint_conc(b4, c_rear, 204)
    mask1[b4[1]:b4[3], b4[0]:b4[2]] = 140

    # Zone 5: Terracotta Standing-Seam Pitched Roof
    b5 = uv_px(0.50, 0.00, 0.75, 0.50)
    x0, y0, x1, y1 = b5
    h5, w5 = y1 - y0, x1 - x0
    n5 = mnoise(h5, w5, [(8, 0.4), (32, 0.35), (128, 0.25)])
    rrgb = np.empty((h5, w5, 3), dtype=np.float32)
    for ch in range(3):
        rrgb[:, :, ch] = c_roof[ch] + n5 * 9.0
    rh = np.full((h5, w5), 118.0, dtype=np.float32) + n5 * 6.0
    for sx in range(0, w5, 32):
        rh[:, sx:min(w5, sx + 6)] = 215.0
        rrgb[:, sx:min(w5, sx + 4)] *= 1.07
    albedo[y0:y1, x0:x1] = np.clip(rrgb, 35, 225).astype(np.uint8)
    height[y0:y1, x0:x1] = np.clip(rh, 0, 255).astype(np.uint8)
    metallic[y0:y1, x0:x1], coat[y0:y1, x0:x1], roughness[y0:y1, x0:x1], snow_remove[y0:y1, x0:x1] = 58, 40, 148, 0

    # Zone 6: Red-Brown Brick
    b6 = uv_px(0.75, 0.75, 1.00, 1.00)
    x0, y0, x1, y1 = b6
    albedo[y0:y1, x0:x1], roughness[y0:y1, x0:x1], height[y0:y1, x0:x1] = make_brick(y1 - y0, x1 - x0, 24, 14)

    # Zone 7: Solar Panel Array
    b7 = uv_px(0.75, 0.625, 0.875, 0.75)
    x0, y0, x1, y1 = b7
    w7, h7 = x1 - x0, y1 - y0
    sa, sh = Image.new("RGB", (w7, h7), (34, 48, 72)), Image.new("L", (w7, h7), 145)
    dsa, dsh = ImageDraw.Draw(sa), ImageDraw.Draw(sh)
    for r in range(4):
        for c in range(6):
            px0, py0, px1, py1 = int(c * w7 / 6), int(r * h7 / 4), int((c + 1) * w7 / 6), int((r + 1) * h7 / 4)
            dsa.rectangle([px0, py0, px1, py1], fill=(32, 46, 70), outline=(182, 188, 196), width=4)
            dsh.rectangle([px0, py0, px1, py1], fill=130, outline=220, width=4)
    albedo[y0:y1, x0:x1], height[y0:y1, x0:x1] = np.asarray(sa, np.uint8), np.asarray(sh, np.uint8)
    metallic[y0:y1, x0:x1], coat[y0:y1, x0:x1], roughness[y0:y1, x0:x1] = 120, 200, 42

    # Zone 8..16: Canopy, White Metal, Perforated AC Cage, AC Unit, Plinth, Coping, Stainless, Dark Trim
    b8 = uv_px(0.875, 0.625, 1.00, 0.75)
    paint_conc(b8, c_canopy, 112)
    metallic[b8[1]:b8[3], b8[0]:b8[2]], snow_remove[b8[1]:b8[3], b8[0]:b8[2]] = 145, 0

    b9 = uv_px(0.75, 0.50, 0.875, 0.625)
    paint_conc(b9, (220, 222, 226), 88)
    metallic[b9[1]:b9[3], b9[0]:b9[2]], coat[b9[1]:b9[3], b9[0]:b9[2]] = 95, 110

    b10 = uv_px(0.875, 0.50, 1.00, 0.625)
    x0, y0, x1, y1 = b10
    w10, h10 = x1 - x0, y1 - y0
    pa, ph, pr = Image.new("RGB", (w10, h10), (218, 220, 224)), Image.new("L", (w10, h10), 210), Image.new("L", (w10, h10), 105)
    dpa, dph, dpr = ImageDraw.Draw(pa), ImageDraw.Draw(ph), ImageDraw.Draw(pr)
    dpa.rectangle([0, 0, w10 - 1, h10 - 1], outline=(192, 195, 200), width=16)
    for ri, py in enumerate(range(28, h10 - 24, 24)):
        off = 12 if ri % 2 else 0
        for px in range(28 + off, w10 - 24, 24):
            dpa.ellipse([px - 6, py - 6, px + 6, py + 6], fill=(42, 46, 52))
            dph.ellipse([px - 6, py - 6, px + 6, py + 6], fill=28)
            dpr.ellipse([px - 6, py - 6, px + 6, py + 6], fill=235)
    albedo[y0:y1, x0:x1], height[y0:y1, x0:x1], roughness[y0:y1, x0:x1] = np.asarray(pa, np.uint8), np.asarray(ph, np.uint8), np.asarray(pr, np.uint8)
    metallic[y0:y1, x0:x1] = 135

    b11 = uv_px(0.75, 0.375, 0.875, 0.50)
    x0, y0, x1, y1 = b11
    w11, h11 = x1 - x0, y1 - y0
    aca, ach = Image.new("RGB", (w11, h11), (212, 210, 204)), Image.new("L", (w11, h11), 180)
    daca, dach = ImageDraw.Draw(aca), ImageDraw.Draw(ach)
    fcx, fcy, fr = int(w11 * 0.38), int(h11 * 0.52), int(min(w11, h11) * 0.34)
    daca.ellipse([fcx - fr, fcy - fr, fcx + fr, fcy + fr], fill=(38, 42, 46), outline=(145, 145, 145), width=6)
    dach.ellipse([fcx - fr, fcy - fr, fcx + fr, fcy + fr], fill=40, outline=210, width=6)
    albedo[y0:y1, x0:x1], height[y0:y1, x0:x1] = np.asarray(aca, np.uint8), np.asarray(ach, np.uint8)
    metallic[y0:y1, x0:x1], roughness[y0:y1, x0:x1] = 110, 128

    b12 = uv_px(0.875, 0.375, 1.00, 0.50)
    paint_conc(b12, (98, 96, 102), 222)

    b14 = uv_px(0.875, 0.25, 1.00, 0.375)
    paint_conc(b14, (192, 193, 198), 175)
    snow_remove[b14[1]:b14[3], b14[0]:b14[2]] = 0

    b15 = uv_px(0.75, 0.125, 0.875, 0.25)
    paint_conc(b15, (196, 200, 206), 64)
    metallic[b15[1]:b15[3], b15[0]:b15[2]] = 232

    b16a = uv_px(0.875, 0.125, 1.00, 0.25)
    albedo[b16a[1]:b16a[3], b16a[0]:b16a[2]] = (54, 56, 62)
    metallic[b16a[1]:b16a[3], b16a[0]:b16a[2]], roughness[b16a[1]:b16a[3], b16a[0]:b16a[2]] = 175, 108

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


# =============================================================================
# PART 2: Data-Driven Blender 5.2 3D Building Generator (runs inside Blender)
# =============================================================================
def build_blend_from_spec(spec_path: Path, blend_out: Path) -> None:
    import bmesh
    import bpy
    from mathutils import Matrix, Vector

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    asset_name = spec["asset_name"]
    rng = random.Random(int(spec.get("seed", 2026)))

    z_found = float(spec.get("z_foundation", -2.0))
    z_plinth = float(spec.get("z_plinth", 0.9))
    h_1f = float(spec.get("h_1f", 2.85))
    fl_h = float(spec.get("floor_h", 2.75))

    def fl_z(i: int) -> tuple[float, float]:
        if i == 0:
            return z_plinth, z_plinth + h_1f
        z0 = z_plinth + h_1f + (i - 1) * fl_h
        return z0, z0 + fl_h

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bm_m = bmesh.new(); uv_m = bm_m.loops.layers.uv.new("UVMap")
    bm_w = bmesh.new(); uv_w = bm_w.loops.layers.uv.new("UVMap")
    bm_g = bmesh.new(); uv_g = bm_g.loops.layers.uv.new("UVMap")
    bm_l1 = bmesh.new(); uv_l1 = bm_l1.loops.layers.uv.new("UVMap")
    bm_l2 = bmesh.new(); uv_l2 = bm_l2.loops.layers.uv.new("UVMap")

    def add_quad(bm, uvl, p0, p1, p2, p3, uv_r, xf=None):
        if xf is not None:
            p0, p1, p2, p3 = xf @ p0, xf @ p1, xf @ p2, xf @ p3
        u0, v0, u1, v1 = uv_r
        vs = [bm.verts.new(p) for p in (p0, p1, p2, p3)]
        try:
            f = bm.faces.new(vs)
        except ValueError:
            return
        for lp, uv in zip(f.loops, [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]):
            lp[uvl].uv = uv

    def add_tri(bm, uvl, p0, p1, p2, uv0, uv1, uv2, xf=None):
        if xf is not None:
            p0, p1, p2 = xf @ p0, xf @ p1, xf @ p2
        vs = [bm.verts.new(p) for p in (p0, p1, p2)]
        try:
            f = bm.faces.new(vs)
        except ValueError:
            return
        for lp, uv in zip(f.loops, (uv0, uv1, uv2)):
            lp[uvl].uv = uv

    def add_box(bm, uvl, x0, x1, y0, y1, z0, z1, uv_r, fuv=None, skip=None, xf=None):
        sk, fm = skip or set(), fuv or {}
        v000, v100, v110, v010 = Vector((x0, y0, z0)), Vector((x1, y0, z0)), Vector((x1, y1, z0)), Vector((x0, y1, z0))
        v001, v101, v111, v011 = Vector((x0, y0, z1)), Vector((x1, y0, z1)), Vector((x1, y1, z1)), Vector((x0, y1, z1))
        if "front" not in sk:  add_quad(bm, uvl, v000, v100, v101, v001, fm.get("front", uv_r), xf)
        if "back" not in sk:   add_quad(bm, uvl, v110, v010, v011, v111, fm.get("back", uv_r), xf)
        if "left" not in sk:   add_quad(bm, uvl, v010, v000, v001, v011, fm.get("left", uv_r), xf)
        if "right" not in sk:  add_quad(bm, uvl, v100, v110, v111, v101, fm.get("right", uv_r), xf)
        if "top" not in sk:    add_quad(bm, uvl, v001, v101, v111, v011, fm.get("top", uv_r), xf)
        if "bottom" not in sk: add_quad(bm, uvl, v010, v110, v100, v000, fm.get("bottom", uv_r), xf)

    def add_recessed_win(wy, sign, x0, x1, z0, z1, wx0, wx1, wz0, wz1, rec, wuv, px, pz, seed, xf):
        def wq(a0, a1, b0, b1):
            if a1 <= a0 + 1e-4 or b1 <= b0 + 1e-4:
                return
            if sign < 0:
                add_quad(bm_m, uv_m, Vector((a0, wy, b0)), Vector((a1, wy, b0)), Vector((a1, wy, b1)), Vector((a0, wy, b1)), wuv, xf)
            else:
                add_quad(bm_m, uv_m, Vector((a1, wy, b0)), Vector((a0, wy, b0)), Vector((a0, wy, b1)), Vector((a1, wy, b1)), wuv, xf)
        wq(x0, x1, z0, wz0); wq(x0, x1, wz1, z1); wq(x0, wx0, wz0, wz1); wq(wx1, x1, wz0, wz1)
        iny = wy - sign * rec
        ya, yb = min(wy, iny), max(wy, iny)
        add_box(bm_m, uv_m, wx0, wx1, ya, yb, wz0, wz0 + 0.05, wuv, skip={"bottom"}, xf=xf)
        add_box(bm_m, uv_m, wx0, wx1, ya, yb, wz1 - 0.05, wz1, wuv, skip={"top"}, xf=xf)
        add_box(bm_m, uv_m, wx0, wx0 + 0.05, ya, yb, wz0 + 0.05, wz1 - 0.05, wuv, skip={"left", "top", "bottom"}, xf=xf)
        add_box(bm_m, uv_m, wx1 - 0.05, wx1, ya, yb, wz0 + 0.05, wz1 - 0.05, wuv, skip={"right", "top", "bottom"}, xf=xf)
        f0, f1 = min(iny, iny + sign * 0.05), max(iny, iny + sign * 0.05)
        add_box(bm_m, uv_m, wx0 + 0.05, wx1 - 0.05, f0, f1, wz0 + 0.05, wz0 + 0.10, UV_WHITE_METAL, xf=xf)
        add_box(bm_m, uv_m, wx0 + 0.05, wx1 - 0.05, f0, f1, wz1 - 0.10, wz1 - 0.05, UV_WHITE_METAL, xf=xf)
        for i in range(1, px):
            mx = wx0 + 0.05 + (wx1 - wx0 - 0.10) * (i / px)
            add_box(bm_m, uv_m, mx - 0.025, mx + 0.025, f0, f1, wz0 + 0.10, wz1 - 0.10, UV_WHITE_METAL, xf=xf)
        for j in range(1, pz):
            mz = wz0 + 0.05 + (wz1 - wz0 - 0.10) * (j / pz)
            add_box(bm_m, uv_m, wx0 + 0.05, wx1 - 0.05, f0, f1, mz - 0.022, mz + 0.022, UV_WHITE_METAL, xf=xf)
        gy = iny + sign * 0.015
        rc, rr = seed % 5, (seed // 5) % 5
        ruv = (rc * 0.2 + 0.01, rr * 0.2 + 0.01, (rc + 1) * 0.2 - 0.01, (rr + 1) * 0.2 - 0.01)
        if sign < 0:
            add_quad(bm_w, uv_w, Vector((wx0 + 0.05, gy, wz0 + 0.05)), Vector((wx1 - 0.05, gy, wz0 + 0.05)), Vector((wx1 - 0.05, gy, wz1 - 0.05)), Vector((wx0 + 0.05, gy, wz1 - 0.05)), ruv, xf)
        else:
            add_quad(bm_w, uv_w, Vector((wx1 - 0.05, gy, wz0 + 0.05)), Vector((wx0 + 0.05, gy, wz0 + 0.05)), Vector((wx0 + 0.05, gy, wz1 - 0.05)), Vector((wx1 - 0.05, gy, wz1 - 0.05)), ruv, xf)

    def add_rail_and_ac(wy, sign, x0, x1, zb, n_pk, is_1f, ac_x, xf):
        ry = wy + sign * 0.09
        add_box(bm_m, uv_m, x0, x1, ry - 0.02, ry + 0.02, zb + 1.02, zb + 1.06, UV_WHITE_METAL, xf=xf)
        add_box(bm_m, uv_m, x0, x1, ry - 0.02, ry + 0.02, zb + 0.90, zb + 0.93, UV_WHITE_METAL, xf=xf)
        add_box(bm_m, uv_m, x0, x1, ry - 0.02, ry + 0.02, zb + 0.04, zb + 0.075, UV_WHITE_METAL, xf=xf)
        if is_1f:
            py = ry - sign * 0.02
            add_box(bm_m, uv_m, x0 + 0.04, x1 - 0.04, py - 0.012, py + 0.012, zb + 0.06, zb + 0.90, UV_PERFORATED, xf=xf)
        else:
            for pi in range(n_pk):
                px = x0 + (x1 - x0) * ((pi + 0.5) / n_pk)
                add_box(bm_m, uv_m, px - 0.014, px + 0.014, ry - 0.012, ry + 0.012, zb + 0.075, zb + 1.02, UV_WHITE_METAL, skip={"top", "bottom"}, xf=xf)
        if ac_x is not None:
            yo = wy + sign * 0.54
            ya, yb = min(wy, yo), max(wy, yo)
            fa, fb = (yo, yo + 0.035) if sign < 0 else (yo - 0.035, yo)
            add_box(bm_m, uv_m, ac_x - 0.46, ac_x + 0.46, ya, yb, zb - 0.05, zb, UV_WHITE_METAL, xf=xf)
            add_box(bm_m, uv_m, ac_x - 0.46, ac_x + 0.46, fa, fb, zb, zb + 0.56, UV_PERFORATED, xf=xf)
            add_box(bm_m, uv_m, ac_x - 0.46, ac_x - 0.425, ya, yb, zb, zb + 0.56, UV_PERFORATED, xf=xf)
            add_box(bm_m, uv_m, ac_x + 0.425, ac_x + 0.46, ya, yb, zb, zb + 0.56, UV_PERFORATED, xf=xf)
            if rng.random() < 0.65:
                acy0 = yo + 0.08 if sign < 0 else yo - 0.42
                fkey = "front" if sign < 0 else "back"
                add_box(bm_m, uv_m, ac_x - 0.36, ac_x + 0.36, acy0, acy0 + 0.34, zb + 0.01, zb + 0.60, UV_WHITE_METAL, fuv={fkey: UV_AC_FRONT}, xf=xf)

    # =========================================================================
    # Build each Wing defined in spec["wings"]
    # =========================================================================
    for w_idx, w in enumerate(spec["wings"]):
        x0, x1 = float(w["x0"]), float(w["x1"])
        y0, y1 = float(w["y0"]), float(w["y1"])
        n_fl = int(w["floors"])
        units = int(w.get("units", 2))
        rot_deg = float(w.get("rot_deg", 0.0))
        xf = Matrix.Rotation(math.radians(rot_deg), 4, "Z")
        z_top = fl_z(n_fl - 1)[1]
        front_style = w.get("front_style", "balcony")  # balcony | corridor | solid
        rear_style = w.get("rear_style", "staircase")  # staircase | corridor | balcony | solid
        front_uv = UV_BY_NAME.get(w.get("front_mat", "front"), UV_FRONT_FLUTE)
        rear_uv = UV_BY_NAME.get(w.get("rear_mat", "rear"), UV_REAR_MID)

        # Foundation & Plinth
        add_box(bm_m, uv_m, x0, x1, y0, y1, z_found, z_plinth, UV_PLINTH_SOLID, xf=xf)

        # Unit facades (Front -Y and Rear +Y)
        uw = (x1 - x0) / max(1, units)
        for ui in range(units):
            ux0, ux1 = x0 + ui * uw, x0 + (ui + 1) * uw
            sp = ux0 + uw * 0.54
            for fl in range(n_fl):
                za, zb = fl_z(fl)
                is_1f = (fl == 0)
                if front_style == "balcony":
                    add_recessed_win(y0, -1.0, ux0, sp, za, zb, ux0 + 0.45, sp - 0.22, za + 0.28, zb - 0.34, 0.22, front_uv, 3, 1, w_idx * 97 + ui * 31 + fl * 5, xf)
                    add_recessed_win(y0, -1.0, sp, ux1, za, zb, sp + 0.22, ux1 - 0.45, za + 0.28, zb - 0.34, 0.22, front_uv, 2, 1, w_idx * 97 + ui * 37 + fl * 7, xf)
                    add_rail_and_ac(y0, -1.0, ux0 + 0.42, sp - 0.20, za + 0.26, 6, is_1f, None, xf)
                    add_rail_and_ac(y0, -1.0, sp + 0.20, ux1 - 0.42, za + 0.26, 5, is_1f, sp + 0.78, xf)
                elif front_style == "corridor":
                    add_recessed_win(y0, -1.0, ux0, ux1, za, zb, ux0 + 0.30, ux1 - 0.30, za + 1.25, zb - 0.38, 0.16, front_uv, 4, 1, w_idx * 83 + ui * 29 + fl * 3, xf)

                if rear_style == "corridor":
                    add_recessed_win(y1, +1.0, ux0, ux1, za, zb, ux0 + 0.30, ux1 - 0.30, za + 1.25, zb - 0.38, 0.16, rear_uv, 4, 1, w_idx * 71 + ui * 41 + fl * 3, xf)
                elif rear_style == "staircase":
                    add_recessed_win(y1, +1.0, ux0, sp, za, zb, ux0 + 0.55, sp - 0.45, za + 0.30, zb - 0.38, 0.18, rear_uv, 2, 1, w_idx * 71 + ui * 43 + fl * 5, xf)
                    add_rail_and_ac(y1, +1.0, ux0 + 0.50, sp - 0.40, za + 0.28, 4, is_1f, None, xf)
                    add_recessed_win(y1, +1.0, sp, ux1, za, zb, sp + 0.45, ux1 - 0.55, za + 1.12, zb - 0.42, 0.16, rear_uv, 2, 1, w_idx * 71 + ui * 47 + fl * 7, xf)
                elif rear_style == "balcony":
                    add_recessed_win(y1, +1.0, ux0, sp, za, zb, ux0 + 0.45, sp - 0.22, za + 0.28, zb - 0.34, 0.22, rear_uv, 3, 1, w_idx * 71 + ui * 31 + fl * 5, xf)
                    add_recessed_win(y1, +1.0, sp, ux1, za, zb, sp + 0.22, ux1 - 0.45, za + 0.28, zb - 0.34, 0.22, rear_uv, 2, 1, w_idx * 71 + ui * 37 + fl * 7, xf)
                    add_rail_and_ac(y1, +1.0, ux0 + 0.42, sp - 0.20, za + 0.26, 6, is_1f, None, xf)
                    add_rail_and_ac(y1, +1.0, sp + 0.20, ux1 - 0.42, za + 0.26, 5, is_1f, sp + 0.78, xf)

        # Left & Right End Walls (Gable or Flush)
        l_mat = UV_BY_NAME.get(w.get("left_mat", "gable"), UV_GABLE_FULL)
        r_mat = UV_BY_NAME.get(w.get("right_mat", "gable"), UV_GABLE_FULL)
        if w.get("left_wall", True):
            add_quad(bm_m, uv_m, Vector((x0, y1, 0.0)), Vector((x0, y0, 0.0)), Vector((x0, y0, z_top + 0.3)), Vector((x0, y1, z_top + 0.3)), l_mat, xf)
            if l_mat == UV_GABLE_FULL and spec.get("gable_brick_base", True):
                add_box(bm_m, uv_m, x0 - 0.10, x0, y0 - 0.04, y1 + 0.04, z_plinth + h_1f, z_plinth + h_1f + 0.20, UV_COPING_GRAY, xf=xf)
        if w.get("right_wall", True):
            add_quad(bm_m, uv_m, Vector((x1, y0, 0.0)), Vector((x1, y1, 0.0)), Vector((x1, y1, z_top + 0.3)), Vector((x1, y0, z_top + 0.3)), r_mat, xf)
            if r_mat == UV_GABLE_FULL and spec.get("gable_brick_base", True):
                add_box(bm_m, uv_m, x1, x1 + 0.10, y0 - 0.04, y1 + 0.04, z_plinth + h_1f, z_plinth + h_1f + 0.20, UV_COPING_GRAY, xf=xf)

        # Pitched Terracotta Roof + optional Solar Panel Array
        rh = float(w.get("ridge_h", 2.2))
        ze, zp = z_top + 0.30, z_top + rh
        ym = (y0 + y1) * 0.5
        add_box(bm_m, uv_m, x0, x1, y0 - 0.14, y0 + 0.14, z_top - 0.05, z_top + 0.48, UV_COPING_GRAY, xf=xf)
        add_box(bm_m, uv_m, x0, x1, y1 - 0.14, y1 + 0.14, z_top - 0.05, z_top + 0.48, UV_COPING_GRAY, xf=xf)
        p_fl, p_fr, p_rl, p_rr, p_bl, p_br = Vector((x0, y0, ze)), Vector((x1, y0, ze)), Vector((x0, ym, zp)), Vector((x1, ym, zp)), Vector((x0, y1, ze)), Vector((x1, y1, ze))
        add_quad(bm_m, uv_m, p_fl, p_fr, p_rr, p_rl, UV_ROOF_TERRA, xf)
        add_quad(bm_m, uv_m, p_br, p_bl, p_rl, p_rr, UV_ROOF_TERRA, xf)
        u0, v0, u1, v1 = UV_FRONT_FLUTE
        add_tri(bm_m, uv_m, p_bl, p_fl, p_rl, (u0, v0), (u1, v0), ((u0 + u1) * 0.5, v1), xf)
        add_tri(bm_m, uv_m, p_fr, p_br, p_rr, (u0, v0), (u1, v0), ((u0 + u1) * 0.5, v1), xf)
        if w.get("solar", False):
            add_quad(bm_m, uv_m, Vector((x0 + 1.4, y0 + 0.65, ze + 0.26)), Vector((x1 - 1.4, y0 + 0.65, ze + 0.26)), Vector((x1 - 1.4, ym - 0.45, zp - 0.06)), Vector((x0 + 1.4, ym - 0.45, zp - 0.06)), UV_SOLAR_PANEL, xf)

        # Custom LOD1 & LOD2 wing volumes
        fuv_lod = {"front": front_uv, "back": rear_uv, "left": l_mat, "right": r_mat, "top": UV_ROOF_TERRA, "bottom": UV_PLINTH_SOLID}
        add_box(bm_l1, uv_l1, x0, x1, y0, y1, z_found, z_top + 0.4, front_uv, fuv=fuv_lod, xf=xf)
        add_box(bm_l2, uv_l2, x0, x1, y0, y1, z_found, z_top + 0.4, front_uv, fuv=fuv_lod, xf=xf)

    # =========================================================================
    # Build Staircase/Elevator Core Towers & Entrances defined in spec["cores"]
    # =========================================================================
    for c_idx, c in enumerate(spec.get("cores", [])):
        cx, cy = float(c["x"]), float(c["y"])
        cw, cd = float(c.get("w", 2.4)), float(c.get("d", 1.2))
        n_fl = int(c["floors"])
        sign = float(c.get("facing_y", 1.0))  # +1 rear, -1 front
        z_top = fl_z(n_fl - 1)[1]
        c_uv = UV_BY_NAME.get(c.get("mat", "accent"), UV_ACCENT_FLUTE)

        # Core shaft + rooftop stepped penthouse
        y_a, y_b = (cy, cy + cd) if sign > 0 else (cy - cd, cy)
        add_box(bm_m, uv_m, cx - cw * 0.5, cx + cw * 0.5, y_a, y_b, z_found, z_top, c_uv)
        # Stairwell windows on outer face
        wy = y_b if sign > 0 else y_a
        for fl in range(1, n_fl):
            za, zb = fl_z(fl)
            add_recessed_win(wy, sign, cx - cw * 0.5, cx + cw * 0.5, za, zb, cx - cw * 0.34, cx + cw * 0.34, za + 0.35, zb - 0.35, 0.14, c_uv, 2, 2, 500 + c_idx * 50 + fl, Matrix.Identity(4))

        # 3-tier stepped cornice penthouse tower
        ph_h = float(c.get("penthouse_h", 3.6))
        py0, py1 = (cy - 3.0, y_b + 0.1) if sign > 0 else (y_a - 0.1, cy + 3.0)
        add_box(bm_m, uv_m, cx - cw * 0.54, cx + cw * 0.54, py0, py1, z_top, z_top + ph_h, c_uv)
        for ti, (exp, th) in enumerate([(0.05, 0.34), (0.11, 0.34), (0.17, 0.38)]):
            tz = z_top + ph_h + ti * 0.35
            add_box(bm_m, uv_m, cx - cw * 0.54 - exp, cx + cw * 0.54 + exp, py0 - exp, py1 + exp, tz, tz + th, c_uv, fuv={"top": UV_COPING_GRAY})

        # 1F Entrance Canopy + Brick Piers + Transparent _Gls Lobby Door (NO building number!)
        cy_out = wy + sign * 2.0
        ca, cb = min(wy, cy_out), max(wy, cy_out)
        add_box(bm_m, uv_m, cx - 2.1, cx + 2.1, ca, cb, 3.10, 3.72, UV_CANOPY_DARK)
        pier_y0, pier_y1 = (cy_out - 0.55, cy_out) if sign > 0 else (cy_out, cy_out + 0.55)
        add_box(bm_m, uv_m, cx - 2.0, cx - 1.45, pier_y0, pier_y1, z_found, 3.10, UV_BRICK)
        add_box(bm_m, uv_m, cx + 1.45, cx + 2.0, pier_y0, pier_y1, z_found, 3.10, UV_BRICK)
        gy_door = wy + sign * 0.04
        if sign > 0:
            add_quad(bm_g, uv_g, Vector((cx + 1.1, gy_door, 0.2)), Vector((cx - 1.1, gy_door, 0.2)), Vector((cx - 1.1, gy_door, 2.95)), Vector((cx + 1.1, gy_door, 2.95)), (0.05, 0.05, 0.95, 0.95))
        else:
            add_quad(bm_g, uv_g, Vector((cx - 1.1, gy_door, 0.2)), Vector((cx + 1.1, gy_door, 0.2)), Vector((cx + 1.1, gy_door, 2.95)), Vector((cx - 1.1, gy_door, 2.95)), (0.05, 0.05, 0.95, 0.95))

        add_box(bm_l1, uv_l1, cx - cw * 0.54, cx + cw * 0.54, py0, py1, z_found, z_top + ph_h + 1.0, c_uv)
        add_box(bm_l1, uv_l1, cx - 2.1, cx + 2.1, ca, cb, 0.0, 3.72, UV_CANOPY_DARK)
        add_box(bm_l2, uv_l2, cx - cw * 0.54, cx + cw * 0.54, py0, py1, z_found, z_top + ph_h + 1.0, c_uv)

    def finalize(bm, name, main_mat=False):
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
    finalize(bm_l1, f"{asset_name}_LOD1")
    finalize(bm_l2, f"{asset_name}_LOD2")

    blend_out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_out))


if __name__ == "__main__":
    # Direct CLI entry:
    #   python tools/cs2_apt_kit.py atlas <spec.json> <textures_dir>
    #   blender --background --python tools/cs2_apt_kit.py -- build <spec.json> <blend_out>
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if len(argv) >= 3 and argv[0] == "atlas":
        generate_atlas_from_spec(json.loads(Path(argv[1]).read_text(encoding="utf-8")), Path(argv[2]))
    elif len(argv) >= 3 and argv[0] == "build":
        build_blend_from_spec(Path(argv[1]), Path(argv[2]))
    else:
        print("Usage: cs2_apt_kit.py [atlas|build] <spec.json> <out_path>", file=sys.stderr)
        raise SystemExit(1)
