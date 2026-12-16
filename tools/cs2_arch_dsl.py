#!/usr/bin/env python3
"""
CS2 고밀도 하이엔드/현대 아파트용 선언형 3D 건축 DSL 엔진 (tools/cs2_arch_dsl.py).

균일 그리드(와플형) 대신, 6면 정사영과 벽체 좌표(*_geom.json)에서 읽어낸
실제 비대칭 평면·비반복 입면 리듬·4면 다크 브론즈 창틀·3D 루버 퍼걸러·
스카이라운지·2동 연결 스카이브리지·옥상정원(_Gra)을 컴팩트한 spec.json 만으로
100% 재현합니다. (carbon 등 중급 모델에서도 버그 없이 최고 퀄리티 구현!)

CLI:
  # 1) 4K 12-Zone PBR 소스 레이어 생성 (System Python)
  python tools/cs2_arch_dsl.py atlas <spec.json> <out_tex_dir>

  # 2) Blender 5.2 정밀 3D 메쉬 + 커스텀 LOD1/LOD2 생성 (Blender --background)
  blender --background --python-exit-code 1 --python tools/cs2_arch_dsl.py -- build <spec.json> <out_blend>
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

# =============================================================================
# 12-Zone 4K PBR Atlas UV Layout (24px mipmap guard, shared between atlas & build)
# =============================================================================
_PAD = 24.0 / 4096.0


def _iuv(u0: float, v0: float, u1: float, v1: float) -> tuple[float, float, float, float]:
    return (u0 + _PAD, v0 + _PAD, u1 - _PAD, v1 - _PAD)


UV_ZONES = {
    "ivory":        (0.0000, 0.5000, 0.3750, 1.0000),
    "podium":       (0.0000, 0.0000, 0.3750, 0.5000),
    "dark_core":    (0.3750, 0.5000, 0.6250, 1.0000),
    "gable_ivory":  (0.3750, 0.0000, 0.6250, 0.5000),
    "slate_louver": (0.6250, 0.7500, 0.8125, 1.0000),
    "bronze_frame": (0.8125, 0.7500, 1.0000, 1.0000),
    "spandrel":     (0.6250, 0.5000, 0.8125, 0.7500),
    "champagne":    (0.8125, 0.5000, 1.0000, 0.7500),
    "roof_paver":   (0.6250, 0.2500, 0.8125, 0.5000),
    "solar":        (0.8125, 0.2500, 1.0000, 0.5000),
    "silver_vent":  (0.6250, 0.0000, 0.8125, 0.2500),
    "shadow_base":  (0.8125, 0.0000, 1.0000, 0.2500),
}

UV_MAP = {
    k: ((0.8160, 0.2540, 0.9960, 0.4960) if k == "solar" else _iuv(*v))
    for k, v in UV_ZONES.items()
}

# World-space tile size (W_M, H_M, PERIOD_W_M, PERIOD_H_M) for undistorted planar UV projection
PLANAR_UV_SPECS = {
    UV_MAP["ivory"]:        (24.0, 30.0, 2.40, 3.00),
    UV_MAP["podium"]:       (24.0, 30.0, 2.40, 3.00),
    UV_MAP["dark_core"]:    (24.0, 30.0, 2.40, 3.00),
    UV_MAP["gable_ivory"]:  (24.0, 30.0, 2.40, 3.00),
    UV_MAP["slate_louver"]: (12.0, 15.0, 1.20, 1.50),
    UV_MAP["bronze_frame"]: (12.0, 15.0, 1.20, 1.50),
    UV_MAP["spandrel"]:     (12.0, 15.0, 1.20, 1.50),
    UV_MAP["champagne"]:    (12.0, 15.0, 1.20, 1.50),
    UV_MAP["roof_paver"]:   (12.0, 15.0, 1.20, 1.20),
    UV_MAP["silver_vent"]:  (12.0, 15.0, 1.20, 1.50),
    UV_MAP["shadow_base"]:  (12.0, 15.0, 1.20, 1.50),
}

DEFAULT_PALETTE = {
    "ivory":        [220, 217, 211],
    "podium":       [64,  59,  57],
    "dark_core":    [82,  74,  78],
    "gable_ivory":  [202, 199, 193],
    "slate_louver": [106, 114, 122],
    "bronze_frame": [50,  47,  46],
    "spandrel":     [112, 110, 114],
    "champagne":    [152, 140, 138],
    "roof_paver":   [182, 178, 170],
    "silver_vent":  [206, 208, 212],
    "shadow_base":  [42,  40,  41],
}


# =============================================================================
# MODE 1: 4K 12-Zone PBR Atlas Generator (System Python)
# =============================================================================
def generate_atlas(spec_path: Path, out_dir: Path) -> None:
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    sz = int(spec.get("texture_resolution", 4096))
    pal = {**DEFAULT_PALETTE, **spec.get("palette", {})}
    seed = int(spec.get("atlas_seed", 202604))
    rng = np.random.default_rng(seed)

    def uv_px(u0: float, v0: float, u1: float, v1: float) -> tuple[int, int, int, int]:
        return int(round(u0 * sz)), int(round((1.0 - v1) * sz)), int(round(u1 * sz)), int(round((1.0 - v0) * sz))

    def periodic_grain(gseed: int, gh: int = 160, gw: int = 160) -> np.ndarray:
        grng = np.random.default_rng(gseed)
        g1 = grng.uniform(-1.0, 1.0, size=(gh, gw)).astype(np.float32)
        g_pad = np.pad(g1, 8, mode="wrap")
        g2 = cv2.GaussianBlur(g_pad, (5, 5), 0.9)[8:-8, 8:-8]
        g2 -= float(np.mean(g2))
        return np.clip(g2 / max(2.2 * float(np.std(g2)), 1e-5), -1.0, 1.0)

    albedo = np.full((sz, sz, 3), 210, dtype=np.uint8)
    metallic = np.zeros((sz, sz), dtype=np.uint8)
    coat = np.zeros((sz, sz), dtype=np.uint8)
    roughness = np.full((sz, sz), 180, dtype=np.uint8)
    height = np.full((sz, sz), 160, dtype=np.uint8)
    emissive = np.zeros((sz, sz, 3), dtype=np.uint8)  # Pure black (CS2 native _Win night lighting!)
    snow_remove = np.full((sz, sz), 255, dtype=np.uint8)
    mask1 = np.zeros((sz, sz), dtype=np.uint8)
    mask2 = np.zeros((sz, sz), dtype=np.uint8)

    def paint_world_zone(
        zkey: str, wm: float, hm: float, pw: float, ph: float, rgb, rval: float,
        jw: float, jh: float, gw_m: float = 0.024, jdark: float = 0.92,
        sub_h: float = 0.0, sub_dark: float = 0.965, running_bond: bool = False,
        amp: float = 1.4, met: int = 0, ct: int = 0, snow: int = 255, s_off: int = 0,
    ) -> tuple[int, int, int, int]:
        zu0, zv0, zu1, zv1 = UV_ZONES[zkey]
        u0, v0, u1, v1 = UV_MAP[zkey]
        x0, y0, x1, y1 = uv_px(zu0, zv0, zu1, zv1)
        xs = (np.arange(x0, x1, dtype=np.float32) + 0.5) / sz
        ys = 1.0 - (np.arange(y0, y1, dtype=np.float32) + 0.5) / sz
        mx = ((xs[None, :] - u0) / (u1 - u0)) * wm
        mz = ((ys[:, None] - v0) / (v1 - v0)) * hm

        gr = periodic_grain(seed + s_off)
        gh, gw = gr.shape
        n = gr[
            np.mod(np.floor((np.mod(mz, ph) / ph) * gh).astype(np.int32), gh),
            np.mod(np.floor((np.mod(mx, pw) / pw) * gw).astype(np.int32), gw),
        ]
        base = np.empty((y1 - y0, x1 - x0, 3), dtype=np.float32)
        for ch in range(3):
            base[:, :, ch] = rgb[ch] + n * amp
        hgt = np.full((y1 - y0, x1 - x0), 168.0, dtype=np.float32) + n * 3.0
        rgh = np.full((y1 - y0, x1 - x0), rval, dtype=np.float32) + n * 4.0

        mask_hz = False
        if jh > 0.0:
            dz = np.minimum(np.mod(mz, jh), jh - np.mod(mz, jh))
            mask_hz = dz < (gw_m * 0.5)
            hgt = np.where(mask_hz, 82.0, hgt)
            base *= np.where(mask_hz[:, :, None], jdark, 1.0)
            rgh = np.where(mask_hz, np.minimum(235.0, rval + 22.0), rgh)
        if sub_h > 0.0:
            dz2 = np.minimum(np.mod(mz, sub_h), sub_h - np.mod(mz, sub_h))
            mask_sub = (dz2 < (gw_m * 0.42)) & (~mask_hz if jh > 0.0 else True)
            hgt = np.where(mask_sub, 118.0, hgt)
            base *= np.where(mask_sub[:, :, None], sub_dark, 1.0)
        if jw > 0.0:
            mx_eff = (mx + np.floor(np.mod(mz, jh * 2.0) / jh) * (jw * 0.5)) if (running_bond and jh > 0.0) else mx
            dx = np.minimum(np.mod(mx_eff, jw), jw - np.mod(mx_eff, jw))
            mask_vx = dx < (gw_m * 0.45)
            hgt = np.where(mask_vx, 96.0, hgt)
            base *= np.where(mask_vx[:, :, None], (1.0 + jdark) * 0.5, 1.0)

        albedo[y0:y1, x0:x1] = np.clip(base, 24, 236).astype(np.uint8)
        height[y0:y1, x0:x1] = np.clip(hgt, 0, 255).astype(np.uint8)
        roughness[y0:y1, x0:x1] = np.clip(rgh, 36, 238).astype(np.uint8)
        metallic[y0:y1, x0:x1] = met
        coat[y0:y1, x0:x1] = ct
        snow_remove[y0:y1, x0:x1] = snow
        return x0, y0, x1, y1

    sc = sz / 4096.0
    b1 = paint_world_zone("ivory", 24.0, 30.0, 2.40, 3.00, pal["ivory"], 172, 1.20, 3.00, 0.026, 0.925, sub_h=1.50, amp=1.4, met=4, s_off=1)
    mask1[b1[1]:b1[3], b1[0]:b1[2]] = 180

    b2 = paint_world_zone("podium", 24.0, 30.0, 2.40, 3.00, pal["podium"], 122, 1.20, 0.75, 0.024, 0.84, running_bond=True, amp=1.8, met=22, ct=65, s_off=2)
    mask2[b2[1]:b2[3], b2[0]:b2[2]] = 180

    b3 = paint_world_zone("dark_core", 24.0, 30.0, 2.40, 3.00, pal["dark_core"], 154, 1.20, 1.50, 0.026, 0.88, amp=1.4, met=28, s_off=3)
    mask2[b3[1]:b3[3], b3[0]:b3[2]] = 150

    b4 = paint_world_zone("gable_ivory", 24.0, 30.0, 2.40, 3.00, pal["gable_ivory"], 176, 2.40, 1.50, 0.028, 0.92, amp=1.4, met=4, s_off=4)
    mask1[b4[1]:b4[3], b4[0]:b4[2]] = 140

    sl = pal["slate_louver"]
    b5 = paint_world_zone("slate_louver", 12.0, 15.0, 1.20, 1.50, sl, 94, 0.0, 1.50, 0.020, 0.92, amp=1.0, met=175, ct=80, s_off=5)
    x0, y0, x1, y1 = b5
    u0, v0, u1, v1 = UV_MAP["slate_louver"]
    mx5 = (((np.arange(x0, x1, dtype=np.float32) + 0.5) / sz - u0) / (u1 - u0)) * 12.0
    phase = np.mod(mx5, 0.20) / 0.20
    hi_rib, sh_rib = phase < 0.32, (phase >= 0.32) & (phase < 0.56)
    height[y0:y1, x0:x1][:, hi_rib] = 222
    albedo[y0:y1, x0:x1][:, hi_rib] = [min(235, c + 14) for c in sl]
    albedo[y0:y1, x0:x1][:, sh_rib] = [max(25, c - 20) for c in sl]

    paint_world_zone("bronze_frame", 12.0, 15.0, 1.20, 1.50, pal["bronze_frame"], 72, 0.0, 0.0, amp=0.8, met=215, ct=120, s_off=6)
    sp7 = pal["spandrel"]
    b7 = paint_world_zone("spandrel", 12.0, 15.0, 1.20, 1.50, sp7, 92, 0.90, 0.0, 0.024, 0.86, amp=0.9, met=150, ct=75, s_off=7)
    x0, y0, x1, y1 = b7
    u0, v0, u1, v1 = UV_MAP["spandrel"]
    mz7 = (((1.0 - (np.arange(y0, y1, dtype=np.float32) + 0.5) / sz) - v0) / (v1 - v0)) * 15.0
    p7 = np.mod(mz7, 0.11) / 0.11
    lip, slot = p7 >= 0.70, p7 < 0.28
    albedo[y0:y1, x0:x1][lip, :] = [min(235, c + 36) for c in sp7]
    albedo[y0:y1, x0:x1][slot, :] = (38, 40, 43)
    height[y0:y1, x0:x1][lip, :] = 232
    height[y0:y1, x0:x1][slot, :] = 42
    roughness[y0:y1, x0:x1][slot, :] = 215
    paint_world_zone("champagne", 12.0, 15.0, 1.20, 1.50, pal["champagne"], 144, 1.20, 1.50, 0.024, 0.90, amp=1.1, met=65, ct=50, s_off=8)
    paint_world_zone("roof_paver", 12.0, 15.0, 1.20, 1.20, pal["roof_paver"], 208, 0.60, 0.60, 0.022, 0.88, amp=1.8, met=0, snow=0, s_off=9)

    b10 = uv_px(*UV_ZONES["solar"])
    x0, y0, x1, y1 = b10
    w10, h10 = x1 - x0, y1 - y0
    sa, sh = Image.new("RGB", (w10, h10), (46, 68, 96)), Image.new("L", (w10, h10), 145)
    dsa, dsh = ImageDraw.Draw(sa), ImageDraw.Draw(sh)
    for r in range(6):
        for c in range(6):
            px0, py0, px1, py1 = int(c * w10 / 6), int(r * h10 / 6), int((c + 1) * w10 / 6), int((r + 1) * h10 / 6)
            dsa.rectangle([px0, py0, px1, py1], fill=(52, 76, 108), outline=(198, 204, 210), width=max(2, int(5 * sc)))
            dsh.rectangle([px0, py0, px1, py1], fill=130, outline=225, width=max(2, int(5 * sc)))
            for gx in range(px0 + max(6, int(18 * sc)), px1 - 4, max(6, int(20 * sc))):
                dsa.line([(gx, py0 + 3), (gx, py1 - 3)], fill=(70, 96, 128), width=1)
    albedo[y0:y1, x0:x1], height[y0:y1, x0:x1] = np.asarray(sa, np.uint8), np.asarray(sh, np.uint8)
    metallic[y0:y1, x0:x1], coat[y0:y1, x0:x1], roughness[y0:y1, x0:x1] = 115, 210, 38

    paint_world_zone("silver_vent", 12.0, 15.0, 1.20, 1.50, pal["silver_vent"], 78, 0.0, 0.0, amp=0.8, met=190, ct=95, snow=0, s_off=11)
    paint_world_zone("shadow_base", 12.0, 15.0, 1.20, 1.50, pal["shadow_base"], 225, 0.0, 0.0, amp=0.6, met=0, s_off=12)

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
    print(f"[OK] {spec['asset_name']} {sz}px 12-Zone PBR 아틀라스 생성 완료 -> {out_dir}")


# =============================================================================
# MODE 2: Blender 5.2 Declarative 3D Architectural Builder
# =============================================================================
def build_blend(spec_path: Path, blend_out: Path) -> None:
    import bmesh
    import bpy
    from mathutils import Vector

    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    asset_name = spec["asset_name"]
    vert = spec.get("vertical", {})
    z_found = float(vert.get("z_found", -2.0))
    h_1f = float(vert.get("h_1f", 5.6))
    floor_h = float(vert.get("floor_h", 3.0))
    podium_floors = int(vert.get("podium_floors", 5))

    def fl_z(i: int) -> tuple[float, float]:
        if i <= 0:
            return 0.0, h_1f
        z0 = h_1f + (i - 1) * floor_h
        return z0, z0 + floor_h

    def floor_top(n_floors: int) -> float:
        return fl_z(n_floors - 1)[1] if n_floors > 0 else 0.0

    def resolve_z(val) -> float:
        if isinstance(val, str):
            if val == "found":
                return z_found
            if val == "1f_top":
                return h_1f
            if val == "podium_top":
                return floor_top(podium_floors)
            if val.startswith("fl:"):
                return floor_top(int(val.split(":", 1)[1]))
        return float(val)

    def uv_of(mat_name: str) -> tuple[float, float, float, float]:
        return UV_MAP[mat_name]

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bm_m   = bmesh.new(); uv_m   = bm_m.loops.layers.uv.new("UVMap")
    bm_w   = bmesh.new(); uv_w   = bm_w.loops.layers.uv.new("UVMap")
    bm_g   = bmesh.new(); uv_g   = bm_g.loops.layers.uv.new("UVMap")
    bm_gra = bmesh.new(); uv_gra = bm_gra.loops.layers.uv.new("UVMap")
    bm_l1  = bmesh.new(); uv_l1  = bm_l1.loops.layers.uv.new("UVMap")
    bm_l2  = bmesh.new(); uv_l2  = bm_l2.loops.layers.uv.new("UVMap")

    def _split_spans(v0: float, v1: float, max_s: float) -> list[tuple[float, float]]:
        sp = v1 - v0
        if sp <= max_s + 1e-4:
            return [(v0, v1)]
        n = max(1, int(math.ceil(sp / max_s)))
        return [(v0 + sp * (i / n), v0 + sp * ((i + 1) / n)) for i in range(n)]

    def _split_z_fl(z0: float, z1: float, max_s: float = 12.0) -> list[tuple[float, float]]:
        if z1 - z0 <= 3.20:
            return [(z0, z1)]
        cuts = [z0]
        zb_val = float(vert.get("z_piloti_beam", h_1f - 0.88))
        if z0 + 1e-3 < zb_val < z1 - 1e-3:
            cuts.append(zb_val)
        k_min = int(math.floor((z0 - h_1f) / floor_h)) - 1
        k_max = int(math.ceil((z1 - h_1f) / floor_h)) + 1
        for k in range(max(0, k_min), k_max + 1):
            zf = h_1f + k * floor_h
            if z0 + 1e-3 < zf < z1 - 1e-3:
                cuts.append(zf)
        cuts.append(z1)
        out: list[tuple[float, float]] = []
        for a, b in zip(cuts[:-1], cuts[1:]):
            out.extend(_split_spans(a, b, max_s))
        return out

    def add_tri(bm, uvl, p0, p1, p2, uv_r):
        u0, v0, u1, v1 = uv_r
        pts = (p0, p1, p2)
        vs = [bm.verts.new(p) for p in pts]
        try:
            f = bm.faces.new(vs)
        except ValueError:
            return
        pspec = PLANAR_UV_SPECS.get(uv_r)
        if pspec is None:
            for lp, uv in zip(f.loops, [(u0, v0), (u1, v0), (u0, v1)]):
                lp[uvl].uv = uv
            return
        wm, hm, pw, ph = pspec
        n = (p1 - p0).cross(p2 - p0)
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        if az >= max(ax, ay):
            ss, ts = [p.x for p in pts], [p.y for p in pts]
        elif ay >= ax:
            ss, ts = [p.x for p in pts], [p.z - h_1f for p in pts]
        else:
            ss, ts = [p.y for p in pts], [p.z - h_1f for p in pts]
        s0 = math.floor(min(ss) / pw) * pw
        t0 = math.floor(min(ts) / ph) * ph
        du, dv = u1 - u0, v1 - v0
        for lp, s, t in zip(f.loops, ss, ts):
            lp[uvl].uv = (
                u0 + min(max((s - s0) / wm, 0.0), 1.0) * du,
                v0 + min(max((t - t0) / hm, 0.0), 1.0) * dv,
            )

    def add_quad(bm, uvl, p0, p1, p2, p3, uv_r):
        u0, v0, u1, v1 = uv_r
        pts = (p0, p1, p2, p3)
        vs = [bm.verts.new(p) for p in pts]
        try:
            f = bm.faces.new(vs)
        except ValueError:
            return
        pspec = PLANAR_UV_SPECS.get(uv_r)
        if pspec is None:
            for lp, uv in zip(f.loops, [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]):
                lp[uvl].uv = uv
            return
        wm, hm, pw, ph = pspec
        n = (p1 - p0).cross(p2 - p0)
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        if az >= max(ax, ay):
            ss, ts = [p.x for p in pts], [p.y for p in pts]
        elif ay >= ax:
            ss, ts = [p.x for p in pts], [p.z - h_1f for p in pts]
        else:
            ss, ts = [p.y for p in pts], [p.z - h_1f for p in pts]
        s0 = math.floor(min(ss) / pw) * pw
        t0 = math.floor(min(ts) / ph) * ph
        du, dv = u1 - u0, v1 - v0
        for lp, s, t in zip(f.loops, ss, ts):
            lp[uvl].uv = (
                u0 + min(max((s - s0) / wm, 0.0), 1.0) * du,
                v0 + min(max((t - t0) / hm, 0.0), 1.0) * dv,
            )

    def add_box(bm, uvl, x0, x1, y0, y1, z0, z1, uv_r, fuv=None, skip=None):
        if x1 <= x0 + 1e-4 or y1 <= y0 + 1e-4 or z1 <= z0 + 1e-4:
            return
        sk, fm = skip or set(), fuv or {}
        active_uvs = [fm.get(side, uv_r) for side in ("front", "back", "left", "right", "top", "bottom") if side not in sk]
        max_xy, max_z = 9.0, 11.5
        for u in active_uvs:
            sp = PLANAR_UV_SPECS.get(u)
            if sp is not None:
                max_xy = min(max_xy, sp[0] - sp[2] - 0.6)
                max_z = min(max_z, sp[1] - sp[3] - 0.6)
        xs, ys, zs = _split_spans(x0, x1, max_xy), _split_spans(y0, y1, max_xy), _split_spans(z0, z1, max_z)
        if "front" not in sk:
            u = fm.get("front", uv_r)
            for xa, xb in xs:
                for za, zb in zs:
                    add_quad(bm, uvl, Vector((xa, y0, za)), Vector((xb, y0, za)), Vector((xb, y0, zb)), Vector((xa, y0, zb)), u)
        if "back" not in sk:
            u = fm.get("back", uv_r)
            for xa, xb in xs:
                for za, zb in zs:
                    add_quad(bm, uvl, Vector((xb, y1, za)), Vector((xa, y1, za)), Vector((xa, y1, zb)), Vector((xb, y1, zb)), u)
        if "left" not in sk:
            u = fm.get("left", uv_r)
            for ya, yb in ys:
                for za, zb in zs:
                    add_quad(bm, uvl, Vector((x0, yb, za)), Vector((x0, ya, za)), Vector((x0, ya, zb)), Vector((x0, yb, zb)), u)
        if "right" not in sk:
            u = fm.get("right", uv_r)
            for ya, yb in ys:
                for za, zb in zs:
                    add_quad(bm, uvl, Vector((x1, ya, za)), Vector((x1, yb, za)), Vector((x1, yb, zb)), Vector((x1, ya, zb)), u)
        if "top" not in sk:
            u = fm.get("top", uv_r)
            for xa, xb in xs:
                for ya, yb in ys:
                    add_quad(bm, uvl, Vector((xa, ya, z1)), Vector((xb, ya, z1)), Vector((xb, yb, z1)), Vector((xa, yb, z1)), u)
        if "bottom" not in sk:
            u = fm.get("bottom", uv_r)
            for xa, xb in xs:
                for ya, yb in ys:
                    add_quad(bm, uvl, Vector((xa, yb, z0)), Vector((xb, yb, z0)), Vector((xb, ya, z0)), Vector((xa, ya, z0)), u)

    def add_cyl_z(bm, uvl, cx, cy, z0, z1, r, segs, uv_r):
        bp = [Vector((cx + math.cos(2 * math.pi * i / segs) * r, cy + math.sin(2 * math.pi * i / segs) * r, z0)) for i in range(segs)]
        tp = [Vector((cx + math.cos(2 * math.pi * i / segs) * r, cy + math.sin(2 * math.pi * i / segs) * r, z1)) for i in range(segs)]
        u0, v0, u1, v1 = uv_r
        for i in range(segs):
            ni = (i + 1) % segs
            vs = [bm.verts.new(p) for p in (bp[i], bp[ni], tp[ni], tp[i])]
            try:
                f = bm.faces.new(vs)
                for lp, uv in zip(f.loops, [(u0, v0), (u1, v0), (u1, v1), (u0, v1)]):
                    lp[uvl].uv = uv
            except ValueError:
                pass
        ct = Vector((cx, cy, z1))
        for i in range(segs):
            ni = (i + 1) % segs
            vs = [bm.verts.new(p) for p in (ct, tp[i], tp[ni])]
            try:
                f = bm.faces.new(vs)
                for lp, uv in zip(f.loops, [((u0 + u1) * 0.5, (v0 + v1) * 0.5), (u0, v0), (u1, v0)]):
                    lp[uvl].uv = uv
            except ValueError:
                pass

    def add_wall_panel(axis, pos, sign, a0, a1, z0, z1, uv_r):
        if a1 <= a0 + 1e-4 or z1 <= z0 + 1e-4:
            return
        sp = PLANAR_UV_SPECS.get(uv_r)
        max_a = (sp[0] - sp[2] - 0.6) if sp is not None else 18.0
        max_z = (sp[1] - sp[3] - 0.6) if sp is not None else 18.0
        pt = (lambda hv, dv, zv: Vector((hv, dv, zv))) if axis == "Y" else (lambda hv, dv, zv: Vector((dv, hv, zv)))
        outward_std = (axis == "Y" and sign < 0) or (axis == "X" and sign > 0)
        for aa, ab in _split_spans(a0, a1, max_a):
            for za, zb in _split_z_fl(z0, z1, max_z):
                if outward_std:
                    add_quad(bm_m, uv_m, pt(aa, pos, za), pt(ab, pos, za), pt(ab, pos, zb), pt(aa, pos, zb), uv_r)
                else:
                    add_quad(bm_m, uv_m, pt(ab, pos, za), pt(aa, pos, za), pt(aa, pos, zb), pt(ab, pos, zb), uv_r)

    def add_bay(axis, pos, sign, a0, a1, z0, z1, kind, is_podium, fl, seed):
        pt = (lambda hv, dv, zv: Vector((hv, dv, zv))) if axis == "Y" else (lambda hv, dv, zv: Vector((dv, hv, zv)))

        def oq(ha0, ha1, dv, za0, za1, uvr, t_bm=bm_m, t_uv=uv_m):
            if ha1 <= ha0 + 1e-4 or za1 <= za0 + 1e-4:
                return
            if (axis == "Y" and sign < 0) or (axis == "X" and sign > 0):
                add_quad(t_bm, t_uv, pt(ha0, dv, za0), pt(ha1, dv, za0), pt(ha1, dv, za1), pt(ha0, dv, za1), uvr)
            else:
                add_quad(t_bm, t_uv, pt(ha1, dv, za0), pt(ha0, dv, za0), pt(ha0, dv, za1), pt(ha1, dv, za1), uvr)

        def slim_bar(ha0, ha1, da0, da1, za0, za1, uvr, horizontal=True):
            sk = {"back"} if (axis == "Y" and sign < 0) else ({"front"} if (axis == "Y" and sign > 0) else ({"left"} if (axis == "X" and sign > 0) else {"right"}))
            sk = (sk | ({"left", "right"} if axis == "Y" else {"front", "back"})) if horizontal else (sk | {"top", "bottom"})
            if axis == "Y":
                add_box(bm_m, uv_m, ha0, ha1, da0, da1, za0, za1, uvr, skip=sk)
            else:
                add_box(bm_m, uv_m, da0, da1, ha0, ha1, za0, za1, uvr, skip=sk)

        paint_l = paint_r = paint_sill = False
        if kind.endswith("_ps"):  # opt-in: paint panel under the window (sill to band)
            paint_sill = True
            kind = kind[:-3]
        if kind.endswith("_pb"):
            paint_l = paint_r = True
            kind = kind[:-3]
        elif kind.endswith("_pl"):
            paint_l = True
            kind = kind[:-3]
        elif kind.endswith("_pr"):
            paint_r = True
            kind = kind[:-3]

        if kind == "stagger":
            kind = "stair_hall"

        is_dark_wall = kind in ("dark_core", "dark_win", "dark_sq", "dark_vent", "refuge_dark", "solid_d")
        pier_uv = UV_MAP["podium"] if is_podium else (UV_MAP["dark_core"] if is_dark_wall else UV_MAP["ivory"])
        paint_uv = UV_MAP["podium"] if is_podium else UV_MAP["dark_core"]
        pz0, pz1 = z0 + 0.50, z1 - 0.45
        outward_std = (axis == "Y" and sign < 0) or (axis == "X" and sign > 0)
        span = a1 - a0
        if kind in ("solid_w", "solid_d"):
            oq(a0, a1, pos, z0, z1, pier_uv)
            return

        if kind == "paint_pier":
            oq(a0, a1, pos, z0,  pz0, pier_uv)
            oq(a0, a1, pos, pz0, pz1, paint_uv)
            oq(a0, a1, pos, pz1, z1,  pier_uv)
            return

        mid_a = (a0 + a1) * 0.5
        ac_side = None
        if kind == "wide":
            w_half = min(1.68, max(0.95, (span - 0.84) * 0.5))
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, pz0, pz1, 0.28, (0.23, 0.77), "open_bars"
        elif kind == "med":
            w_half = min(0.91, max(0.55, (span - 0.80) * 0.5))
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, pz0, pz1, 0.24, (0.50,), "glass_transom"
        elif kind == "tall_narrow":
            w_half = min(0.56, max(0.36, (span - 0.56) * 0.5))
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, pz0, pz1, 0.22, (0.50,), "glass_transom"
        elif kind == "louver":
            w_half = min(0.65, max(0.40, (span - 0.64) * 0.5))
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, pz0, pz1, 0.24, (), "none"
            ac_side = "full"
        elif kind in ("ac_left", "ac_right"):
            w_half = min(1.32, max(0.78, (span - 0.68) * 0.5))
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, pz0, pz1, 0.26, (), "none"
            ac_side = "left" if kind == "ac_left" else "right"
        elif kind == "ac_wide":
            w_half = min(0.88, max(0.48, (span - 0.90) * 0.5))
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, z0 + 0.96, z1 - 0.82, 0.26, (), "none"
            ac_side = "full"
        elif kind == "small_sq":
            w_half = min(0.48, span * 0.28)
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, z0 + 0.96, z0 + 2.08, 0.22, (), "none"
        elif kind == "loggia":
            w_half = min(1.55, max(0.80, (span - 0.64) * 0.5))
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, z0 + 0.34, z1 - 0.32, 0.68, (0.50,), "open_bars"
        elif kind in ("dark_core", "dark_win"):
            w_half = min(0.89, max(0.52, (span - 0.76) * 0.5))
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, pz0, pz1, 0.28, (0.50,), "glass_transom"
        elif kind == "dark_sq":
            w_half = min(0.48, span * 0.26)
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, z0 + 0.96, z0 + 2.04, 0.24, (), "none"
        elif kind == "dark_vent":
            w_half = min(0.64, span * 0.28)
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, z0 + 1.08, z0 + 2.02, 0.24, (), "none"
            ac_side = "full"
        elif kind == "refuge_dark":
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = a0 + 0.10, a1 - 0.10, z0 + 0.28, z1 - 0.26, 0.85, (0.33, 0.67), "open_bars"
        elif kind == "stair_land":
            w_half = min(0.54, span * 0.27)
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, z0 + 1.68, z0 + 2.48, 0.22, (), "none"
        elif kind in ("stair", "stair_hall"):
            w_half = min(0.50, span * 0.25)
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, z0 + 0.86, z0 + 1.76, 0.22, (), "none"
        else:  # 'slit'
            w_half = min(0.42, span * 0.24)
            wa0, wa1, wz0, wz1, rec, m_fracs, r_style = mid_a - w_half, mid_a + w_half, z0 + 0.72, z1 - 0.46, 0.20, (), "none"

        if wa1 <= wa0 + 0.20 or wz1 <= wz0 + 0.22:
            oq(a0, a1, pos, z0, z1, pier_uv)
            return

        if outward_std:
            add_quad(bm_m, uv_m, pt(a0, pos, z0),   pt(a1, pos, z0),   pt(wa1, pos, wz0), pt(wa0, pos, wz0), pier_uv)
            add_quad(bm_m, uv_m, pt(wa0, pos, wz1), pt(wa1, pos, wz1), pt(a1, pos, z1),   pt(a0, pos, z1),   pier_uv)
            if paint_l:
                add_tri(bm_m, uv_m,  pt(a0, pos, z0),  pt(wa0, pos, wz0), pt(a0, pos, pz0), pier_uv)
                add_quad(bm_m, uv_m, pt(a0, pos, pz0), pt(wa0, pos, wz0), pt(wa0, pos, wz1), pt(a0, pos, pz1), paint_uv)
                add_tri(bm_m, uv_m,  pt(a0, pos, pz1), pt(wa0, pos, wz1), pt(a0, pos, z1),  pier_uv)
            else:
                add_quad(bm_m, uv_m, pt(a0, pos, z0),  pt(wa0, pos, wz0), pt(wa0, pos, wz1), pt(a0, pos, z1),  pier_uv)
            if paint_r:
                add_tri(bm_m, uv_m,  pt(wa1, pos, wz0), pt(a1, pos, z0),  pt(a1, pos, pz0), pier_uv)
                add_quad(bm_m, uv_m, pt(wa1, pos, wz0), pt(a1, pos, pz0), pt(a1, pos, pz1), pt(wa1, pos, wz1), paint_uv)
                add_tri(bm_m, uv_m,  pt(wa1, pos, wz1), pt(a1, pos, pz1), pt(a1, pos, z1),  pier_uv)
            else:
                add_quad(bm_m, uv_m, pt(wa1, pos, wz0), pt(a1, pos, z0),  pt(a1, pos, z1),  pt(wa1, pos, wz1), pier_uv)
        else:
            add_quad(bm_m, uv_m, pt(a1, pos, z0),   pt(a0, pos, z0),   pt(wa0, pos, wz0), pt(wa1, pos, wz0), pier_uv)
            add_quad(bm_m, uv_m, pt(wa1, pos, wz1), pt(wa0, pos, wz1), pt(a0, pos, z1),   pt(a1, pos, z1),   pier_uv)
            if paint_l:
                add_tri(bm_m, uv_m,  pt(a0, pos, z0),  pt(a0, pos, pz0),  pt(wa0, pos, wz0), pier_uv)
                add_quad(bm_m, uv_m, pt(wa0, pos, wz0), pt(a0, pos, pz0), pt(a0, pos, pz1),  pt(wa0, pos, wz1), paint_uv)
                add_tri(bm_m, uv_m,  pt(a0, pos, pz1), pt(a0, pos, z1),   pt(wa0, pos, wz1), pier_uv)
            else:
                add_quad(bm_m, uv_m, pt(wa0, pos, wz0), pt(a0, pos, z0),  pt(a0, pos, z1),   pt(wa0, pos, wz1), pier_uv)
            if paint_r:
                add_tri(bm_m, uv_m,  pt(wa1, pos, wz0), pt(a1, pos, pz0), pt(a1, pos, z0),   pier_uv)
                add_quad(bm_m, uv_m, pt(a1, pos, pz0), pt(wa1, pos, wz0), pt(wa1, pos, wz1), pt(a1, pos, pz1), paint_uv)
                add_tri(bm_m, uv_m,  pt(wa1, pos, wz1), pt(a1, pos, z1),  pt(a1, pos, pz1),  pier_uv)
            else:
                add_quad(bm_m, uv_m, pt(a1, pos, z0),  pt(wa1, pos, wz0), pt(wa1, pos, wz1), pt(a1, pos, z1),   pier_uv)

        if paint_sill and wz0 > pz0 + 0.05:
            oq(wa0, wa1, pos + sign * 0.006, pz0, wz0, paint_uv)

        in_p = pos - sign * rec
        jamb_uv = (UV_MAP["podium"] if is_podium else UV_MAP["dark_core"]) if (kind in ("loggia", "refuge_dark") or is_dark_wall) else pier_uv
        if (axis == "Y" and sign < 0) or (axis == "X" and sign > 0):
            add_quad(bm_m, uv_m, pt(wa0, pos, wz0), pt(wa1, pos, wz0), pt(wa1, in_p, wz0), pt(wa0, in_p, wz0), jamb_uv)
            add_quad(bm_m, uv_m, pt(wa0, in_p, wz1), pt(wa1, in_p, wz1), pt(wa1, pos, wz1), pt(wa0, pos, wz1), jamb_uv)
            add_quad(bm_m, uv_m, pt(wa0, pos, wz0), pt(wa0, in_p, wz0), pt(wa0, in_p, wz1), pt(wa0, pos, wz1), jamb_uv)
            add_quad(bm_m, uv_m, pt(wa1, in_p, wz0), pt(wa1, pos, wz0), pt(wa1, pos, wz1), pt(wa1, in_p, wz1), jamb_uv)
        else:
            add_quad(bm_m, uv_m, pt(wa1, pos, wz0), pt(wa0, pos, wz0), pt(wa0, in_p, wz0), pt(wa1, in_p, wz0), jamb_uv)
            add_quad(bm_m, uv_m, pt(wa1, in_p, wz1), pt(wa0, in_p, wz1), pt(wa0, pos, wz1), pt(wa1, pos, wz1), jamb_uv)
            add_quad(bm_m, uv_m, pt(wa0, in_p, wz0), pt(wa0, pos, wz0), pt(wa0, pos, wz1), pt(wa0, in_p, wz1), jamb_uv)
            add_quad(bm_m, uv_m, pt(wa1, pos, wz0), pt(wa1, in_p, wz0), pt(wa1, in_p, wz1), pt(wa1, pos, wz1), jamb_uv)

        oq(wa0, wa1, in_p, wz0, wz1, UV_MAP["shadow_base"])

        # Full 4-sided dark anodized bronze window frame (flush at in_p -> 0.000m rear gap!)
        fp_back, fp_front = in_p, in_p + sign * 0.068
        f0, f1 = min(fp_back, fp_front), max(fp_back, fp_front)
        ia0, ia1, iz0, iz1 = wa0 + 0.08, wa1 - 0.08, wz0 + 0.09, wz1 - 0.09
        slim_bar(wa0, wa1, f0, f1, wz0, iz0, UV_MAP["bronze_frame"], horizontal=True)
        slim_bar(wa0, wa1, f0, f1, iz1, wz1, UV_MAP["bronze_frame"], horizontal=True)
        slim_bar(wa0, ia0, f0, f1, iz0, iz1, UV_MAP["bronze_frame"], horizontal=False)
        slim_bar(ia1, wa1, f0, f1, iz0, iz1, UV_MAP["bronze_frame"], horizontal=False)

        rc, rr = seed % 5, (seed // 5) % 5
        ruv = (rc * 0.2 + 0.01, rr * 0.2 + 0.01, (rc + 1) * 0.2 - 0.01, (rr + 1) * 0.2 - 0.01)
        win_p = in_p + sign * 0.026
        b0, b1 = min(in_p + sign * 0.012, fp_front + sign * 0.012), max(in_p + sign * 0.012, fp_front + sign * 0.012)

        def build_3d_louver_sash(la0: float, la1: float, lz0: float, lz1: float):
            lw, lh = la1 - la0, lz1 - lz0
            oq(la0, la1, in_p + sign * 0.016, lz0, lz1, UV_MAP["spandrel"])
            if lw > 1.08:
                mid_l = (la0 + la1) * 0.5
                slim_bar(mid_l - 0.028, mid_l + 0.028, f0, f1, lz0, lz1, UV_MAP["bronze_frame"], horizontal=False)
            n_blades = max(3, min(5, int(round(lh / 0.36))))
            step_z = lh / (n_blades + 0.4)
            for bi in range(n_blades):
                bz = lz0 + step_z * (bi + 0.7)
                if lz0 + 0.05 < bz < lz1 - 0.05:
                    slim_bar(la0, la1, b0, b1, bz - 0.028, bz + 0.028, UV_MAP["spandrel"], horizontal=True)

        if ac_side == "full":
            build_3d_louver_sash(ia0, ia1, iz0, iz1)
            if r_style == "open_bars":
                rail_p = pos - sign * 0.14
                r0, r1 = min(rail_p - 0.022, rail_p + 0.022), max(rail_p - 0.022, rail_p + 0.022)
                for rz in (wz0 + 0.24, wz0 + 0.52, wz0 + 0.80):
                    slim_bar(wa0, wa1, r0, r1, rz - 0.024, rz + 0.024, UV_MAP["bronze_frame"], horizontal=True)
            return
        elif ac_side in ("left", "right"):
            split_a = ia0 + (ia1 - ia0) * (0.38 if ac_side == "left" else 0.62)
            slim_bar(split_a - 0.04, split_a + 0.04, f0, f1, iz0, iz1, UV_MAP["bronze_frame"], horizontal=False)
            la0, la1 = (ia0, split_a - 0.04) if ac_side == "left" else (split_a + 0.04, ia1)
            ga0, ga1 = (split_a + 0.04, ia1) if ac_side == "left" else (ia0, split_a - 0.04)
            build_3d_louver_sash(la0, la1, iz0, iz1)
            tz = iz0 + (iz1 - iz0) * 0.34
            slim_bar(ga0, ga1, f0, f1, tz - 0.030, tz + 0.030, UV_MAP["bronze_frame"], horizontal=True)
            if (ga1 - ga0) > 1.15:
                gmx = ga0 + (ga1 - ga0) * 0.50
                slim_bar(gmx - 0.028, gmx + 0.028, f0, f1, tz + 0.030, iz1, UV_MAP["bronze_frame"], horizontal=False)
            oq(ga0, ga1, win_p, iz0, iz1, ruv, bm_w, uv_w)
            return

        win_h = iz1 - iz0
        if r_style == "glass_transom":
            tz = iz0 + win_h * 0.34
            slim_bar(ia0, ia1, f0, f1, tz - 0.032, tz + 0.032, UV_MAP["bronze_frame"], horizontal=True)
            for frac in m_fracs:
                mx = ia0 + (ia1 - ia0) * frac
                slim_bar(mx - 0.032, mx + 0.032, f0, f1, tz + 0.032, iz1, UV_MAP["bronze_frame"], horizontal=False)
        else:
            for frac in m_fracs:
                mx = ia0 + (ia1 - ia0) * frac
                slim_bar(mx - 0.032, mx + 0.032, f0, f1, iz0, iz1, UV_MAP["bronze_frame"], horizontal=False)

        if r_style == "open_bars":
            rail_p = pos - sign * (0.14 if kind in ("loggia", "refuge_dark") else 0.08)
            r0, r1 = min(rail_p - 0.022, rail_p + 0.022), max(rail_p - 0.022, rail_p + 0.022)
            for rz in (wz0 + 0.26, wz0 + 0.56, wz0 + 0.88):
                slim_bar(wa0, wa1, r0, r1, rz - 0.024, rz + 0.024, UV_MAP["bronze_frame"], horizontal=True)

        oq(ia0, ia1, win_p, iz0, iz1, ruv, bm_w, uv_w)

    def add_solar_array(x0: float, x1: float, y0: float, y1: float, z_deck: float, tilt_deg: float = 22.0):
        w, d = x1 - x0, y1 - y0
        if w < 1.0 or d < 1.0:
            return
        n_rows = max(2, min(4, int(round(d / 1.95))))
        row_gap = 0.38
        row_d = max(0.85, (d - row_gap * (n_rows - 1)) / n_rows)
        n_cols = max(2, min(5, int(round(w / 1.35))))
        col_gap = 0.08
        mod_w = (w - col_gap * (n_cols - 1)) / n_cols
        z_lo = z_deck + 0.24
        z_hi = z_lo + row_d * math.tan(math.radians(tilt_deg))
        thick = 0.07
        for r in range(n_rows):
            ry0 = y0 + r * (row_d + row_gap)
            ry1 = ry0 + row_d
            n_legs = max(2, min(4, n_cols))
            for li in range(n_legs):
                lx = x0 + 0.18 + (w - 0.36) * (li / (n_legs - 1))
                add_box(bm_m, uv_m, lx - 0.045, lx + 0.045, ry0 + 0.10, ry0 + 0.19, z_deck, z_lo, UV_MAP["silver_vent"])
                add_box(bm_m, uv_m, lx - 0.045, lx + 0.045, ry1 - 0.19, ry1 - 0.10, z_deck, z_hi, UV_MAP["silver_vent"])
            add_box(bm_m, uv_m, x0 + 0.06, x1 - 0.06, ry0 + 0.11, ry0 + 0.18, z_lo - 0.05, z_lo, UV_MAP["silver_vent"])
            add_box(bm_m, uv_m, x0 + 0.06, x1 - 0.06, ry1 - 0.18, ry1 - 0.11, z_hi - 0.05, z_hi, UV_MAP["silver_vent"])
            for c in range(n_cols):
                mx0 = x0 + c * (mod_w + col_gap)
                mx1 = mx0 + mod_w
                b00, b10, b11, b01 = Vector((mx0, ry0, z_lo)), Vector((mx1, ry0, z_lo)), Vector((mx1, ry1, z_hi)), Vector((mx0, ry1, z_hi))
                t00, t10, t11, t01 = Vector((mx0, ry0, z_lo + thick)), Vector((mx1, ry0, z_lo + thick)), Vector((mx1, ry1, z_hi + thick)), Vector((mx0, ry1, z_hi + thick))
                add_quad(bm_m, uv_m, t00, t10, t11, t01, UV_MAP["solar"])
                add_quad(bm_m, uv_m, b01, b11, b10, b00, UV_MAP["silver_vent"])
                add_quad(bm_m, uv_m, b00, b10, t10, t00, UV_MAP["silver_vent"])
                add_quad(bm_m, uv_m, b11, b01, t01, t11, UV_MAP["silver_vent"])
                add_quad(bm_m, uv_m, b01, b00, t00, t01, UV_MAP["silver_vent"])
                add_quad(bm_m, uv_m, b10, b11, t11, t10, UV_MAP["silver_vent"])
        add_box(bm_m, uv_m, x0 - 0.55, x0 - 0.12, y0 + 0.20, y0 + 0.68, z_deck, z_deck + 0.78, UV_MAP["silver_vent"])

    z_pod = floor_top(podium_floors)
    z_beam = float(vert.get("z_piloti_beam", h_1f - 0.88))
    lobby_cores = [(float(c["x0"]), float(c["x1"]), float(c["y0"]), float(c["y1"])) for c in spec.get("lobby_cores", [])]

    def ov2d(ax0, ax1, ay0, ay1, bx0, bx1, by0, by1, m=0.05) -> bool:
        return not (ax1 <= bx0 + m or ax0 >= bx1 - m or ay1 <= by0 + m or ay0 >= by1 - m)

    # 1A. Enclosed 1F Hotel Lobby Cores (when open piloti structure is used)
    for c in spec.get("lobby_cores", []):
        cx0, cx1, cy0, cy1 = float(c["x0"]), float(c["x1"]), float(c["y0"]), float(c["y1"])
        ctop = resolve_z(c.get("z_top", z_beam))
        add_box(bm_m, uv_m, cx0, cx1, cy0, cy1, z_found, ctop, UV_MAP["podium"], skip={"top"})
        for bm_l, uv_l in ((bm_l1, uv_l1), (bm_l2, uv_l2)):
            add_box(bm_l, uv_l, cx0, cx1, cy0, cy1, z_found, z_beam, UV_MAP["podium"])

    # 1B. Wings: Open 6m Piloti Columns (or solid 1F) + Roof Deck & Parapets + LOD1/LOD2
    for w in spec.get("wings", []):
        x0, x1, y0, y1 = float(w["x0"]), float(w["x1"]), float(w["y0"]), float(w["y1"])
        nf = int(w["floors"])
        z_top = floor_top(nf)
        use_piloti = bool(w.get("piloti", bool(lobby_cores)))
        if use_piloti:
            sk_hdr = {"top"} | set(w.get("skip_header", []))
            sk_edges = set(w.get("skip_col_edges", []))
            col_w = float(w.get("col_w", 1.30))
            add_box(bm_m, uv_m, x0, x1, y0, y1, z_beam, h_1f, UV_MAP["podium"], skip=sk_hdr)
            ww, wd = x1 - x0, y1 - y0
            nx = max(2, int(round((ww - col_w) / 5.2)) + 1)
            ny = 3 if wd <= 16.5 else max(3, int(round((wd - col_w) / 5.4)) + 1)
            xs = [x0 + col_w * 0.5 + (ww - col_w) * (i / (nx - 1)) for i in range(nx)]
            ys = [y0 + col_w * 0.5 + (wd - col_w) * (j / (ny - 1)) for j in range(ny)]
            for i, cx in enumerate(xs):
                if (i == 0 and "left" in sk_edges) or (i == nx - 1 and "right" in sk_edges):
                    continue
                for j, cy in enumerate(ys):
                    if (j == 0 and "front" in sk_edges) or (j == ny - 1 and "back" in sk_edges):
                        continue
                    if not (i == 0 or i == nx - 1 or j == 0 or j == ny - 1 or (ny >= 5 and j % 2 == 0 and i % 2 == 0)):
                        continue
                    qx0, qx1, qy0, qy1 = cx - col_w * 0.5, cx + col_w * 0.5, cy - col_w * 0.5, cy + col_w * 0.5
                    if any(ov2d(qx0, qx1, qy0, qy1, bx0, bx1, by0, by1) for (bx0, bx1, by0, by1) in lobby_cores):
                        continue
                    add_box(bm_m, uv_m, qx0, qx1, qy0, qy1, z_found, z_beam, UV_MAP["podium"], skip={"top"})
        else:
            add_box(bm_m, uv_m, x0, x1, y0, y1, z_found, 0.0, UV_MAP["shadow_base"])
            add_box(bm_m, uv_m, x0, x1, y0, y1, 0.0, h_1f, UV_MAP["podium"], skip={"top", "bottom"})
        if w.get("podium_belt", False) and podium_floors > 0:
            add_box(bm_m, uv_m, x0 - 0.15, x1 + 0.15, y0 - 0.15, y1 + 0.15, z_pod - 0.15, z_pod + 0.12, UV_MAP["bronze_frame"])
        if w.get("has_roof", True):
            add_box(bm_m, uv_m, x0, x1, y0, y1, z_top, z_top + 0.35, UV_MAP["roof_paver"])
            parapets = set(w.get("roof_parapets", ["front", "back", "left", "right"]))
            if "front" in parapets: add_box(bm_m, uv_m, x0, x1, y0, y0 + 0.32, z_top + 0.36, z_top + 1.15, UV_MAP["ivory"])
            if "back"  in parapets: add_box(bm_m, uv_m, x0, x1, y1 - 0.32, y1, z_top + 0.36, z_top + 1.15, UV_MAP["ivory"])
            if "left"  in parapets: add_box(bm_m, uv_m, x0, x0 + 0.32, y0 + 0.34, y1 - 0.34, z_top + 0.36, z_top + 1.15, UV_MAP["ivory"])
            if "right" in parapets: add_box(bm_m, uv_m, x1 - 0.32, x1, y0 + 0.34, y1 - 0.34, z_top + 0.36, z_top + 1.15, UV_MAP["ivory"])
        if w.get("in_lod", True):
            lf = {k: uv_of(v) for k, v in w.get("lod_faces", {}).items()}
            lf.setdefault("top", UV_MAP["roof_paver"])
            lod_z0 = z_beam if use_piloti else z_found
            for bm_l, uv_l in ((bm_l1, uv_l1), (bm_l2, uv_l2)):
                add_box(bm_l, uv_l, x0, x1, y0, y1, lod_z0, z_pod, UV_MAP["podium"])
                add_box(bm_l, uv_l, x0, x1, y0, y1, z_pod, z_top + (1.1 if w.get("has_roof", True) else 0.0), UV_MAP["ivory"], fuv=lf)

    # 2. Zero-Z-Fighting 1F Hotel Entrance Portals (_Win + _Gls)
    for p in spec.get("portals", []):
        axis = p.get("axis", "Y")
        pos = float(p["pos"])
        sign = float(p.get("sign", -1.0))
        ctr = float(p["center"])
        hw = float(p.get("half_w", 2.6))
        canopy_d = float(p.get("depth", 1.55))
        style = p.get("style", "canopy")
        a0, a1 = ctr - hw, ctr + hw
        p_ceil = z_beam if lobby_cores else h_1f
        z_top, z_dt = p_ceil - 0.12, p_ceil - 0.92
        frame_d, pier_w = 0.55, 0.52

        def pbox(ha0, ha1, off0, off1, za0, za1, uvr, skip_back=False):
            pa, pb = pos + sign * off0, pos + sign * off1
            d0, d1 = min(pa, pb), max(pa, pb)
            sk = None
            if skip_back:
                sk = {"back"} if (axis == "Y" and sign < 0) else ({"front"} if (axis == "Y" and sign > 0) else ({"left"} if (axis == "X" and sign > 0) else {"right"}))
            if axis == "Y":
                add_box(bm_m, uv_m, ha0, ha1, d0, d1, za0, za1, uvr, skip=sk)
            else:
                add_box(bm_m, uv_m, d0, d1, ha0, ha1, za0, za1, uvr, skip=sk)

        def pquad(ha0, ha1, off, za0, za1, uvr, t_bm, t_uv):
            dp = pos + sign * off
            pt = (lambda hv, dv, zv: Vector((hv, dv, zv))) if axis == "Y" else (lambda hv, dv, zv: Vector((dv, hv, zv)))
            if (axis == "Y" and sign < 0) or (axis == "X" and sign > 0):
                add_quad(t_bm, t_uv, pt(ha0, dp, za0), pt(ha1, dp, za0), pt(ha1, dp, za1), pt(ha0, dp, za1), uvr)
            else:
                add_quad(t_bm, t_uv, pt(ha1, dp, za0), pt(ha0, dp, za0), pt(ha0, dp, za1), pt(ha1, dp, za1), uvr)

        surr_uv = UV_MAP["champagne"] if style == "canopy" else UV_MAP["gable_ivory"]
        pbox(a0, a0 + pier_w, 0.0, frame_d, 0.0, z_dt, surr_uv, skip_back=True)
        pbox(a1 - pier_w, a1, 0.0, frame_d, 0.0, z_dt, surr_uv, skip_back=True)
        pbox(a0, a1, 0.0, frame_d, z_dt, z_top, surr_uv, skip_back=True)
        if style == "canopy" and canopy_d > frame_d + 0.2:
            pbox(a0 - 0.22, a1 + 0.22, frame_d, canopy_d, z_dt + 0.25, z_top, UV_MAP["champagne"], skip_back=True)
            pbox(a0 - 0.12, a0 + 0.42, canopy_d - 0.56, canopy_d - 0.04, z_found, z_dt + 0.25, UV_MAP["podium"])
            pbox(a1 - 0.42, a1 + 0.12, canopy_d - 0.56, canopy_d - 0.04, z_found, z_dt + 0.25, UV_MAP["podium"])
        da0, da1 = a0 + pier_w, a1 - pier_w
        pbox(da0, da1, 0.14, 0.26, z_dt - 0.14, z_dt, UV_MAP["bronze_frame"])
        pbox(da0, da1, 0.14, 0.26, 0.0, 0.12, UV_MAP["bronze_frame"])
        for frac in (0.25, 0.50, 0.75):
            mx = da0 + (da1 - da0) * frac
            pbox(mx - 0.045, mx + 0.045, 0.16, 0.28, 0.12, z_dt - 0.14, UV_MAP["bronze_frame"])
        pbox(da0, da1, 0.16, 0.26, z_dt * 0.68, z_dt * 0.68 + 0.09, UV_MAP["bronze_frame"])
        pquad(da0 + 0.02, da1 - 0.02, 0.06, 0.12, z_dt - 0.14, (0.21, 0.21, 0.39, 0.39), bm_w, uv_w)
        pquad(da0 + 0.02, da1 - 0.02, 0.11, 0.12, z_dt - 0.14, (0.05, 0.05, 0.95, 0.95), bm_g, uv_g)

    # 3. Non-Copy-Paste Architectural Facades (8 bay types!)
    for idx, fac in enumerate(spec.get("facades", [])):
        axis = fac["axis"]
        pos = float(fac["pos"])
        sign = float(fac["sign"])
        start_fl = int(fac.get("start_floor", 1))
        n_floors = int(fac["floors"])
        seed_base = int(fac.get("seed", (idx + 1) * 100))
        cols = fac["cols"]
        for fl in range(start_fl, n_floors):
            za, zb = fl_z(fl)
            is_pod = (fl < podium_floors)
            for ci, (a0, a1, kind) in enumerate(cols):
                add_bay(axis, pos, sign, float(a0), float(a1), za, zb, kind, is_pod, fl, seed_base + fl * 23 + ci * 7)

    # 4. Solid Blank / Two-Tone Gable & Step-Up Walls
    for sw in spec.get("solid_walls", []):
        axis, pos, sign = sw["axis"], float(sw["pos"]), float(sw["sign"])
        a0, a1 = float(sw["a0"]), float(sw["a1"])
        z0 = resolve_z(sw.get("z0", "1f_top"))
        z1 = resolve_z(sw["z1"])
        mat = uv_of(sw.get("mat", "gable_ivory"))
        if sw.get("podium_split", False) and z0 < z_pod < z1:
            add_wall_panel(axis, pos, sign, a0, a1, z0, z_pod, UV_MAP["podium"])
            add_wall_panel(axis, pos, sign, a0, a1, z_pod, z1, mat)
        else:
            add_wall_panel(axis, pos, sign, a0, a1, z0, z1, mat)

    # 5. Architectural Accent Boxes (Gable louver crowns, parapet walls, etc.)
    for bx in spec.get("boxes", []):
        fuv = {k: uv_of(v) for k, v in bx.get("fuv", {}).items()}
        z0, z1 = resolve_z(bx["z0"]), resolve_z(bx["z1"])
        add_box(bm_m, uv_m, float(bx["x0"]), float(bx["x1"]), float(bx["y0"]), float(bx["y1"]), z0, z1, uv_of(bx["mat"]), fuv=fuv)
        if bx.get("in_lod", False):
            for bm_l, uv_l in ((bm_l1, uv_l1), (bm_l2, uv_l2)):
                add_box(bm_l, uv_l, float(bx["x0"]), float(bx["x1"]), float(bx["y0"]), float(bx["y1"]), z0, z1, uv_of(bx["mat"]), fuv=fuv)

    # 6. Penthouses + Solar Arrays
    for ph in spec.get("penthouses", []):
        x0, x1, y0, y1 = float(ph["x0"]), float(ph["x1"]), float(ph["y0"]), float(ph["y1"])
        zb = floor_top(int(ph["base_floors"])) if "base_floors" in ph else resolve_z(ph["z_base"])
        zt = zb + float(ph.get("height", 5.0))
        mat = uv_of(ph.get("mat", "ivory"))
        add_box(bm_m, uv_m, x0, x1, y0, y1, zb, zt, mat, fuv={"top": UV_MAP["roof_paver"]})
        if ph.get("solar", True):
            ins = float(ph.get("solar_inset", 0.65))
            add_solar_array(x0 + ins, x1 - ins, y0 + ins, y1 - ins, zt)
        for bm_l, uv_l in ((bm_l1, uv_l1), (bm_l2, uv_l2)):
            add_box(bm_l, uv_l, x0, x1, y0, y1, zb, zt, mat, fuv={"top": UV_MAP["solar"] if ph.get("solar", True) else UV_MAP["roof_paver"]})

    # 7. Zero-Z-Fighting 3D Floating Louvered Sky-Frame Pergolas
    for pg in spec.get("pergolas", []):
        x0, x1, y0, y1 = float(pg["x0"]), float(pg["x1"]), float(pg["y0"]), float(pg["y1"])
        zr = floor_top(int(pg["base_floors"])) if "base_floors" in pg else resolve_z(pg["z_base"])
        h_pg = float(pg.get("height", 3.4))
        along = pg.get("along", "X")
        nl = int(pg.get("n_louvers", 16))
        z_base = zr + 0.36
        zt = zr + 1.05 + h_pg
        if along == "X":
            add_box(bm_m, uv_m, x0, x0 + 0.85, y0, y1, z_base, zt, UV_MAP["slate_louver"])
            add_box(bm_m, uv_m, x1 - 0.85, x1, y0, y1, z_base, zt, UV_MAP["slate_louver"])
            add_box(bm_m, uv_m, x0 + 0.85, x1 - 0.85, y0, y0 + 0.72, zt - 1.00, zt, UV_MAP["slate_louver"])
            add_box(bm_m, uv_m, x0 + 0.85, x1 - 0.85, y1 - 0.72, y1, zt - 1.00, zt, UV_MAP["slate_louver"])
            span = (x1 - 0.85) - (x0 + 0.85)
            for i in range(1, nl):
                lx = (x0 + 0.85) + span * (i / nl)
                add_box(bm_m, uv_m, lx - 0.12, lx + 0.12, y0 + 0.73, y1 - 0.73, zt - 0.72, zt - 0.16, UV_MAP["slate_louver"])
        else:
            add_box(bm_m, uv_m, x0, x1, y0, y0 + 0.85, z_base, zt, UV_MAP["slate_louver"])
            add_box(bm_m, uv_m, x0, x1, y1 - 0.85, y1, z_base, zt, UV_MAP["slate_louver"])
            add_box(bm_m, uv_m, x0, x0 + 0.72, y0 + 0.85, y1 - 0.85, zt - 1.00, zt, UV_MAP["slate_louver"])
            add_box(bm_m, uv_m, x1 - 0.72, x1, y0 + 0.85, y1 - 0.85, zt - 1.00, zt, UV_MAP["slate_louver"])
            span = (y1 - 0.85) - (y0 + 0.85)
            for i in range(1, nl):
                ly = (y0 + 0.85) + span * (i / nl)
                add_box(bm_m, uv_m, x0 + 0.73, x1 - 0.73, ly - 0.12, ly + 0.12, zt - 0.72, zt - 0.16, UV_MAP["slate_louver"])
        for bm_l, uv_l in ((bm_l1, uv_l1), (bm_l2, uv_l2)):
            add_box(bm_l, uv_l, x0, x1, y0, y1, zr + 1.1, zt, UV_MAP["slate_louver"])

    # 8. 360° Panoramic Glass Sky Lounges (_Win + _Gls)
    for sl in spec.get("sky_lounges", []):
        x0, x1, y0, y1 = float(sl["x0"]), float(sl["x1"]), float(sl["y0"]), float(sl["y1"])
        z0 = floor_top(int(sl["base_floors"])) if "base_floors" in sl else resolve_z(sl["z_base"])
        z1 = z0 + float(sl.get("height", 6.2))
        open_sides = set(sl.get("open_sides", ["front", "back", "left", "right"]))
        add_box(bm_m, uv_m, x0 - 0.14, x1 + 0.14, y0 - 0.14, y1 + 0.14, z0, z0 + 0.55, UV_MAP["ivory"])
        add_box(bm_m, uv_m, x0 - 0.22, x1 + 0.22, y0 - 0.22, y1 + 0.22, z1 - 0.90, z1, UV_MAP["ivory"], fuv={"top": UV_MAP["roof_paver"]})
        cw = 1.05
        for cx0, cx1 in ((x0, x0 + cw), (x1 - cw, x1)):
            for cy0, cy1 in ((y0, y0 + cw), (y1 - cw, y1)):
                add_box(bm_m, uv_m, cx0, cx1, cy0, cy1, z0 + 0.55, z1 - 0.90, UV_MAP["ivory"])
        if "solid_back_x" in sl:
            sb0, sb1 = float(sl["solid_back_x"][0]), float(sl["solid_back_x"][1])
            add_box(bm_m, uv_m, sb0, sb1, y1 - 0.65, y1, z0 + 0.55, z1 - 0.90, UV_MAP["gable_ivory"])
        add_box(bm_m, uv_m, x0 + 0.26, x1 - 0.26, y0 + 0.26, y1 - 0.65, z0 + 0.55, z1 - 0.90, UV_MAP["shadow_base"])
        gz0, gz1 = z0 + 0.55, z1 - 0.90
        mid_z = gz0 + (gz1 - gz0) * 0.54
        nx = max(4, int(round((x1 - x0 - 2 * cw) / 2.2)))
        for side, gy, sign in (("front", y0 + 0.18, -1.0), ("back", y1 - 0.18, +1.0)):
            if side not in open_sides:
                continue
            d0, d1 = (gy - 0.06, y0 + 0.26) if sign < 0 else (y1 - 0.26, gy + 0.06)
            add_box(bm_m, uv_m, x0 + cw, x1 - cw, d0, d1, gz0, gz0 + 0.09, UV_MAP["bronze_frame"])
            add_box(bm_m, uv_m, x0 + cw, x1 - cw, d0, d1, gz1 - 0.09, gz1, UV_MAP["bronze_frame"])
            for i in range(nx):
                bx0 = (x0 + cw) + (x1 - x0 - 2 * cw) * (i / nx)
                bx1 = (x0 + cw) + (x1 - x0 - 2 * cw) * ((i + 1) / nx)
                if i > 0:
                    add_box(bm_m, uv_m, bx0 - 0.045, bx0 + 0.045, d0, d1, gz0 + 0.09, gz1 - 0.09, UV_MAP["bronze_frame"])
                mx0, mx1 = bx0 + (0.045 if i > 0 else 0.0), bx1 - (0.045 if i < nx - 1 else 0.0)
                add_box(bm_m, uv_m, mx0, mx1, d0, d1, mid_z, mid_z + 0.08, UV_MAP["bronze_frame"])
                rc, rr = (i * 2) % 5, (i + (1 if sign < 0 else 3)) % 5
                ruv = (rc * 0.2 + 0.01, rr * 0.2 + 0.01, (rc + 1) * 0.2 - 0.01, (rr + 1) * 0.2 - 0.01)
                if sign < 0:
                    add_quad(bm_w, uv_w, Vector((mx0, gy + 0.04, gz0 + 0.09)), Vector((mx1, gy + 0.04, gz0 + 0.09)), Vector((mx1, gy + 0.04, mid_z)), Vector((mx0, gy + 0.04, mid_z)), ruv)
                    add_quad(bm_w, uv_w, Vector((mx0, gy + 0.04, mid_z + 0.08)), Vector((mx1, gy + 0.04, mid_z + 0.08)), Vector((mx1, gy + 0.04, gz1 - 0.09)), Vector((mx0, gy + 0.04, gz1 - 0.09)), ruv)
                else:
                    add_quad(bm_w, uv_w, Vector((mx1, gy - 0.04, gz0 + 0.09)), Vector((mx0, gy - 0.04, gz0 + 0.09)), Vector((mx0, gy - 0.04, mid_z)), Vector((mx1, gy - 0.04, mid_z)), ruv)
                    add_quad(bm_w, uv_w, Vector((mx1, gy - 0.04, mid_z + 0.08)), Vector((mx0, gy - 0.04, mid_z + 0.08)), Vector((mx0, gy - 0.04, gz1 - 0.09)), Vector((mx1, gy - 0.04, gz1 - 0.09)), ruv)
        ny = max(4, int(round((y1 - y0 - 2 * cw) / 2.2)))
        for side, gx, sign in (("right", x1 - 0.18, +1.0), ("left", x0 + 0.18, -1.0)):
            if side not in open_sides:
                continue
            d0, d1 = (x1 - 0.26, gx + 0.06) if sign > 0 else (gx - 0.06, x0 + 0.26)
            add_box(bm_m, uv_m, d0, d1, y0 + cw, y1 - cw, gz0, gz0 + 0.09, UV_MAP["bronze_frame"])
            add_box(bm_m, uv_m, d0, d1, y0 + cw, y1 - cw, gz1 - 0.09, gz1, UV_MAP["bronze_frame"])
            for i in range(ny):
                by0 = (y0 + cw) + (y1 - y0 - 2 * cw) * (i / ny)
                by1 = (y0 + cw) + (y1 - y0 - 2 * cw) * ((i + 1) / ny)
                my0, my1 = by0 + (0.045 if i > 0 else 0.0), by1 - (0.045 if i < ny - 1 else 0.0)
                if i > 0:
                    add_box(bm_m, uv_m, d0, d1, by0 - 0.045, by0 + 0.045, gz0 + 0.09, gz1 - 0.09, UV_MAP["bronze_frame"])
                add_box(bm_m, uv_m, d0, d1, my0, my1, mid_z, mid_z + 0.08, UV_MAP["bronze_frame"])
                rc, rr = (i * 3 + 1) % 5, (i + (0 if sign > 0 else 2)) % 5
                ruv = (rc * 0.2 + 0.01, rr * 0.2 + 0.01, (rc + 1) * 0.2 - 0.01, (rr + 1) * 0.2 - 0.01)
                if sign > 0:
                    add_quad(bm_w, uv_w, Vector((gx - 0.04, my0, gz0 + 0.09)), Vector((gx - 0.04, my1, gz0 + 0.09)), Vector((gx - 0.04, my1, mid_z)), Vector((gx - 0.04, my0, mid_z)), ruv)
                    add_quad(bm_w, uv_w, Vector((gx - 0.04, my0, mid_z + 0.08)), Vector((gx - 0.04, my1, mid_z + 0.08)), Vector((gx - 0.04, my1, gz1 - 0.09)), Vector((gx - 0.04, my0, gz1 - 0.09)), ruv)
                else:
                    add_quad(bm_w, uv_w, Vector((gx + 0.04, my1, gz0 + 0.09)), Vector((gx + 0.04, my0, gz0 + 0.09)), Vector((gx + 0.04, my0, mid_z)), Vector((gx + 0.04, my1, mid_z)), ruv)
                    add_quad(bm_w, uv_w, Vector((gx + 0.04, my1, mid_z + 0.08)), Vector((gx + 0.04, my0, mid_z + 0.08)), Vector((gx + 0.04, my0, gz1 - 0.09)), Vector((gx + 0.04, my1, gz1 - 0.09)), ruv)
        for bm_l, uv_l in ((bm_l1, uv_l1), (bm_l2, uv_l2)):
            add_box(bm_l, uv_l, x0, x1, y0, y1, z0, z1, UV_MAP["spandrel"], fuv={"top": UV_MAP["roof_paver"], "back": UV_MAP["gable_ivory"]})

    # 9. Zero-Z-Fighting Connecting Structural Sky-Bridges (_Gls + LOD1/LOD2)
    for sb in spec.get("sky_bridges", []):
        x0, x1, y0, y1 = float(sb["x0"]), float(sb["x1"]), float(sb["y0"]), float(sb["y1"])
        z_deck = (floor_top(int(sb["base_floors"])) if "base_floors" in sb else resolve_z(sb["z_base"])) + float(sb.get("z_offset", 0.25))
        add_box(bm_m, uv_m, x0 + 0.02, x1 - 0.02, y0 + 0.15, y0 + 0.45, z_deck - 2.10, z_deck - 1.65, UV_MAP["bronze_frame"])
        add_box(bm_m, uv_m, x0 + 0.02, x1 - 0.02, y1 - 0.45, y1 - 0.15, z_deck - 2.10, z_deck - 1.65, UV_MAP["bronze_frame"])
        add_box(bm_m, uv_m, x0 + 0.01, x1 - 0.01, y0, y1, z_deck - 1.65, z_deck - 0.22, UV_MAP["ivory"], fuv={"bottom": UV_MAP["bronze_frame"]})
        add_box(bm_m, uv_m, x0 + 0.01, x1 - 0.01, y0 - 0.10, y1 + 0.10, z_deck - 0.22, z_deck + 0.15, UV_MAP["champagne"], fuv={"top": UV_MAP["roof_paver"]})
        for gy, sign in ((y0 + 0.10, -1.0), (y1 - 0.10, +1.0)):
            add_box(bm_m, uv_m, x0 + 0.02, x1 - 0.02, gy - 0.05, gy + 0.05, z_deck + 1.25, z_deck + 1.35, UV_MAP["bronze_frame"])
            for pi in range(4):
                px = x0 + 0.08 + (x1 - x0 - 0.16) * (pi / 3.0)
                add_box(bm_m, uv_m, px - 0.045, px + 0.045, gy - 0.045, gy + 0.045, z_deck + 0.15, z_deck + 1.25, UV_MAP["bronze_frame"])
            if sign < 0:
                add_quad(bm_g, uv_g, Vector((x0 + 0.08, gy, z_deck + 0.18)), Vector((x1 - 0.08, gy, z_deck + 0.18)), Vector((x1 - 0.08, gy, z_deck + 1.24)), Vector((x0 + 0.08, gy, z_deck + 1.24)), (0.05, 0.05, 0.95, 0.95))
            else:
                add_quad(bm_g, uv_g, Vector((x1 - 0.08, gy, z_deck + 0.18)), Vector((x0 + 0.08, gy, z_deck + 0.18)), Vector((x0 + 0.08, gy, z_deck + 1.24)), Vector((x1 - 0.08, gy, z_deck + 1.24)), (0.05, 0.05, 0.95, 0.95))
        for bm_l, uv_l in ((bm_l1, uv_l1), (bm_l2, uv_l2)):
            add_box(bm_l, uv_l, x0, x1, y0, y1, z_deck - 1.75, z_deck + 1.05, UV_MAP["ivory"])

    # 10. Rooftop Sky-Gardens (_Gra)
    for rg in spec.get("roof_gardens", []):
        x0, x1, y0, y1 = float(rg["x0"]), float(rg["x1"]), float(rg["y0"]), float(rg["y1"])
        zr = floor_top(int(rg["base_floors"])) if "base_floors" in rg else resolve_z(rg["z_base"])
        add_box(bm_m, uv_m, x0, x1, y0, y1, zr + 0.35, zr + 0.72, UV_MAP["gable_ivory"])
        add_quad(bm_gra, uv_gra, Vector((x0 + 0.25, y0 + 0.25, zr + 0.75)), Vector((x1 - 0.25, y0 + 0.25, zr + 0.75)), Vector((x1 - 0.25, y1 - 0.25, zr + 0.75)), Vector((x0 + 0.25, y1 - 0.25, zr + 0.75)), (0.05, 0.05, 0.95, 0.95))

    # 11. Standalone Solar Banks & Rooftop Vents
    for sb in spec.get("solar_banks", []):
        zb = resolve_z(sb["z_base"])
        add_box(bm_m, uv_m, float(sb["x0"]), float(sb["x1"]), float(sb["y0"]), float(sb["y1"]), zb, zb + float(sb.get("height", 0.6)), UV_MAP["solar"])
    for vt in spec.get("vents", []):
        zb = (floor_top(int(vt["base_floors"])) + 0.35) if "base_floors" in vt else resolve_z(vt["z_base"])
        add_cyl_z(bm_m, uv_m, float(vt["x"]), float(vt["y"]), zb, zb + float(vt.get("height", 1.05)), float(vt.get("r", 0.56)), 10, UV_MAP["silver_vent"])

    def finalize(bm, name: str, main_mat: bool = False):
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

    finalize(bm_m,   asset_name, main_mat=True)
    finalize(bm_w,   f"{asset_name}_Win")
    finalize(bm_g,   f"{asset_name}_Gls")
    finalize(bm_gra, f"{asset_name}_Gra")
    finalize(bm_l1,  f"{asset_name}_LOD1")
    finalize(bm_l2,  f"{asset_name}_LOD2")

    blend_out.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_out))
    print(f"[OK] 저장 완료: {blend_out}")


def main() -> int:
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    if len(argv) < 3 or argv[0] not in ("atlas", "build"):
        print("사용법:\n  cs2_arch_dsl.py atlas <spec.json> <out_tex_dir>\n  cs2_arch_dsl.py build <spec.json> <out_blend>", file=sys.stderr)
        return 1
    mode, spec_p, out_p = argv[0], Path(argv[1]).resolve(), Path(argv[2]).resolve()
    if mode == "atlas":
        generate_atlas(spec_p, out_p)
    else:
        build_blend(spec_p, out_p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
