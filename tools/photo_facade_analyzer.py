#!/usr/bin/env python3
"""
사진 전용 프로젝트용 입면 정밀 분석기 (tools/photo_facade_analyzer.py).

정사영(원근 보정된) 입면 사진 1장에서 층 피치/슬래브 위상 -> 개구부 열(column) 분할 ->
각 열을 glass(창) / louver(루버창) / dark_paint(창간 도색) / ivory(벽체)로 판별하고
창살(멀리언/트랜섬), 개구부 상·하단 높이, 슬랫 피치를 측정하여
cs2_arch_dsl / theh_arch_lib 의 베이 열 목록(kind 접미사 _pl/_pr/_pb 포함)을 제안합니다.

서브커맨드:
  analyze  입면 전체 분석 -> analysis.json, overlay.png, sheet_N.png(육안 검수용), suggested_cols.py
  probe    단일 개구부 근접 사진 1장의 루버/유리/도색 판정 + 창살 측정
  diff     두 analysis.json(사진 vs 렌더) 비교 -> 불일치 열 리포트 (불일치 시 exit 1)

사용 예:
  python tools/analyze_photos.py rectify raw.jpg --points "..." --out refs/front.png   # 먼저 원근 보정
  python tools/photo_facade_analyzer.py analyze refs/front.png --width-m 47.2 --floors 22 --crop 0.1,0.1,0.9,0.7 --out refs/front_an
  python tools/photo_facade_analyzer.py probe closeups/bay03.jpg --px-per-m 120
  python tools/photo_facade_analyzer.py diff refs/front_an/analysis.json renders/front_an/analysis.json

정확도 팁: 루버 슬랫 피치(0.10~0.20m)를 판별하려면 해상도 >= 60 px/m 권장.
부족하면 개구부 근접 사진으로 probe 를 사용하세요. confidence < 0.6 또는 review=true 열은 반드시 육안 확인.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

LABEL_COLOR = {"glass": (40, 200, 255), "louver": (255, 150, 30), "dark_paint": (220, 60, 200), "ivory": (200, 200, 200)}


# ----------------------------------------------------------------------------- helpers
def _smooth(x: np.ndarray, sigma: float, circular: bool = False) -> np.ndarray:
    sigma = max(0.5, float(sigma))
    r = int(sigma * 3) + 1
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    xp = np.pad(x, r, mode="wrap" if circular else "reflect")
    return np.convolve(xp, k, mode="valid")


def _peaks(p: np.ndarray, prom: float) -> list[int]:
    n, out = len(p), []
    w = max(2, n // 12)
    for i in range(1, n - 1):
        if p[i] > p[i - 1] and p[i] >= p[i + 1]:
            lo = min(p[max(0, i - w): i + 1].min(), p[i: min(n, i + w + 1)].min())
            if p[i] - lo >= prom:
                out.append(i)
    return out


def classify_patch(patch: np.ndarray, px_per_m_y: float, px_per_m_x: float, ivory_luma: float) -> dict:
    """patch: BGR uint8/float 개구부(또는 도색/벽체) 영역. 슬랫 주기성/청색 반사/균일도로 판별."""
    p = patch.astype(np.float32)
    g = p.mean(axis=2)
    h, w = g.shape
    x0, x1 = int(w * 0.15), max(int(w * 0.15) + 1, int(w * 0.85))
    prof = g[:, x0:x1].mean(axis=1)
    ds = _smooth(prof - _smooth(prof, max(2.0, h / 6)), 0.8)
    std = float(ds.std())
    prom = max(3.5, 0.9 * std)
    pk = _peaks(ds, prom)
    sp = np.diff(pk).astype(np.float32)
    cv = float(sp.std() / sp.mean()) if len(sp) >= 3 else 9.0
    pitch_m = float(sp.mean() / px_per_m_y) if len(sp) >= 1 else 0.0
    # 자기상관으로 슬랫 피치 강건 추정 (노이즈 피크 중복 계수 방지)
    ac = np.correlate(ds, ds, mode="full")[h - 1:]
    ac = ac / max(ac[0], 1e-6)
    ac_lag, ac_val = 0, 0.0
    neg = np.where(ac < 0)[0]
    if len(neg):
        for lag in range(int(neg[0]) + 1, h // 2):
            if ac[lag] > ac[lag - 1] and ac[lag] >= ac[min(lag + 1, h - 1)] and ac[lag] > 0.25:
                ac_lag, ac_val = lag, float(ac[lag])
                break
    if ac_lag:
        pitch_m = ac_lag / px_per_m_y
        n_blades = int(round(h / ac_lag))
    else:
        n_blades = len(pk)
    blue = float((p[..., 0].mean() - p[..., 2].mean()) / 255.0)
    lum = float(g.mean())
    dark_ratio = lum / max(ivory_luma, 1.0)
    plausible_pitch = 0.05 <= pitch_m <= 0.40
    louver_strong = n_blades >= 4 and plausible_pitch and ((ac_val >= 0.4) or (len(pk) >= 4 and cv < 0.45))
    louver_weak = n_blades >= 3 and plausible_pitch and (ac_val >= 0.25 or cv < 0.7)

    if louver_strong and blue < 0.10:
        label, conf = "louver", min(1.0, 0.55 + 0.1 * n_blades + 0.4 * ac_val)
    elif dark_ratio >= 0.86 and std < 6:
        label, conf = "ivory", 0.8
    elif std < 5.0 and blue < 0.05 and len(pk) <= 1:
        label, conf = "dark_paint", min(1.0, 0.65 + (6 - std) * 0.05)
    else:
        label = "glass"
        conf = float(min(1.0, 0.45 + blue * 3.0 + min(std, 20) * 0.015 - (0.15 if louver_weak else 0)))
    review = bool(louver_weak and label != "louver") or conf < 0.6

    # 창살: 세로 멀리언(좁은 수직 피크), 가로 트랜섬(비주기 강한 수평 피크)
    mull, trans = [], []
    if label == "glass" and w >= 8 and h >= 8:
        cp = g[int(h * 0.2): int(h * 0.8)].mean(axis=0)
        cd = _smooth(cp - _smooth(cp, max(2.0, w / 6)), 0.8)
        for i in _peaks(np.abs(cd), max(3.0, 1.2 * cd.std())):
            f = i / max(w - 1, 1)
            if 0.12 < f < 0.88:
                mull.append(round(f, 3))
        for i in _peaks(np.abs(ds), max(6.0, 2.2 * std)):
            f = i / max(h - 1, 1)
            if 0.12 < f < 0.88 and ac_val < 0.25:
                trans.append(round(f, 3))
    return {
        "label": label, "confidence": round(conf, 2), "review": review,
        "blade_count": n_blades, "blade_pitch_m": round(pitch_m, 3), "blade_regularity_cv": round(cv, 2), "blade_autocorr": round(ac_val, 2),
        "blue_bias": round(blue, 3), "luma_ratio": round(dark_ratio, 2), "vstd": round(std, 1),
        "mullion_x_frac": mull, "transom_y_frac": trans,
    }


def find_pitch_and_phase(ivory_row: np.ndarray, pitch0: float):
    best = None
    for pitch in np.linspace(pitch0 * 0.82, pitch0 * 1.18, 121):
        n = max(8, int(round(pitch)))
        fold, cnt = np.zeros(n), np.zeros(n)
        idx = np.minimum((np.arange(len(ivory_row)) % pitch).astype(int), n - 1)
        np.add.at(fold, idx, ivory_row)
        np.add.at(cnt, idx, 1)
        fold /= np.maximum(cnt, 1)
        sm = _smooth(fold, n * 0.03, circular=True)
        contrast = float(sm.max() - sm.min())
        if best is None or contrast > best[0]:
            best = (contrast, pitch, sm, int(np.argmax(sm)))
    return best[1], best[2], best[3], best[0]


# ----------------------------------------------------------------------------- analyze
def cmd_analyze(a: argparse.Namespace) -> int:
    im = cv2.imread(a.image, cv2.IMREAD_COLOR)
    if im is None:
        print(f"[ERR] 이미지를 열 수 없습니다: {a.image}")
        return 1
    if a.crop:
        v = [float(t) for t in a.crop.split(",")]
        H0, W0 = im.shape[:2]
        if max(v) <= 1.0:
            v = [v[0] * W0, v[1] * H0, v[2] * W0, v[3] * H0]
        im = im[int(v[1]): int(v[3]), int(v[0]): int(v[2])]
    sc = a.work_width / im.shape[1]
    im = cv2.resize(im, (a.work_width, int(im.shape[0] * sc)), interpolation=cv2.INTER_CUBIC if sc > 1 else cv2.INTER_AREA)
    H, W = im.shape[:2]
    gray = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    sat = cv2.cvtColor(im, cv2.COLOR_BGR2HSV)[..., 1].astype(np.float32) / 255.0
    ivory_luma = a.ivory_luma or float(np.percentile(gray, 85) * 0.88)
    pitch0 = a.pitch_px or H / a.floors
    ivory = ((gray > ivory_luma) & (sat < 0.42)).astype(np.float32)
    pitch, sm, t_s, contrast = find_pitch_and_phase(ivory.mean(axis=1), pitch0)
    if not a.ivory_luma:  # 2-pass: 슬래브 행(아이보리 100%)의 실제 밝기로 임계값 재보정 후 위상 재탐색
        yy = (np.arange(H) - t_s) % pitch
        slab = (yy < 0.06 * pitch) | (yy > 0.94 * pitch)
        ivory_luma = float(np.percentile(gray[slab], 65) * 0.88)
        ivory = ((gray > ivory_luma) & (sat < 0.42)).astype(np.float32)
        pitch, sm, t_s, contrast = find_pitch_and_phase(ivory.mean(axis=1), pitch)
    n = len(sm)
    fr = np.roll(sm, -t_s)
    thr = fr.min() + 0.45 * (fr.max() - fr.min())
    amin = int(np.argmin(fr))
    lo = hi = amin
    while lo > 0 and fr[lo - 1] < thr:
        lo -= 1
    while hi < n - 1 and fr[hi + 1] < thr:
        hi += 1
    band_a, band_b = lo, hi + 1  # 슬래브 중심(위쪽 층경계)에서 아래로의 개구부 밴드 [a,b)
    ys = [int(round(t_s + j * pitch)) for j in range(-1, int(H / pitch) + 2)]
    floors = [(y, int(round(y + pitch))) for y in ys if y >= 0 and int(round(y + pitch)) <= H]
    if len(floors) < 3:
        print("[WARN] 완전한 층이 3개 미만입니다. --floors/--crop 을 확인하세요.")
    px_m_x = W / a.width_m
    px_m_y = pitch / a.floor_h
    ph = int(round(pitch))

    def floor_patch(j: int) -> np.ndarray:
        y0, y1 = floors[j]
        return cv2.resize(im[y0:y1], (W, ph)).astype(np.float32)

    stack = np.stack([floor_patch(j) for j in range(len(floors))])  # (F, ph, W, 3)
    mean_floor = stack.mean(axis=0)
    band = slice(band_a + max(1, int(0.06 * (band_b - band_a))), band_b - max(1, int(0.06 * (band_b - band_a))))
    mean_band = mean_floor[band]
    gray_mean_col = mean_band.mean(axis=2).mean(axis=0)
    non_ivory = _smooth(gray_mean_col, 2.0) < ivory_luma * 0.97

    # 1) 비아이보리 연속 구간 -> 2) 블록 단위 라벨 -> 3) 병합/재판정
    blk = max(4, int(0.18 * px_m_x))
    runs_px, x = [], 0
    while x < W:
        if non_ivory[x]:
            e = x
            while e < W and non_ivory[e]:
                e += 1
            if (e - x) / px_m_x >= a.min_run_m:
                runs_px.append((x, e))
            x = e
        else:
            x += 1
    runs = []
    for (x0, x1) in runs_px:
        labs = []
        for bx in range(x0, x1, blk):
            bx1 = min(x1, bx + blk)
            if bx1 - bx < 3:
                continue
            c = classify_patch(mean_band[:, bx:bx1], px_m_y, px_m_x, ivory_luma)
            labs.append((bx, bx1, c["label"] if c["label"] != "ivory" else "dark_paint"))
        for i in range(1, len(labs) - 1):  # 3-블록 다수결
            if labs[i - 1][2] == labs[i + 1][2] != labs[i][2]:
                labs[i] = (labs[i][0], labs[i][1], labs[i - 1][2])
        cur = None
        for bx, bx1, lb in labs:
            if cur and cur[2] == lb:
                cur[1] = bx1
            else:
                if cur:
                    runs.append(cur)
                cur = [bx, bx1, lb]
        if cur:
            runs.append(cur)
    out_runs = []
    for (x0, x1, _lb) in runs:
        if (x1 - x0) / px_m_x < a.min_run_m:
            continue
        pm = mean_band[:, x0:x1]
        c = classify_patch(pm, px_m_y, px_m_x, ivory_luma)
        inner = mean_floor[:, x0 + int((x1 - x0) * 0.2): max(x0 + int((x1 - x0) * 0.2) + 1, x1 - int((x1 - x0) * 0.2))]
        rowl = _smooth(inner.mean(axis=2).mean(axis=1), 1.0)
        dk = rowl < ivory_luma * 0.97
        best, i = (0, 0), 0
        while i < len(dk):
            if dk[i]:
                j = i
                while j < len(dk) and dk[j]:
                    j += 1
                if j - i > best[1] - best[0]:
                    best = (i, j)
                i = j
            else:
                i += 1
        head_u, sill_u = best  # 위쪽 슬래브 중심 기준 픽셀
        out_runs.append({
            "x0_m": round(a.x0_m + x0 / px_m_x, 2), "x1_m": round(a.x0_m + x1 / px_m_x, 2),
            "width_m": round((x1 - x0) / px_m_x, 2),
            "sill_m": round((ph - sill_u) / px_m_y, 2), "head_m": round((ph - head_u) / px_m_y, 2),
            "px": [x0, x1], **c,
        })
    # 층별 일관성(같은 열을 층마다 재판정, 일치 비율)
    for r in out_runs:
        x0, x1 = r["px"]
        agree = 0
        for j in range(len(floors)):
            pj = stack[j][band, x0:x1]
            agree += classify_patch(pj, px_m_y, px_m_x, ivory_luma)["label"] == r["label"]
        r["floor_agreement"] = round(agree / max(len(floors), 1), 2)
        if r["floor_agreement"] < 0.6:
            r["review"] = True

    result = {
        "image": a.image, "width_m": a.width_m, "x0_m": a.x0_m, "floor_h_m": a.floor_h, "floors_analyzed": len(floors),
        "px_per_m": [round(px_m_x, 1), round(px_m_y, 1)], "ivory_luma": round(ivory_luma, 1),
        "pitch_px": round(pitch, 2), "pitch_contrast": round(contrast, 3),
        "opening_band_frac": [round(band_a / pitch, 3), round(band_b / pitch, 3)],
        "runs": out_runs,
    }
    if px_m_x < 45:
        result["warning"] = f"해상도 {px_m_x:.0f} px/m: 루버 슬랫 판별 불가 가능성 -> 근접 사진 probe 권장"
    odir = Path(a.out)
    odir.mkdir(parents=True, exist_ok=True)
    (odir / "analysis.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    # overlay
    ov = Image.fromarray(cv2.cvtColor(im, cv2.COLOR_BGR2RGB)).convert("RGBA")
    layer = Image.new("RGBA", ov.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for i, r in enumerate(out_runs):
        col = LABEL_COLOR.get(r["label"], (255, 255, 255))
        for (y0, _y1) in floors:
            d.rectangle([r["px"][0], y0 + band_a, r["px"][1], y0 + band_b], fill=col + (70,), outline=col + (200,))
        d.text((r["px"][0] + 2, max(0, floors[0][0] + band_a - 12)), f"{i}", fill=(255, 255, 0, 255))
    ov = Image.alpha_composite(ov, layer).convert("RGB")
    if ov.width > 1600:
        ov = ov.resize((1600, int(ov.height * 1600 / ov.width)))
    ov.save(odir / "overlay.png")

    # 육안 검수 시트 (판정 불확실/루버/도색 우선, 최대 8열씩, 폭 <= 640)
    rows, fidx = [], [0, len(floors) // 2, max(0, len(floors) - 1)]
    for i, r in enumerate(out_runs):
        x0, x1 = r["px"]
        tiles = [mean_band[:, x0:x1]] + [stack[j][band, x0:x1] for j in fidx]
        tiles = [np.clip(t, 0, 255).astype(np.uint8) for t in tiles]
        tiles = [cv2.resize(t, (max(8, min(150, int(t.shape[1] * 96 / max(t.shape[0], 1)))), 96)) for t in tiles]
        row = Image.new("RGB", (sum(t.shape[1] for t in tiles) + 6 * len(tiles) + 230, 100), (25, 25, 25))
        xx = 2
        for t in tiles:
            row.paste(Image.fromarray(cv2.cvtColor(t, cv2.COLOR_BGR2RGB)), (xx, 2))
            xx += t.shape[1] + 6
        ImageDraw.Draw(row).text((xx + 4, 8), f"#{i} {r['label']} c={r['confidence']}{' REVIEW' if r['review'] else ''}\n"
                                 f"x={r['x0_m']}..{r['x1_m']} w={r['width_m']}m\nblades={r['blade_count']} "
                                 f"p={r['blade_pitch_m']}m cv={r['blade_regularity_cv']}\nblue={r['blue_bias']} agree={r['floor_agreement']}",
                                 fill=(255, 255, 255))
        rows.append(row)
    for s in range(0, len(rows), 8):
        chunk = rows[s: s + 8]
        sheet = Image.new("RGB", (max(r.width for r in chunk), 102 * len(chunk)), (10, 10, 10))
        for k, r in enumerate(chunk):
            sheet.paste(r, (0, k * 102))
        sheet.save(odir / f"sheet_{s // 8}.png")

    (odir / "suggested_cols.py").write_text(suggest_cols(out_runs, a.x0_m, a.width_m), encoding="utf-8")
    print(f"[OK] {len(out_runs)} runs, floors={len(floors)}, pitch={pitch:.1f}px, px/m={px_m_x:.0f}, "
          f"review={sum(r['review'] for r in out_runs)} -> {odir}")
    for i, r in enumerate(out_runs):
        print(f"  #{i} {r['label']:<10} x={r['x0_m']:+.1f}..{r['x1_m']:+.1f} w={r['width_m']:.1f}m sill={r['sill_m']:.2f} "
              f"head={r['head_m']:.2f} blades={r['blade_count']}(p={r['blade_pitch_m']}) mull={r['mullion_x_frac']} "
              f"trans={r['transom_y_frac']} conf={r['confidence']} agree={r['floor_agreement']}{' REVIEW' if r['review'] else ''}")
    return 0


# ----------------------------------------------------------------------------- DSL suggestion
def _kind(r: dict) -> str:
    w, hf = r["width_m"], r["head_m"] - r["sill_m"]
    if r["label"] == "louver":
        return "ac_wide" if hf < 1.3 else "louver"
    if hf < 1.35:
        return "small_sq" if w <= 1.3 else "med"
    if w <= 1.2:
        return "tall_narrow"
    return "med" if w <= 2.4 else "wide"


def suggest_cols(runs: list[dict], x0_m: float, width_m: float) -> str:
    x_end = x0_m + width_m
    groups, cur = [], []
    for r in runs:
        if cur and r["x0_m"] - cur[-1]["x1_m"] > 0.25:
            groups.append(cur)
            cur = []
        cur.append(r)
    if cur:
        groups.append(cur)
    bays = []
    for g in groups:
        ops = [r for r in g if r["label"] in ("glass", "louver")]
        if not ops:
            continue
        paint_w = sum(r["width_m"] for r in g if r["label"] == "dark_paint")
        total = g[-1]["x1_m"] - g[0]["x0_m"]
        dark_core = total >= 3.0 and paint_w >= 0.4 * total
        for k, o in enumerate(ops):
            li, ri = g.index(o) - 1, g.index(o) + 1
            lp = g[li] if li >= 0 and g[li]["label"] == "dark_paint" else None
            rp = g[ri] if ri < len(g) and g[ri]["label"] == "dark_paint" else None
            a0 = (lp["x0_m"] + lp["x1_m"]) / 2 if lp and k > 0 else (lp["x0_m"] if lp else o["x0_m"] - 0.4)
            a1 = (rp["x0_m"] + rp["x1_m"]) / 2 if rp and k < len(ops) - 1 else (rp["x1_m"] if rp else o["x1_m"] + 0.4)
            kind = _kind(o)
            if dark_core:
                kind = {"med": "dark_win", "wide": "dark_win", "tall_narrow": "dark_win", "small_sq": "dark_sq", "ac_wide": "dark_vent"}.get(kind, kind)
            else:
                kind += "_pb" if (lp and rp) else "_pl" if lp else "_pr" if rp else ""
            bays.append([round(a0, 1), round(a1, 1), kind])
    # 인접 glass+louver(도색/아이보리 틈 없음) -> ac_left / ac_right 결합 베이
    merged, i = [], 0
    while i < len(bays):
        if i + 1 < len(bays) and abs(bays[i][1] - bays[i + 1][0]) < 0.45:
            ka, kb = bays[i][2].split("_p")[0], bays[i + 1][2].split("_p")[0]
            if ka == "louver" and kb in ("med", "wide", "tall_narrow"):
                merged.append([bays[i][0], bays[i + 1][1], "ac_left"]); i += 2; continue
            if kb == "louver" and ka in ("med", "wide", "tall_narrow"):
                merged.append([bays[i][0], bays[i + 1][1], "ac_right"]); i += 2; continue
        merged.append(bays[i]); i += 1
    cols, x = [], x0_m
    for b in merged:
        if b[0] - x >= 0.3:
            cols.append((round(x, 1), b[0], "solid_w"))
        elif cols and b[0] - x > 0.0:
            b[0] = round(x, 1)
        cols.append((max(b[0], round(x, 1)), b[1], b[2]))
        x = b[1]
    if x_end - x >= 0.3:
        cols.append((round(x, 1), round(x_end, 1), "solid_w"))
    lines = ["# 자동 제안(검증 필수): REVIEW 표시 열과 overlay.png / sheet_*.png 를 육안 확인 후 사용",
             "cols = ["] + [f"    ({a:+.1f}, {b:+.1f}, \"{k}\")," for a, b, k in cols] + ["]"]
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- probe / diff
def cmd_probe(a: argparse.Namespace) -> int:
    im = cv2.imread(a.image, cv2.IMREAD_COLOR)
    if im is None:
        print(f"[ERR] 이미지를 열 수 없습니다: {a.image}")
        return 1
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    ivory = a.ivory_luma or float(np.percentile(g, 90))
    c = classify_patch(im, a.px_per_m, a.px_per_m, ivory)
    print(json.dumps(c, ensure_ascii=False, indent=1))
    verdict = {"louver": "루버창(수평 슬랫 그릴)", "glass": "유리창", "dark_paint": "도색 벽체(개구부 아님)", "ivory": "아이보리 벽체"}[c["label"]]
    print(f"[판정] {verdict} (conf={c['confidence']}{', 육안 재확인 필요' if c['review'] else ''})")
    return 0


def cmd_diff(a: argparse.Namespace) -> int:
    ra = json.loads(Path(a.a).read_text(encoding="utf-8"))["runs"]
    rb = json.loads(Path(a.b).read_text(encoding="utf-8"))["runs"]
    bad = 0

    def iou(p, q):
        i = max(0.0, min(p["x1_m"], q["x1_m"]) - max(p["x0_m"], q["x0_m"]))
        return i / max(p["x1_m"] - p["x0_m"] + q["x1_m"] - q["x0_m"] - i, 1e-6)

    for i, p in enumerate(ra):
        q = max(rb, key=lambda t: iou(p, t), default=None)
        if q is None or iou(p, q) < 0.4:
            print(f"[MISSING] ref#{i} {p['label']} x={p['x0_m']}..{p['x1_m']} 가 결과물에 없음")
            bad += 1
        elif q["label"] != p["label"]:
            print(f"[CLASS] ref#{i} x={p['x0_m']}..{p['x1_m']}: ref={p['label']} vs out={q['label']}")
            bad += 1
        elif abs(q["width_m"] - p["width_m"]) > a.tol_m:
            print(f"[WIDTH] ref#{i} {p['label']} x={p['x0_m']}: ref={p['width_m']}m vs out={q['width_m']}m")
            bad += 1
    for j, q in enumerate(rb):
        if max((iou(q, p) for p in ra), default=0) < 0.4:
            print(f"[EXTRA] out#{j} {q['label']} x={q['x0_m']}..{q['x1_m']} 가 사진에 없음")
            bad += 1
    print(f"[diff] mismatches={bad}")
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("analyze")
    s.add_argument("image")
    s.add_argument("--width-m", type=float, required=True, help="크롭된 입면의 실제 폭(m)")
    s.add_argument("--floors", type=float, required=True, help="크롭 영역 내 대략적인 층 수")
    s.add_argument("--floor-h", type=float, default=3.0)
    s.add_argument("--x0-m", type=float, default=0.0, help="왼쪽 끝 X 좌표(m), DSL 좌표 맞춤용")
    s.add_argument("--crop", help="x0,y0,x1,y1 (0~1 비율 또는 px)")
    s.add_argument("--work-width", type=int, default=2400)
    s.add_argument("--pitch-px", type=float)
    s.add_argument("--ivory-luma", type=float)
    s.add_argument("--min-run-m", type=float, default=0.3)
    s.add_argument("--out", default="facade_analysis")
    s.set_defaults(fn=cmd_analyze)
    p = sub.add_parser("probe")
    p.add_argument("image")
    p.add_argument("--px-per-m", type=float, required=True)
    p.add_argument("--ivory-luma", type=float)
    p.set_defaults(fn=cmd_probe)
    d = sub.add_parser("diff")
    d.add_argument("a")
    d.add_argument("b")
    d.add_argument("--tol-m", type=float, default=0.35)
    d.set_defaults(fn=cmd_diff)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
