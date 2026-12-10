#!/usr/bin/env python3
"""
KTX2(KHR_texture_basisu) 압축 텍스처가 포함된 GLB 파일을 Blender 5.2 호환 PNG GLB로 변환하고
텍스처 PNG들을 추출하는 범용 도구.

사용 예:
  python tools/glb_ktx2_unpack.py projects/theh_honorhills/model/3dview.glb
"""

from __future__ import annotations

import argparse
import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

DECODER_JS = Path(__file__).resolve().parent / "ktx2_node" / "decode_ktx2.mjs"


def decode_ktx2_bytes_to_png_bytes(ktx2_bytes: bytes, tmp_dir: Path, idx: int) -> tuple[bytes, int, int]:
    ktx_p = tmp_dir / f"tex_{idx}.ktx2"
    rgba_p = tmp_dir / f"tex_{idx}.rgba"
    meta_p = tmp_dir / f"tex_{idx}.json"
    png_p = tmp_dir / f"tex_{idx}.png"

    ktx_p.write_bytes(ktx2_bytes)
    node_exe = shutil.which("node")
    if not node_exe:
        cand = Path.home() / "AppData" / "Local" / "pi-node" / "current" / "node.exe"
        node_exe = str(cand) if cand.exists() else "node"
    proc = subprocess.run(
        [node_exe, str(DECODER_JS), str(ktx_p), str(rgba_p), str(meta_p)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"KTX2 디코딩 실패(idx={idx}): {proc.stderr or proc.stdout}")

    meta = json.loads(meta_p.read_text(encoding="utf-8"))
    w, h = int(meta["width"]), int(meta["height"])
    raw = rgba_p.read_bytes()
    img = Image.frombytes("RGBA", (w, h), raw)
    img.save(png_p, format="PNG")
    return png_p.read_bytes(), w, h


def main() -> int:
    parser = argparse.ArgumentParser(description="KTX2 포함 GLB -> Blender 호환 PNG GLB 변환기")
    parser.add_argument("glb_path", help="입력 .glb 경로")
    parser.add_argument("--out", help="출력 PNG GLB 경로 (기본: <stem>_png.glb)")
    parser.add_argument("--extract-dir", help="추출된 PNG 저장 폴더 (기본: <glb_dir>/extracted_textures)")
    args = parser.parse_args()

    src = Path(args.glb_path).resolve()
    dst = Path(args.out).resolve() if args.out else src.with_name(f"{src.stem}_png.glb")
    ext_dir = Path(args.extract_dir).resolve() if args.extract_dir else (src.parent / "extracted_textures")
    ext_dir.mkdir(parents=True, exist_ok=True)

    data = src.read_bytes()
    magic, version, _ = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67:
        print("오류: 유효한 GLB 파일이 아닙니다.", file=sys.stderr)
        return 1

    c0_len, c0_type = struct.unpack_from("<II", data, 12)
    gltf = json.loads(data[20:20 + c0_len].decode("utf-8"))
    c1_len, c1_type = struct.unpack_from("<II", data, 20 + c0_len)
    bin_data = bytearray(data[28 + c0_len:28 + c0_len + c1_len])

    bvs = gltf.get("bufferViews", [])
    images = gltf.get("images", [])

    with tempfile.TemporaryDirectory() as td:
        tmp_dir = Path(td)
        for idx, im in enumerate(images):
            if im.get("mimeType") != "image/ktx2":
                continue
            bv = bvs[im["bufferView"]]
            off = bv.get("byteOffset", 0)
            blen = bv["byteLength"]
            ktx_bytes = bytes(bin_data[off:off + blen])

            png_bytes, w, h = decode_ktx2_bytes_to_png_bytes(ktx_bytes, tmp_dir, idx)
            out_name = im.get("name") or f"tex_{idx}.png"
            if not out_name.lower().endswith(".png"):
                out_name += ".png"
            (ext_dir / out_name).write_bytes(png_bytes)

            # Append decoded PNG to binary buffer (4-byte aligned) and create new bufferView
            while len(bin_data) % 4 != 0:
                bin_data.append(0)
            new_off = len(bin_data)
            bin_data.extend(png_bytes)
            new_bv_idx = len(bvs)
            bvs.append({"buffer": 0, "byteOffset": new_off, "byteLength": len(png_bytes)})

            im["bufferView"] = new_bv_idx
            im["mimeType"] = "image/png"
            print(f"[OK] KTX2 -> PNG 디코딩 완료: {out_name} ({w}x{h}, {len(png_bytes)/1024:.0f} KB)")

    # Rewrite textures to reference standard source instead of KHR_texture_basisu
    for tex in gltf.get("textures", []):
        ext = tex.get("extensions", {})
        if "KHR_texture_basisu" in ext:
            tex["source"] = ext["KHR_texture_basisu"]["source"]
            del ext["KHR_texture_basisu"]
            if not ext:
                tex.pop("extensions", None)

    for key in ("extensionsUsed", "extensionsRequired"):
        if key in gltf:
            gltf[key] = [e for e in gltf[key] if e != "KHR_texture_basisu"]
            if not gltf[key]:
                gltf.pop(key, None)

    if gltf.get("buffers"):
        gltf["buffers"][0]["byteLength"] = len(bin_data)

    jbytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    while len(jbytes) % 4 != 0:
        jbytes += b" "
    while len(bin_data) % 4 != 0:
        bin_data.append(0)

    total = 12 + 8 + len(jbytes) + 8 + len(bin_data)
    out = (
        struct.pack("<III", 0x46546C67, version, total)
        + struct.pack("<II", len(jbytes), 0x4E4F534A)
        + jbytes
        + struct.pack("<II", len(bin_data), 0x004E4942)
        + bytes(bin_data)
    )
    dst.write_bytes(out)
    print(f"[DONE] Blender 호환 PNG GLB 저장 완료: {dst} ({len(out)/1024/1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
