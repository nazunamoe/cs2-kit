#!/usr/bin/env python3
"""
참고 사진 분석, 연락 시트(contact sheet) 생성, 파사드 원근 보정(rectify) 및 디라이팅 도구.

사용 예:
    1) 프로젝트 photos/ 폴더 전체 분석 및 contact_sheet.png 생성:
       python tools/analyze_photos.py inspect projects/seoul_brick_cafe

    2) 기울어진 건물 정면 사진을 정사(orthographic) 파사드로 원근 보정:
       python tools/analyze_photos.py rectify projects/seoul_brick_cafe/photos/front.jpg \
           --points "120,80;980,95;1010,1320;90,1310" \
           --out projects/seoul_brick_cafe/refs/front_rectified.png \
           --width 2048 --height 2048 --delight
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import ExifTags, Image, ImageDraw, ImageFont, ImageOps

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}

EXIF_TAG_MAP = {v: k for k, v in ExifTags.TAGS.items()}


def extract_exif_summary(img: Image.Image) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    try:
        exif = img.getexif()
    except Exception:
        return summary
    if not exif:
        return summary

    keys_of_interest = [
        "Make",
        "Model",
        "DateTimeOriginal",
        "DateTime",
        "FocalLength",
        "FocalLengthIn35mmFilm",
        "FNumber",
        "ExposureTime",
        "ISOSpeedRatings",
    ]
    for key in keys_of_interest:
        tag_id = EXIF_TAG_MAP.get(key)
        if tag_id is not None and tag_id in exif:
            val = exif.get(tag_id)
            if hasattr(val, "numerator") and hasattr(val, "denominator"):
                summary[key] = round(float(val), 2) if val.denominator else str(val)
            else:
                summary[key] = str(val).strip()
    return summary


def dominant_colors_hex(img_rgb: Image.Image, n_colors: int = 5) -> list[str]:
    small = img_rgb.copy()
    small.thumbnail((160, 160))
    quantized = small.quantize(colors=n_colors, method=Image.Quantize.MEDIANCUT)
    palette = quantized.getpalette() or []
    counts = quantized.getcolors() or []
    counts.sort(key=lambda item: item[0], reverse=True)
    hex_list: list[str] = []
    for _, idx in counts[:n_colors]:
        base = idx * 3
        if base + 2 < len(palette):
            r, g, b = palette[base], palette[base + 1], palette[base + 2]
            hex_list.append(f"#{r:02X}{g:02X}{b:02X}")
    return hex_list


def build_contact_sheet(
    items: list[tuple[Path, Image.Image, dict[str, Any]]],
    out_path: Path,
    cols: int = 3,
    thumb_w: int = 640,
    thumb_h: int = 480,
) -> None:
    if not items:
        return
    cols = max(1, min(cols, len(items)))
    rows = math.ceil(len(items) / cols)
    pad = 24
    header_h = 56
    caption_h = 54

    cell_w = thumb_w + pad
    cell_h = thumb_h + caption_h + pad
    canvas_w = cols * cell_w + pad
    canvas_h = header_h + rows * cell_h + pad

    canvas = Image.new("RGB", (canvas_w, canvas_h), (24, 26, 30))
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()

    draw.text(
        (pad, 18),
        f"Reference Photo Contact Sheet ({len(items)} images)",
        fill=(235, 238, 245),
        font=font,
    )

    for idx, (path, img_rgb, meta) in enumerate(items):
        r = idx // cols
        c = idx % cols
        x0 = pad + c * cell_w
        y0 = header_h + pad + r * cell_h

        # Frame background
        draw.rectangle(
            [x0 - 2, y0 - 2, x0 + thumb_w + 2, y0 + thumb_h + caption_h],
            fill=(36, 39, 46),
            outline=(70, 76, 88),
            width=1,
        )

        # Fit thumbnail preserving aspect ratio
        thumb = ImageOps.contain(img_rgb, (thumb_w, thumb_h), Image.Resampling.LANCZOS)
        tx = x0 + (thumb_w - thumb.width) // 2
        ty = y0 + (thumb_h - thumb.height) // 2
        canvas.paste(thumb, (tx, ty))

        # Caption
        label1 = f"[{idx + 1:02d}] {path.name}"
        label2 = (
            f"{meta['width']}x{meta['height']} "
            f"(AR {meta['aspect_ratio']:.2f}) | Luma {meta['mean_luma']:.0f}"
        )
        draw.text((x0 + 8, y0 + thumb_h + 6), label1, fill=(245, 245, 245), font=font)
        draw.text((x0 + 8, y0 + thumb_h + 24), label2, fill=(175, 182, 196), font=font)

        # Palette swatches on bottom-right of caption
        sw_x = x0 + thumb_w - 10
        sw_y = y0 + thumb_h + 10
        for hex_col in reversed(meta.get("dominant_colors", [])[:5]):
            sw_x -= 22
            draw.rectangle([sw_x, sw_y, sw_x + 18, sw_y + 18], fill=hex_col, outline=(200, 200, 200))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG", optimize=True)


def cmd_inspect(args: argparse.Namespace) -> int:
    project_dir = Path(args.project_dir).resolve()
    photos_dir = project_dir / "photos"
    refs_dir = project_dir / "refs"

    if not photos_dir.exists():
        print(f"오류: photos 폴더를 찾을 수 없습니다: {photos_dir}", file=sys.stderr)
        return 1

    photo_paths = sorted(
        p for p in photos_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
    )
    if not photo_paths:
        print(f"안내: {photos_dir} 에 분석할 이미지 파일이 없습니다.")
        return 0

    refs_dir.mkdir(parents=True, exist_ok=True)
    report_items: list[dict[str, Any]] = []
    sheet_items: list[tuple[Path, Image.Image, dict[str, Any]]] = []

    for idx, p in enumerate(photo_paths, start=1):
        with Image.open(p) as raw:
            exif = extract_exif_summary(raw)
            img = ImageOps.exif_transpose(raw).convert("RGB")
            w, h = img.size
            arr = np.asarray(img, dtype=np.float32)
            luma = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
            palette = dominant_colors_hex(img, n_colors=5)

            meta = {
                "index": idx,
                "filename": p.name,
                "relative_path": f"photos/{p.name}",
                "width": w,
                "height": h,
                "megapixels": round((w * h) / 1_000_000, 2),
                "aspect_ratio": round(w / h, 3) if h else 0.0,
                "orientation": "landscape" if w > h else ("portrait" if h > w else "square"),
                "mean_luma": round(float(luma.mean()), 1),
                "std_luma": round(float(luma.std()), 1),
                "dominant_colors": palette,
                "exif": exif,
            }
            report_items.append(meta)
            sheet_items.append((p, img.copy(), meta))

    report_json = refs_dir / "photos_report.json"
    report_json.write_text(
        json.dumps(
            {"project_dir": str(project_dir), "count": len(report_items), "photos": report_items},
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

    # Markdown report
    lines = [
        f"# 참고 사진 분석 리포트 ({project_dir.name})",
        "",
        f"- 총 사진 수: **{len(report_items)}장**",
        f"- 연락 시트: `refs/contact_sheet.png`",
        "",
        "| # | 파일명 | 해상도 | 비율 | 방향 | 평균 밝기 | 주요 컬러 팔레트 |",
        "| :-: | :--- | :---: | :---: | :---: | :---: | :--- |",
    ]
    for item in report_items:
        cols = " ".join(f"`{c}`" for c in item["dominant_colors"])
        lines.append(
            f"| {item['index']:02d} | `{item['filename']}` | {item['width']}×{item['height']} "
            f"| {item['aspect_ratio']:.2f} | {item['orientation']} | {item['mean_luma']:.0f} | {cols} |"
        )
    report_md = refs_dir / "photos_report.md"
    report_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    contact_sheet_path = refs_dir / "contact_sheet.png"
    build_contact_sheet(sheet_items, contact_sheet_path, cols=args.cols)

    print(f"[OK] 사진 {len(report_items)}장 분석 완료:")
    print(f"     - JSON 리포트 : {report_json}")
    print(f"     - MD 리포트   : {report_md}")
    print(f"     - 연락 시트   : {contact_sheet_path}")
    return 0


def parse_points(points_str: str) -> np.ndarray:
    pairs = [tok.strip() for tok in points_str.split(";") if tok.strip()]
    if len(pairs) != 4:
        raise ValueError("4개의 꼭짓점 좌표가 필요합니다 (좌상;우상;우하;좌하).")
    pts = []
    for pair in pairs:
        parts = [v.strip() for v in pair.split(",")]
        if len(parts) != 2:
            raise ValueError(f"좌표 형식 오류: '{pair}' (예: 120,80)")
        pts.append([float(parts[0]), float(parts[1])])
    return np.array(pts, dtype=np.float32)


def gentle_delight_bgr(img_bgr: np.ndarray, strength: float = 0.6) -> np.ndarray:
    """LAB 명도 채널의 저주파 조명 기울기(그림자/직사광)를 부드럽게 중화합니다."""
    lab = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    l_chan, a_chan, b_chan = cv2.split(lab)

    sigma = max(img_bgr.shape[0], img_bgr.shape[1]) * 0.08
    sigma = max(15.0, sigma)
    low_freq = cv2.GaussianBlur(l_chan, (0, 0), sigmaX=sigma, sigmaY=sigma)
    mean_l = float(np.mean(l_chan))

    # Neutralize slow illumination variation while keeping local contrast
    normalized_l = l_chan - low_freq + mean_l
    blended_l = (1.0 - strength) * l_chan + strength * normalized_l
    blended_l = np.clip(blended_l, 25.0, 235.0)

    merged = cv2.merge([blended_l, a_chan, b_chan]).astype(np.uint8)
    return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)


def cmd_rectify(args: argparse.Namespace) -> int:
    in_path = Path(args.image).resolve()
    out_path = Path(args.out).resolve()
    if not in_path.exists():
        print(f"오류: 입력 이미지를 찾을 수 없습니다: {in_path}", file=sys.stderr)
        return 1

    try:
        src_pts = parse_points(args.points)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1

    # Load via PIL first to respect EXIF orientation & unicode Windows paths
    with Image.open(in_path) as raw:
        rgb = np.asarray(ImageOps.exif_transpose(raw).convert("RGB"))
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

    # Auto-calculate output size if not specified
    w_top = float(np.linalg.norm(src_pts[1] - src_pts[0]))
    w_bot = float(np.linalg.norm(src_pts[2] - src_pts[3]))
    h_left = float(np.linalg.norm(src_pts[3] - src_pts[0]))
    h_right = float(np.linalg.norm(src_pts[2] - src_pts[1]))

    out_w = args.width or max(64, int(round(max(w_top, w_bot))))
    out_h = args.height or max(64, int(round(max(h_left, h_right))))

    dst_pts = np.array(
        [[0, 0], [out_w - 1, 0], [out_w - 1, out_h - 1], [0, out_h - 1]],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(src_pts, dst_pts)
    warped = cv2.warpPerspective(
        bgr,
        matrix,
        (out_w, out_h),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_REPLICATE,
    )

    if args.delight:
        warped = gentle_delight_bgr(warped, strength=args.delight_strength)

    out_rgb = cv2.cvtColor(warped, cv2.COLOR_BGR2RGB)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(out_rgb).save(out_path, format="PNG")
    print(f"[OK] 원근 보정 파사드 저장 완료: {out_path} ({out_w}x{out_h})")
    return 0


def cmd_sheet(args: argparse.Namespace) -> int:
    """특정 접두사(예: etype) 사진만 1장의 토큰 절약형 고선명 컴팩트 시트로 묶어 저장합니다."""
    project_dir = Path(args.project_dir).resolve()
    photos_dir = project_dir / "photos"
    refs_dir = project_dir / "refs"
    if not photos_dir.exists():
        print(f"오류: photos 폴더 없음: {photos_dir}", file=sys.stderr)
        return 1

    prefix = args.prefix.lower()
    matched = sorted(
        p for p in photos_dir.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS and p.name.lower().startswith(prefix)
    )
    if not matched:
        print(f"오류: '{args.prefix}' 접두사 사진이 없습니다: {photos_dir}", file=sys.stderr)
        return 1

    items = []
    for idx, p in enumerate(matched, start=1):
        with Image.open(p) as raw:
            img = ImageOps.exif_transpose(raw).convert("RGB")
            w, h = img.size
            arr = np.asarray(img, dtype=np.float32)
            luma = float((0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]).mean())
            meta = {
                "width": w,
                "height": h,
                "aspect_ratio": w / h if h else 1.0,
                "mean_luma": luma,
                "dominant_colors": dominant_colors_hex(img, n_colors=4),
            }
            items.append((p, img.copy(), meta))

    out_path = Path(args.out).resolve() if args.out else (refs_dir / f"sheet_{args.prefix}.png")
    build_contact_sheet(items, out_path, cols=args.cols, thumb_w=args.thumb_w, thumb_h=args.thumb_h)
    print(f"[OK] 컴팩트 시트 생성 ({len(items)}장 -> 1장): {out_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="건물 참고 사진 분석 및 원근 보정 도구")
    sub = parser.add_subparsers(dest="command", required=True)

    p_inspect = sub.add_parser("inspect", help="프로젝트 photos/ 폴더 분석 및 연락 시트 생성")
    p_inspect.add_argument("project_dir", help="프로젝트 디렉터리 (예: projects/seoul_brick_cafe)")
    p_inspect.add_argument("--cols", type=int, default=3, help="연락 시트 열 수 (기본값: 3)")
    p_inspect.set_defaults(func=cmd_inspect)

    p_sheet = sub.add_parser("sheet", help="특정 타입 접두사 사진만 1장의 컴팩트 시트로 결합 (토큰 절약)")
    p_sheet.add_argument("project_dir", help="프로젝트 디렉터리")
    p_sheet.add_argument("--prefix", required=True, help="파일명 접두사 (예: etype)")
    p_sheet.add_argument("--cols", type=int, default=3, help="열 수 (기본 3)")
    p_sheet.add_argument("--thumb-w", type=int, default=560, help="썸네일 가로 (기본 560)")
    p_sheet.add_argument("--thumb-h", type=int, default=560, help="썸네일 세로 (기본 560)")
    p_sheet.add_argument("--out", help="출력 경로 (기본: refs/sheet_<prefix>.png)")
    p_sheet.set_defaults(func=cmd_sheet)

    p_rect = sub.add_parser("rectify", help="4점 지정 원근 보정으로 정사 파사드 텍스처 추출")
    p_rect.add_argument("image", help="입력 사진 경로")
    p_rect.add_argument(
        "--points",
        required=True,
        help="4개 꼭짓점 좌표 'x1,y1;x2,y2;x3,y3;x4,y4' (시계방향: 좌상;우상;우하;좌하)",
    )
    p_rect.add_argument("--out", required=True, help="출력 PNG 경로")
    p_rect.add_argument("--width", type=int, default=0, help="출력 가로 픽셀 (0=자동)")
    p_rect.add_argument("--height", type=int, default=0, help="출력 세로 픽셀 (0=자동)")
    p_rect.add_argument("--delight", action="store_true", help="조명/그림자 완만 보정(디라이팅) 적용")
    p_rect.add_argument(
        "--delight-strength",
        type=float,
        default=0.6,
        help="디라이팅 강도 0.0~1.0 (기본값: 0.6)",
    )
    p_rect.set_defaults(func=cmd_rectify)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
