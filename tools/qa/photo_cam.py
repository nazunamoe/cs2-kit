# -*- coding: utf-8 -*-
"""
photo_cam.py — solve the camera of ANY photo from a few picked points, render the model from that camera
(no Blender, works on quick builds) and lay the model over the photo. Use it where no meta camera exists
(road view, video frames, phone photos) so a face is compared with the same camera, not by eye.

  python tools/qa/photo_cam.py --project P --asset output/<asset> --photo photos/04.png --pts work/cam_04.json
        [--crop name:x0,y0,x1,y1 ...] [--out previews/cam/04] [--focal PX]

  python tools/qa/photo_cam.py --project P --asset output/<asset> --corners [--views yaw-35:pitch20,yaw35:pitch20]
        numbered mass corners (LOD2 vertices) -> previews/cam/corners.png + corners.json; then pick by id

pts file (photo pixels of the ORIGINAL image; a corner id from --corners, or xyz in generator coordinates):
  {"points": [{"name": "front-left roof", "px": [412, 133], "id": 17},
              {"name": "crown tip", "px": [430, 60], "xyz": [-26.8, 0.0, 171.1]}, ...]}
  6+ points, spread over the picture and not all on one plane (two walls + a roof line is ideal).
  Read pixels on `python tools/sat_grid.py grid <photo> -o ... --crop x0,y0,x1,y1 --zoom 3 --step 10`
  (the ruler shows original pixels); take model corners from the generator, `check.py` examples or `agent.py probe`.

Writes to --out (default previews/cam/<photo name>/):
  points.png   picked point (green) vs reprojected point (red) with names - read this first: a bad fit is a bad pick
  model.png    the model rendered with the solved camera at photo size
  overlay.png  photo with the model's mass edges in red (LOD2 outline, creases, setbacks + main silhouette)
  overlay_detail.png  + window/paint edges in magenta, 1 px (floors and bays; read it on --crop pairs)
  blend.png    50/50 mix of photo and model
  pair_<name>.png  for each --crop: photo | overlay_detail | model at original resolution (use for details)
Last line: PHOTOCAM OK|WARN rms=<px> f=<px> fov_v=<deg> cam=<generator xyz>. WARN when rms > 0.6% of the photo
diagonal or a point is off by > 3x the median: fix that pick before judging the model.
"""
import argparse
import json
import math
import os
import sys

KIT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(KIT, "tools"))
import proj  # noqa: E402,F401  (cwd = project folder)
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from objio import load_asset  # noqa: E402
from render import Tex, render  # noqa: E402


def solve(obj, img, W, H, focal=None):
    """Pinhole camera, principal point at the centre, no distortion. Unknown focal: scan, keep the best."""
    import cv2
    best = None
    cands = [focal] if focal else list(np.geomspace(0.25 * max(W, H), 8.0 * max(W, H), 72))
    for f in cands:
        K = np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1]], np.float64)
        try:
            ok, rv, tv = cv2.solvePnP(obj, img, K, None, flags=cv2.SOLVEPNP_SQPNP)
            if not ok:
                continue
            rv, tv = cv2.solvePnPRefineLM(obj, img, K, None, rv, tv)
        except cv2.error:
            continue
        pr, _ = cv2.projectPoints(obj, rv, tv, K, None)
        err = np.linalg.norm(pr.reshape(-1, 2) - img, axis=1)
        R, _ = cv2.Rodrigues(rv)
        if ((R @ obj.T).T + tv.ravel())[:, 2].min() <= 0:          # points behind the camera: not a solution
            continue
        rms = float(np.sqrt((err ** 2).mean()))
        if best is None or rms < best[0]:
            best = (rms, f, rv, tv, err)
    if best is None:
        raise SystemExit("no camera fits these points: check that px and xyz pairs match")
    if not focal:                                                   # refine the focal around the best scan step
        lo, hi = best[1] / 1.07, best[1] * 1.07
        for _ in range(30):
            m1, m2 = lo + (hi - lo) / 3, hi - (hi - lo) / 3
            r1, r2 = solve(obj, img, W, H, m1), solve(obj, img, W, H, m2)
            if r1[0] < r2[0]:
                hi = m2
            else:
                lo = m1
        fin = solve(obj, img, W, H, (lo + hi) / 2)
        if fin[0] <= best[0]:
            best = fin
    return best


def mass_corners(M, shift):
    """Unique LOD2 vertices (the mass corners), numbered from the top down, in generator coordinates."""
    mesh = M.get("lod2") or M.get("main")
    V = np.unique(np.round(mesh.verts, 2), axis=0)
    V = V[np.lexsort((V[:, 0], V[:, 1], -V[:, 2]))]
    return [{"id": i, "xyz": [round(float(v[0] - shift[0]), 2), round(float(v[1] - shift[1]), 2), round(float(v[2]), 2)]}
            for i, v in enumerate(V)]


def list_corners(a):
    """Render the mass from a few views with every corner id written on it (same projection as render.py)."""
    asset, M, texdir, man = load_asset(a.asset)
    shift = (man or {}).get("pivot_shift") or [0.0, 0.0]
    cs = mass_corners(M, shift)
    P = np.array([[c["xyz"][0] + shift[0], c["xyz"][1] + shift[1], c["xyz"][2]] for c in cs])
    parts = [(M.get("lod2") or M.get("main"), "s")]
    allv = (M.get("lod2") or M.get("main")).verts
    W, H = 1100, 1100
    tiles = []
    for v in a.views.split(","):
        yaw = pitch = 0.0
        for tok in v.split(":"):
            if tok.startswith("yaw"):
                yaw = float(tok[3:])
            elif tok.startswith("pitch"):
                pitch = float(tok[5:])
        dz = {}
        im = render(parts, None, yaw, pitch, (W, H), f"{v}", label=True, depth_out=dz)
        yw, pt = math.radians(yaw), math.radians(pitch)
        cy, sy, cp, sp = math.cos(yw), math.sin(yw), math.cos(pt), math.sin(pt)

        def scr(Q):
            Pm = Q @ np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]]).T
            return Pm[:, 0], Pm[:, 2] * cp + Pm[:, 1] * sp, Pm[:, 1] * cp - Pm[:, 2] * sp
        ax, az, _ = scr(allv)
        sc = 0.92 * min(W / max(1e-6, ax.max() - ax.min()), H / max(1e-6, az.max() - az.min()))
        cx0, cz0 = (ax.max() + ax.min()) / 2, (az.max() + az.min()) / 2
        x, z, dep = scr(P)
        X, Y = (x - cx0) * sc + W / 2, H / 2 - (z - cz0) * sc
        d = ImageDraw.Draw(im)
        zb = dz["zb"]
        taken = []
        for i in np.argsort(dep):                        # near first; hidden corners and crowded labels are skipped
            px, py = int(round(X[i])), int(round(Y[i]))
            win = zb[max(0, py - 2):py + 3, max(0, px - 2):px + 3]
            if not win.size or dep[i] > win.min() + 0.6:
                continue
            if any(abs(X[i] - tx) < 14 and abs(Y[i] - ty) < 10 for tx, ty in taken):
                continue
            taken.append((X[i], Y[i]))
            d.ellipse([X[i] - 3, Y[i] - 3, X[i] + 3, Y[i] + 3], fill=(220, 0, 0))
            d.text((X[i] + 4, Y[i] - 6), str(cs[i]["id"]), fill=(0, 0, 160))
        tiles.append(im)
    sheet = Image.new("RGB", (W * min(2, len(tiles)), H * math.ceil(len(tiles) / 2)), "white")
    for k, im in enumerate(tiles):
        sheet.paste(im, ((k % 2) * W, (k // 2) * H))
    out = os.path.join("previews", "cam")
    os.makedirs(out, exist_ok=True)
    sheet.save(os.path.join(out, f"corners_{asset}.png"))
    with open(os.path.join(out, f"corners_{asset}.json"), "w", encoding="utf-8") as f:
        json.dump({"asset": asset, "coords": "generator", "corners": cs}, f, ensure_ascii=False, indent=0)
    print(f"[photo_cam] {len(cs)} corners -> {out}/corners_{asset}.png and .json (ids numbered from the top down;"
          " only visible, uncrowded ones are drawn; every id is in the .json)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--asset", required=True)
    ap.add_argument("--photo")
    ap.add_argument("--pts")
    ap.add_argument("--corners", action="store_true", help="list numbered mass corners to pick from, then exit")
    ap.add_argument("--views", default="yaw-35:pitch20,yaw35:pitch20,yaw145:pitch20,yaw-145:pitch20")
    ap.add_argument("--out")
    ap.add_argument("--focal", type=float, help="fix the focal length in pixels instead of solving it")
    ap.add_argument("--crop", action="append", default=[], metavar="NAME:x0,y0,x1,y1")
    a = ap.parse_args()
    import cv2
    if a.corners:
        return list_corners(a)
    if not (a.photo and a.pts):
        raise SystemExit("give --photo and --pts (or --corners to list pickable corners)")

    photo = Image.open(a.photo).convert("RGB")
    W, H = photo.size
    with open(a.pts, encoding="utf-8") as f:
        pts = json.load(f)["points"]
    if len(pts) < 6:
        raise SystemExit(f"need 6+ points (got {len(pts)}); spread them over two walls and a roof line")
    asset, M, texdir, man = load_asset(a.asset)
    shift = (man or {}).get("pivot_shift") or [0.0, 0.0]            # exported = generator + pivot_shift
    corners = None
    for p in pts:
        if "xyz" not in p:
            if corners is None:
                corners = {c["id"]: c["xyz"] for c in mass_corners(M, shift)}
            if p.get("id") not in corners:
                raise SystemExit(f"corner id {p.get('id')} not found; run --corners for this asset")
            p["xyz"] = corners[p["id"]]
    obj = np.array([[p["xyz"][0] + shift[0], p["xyz"][1] + shift[1], p["xyz"][2]] for p in pts], np.float64)
    img = np.array([p["px"] for p in pts], np.float64)
    rms, f, rv, tv, err = solve(obj, img, W, H, a.focal)
    R, _ = cv2.Rodrigues(rv)
    t = tv.ravel()
    cam = -R.T @ t
    cam_gen = [round(float(cam[0] - shift[0]), 2), round(float(cam[1] - shift[1]), 2), round(float(cam[2]), 2)]
    fov_v = math.degrees(2 * math.atan(H / 2 / f))

    def project(T):
        P = T.reshape(-1, 3) @ R.T + t
        Z = P[:, 2]
        Zs = np.where(np.abs(Z) < 1e-9, 1e-9, Z)
        X = f * P[:, 0] / Zs + W / 2
        Y = f * P[:, 1] / Zs + H / 2
        shape = T.shape[:-1]
        return X.reshape(shape), Y.reshape(shape), Z.reshape(shape)

    out = a.out or os.path.join("previews", "cam", os.path.splitext(os.path.basename(a.photo))[0])
    os.makedirs(out, exist_ok=True)
    parts = [(M.get("main"), "s"), (M.get("win"), "window"), (M.get("gls"), "glass")]
    tex = Tex(texdir, asset, False, "color")
    model = render(parts, tex, 0, 0, (W, H), label=False, proj=project)
    mask = render(parts, tex, 0, 0, (W, H), label=False, proj=project, mask=True).convert("L")
    model.save(os.path.join(out, "model.png"))

    # mass edges: the LOD2 mesh (<= 500 tris) rendered untextured, shaded by face orientation only, gives the
    # outline, creases and setbacks without window reveals; the detail edges come from the textured main render
    mass_parts = [(M.get("lod2"), "s")] if M.get("lod2") is not None else parts
    shape = render(mass_parts, None, 0, 0, (W, H), label=False, proj=project)
    edges = cv2.Canny(cv2.cvtColor(np.asarray(shape), cv2.COLOR_RGB2GRAY), 6, 18)
    edges |= cv2.Canny(np.asarray(mask), 50, 150)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8))
    ov = np.asarray(photo).copy()
    ov[edges > 0] = (255, 30, 30)
    overlay = Image.fromarray(ov)
    overlay.save(os.path.join(out, "overlay.png"))
    detail = cv2.Canny(cv2.cvtColor(np.asarray(model), cv2.COLOR_RGB2GRAY), 25, 70)
    od = np.asarray(photo).copy()
    od[detail > 0] = (255, 40, 200)
    od[edges > 0] = (255, 30, 30)
    detail_im = Image.fromarray(od)
    detail_im.save(os.path.join(out, "overlay_detail.png"))
    Image.blend(photo, model, 0.5).save(os.path.join(out, "blend.png"))

    pim = photo.copy()
    d = ImageDraw.Draw(pim)
    r = max(4, int(0.006 * max(W, H)))
    pr, _ = cv2.projectPoints(obj, rv, tv, np.array([[f, 0, W / 2], [0, f, H / 2], [0, 0, 1]]), None)
    med = float(np.median(err))
    bad = []
    for p, q, e in zip(pts, pr.reshape(-1, 2), err):
        x, y = p["px"]
        d.ellipse([x - r, y - r, x + r, y + r], outline=(0, 230, 0), width=2)
        d.line([x, y, q[0], q[1]], fill=(255, 40, 40), width=2)
        d.ellipse([q[0] - 2, q[1] - 2, q[0] + 2, q[1] + 2], fill=(255, 40, 40))
        d.text((x + r + 2, y - r), "%s %.1fpx" % (p.get("name", ""), e), fill=(255, 255, 0))
        if e > max(3 * med, 2.0):
            bad.append("%s %.1fpx" % (p.get("name", "?"), e))
    pim.save(os.path.join(out, "points.png"))

    for spec in a.crop:
        name, _, box = spec.partition(":")
        x0, y0, x1, y1 = [int(float(v)) for v in box.split(",")]
        tiles = [im.crop((x0, y0, x1, y1)) for im in (photo, detail_im, model)]
        sheet = Image.new("RGB", (3 * (x1 - x0) + 8, y1 - y0), "white")
        for k, tl in enumerate(tiles):
            sheet.paste(tl, (k * (x1 - x0 + 4), 0))
        sheet.save(os.path.join(out, f"pair_{name}.png"))

    diag = math.hypot(W, H)
    warn = rms > 0.006 * diag or bool(bad)
    print(f"[photo_cam] points {len(pts)}, residuals: " + ", ".join("%s %.1f" % (p.get("name", "?"), e) for p, e in zip(pts, err)))
    if bad:
        print("[photo_cam][WARN] check these picks first: " + "; ".join(bad))
    print(f"[photo_cam] wrote {out}/points.png overlay.png overlay_detail.png blend.png model.png" + (" + pairs" if a.crop else ""))
    print(f"PHOTOCAM {'WARN' if warn else 'OK'} rms={rms:.2f}px f={f:.0f}px fov_v={fov_v:.1f} cam={cam_gen}")


if __name__ == "__main__":
    main()
