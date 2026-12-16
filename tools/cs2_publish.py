# -*- coding: utf-8 -*-
"""Standard deliverable layout: one folder per building, rebuilt from scratch on every run.

python tools/cs2_publish.py projects/<complex>/<dong>     -> projects/<complex>/output/<dong>/
python tools/cs2_publish.py projects/<single>            -> projects/<single>/output/<AssetName>/
  (--out <dir> overrides)

<out>/
  <Asset>/            in-game files: FBX, maps (+ LOD maps), settings.json, thumbnail
  <Asset>.zip         the same folder zipped
  previews/           preview_8dir.png + the single views from renders/
  thumbnails/         <Asset>_Thumbnail.png
  README.md           copied from <building>/README.md (written per building)
  PARADOX_MODS_DESC.md  from export/ (cs2_paradox_desc.py --out <building>/export/PARADOX_MODS_DESC.md)
"""
import argparse
import json
import shutil
import sys
import zipfile
from pathlib import Path


def default_out(bdir: Path, asset: str) -> Path:
    # a building inside a complex (projects/<complex>/<dong>) publishes to the complex's output/<dong>
    if bdir.parent.name != "projects" and bdir.parent.parent.name == "projects":
        return bdir.parent / "output" / bdir.name
    return bdir / "output" / asset


def publish(bdir: Path, out: Path | None = None) -> Path:
    asset = json.loads((bdir / "project.json").read_text(encoding="utf-8"))["asset_name"]
    exp, ren = bdir / "export", bdir / "renders"
    out = out or default_out(bdir, asset)
    if not (exp / f"{asset}.fbx").exists():
        raise SystemExit(f"[ERROR] {exp / (asset + '.fbx')} missing: build and export first")
    if out.exists():
        shutil.rmtree(out)
    game = out / asset
    for d in (game, out / "previews", out / "thumbnails"):
        d.mkdir(parents=True)
    for f in sorted(exp.iterdir()):
        if (f.name.startswith(asset) and f.suffix in (".fbx", ".png")) or f.name == "settings.json":
            shutil.copy2(f, game)
    thumb = exp / f"{asset}_Thumbnail.png"
    if thumb.exists():
        shutil.copy2(thumb, out / "thumbnails")
    else:
        print("[WARN] no thumbnail (run cs2_thumbnail.py)")
    pngs = sorted(ren.glob("*.png")) if ren.exists() else []
    if not any(p.name == "preview_8dir.png" for p in pngs):
        print("[WARN] no renders/preview_8dir.png (run cs2_render_qa.py --eight-dir)")
    for p in pngs:
        shutil.copy2(p, out / "previews")
    for name, src in (("PARADOX_MODS_DESC.md", exp / "PARADOX_MODS_DESC.md"), ("README.md", bdir / "README.md")):
        if src.exists():
            shutil.copy2(src, out / name)
        else:
            print(f"[WARN] no {src}")
    with zipfile.ZipFile(out / f"{asset}.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(game.iterdir()):
            z.write(f, f"{asset}/{f.name}")
    for p in sorted(out.rglob("*")):
        if p.is_file():
            print(f"{str(p.relative_to(out)):60s} {p.stat().st_size:>10,}")
    print(f"[OK] published -> {out}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("building_dir")
    ap.add_argument("--out")
    a = ap.parse_args()
    publish(Path(a.building_dir).resolve(), Path(a.out).resolve() if a.out else None)
    sys.exit(0)
