# -*- coding: utf-8 -*-
"""
sat_grid.py — 사진·위성(옥상) 사진에 좌표 격자를 그려 픽셀 위치를 읽고, 픽셀 → 미터 변환

1) 격자 그리기 (점 좌표를 눈으로 읽을 때)
   python tools/sat_grid.py grid refs/roof.jpg -o previews/roof_grid.png --step 50
   python tools/sat_grid.py grid refs/roof.jpg -o previews/roof_zoom.png --crop 400,300,800,600 --zoom 3 --step 10
     --crop x0,y0,x1,y1 일부만, --zoom 확대 배율, --step 격자 간격(원본 px). 눈금 숫자는 원본 픽셀 좌표

2) 축척 (두 점 거리 = 실제 m)
   python tools/sat_grid.py scale --p 102,330 --q 912,318 --meters 74
     → px/m 와 m/px 출력

4) 벽면 층·칸 격자 (세기 → 확인; 원근 그대로)
   python tools/sat_grid.py face photos/04.png -o previews/face04.png --quad 110,900,300,905,296,40,112,38 --rows 43 --cols 8
     quad = 벽 네 모서리 px (아래 왼, 아래 오른, 위 오른, 위 왼), rows = 그 사이 층 수, cols = 칸 수.
     번호 붙은 선이 위까지 슬래브 띠·창 기둥에 계속 맞으면 수가 맞음. 위로 갈수록 밀리면 수(또는 모서리)가 틀림.
     --first 3 (아래 모서리가 3층 바닥일 때), --crop/--zoom 으로 원본 해상도 확대

3) 건물 로컬 좌표 (네 모서리 → 미터)
   python tools/sat_grid.py frame --corners 120,90,880,96,872,770,114,764 --size 74x89 --pts 300,200;450,610
     corners = 건물 외곽 (정면 왼쪽, 정면 오른쪽, 후면 오른쪽, 후면 왼쪽) 순서 픽셀, size = 실제 가로 x 깊이 m
     pts 를 건물 중심 기준 (x 오른쪽, y 후면 쪽 = +Y) 미터로 변환 → 생성기 좌표에 바로 사용 (정면 = -Y)
     --show out.png 를 주면 변환 격자(2 m 간격, 10 m 굵게)를 사진 위에 그림
"""
import argparse
import math
import sys

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import proj  # noqa: E402,F401  (decides the project folder, chdir; must come before argparse)
from extract_texture import homography  # noqa: E402

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows 콘솔(cp949)에서 한글·기호 출력 오류 방지
except Exception:
    pass


def cmd_grid(a):
    im = Image.open(a.image).convert("RGB")
    x0, y0, x1, y1 = (0, 0, im.size[0], im.size[1])
    if a.crop:
        x0, y0, x1, y1 = (int(t) for t in a.crop.split(","))
        im = im.crop((x0, y0, x1, y1))
    z = a.zoom
    im = im.resize((int(im.size[0] * z), int(im.size[1] * z)), Image.NEAREST if z >= 2 else Image.LANCZOS)
    d = ImageDraw.Draw(im)
    step = a.step
    gx = math.ceil(x0 / step) * step
    while gx < x1:
        X = (gx - x0) * z
        major = (gx // step) % 5 == 0
        d.line([(X, 0), (X, im.size[1])], fill=(255, 0, 0) if major else (255, 160, 160), width=1)
        if major:
            d.text((X + 2, 2), str(gx), fill=(255, 255, 0))
        gx += step
    gy = math.ceil(y0 / step) * step
    while gy < y1:
        Y = (gy - y0) * z
        major = (gy // step) % 5 == 0
        d.line([(0, Y), (im.size[0], Y)], fill=(0, 120, 255) if major else (150, 190, 255), width=1)
        if major:
            d.text((2, Y + 2), str(gy), fill=(255, 255, 0))
        gy += step
    im.save(a.out)
    print(f"[grid] {a.out}  {im.size[0]}x{im.size[1]}  (source area {x0},{y0}-{x1},{y1}, grid {step}px, bold every {step * 5}px; labels = source pixels)")


def cmd_scale(a):
    p = np.array([float(t) for t in a.p.split(",")]); q = np.array([float(t) for t in a.q.split(",")])
    dpx = np.linalg.norm(q - p)
    print(f"[scale] {dpx:.1f} px = {a.meters} m -> {dpx / a.meters:.3f} px/m, {a.meters / dpx:.4f} m/px")


def cmd_frame(a):
    v = [float(t) for t in a.corners.replace(";", ",").split(",")]
    C = [(v[i], v[i + 1]) for i in range(0, 8, 2)]
    W, D = (float(t) for t in a.size.lower().split("x"))
    # 정면 왼쪽(-W/2,-D/2), 정면 오른쪽(W/2,-D/2), 후면 오른쪽(W/2,D/2), 후면 왼쪽(-W/2,D/2)
    M = [(-W / 2, -D / 2), (W / 2, -D / 2), (W / 2, D / 2), (-W / 2, D / 2)]
    H = homography(C, M)
    Hi = np.linalg.inv(H)

    def to_m(x, y):
        r = H @ [x, y, 1]
        return r[0] / r[2], r[1] / r[2]

    def to_px(x, y):
        r = Hi @ [x, y, 1]
        return r[0] / r[2], r[1] / r[2]
    if a.pts:
        for tok in a.pts.split(";"):
            x, y = (float(t) for t in tok.split(","))
            mx, my = to_m(x, y)
            print(f"[frame] px ({x:g},{y:g}) -> x {mx:+.2f} m, y {my:+.2f} m")
    if a.show:
        im = Image.open(a.image).convert("RGB") if a.image else None
        if im is None:
            raise SystemExit("--show needs --image")
        d = ImageDraw.Draw(im)
        xs = np.arange(math.ceil(-W / 2 / 2) * 2, W / 2 + 1e-6, 2.0)
        ys = np.arange(math.ceil(-D / 2 / 2) * 2, D / 2 + 1e-6, 2.0)
        for x in xs:
            col = (255, 0, 0) if abs(x % 10) < 1e-6 else (255, 170, 170)
            d.line([to_px(x, -D / 2), to_px(x, D / 2)], fill=col, width=2 if col[1] == 0 else 1)
            if abs(x % 10) < 1e-6:
                d.text(to_px(x, -D / 2), f"x{x:g}", fill=(255, 255, 0))
        for y in ys:
            col = (0, 120, 255) if abs(y % 10) < 1e-6 else (160, 200, 255)
            d.line([to_px(-W / 2, y), to_px(W / 2, y)], fill=col, width=2 if col[0] == 0 else 1)
            if abs(y % 10) < 1e-6:
                d.text(to_px(-W / 2, y), f"y{y:g}", fill=(255, 255, 0))
        d.text(to_px(0, -D / 2), "FRONT (-Y)", fill=(255, 255, 255))
        im.save(a.show)
        print(f"[frame] {a.show}  (2 m grid, bold 10 m, building center = 0,0)")


def cmd_face(a):
    """Numbered floor/bay lines on one wall in the photo, in perspective (homography of the wall's 4 corners).
    Counting becomes checking: if the lines fall on the slab bands and mullions, the count is right; if they drift,
    the count (or a corner pick) is wrong. Fractional --rows/--cols edges are not drawn twice."""
    im = Image.open(a.image).convert("RGB")
    v = [float(t) for t in a.quad.replace(";", ",").split(",")]
    C = [(v[i], v[i + 1]) for i in range(0, 8, 2)]          # bottom-left, bottom-right, top-right, top-left
    rows, cols = a.rows, a.cols
    U = [(0, 0), (cols, 0), (cols, rows), (0, rows)]          # u = bay index, w = floor index from the bottom
    Hi = np.linalg.inv(homography(C, U))

    def px(u, w):
        r = Hi @ [u, w, 1]
        return r[0] / r[2], r[1] / r[2]
    d = ImageDraw.Draw(im)
    for w in range(rows + 1):
        major = w % 5 == 0
        d.line([px(0, w), px(cols, w)], fill=(255, 40, 40) if major else (255, 150, 60), width=2 if major else 1)
        if w < rows:
            x, y = px(0, w + 0.5)
            d.text((x - 8 - 7 * len(str(w + a.first)), y - 6), str(w + a.first), fill=(255, 255, 0))
    for u in range(cols + 1):
        d.line([px(u, 0), px(u, rows)], fill=(40, 200, 255), width=1)
        if u < cols:
            x, y = px(u + 0.5, rows)
            d.text((x - 3, y - 14), str(u + 1), fill=(0, 255, 255))
    if a.crop:
        x0, y0, x1, y1 = (int(t) for t in a.crop.split(","))
        im = im.crop((x0, y0, x1, y1))
    if a.zoom != 1:
        im = im.resize((int(im.size[0] * a.zoom), int(im.size[1] * a.zoom)), Image.LANCZOS)
    im.save(a.out)
    print(f"[face] {a.out}  {rows} floors (labels {a.first}..{a.first + rows - 1}, from the bottom corner pair) x {cols} bays;"
          " lines must sit on slab bands / mullions all the way up, else the count or a corner is wrong")


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("grid"); g.add_argument("image"); g.add_argument("-o", "--out", required=True)
    g.add_argument("--step", type=int, default=50); g.add_argument("--crop"); g.add_argument("--zoom", type=float, default=1.0)
    s = sp.add_parser("scale"); s.add_argument("--p", required=True); s.add_argument("--q", required=True)
    s.add_argument("--meters", type=float, required=True)
    f = sp.add_parser("frame"); f.add_argument("--corners", required=True); f.add_argument("--size", required=True)
    f.add_argument("--pts"); f.add_argument("--image"); f.add_argument("--show")
    fc = sp.add_parser("face"); fc.add_argument("image"); fc.add_argument("-o", "--out", required=True)
    fc.add_argument("--quad", required=True, help="wall corners in photo px: bottom-left, bottom-right, top-right, top-left")
    fc.add_argument("--rows", type=int, required=True, help="floors between the bottom and top corner pairs")
    fc.add_argument("--cols", type=int, default=1, help="bays (window columns) between left and right corners")
    fc.add_argument("--first", type=int, default=1, help="floor number of the first row (default 1)")
    fc.add_argument("--crop"); fc.add_argument("--zoom", type=float, default=1.0)
    a = ap.parse_args()
    {"grid": cmd_grid, "scale": cmd_scale, "frame": cmd_frame, "face": cmd_face}[a.cmd](a)


if __name__ == "__main__":
    main()
