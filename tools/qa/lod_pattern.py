"""LOD1 무늬 손실 검사 - 메인과 LOD1 을 같은 카메라(정면·좌·후면·우, 내려다봄 8도)로 그려 색 차이를 잰다.

lod_check 는 구멍(투명)만 보므로, LOD1 에서 색 띠·가는 기둥·핀 같은 입면 무늬가 빠져도 PASS 였다
(elife_duryu 2026-12-06: 갈색 띠와 0.4 m 기둥이 LOD1 에 없었음). 이 검사는 판정을 바꾸지 않고 WARN 만 낸다.

  python tools/qa/lod_pattern.py output/<asset>          # 활성 프로젝트 기준 경로, 또는 절대 경로
  출력 줄: LODPATTERN ok|WARN worst <보기> diff X% (기준 Y%) -> previews/lod_check/<asset>/pattern.png

방법: 렌더(tools/render.py, --transparent)를 4x4 픽셀 평균으로 줄인 뒤(먼 거리에서 보이는 크기) 두 그림이 모두
건물인 칸에서 RGB 평균 차이가 40 을 넘는 칸의 비율. 보정값: elife_duryu 105 수정 전 정면 5.8 %, 수정 후 0.2 %.
"""
import os
import subprocess
import sys

import numpy as np
from PIL import Image

KIT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
YAWS = (0, 90, 180, -90)
SIZE = (400, 600)
BLOCK = 4
DIFF = 40.0
LIMIT_PCT = 2.0


def measure(asset_dir, out_png):
    """[(yaw, pct)] for main vs LOD1. Raises on a render failure."""
    views = []
    for y in YAWS:
        views += [f"yaw{y}:pitch8", f"lod1:yaw{y}:pitch8"]
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    r = subprocess.run([sys.executable, os.path.join(KIT, "tools", "render.py"), os.path.abspath(asset_dir), "-o",
                        os.path.abspath(out_png), "--views", ",".join(views), "--cols", "2",
                        "--size", "%dx%d" % SIZE, "--transparent"], capture_output=True, text=True, cwd=KIT)
    if r.returncode != 0 or not os.path.isfile(out_png):
        raise RuntimeError((r.stdout + r.stderr)[-800:])
    im = np.asarray(Image.open(out_png).convert("RGBA")).astype(float)
    W, H = SIZE
    res = []
    for i, y in enumerate(YAWS):
        a, b = im[i * H:(i + 1) * H, :W], im[i * H:(i + 1) * H, W:2 * W]
        m = (a[..., 3] > 0) & (b[..., 3] > 0)
        sm = lambda x: x[:H - H % BLOCK, :W - W % BLOCK].reshape(H // BLOCK, BLOCK, W // BLOCK, BLOCK, -1).mean((1, 3))
        A, B = sm(a[..., :3]), sm(b[..., :3])
        M = sm(m[..., None].astype(float))[..., 0] > 0.99
        if M.sum() < 50:
            continue
        d = np.abs(A - B).mean(-1)[M]
        res.append((y, float((d > DIFF).mean() * 100)))
    return res


def line(asset_dir, out_png):
    try:
        res = measure(asset_dir, out_png)
    except Exception as e:  # noqa
        return f"LODPATTERN NOT_CHECKED ({type(e).__name__}: {str(e)[-200:]})"
    if not res:
        return "LODPATTERN NOT_CHECKED (no LOD1 view)"
    y, pct = max(res, key=lambda t: t[1])
    tag = "WARN" if pct > LIMIT_PCT else "ok"
    hint = ("  (main and LOD1 look different from this side: a lost pattern (paints / thin piers / fins kept main-only) "
            "or a different texture scale; look at pattern.png or render.py --views front,back --lods)" if tag == "WARN" else "")
    return f"LODPATTERN {tag} worst yaw {y} diff {pct:.1f}% (limit {LIMIT_PCT:.1f}%) -> {out_png}{hint}"


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    p = sys.argv[1]
    if not os.path.isabs(p):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from lod_check import active_project
        p = os.path.join(active_project(), p)
    if p.endswith(".blend"):
        p = os.path.dirname(p)
    name = os.path.basename(os.path.normpath(p))
    proj = os.path.dirname(os.path.dirname(os.path.normpath(p)))
    print(line(p, os.path.join(proj, "previews", "lod_check", name, "pattern.png")))


if __name__ == "__main__":
    main()
