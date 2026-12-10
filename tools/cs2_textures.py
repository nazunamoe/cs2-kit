#!/usr/bin/env python3
"""
Cities: Skylines II 공식 5종 PBR 텍스처 패킹/변환 도구.

생성 파일 (대소문자 엄수):
  - <AssetName>_BaseColor.png   (RGBA: RGB=Albedo, A=Opacity)
  - <AssetName>_ControlMask.png (RGBA: R/G/B=ColorMask 1~3, A=SnowRemove[255=눈방지,0=적설])
  - <AssetName>_MaskMap.png     (RGBA: R=Metallic, G=Coat, B=0고정, A=Glossiness[1-Roughness])
  - <AssetName>_Normal.png      (RGB : OpenGL +Y Up, 기본 평면 128,128,255)
  - <AssetName>_Emissive.png    (RGB : 자체 발광, 비발광 0,0,0)

사용 예:
  python tools/cs2_textures.py pack --asset-name SeoulBrickCafe \
      --from-dir projects/seoul_brick_cafe/textures \
      --out-dir projects/seoul_brick_cafe/export --size 2048

  python tools/cs2_textures.py height-to-normal height.png normal.png --strength 3.0
  python tools/cs2_textures.py downscale-lod projects/seoul_brick_cafe/export SeoulBrickCafe --size 512
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

VALID_SIZES = {512, 1024, 2048, 4096}
TEXTURE_SUFFIXES = ["BaseColor", "ControlMask", "MaskMap", "Normal", "Emissive"]


def load_rgb(path: Path, size: tuple[int, int]) -> np.ndarray:
    with Image.open(path) as img:
        rgb = img.convert("RGB")
        if rgb.size != size:
            rgb = rgb.resize(size, Image.Resampling.LANCZOS)
        return np.asarray(rgb, dtype=np.uint8)


def load_gray(path: Path, size: tuple[int, int]) -> np.ndarray:
    with Image.open(path) as img:
        gray = img.convert("L")
        if gray.size != size:
            gray = gray.resize(size, Image.Resampling.LANCZOS)
        return np.asarray(gray, dtype=np.uint8)


def height_to_opengl_normal(height_u8: np.ndarray, strength: float = 2.5) -> np.ndarray:
    """그레이스케일 높이맵(0..255)을 OpenGL (+Y Up) 탄젠트 스페이스 노멀맵으로 변환합니다."""
    h = height_u8.astype(np.float32) / 255.0
    pad = 8
    h_pad = np.pad(h, pad, mode="wrap")

    # Multi-scale Scharr gradients on wrap-padded array for seamless tiling & crisp micro-detail
    gx_fine = cv2.Scharr(h_pad, cv2.CV_32F, 1, 0, borderType=cv2.BORDER_REPLICATE) / 16.0
    gy_fine = cv2.Scharr(h_pad, cv2.CV_32F, 0, 1, borderType=cv2.BORDER_REPLICATE) / 16.0

    h_blur = cv2.GaussianBlur(h_pad, (0, 0), sigmaX=1.5, borderType=cv2.BORDER_REPLICATE)
    gx_mid = cv2.Scharr(h_blur, cv2.CV_32F, 1, 0, borderType=cv2.BORDER_REPLICATE) / 16.0
    gy_mid = cv2.Scharr(h_blur, cv2.CV_32F, 0, 1, borderType=cv2.BORDER_REPLICATE) / 16.0

    dx = ((0.7 * gx_fine + 0.3 * gx_mid) * strength)[pad:-pad, pad:-pad]
    dy = ((0.7 * gy_fine + 0.3 * gy_mid) * strength)[pad:-pad, pad:-pad]

    # Image y increases downward; OpenGL +Y points upward -> +dy gives +Y normal tilt
    nx = -dx
    ny = dy
    nz = np.ones_like(nx, dtype=np.float32)

    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    nx /= norm
    ny /= norm
    nz /= norm

    r = np.clip((nx * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    g = np.clip((ny * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    b = np.clip((nz * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    return np.stack([r, g, b], axis=-1)


def renormalize_normal_u8(normal_rgb: np.ndarray) -> np.ndarray:
    vec = (normal_rgb.astype(np.float32) / 255.0) * 2.0 - 1.0
    vec[:, :, 2] = np.maximum(vec[:, :, 2], 0.01)
    mag = np.linalg.norm(vec, axis=-1, keepdims=True) + 1e-8
    vec /= mag
    return np.clip((vec * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)


def find_source_file(src_dir: Path | None, candidates: list[str]) -> Path | None:
    if src_dir is None or not src_dir.exists():
        return None
    exts = [".png", ".jpg", ".jpeg", ".tga", ".tif", ".tiff", ".webp"]
    for stem in candidates:
        for ext in exts:
            p = src_dir / f"{stem}{ext}"
            if p.exists():
                return p
    return None


def resolve_input(explicit: str | None, src_dir: Path | None, candidates: list[str]) -> Path | None:
    if explicit:
        p = Path(explicit).resolve()
        if not p.exists():
            raise FileNotFoundError(f"입력 텍스처를 찾을 수 없습니다: {p}")
        return p
    return find_source_file(src_dir, candidates)


def cmd_pack(args: argparse.Namespace) -> int:
    if args.size not in VALID_SIZES:
        print(f"오류: 지원되는 CS2 텍스처 해상도는 {sorted(VALID_SIZES)} 중 하나여야 합니다.", file=sys.stderr)
        return 1

    size = (args.size, args.size)
    src_dir = Path(args.from_dir).resolve() if args.from_dir else None
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    asset = args.asset_name

    try:
        albedo_p = resolve_input(args.albedo, src_dir, ["albedo", "basecolor", "BaseColor", "diffuse"])
        opacity_p = resolve_input(args.opacity, src_dir, ["opacity", "alpha"])
        metallic_p = resolve_input(args.metallic, src_dir, ["metallic", "metalness", "metal"])
        coat_p = resolve_input(args.coat, src_dir, ["coat", "clearcoat"])
        rough_p = resolve_input(args.roughness, src_dir, ["roughness", "rough"])
        gloss_p = resolve_input(args.glossiness, src_dir, ["glossiness", "gloss", "smoothness"])
        normal_p = resolve_input(args.normal, src_dir, ["normal", "Normal", "normal_opengl"])
        height_p = resolve_input(args.height, src_dir, ["height", "bump", "displacement"])
        emissive_p = resolve_input(args.emissive, src_dir, ["emissive", "Emissive", "emission"])
        mask1_p = resolve_input(args.mask1, src_dir, ["color_mask_1", "mask1"])
        mask2_p = resolve_input(args.mask2, src_dir, ["color_mask_2", "mask2"])
        mask3_p = resolve_input(args.mask3, src_dir, ["color_mask_3", "mask3"])
        snow_p = resolve_input(args.snow_remove, src_dir, ["snow_remove", "snowremove", "no_snow"])
    except FileNotFoundError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1

    # 1. BaseColor (RGBA)
    if albedo_p:
        base_rgb = load_rgb(albedo_p, size)
    else:
        base_rgb = np.full((size[1], size[0], 3), 180, dtype=np.uint8)
    if args.clamp_albedo:
        base_rgb = np.clip(base_rgb, 30, 235).astype(np.uint8)
    if opacity_p:
        alpha = load_gray(opacity_p, size)
    else:
        alpha = np.full((size[1], size[0]), 255, dtype=np.uint8)
    base_rgba = np.dstack([base_rgb, alpha])
    Image.fromarray(base_rgba, mode="RGBA").save(out_dir / f"{asset}_BaseColor.png", format="PNG")

    # 2. ControlMask (RGBA: R/G/B Color Masks, A=SnowRemove)
    m1 = load_gray(mask1_p, size) if mask1_p else np.zeros((size[1], size[0]), dtype=np.uint8)
    m2 = load_gray(mask2_p, size) if mask2_p else np.zeros((size[1], size[0]), dtype=np.uint8)
    m3 = load_gray(mask3_p, size) if mask3_p else np.zeros((size[1], size[0]), dtype=np.uint8)
    if snow_p:
        snow_a = load_gray(snow_p, size)
    else:
        default_snow = 255 if args.default_no_snow else 0
        snow_a = np.full((size[1], size[0]), default_snow, dtype=np.uint8)
    control_rgba = np.dstack([m1, m2, m3, snow_a])
    Image.fromarray(control_rgba, mode="RGBA").save(out_dir / f"{asset}_ControlMask.png", format="PNG")

    # 3. MaskMap (RGBA: R=Metallic, G=Coat, B=0, A=Glossiness)
    metal = load_gray(metallic_p, size) if metallic_p else np.zeros((size[1], size[0]), dtype=np.uint8)
    coat = load_gray(coat_p, size) if coat_p else np.zeros((size[1], size[0]), dtype=np.uint8)
    zero_b = np.zeros((size[1], size[0]), dtype=np.uint8)
    if gloss_p:
        gloss = load_gray(gloss_p, size)
    elif rough_p:
        rough = load_gray(rough_p, size)
        gloss = (255 - rough).astype(np.uint8)
    else:
        gloss = np.full((size[1], size[0]), args.default_gloss, dtype=np.uint8)
    mask_rgba = np.dstack([metal, coat, zero_b, gloss])
    Image.fromarray(mask_rgba, mode="RGBA").save(out_dir / f"{asset}_MaskMap.png", format="PNG")

    # 4. Normal (RGB OpenGL)
    if normal_p:
        nrm = load_rgb(normal_p, size)
        if args.directx_normal:
            nrm = nrm.copy()
            nrm[:, :, 1] = 255 - nrm[:, :, 1]
        nrm = renormalize_normal_u8(nrm)
    elif height_p:
        h_map = load_gray(height_p, size)
        nrm = height_to_opengl_normal(h_map, strength=args.normal_strength)
    else:
        nrm = np.empty((size[1], size[0], 3), dtype=np.uint8)
        nrm[:, :, 0] = 128
        nrm[:, :, 1] = 128
        nrm[:, :, 2] = 255
    Image.fromarray(nrm, mode="RGB").save(out_dir / f"{asset}_Normal.png", format="PNG")

    # 5. Emissive (RGB)
    if emissive_p:
        emis = load_rgb(emissive_p, size)
    else:
        emis = np.zeros((size[1], size[0], 3), dtype=np.uint8)
    Image.fromarray(emis, mode="RGB").save(out_dir / f"{asset}_Emissive.png", format="PNG")

    print(f"[OK] CS2 5종 텍스처 패킹 완료 ({args.size}x{args.size}): {out_dir}")
    for suf in TEXTURE_SUFFIXES:
        print(f"     - {asset}_{suf}.png")
    return 0


def cmd_height_to_normal(args: argparse.Namespace) -> int:
    in_p = Path(args.input).resolve()
    out_p = Path(args.output).resolve()
    if not in_p.exists():
        print(f"오류: 입력 파일 없음: {in_p}", file=sys.stderr)
        return 1
    with Image.open(in_p) as img:
        h = np.asarray(img.convert("L"), dtype=np.uint8)
    nrm = height_to_opengl_normal(h, strength=args.strength)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(nrm, mode="RGB").save(out_p, format="PNG")
    print(f"[OK] OpenGL 노멀맵 생성 완료: {out_p} ({nrm.shape[1]}x{nrm.shape[0]})")
    return 0


def cmd_downscale_lod(args: argparse.Namespace) -> int:
    if args.size not in VALID_SIZES:
        print(f"오류: LOD 해상도는 {sorted(VALID_SIZES)} 중 하나여야 합니다.", file=sys.stderr)
        return 1
    export_dir = Path(args.export_dir).resolve()
    asset = args.asset_name
    lod_suffix = args.lod_suffix
    target_size = (args.size, args.size)

    for suf in TEXTURE_SUFFIXES:
        src = export_dir / f"{asset}_{suf}.png"
        if not src.exists():
            print(f"경고: 원본 텍스처 없음 (건너뜀): {src.name}")
            continue
        dst = export_dir / f"{asset}_{lod_suffix}_{suf}.png"
        with Image.open(src) as img:
            resized = img.resize(target_size, Image.Resampling.LANCZOS)
            if suf == "Normal":
                arr = renormalize_normal_u8(np.asarray(resized.convert("RGB"), dtype=np.uint8))
                Image.fromarray(arr, mode="RGB").save(dst, format="PNG")
            elif suf == "MaskMap":
                arr = np.asarray(resized.convert("RGBA"), dtype=np.uint8).copy()
                arr[:, :, 2] = 0  # Ensure B channel remains strictly 0
                Image.fromarray(arr, mode="RGBA").save(dst, format="PNG")
            else:
                resized.save(dst, format="PNG")
        print(f"[OK] LOD 텍스처 생성: {dst.name} ({args.size}x{args.size})")

    if args.share_lod1:
        settings_path = export_dir / "settings.json"
        sdata: dict = {}
        if settings_path.exists():
            try:
                sdata = json.loads(settings_path.read_text(encoding="utf-8"))
            except Exception:
                sdata = {}
        shared = sdata.setdefault("sharedAssets", {})
        for suf in TEXTURE_SUFFIXES:
            shared[f"{asset}_LOD1_{suf}.png"] = f"{asset}_{suf}.png"
        settings_path.write_text(json.dumps(sdata, indent=2) + "\n", encoding="utf-8")
        print(f"[OK] LOD1 텍스처 공유 settings.json 생성: {settings_path}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Cities: Skylines II PBR 텍스처 패킹/변환 도구")
    sub = parser.add_subparsers(dest="command", required=True)

    p_pack = sub.add_parser("pack", help="PBR 소스 맵을 CS2 공식 5종 PNG로 패킹")
    p_pack.add_argument("--asset-name", required=True, help="CS2 에셋 이름 (예: SeoulBrickCafe)")
    p_pack.add_argument("--from-dir", help="소스 텍스처를 자동 탐색할 폴더 (예: projects/foo/textures)")
    p_pack.add_argument("--out-dir", required=True, help="출력 폴더 (예: projects/foo/export)")
    p_pack.add_argument("--size", type=int, default=2048, help="출력 해상도 (512|1024|2048|4096)")
    p_pack.add_argument("--albedo", help="Albedo/Diffuse 이미지 경로")
    p_pack.add_argument("--opacity", help="Opacity 그레이스케일 이미지 경로")
    p_pack.add_argument("--metallic", help="Metallic 그레이스케일 이미지 경로")
    p_pack.add_argument("--coat", help="Coat(클리어코트) 그레이스케일 이미지 경로")
    p_pack.add_argument("--roughness", help="Roughness 이미지 경로 (자동 반전하여 Glossiness로 저장)")
    p_pack.add_argument("--glossiness", help="Glossiness 이미지 경로 (지정 시 roughness보다 우선)")
    p_pack.add_argument("--normal", help="Normal 맵 경로 (기본 OpenGL 가정)")
    p_pack.add_argument("--directx-normal", action="store_true", help="입력 노멀이 DirectX 형식일 경우 Y(G) 반전")
    p_pack.add_argument("--height", help="Height/Bump 이미지 경로 (normal 미지정 시 OpenGL 노멀 자동 생성)")
    p_pack.add_argument("--normal-strength", type=float, default=2.5, help="Height->Normal 강도 (기본 2.5)")
    p_pack.add_argument("--emissive", help="Emissive 발광 이미지 경로")
    p_pack.add_argument("--mask1", help="ControlMask R (Color Mask 1) 경로")
    p_pack.add_argument("--mask2", help="ControlMask G (Color Mask 2) 경로")
    p_pack.add_argument("--mask3", help="ControlMask B (Color Mask 3) 경로")
    p_pack.add_argument("--snow-remove", help="ControlMask A (Snow Remove: 255=눈 방지, 0=적설) 경로")
    p_pack.add_argument("--default-no-snow", action="store_true", help="snow-remove 미지정 시 기본값을 255(눈 방지)로 설정")
    p_pack.add_argument("--default-gloss", type=int, default=64, help="roughness/glossiness 미지정 시 기본 Glossiness (0..255)")
    p_pack.add_argument("--clamp-albedo", action="store_true", help="BaseColor RGB를 물리 기반 안전 범위(30..235)로 클램프")
    p_pack.set_defaults(func=cmd_pack)

    p_h2n = sub.add_parser("height-to-normal", help="높이맵을 OpenGL 노멀맵으로 변환")
    p_h2n.add_argument("input", help="입력 높이맵 경로")
    p_h2n.add_argument("output", help="출력 OpenGL 노멀맵 경로")
    p_h2n.add_argument("--strength", type=float, default=2.5, help="노멀 강도 (기본 2.5)")
    p_h2n.set_defaults(func=cmd_height_to_normal)

    p_lod = sub.add_parser("downscale-lod", help="메인 5종 텍스처를 LOD 해상도로 안전 다운스케일")
    p_lod.add_argument("export_dir", help="export 폴더 경로")
    p_lod.add_argument("asset_name", help="CS2 에셋 이름")
    p_lod.add_argument("--size", type=int, default=512, help="LOD 해상도 (기본 512)")
    p_lod.add_argument("--lod-suffix", default="LOD2", help="LOD 접미사 (기본 LOD2)")
    p_lod.add_argument("--share-lod1", action="store_true", help="LOD1이 메인 5종 텍스처를 공유하도록 settings.json 작성")
    p_lod.set_defaults(func=cmd_downscale_lod)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
