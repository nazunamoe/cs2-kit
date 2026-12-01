# -*- coding: utf-8 -*-
"""카카오맵 로드뷰 반자동 캡처 (사용자가 Chrome 에서 뷰어를 조작, 스크립트가 캡처·기록).

준비: 디버그 포트로 Chrome 을 띄운다 (naver_vr.py 와 같은 프로필 재사용).
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" --remote-debugging-port=9222 --user-data-dir=capture/.chrome-vr https://map.kakao.com/

사용:
  python capture/kakao_rv.py info                          # 현재 탭의 pano id·촬영월 표시
  python capture/kakao_rv.py shot --project P --dong 101 --dir N [--note 입구] [--tag 11b]

동작(shot):
  1) map.kakao.com 탭을 찾아 URL·본문에서 pano id 와 촬영월("2018년 04월")을 읽는다
  2) 로드뷰 장면(가장 큰 canvas/img 의 조상)만 남기고 UI 를 숨긴 뒤 뷰포트를 캡처, UI 복원
  3) 좌하단에 캡션(동·pano·촬영월·방향)을 찍어 projects/<P>/photos/kakao_rv/NN_rv_<동>_<방향>_p<pano>.jpg 로 저장
     (pano 를 못 읽으면 p- 부분 생략)
  4) captures.json 에 URL·pano·촬영월·시각을 덧붙인다
"""
import argparse, json, re, sys, time
from pathlib import Path

CDP = "http://127.0.0.1:9222"
ROOT = Path(__file__).resolve().parent.parent

# 장면(가장 큰 canvas 또는 큰 img)의 조상만 보이게 하고 나머지는 숨긴다
JS_MARK_SCENE = r"""
() => {
  const cand = [...document.querySelectorAll('canvas, img')].filter(e => {
    const r = e.getBoundingClientRect();
    return r.width * r.height > innerWidth * innerHeight * 0.25 && r.width > 300;
  });
  if (!cand.length) return null;
  cand.sort((a, b) => {
    const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
    return rb.width * rb.height - ra.width * ra.height;
  });
  let el = cand[0];
  // 장면 조상: 뷰포트 대부분을 덮는 첫 부모 (그 안의 버튼·라벨은 개별 숨김)
  let host = el;
  while (host.parentElement && host.parentElement !== document.body) {
    const r = host.parentElement.getBoundingClientRect();
    if (r.width >= innerWidth * 0.98 && r.height >= innerHeight * 0.98) { host = host.parentElement; break; }
    host = host.parentElement;
  }
  window.__rvHost = host;
  host.setAttribute('data-rv-host', '1');
  const r = host.getBoundingClientRect();
  return {tag: el.tagName, w: r.width, h: r.height};
}
"""
CSS_HIDE = """
body *{visibility:hidden !important}
[data-rv-host],[data-rv-host] canvas,[data-rv-host] img{visibility:visible !important}
[data-rv-host] button,[data-rv-host] a,[data-rv-host] [class*=btn],[data-rv-host] [class*=Btn],
[data-rv-host] [class*=layer],[data-rv-host] [class*=Layer],[data-rv-host] [class*=txt],
[data-rv-host] [class*=Txt],[data-rv-host] [class*=compass],[data-rv-host] [class*=date]{visibility:hidden !important}
"""

JS_INFO = r"""
() => {
  // 1순위: 로드뷰 상단의 현재 촬영월 라벨
  let month = null;
  const lbl = document.querySelector('.info_roadview:not(.info_viewpast) .wrap_opt a.label, .info_roadview:not(.info_viewpast) .txt_date');
  const lm = lbl && lbl.textContent.match(/(\d{4})\s*년\s*(\d{1,2})\s*월/);
  if (lm) month = `${lm[1]}-${String(lm[2]).padStart(2, '0')}`;
  const t = document.body ? document.body.innerText : '';
  if (!month) { const m = t.match(/(\d{4})\s*년\s*(\d{1,2})\s*월\s*촬영/) || t.match(/(\d{4})\s*년\s*(\d{1,2})\s*월/); if (m) month = `${m[1]}-${String(m[2]).padStart(2, '0')}`; }
  let pano = null;
  const u = new URL(location.href);
  pano = u.searchParams.get('panoid') || u.searchParams.get('panoId');
  if (!pano) { const h = document.documentElement.innerHTML.match(/panoid["'=:\s]+["']?(\d{6,})/i); if (h) pano = h[1]; }
  if (!pano) {
    const res = performance.getEntriesByType('resource').map(e => e.name).filter(n => /roadview|pano/i.test(n));
    for (const n of res) { const h = n.match(/(?:roadview|pano)[^0-9]{0,20}(\d{9,})/i); if (h) { pano = h[1]; break; } }
  }
  const rv = !!document.querySelector('.roadview canvas');
  return {url: location.href, pano, month, title: document.title, rvMode: rv};
}
"""


def log(*a):
    print(*a, flush=True)


def connect(p):
    br = p.chromium.connect_over_cdp(CDP)
    pages = [x for c in br.contexts for x in c.pages if "map.kakao.com" in x.url]
    if not pages:
        sys.exit("map.kakao.com 탭을 찾지 못함 - 디버그 포트(9222) Chrome 에서 카카오맵을 열 것")
    return br, pages[0]


def page_info(pg):
    try:
        return pg.evaluate(JS_INFO)
    except Exception as e:
        return {"url": pg.url, "pano": None, "month": None, "error": str(e)}


def next_nn(out_dir):
    ns = [0]
    for f in out_dir.glob("*.jpg"):
        m = re.match(r"(\d+)", f.name)
        if m:
            ns.append(int(m.group(1)))
    return max(ns) + 1


def stamp_caption(img_path, caption):
    from PIL import Image, ImageDraw
    im = Image.open(img_path).convert("RGB")
    d = ImageDraw.Draw(im)
    x, y = 6, im.height - 18
    d.rectangle([0, im.height - 24, 8 + d.textlength(caption) + 8, im.height], fill=(0, 0, 0))
    d.text((x, y - 2), caption, fill=(255, 255, 255))
    im.save(img_path, quality=92)


def cmd_info(args):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        br, pg = connect(p)
        info = page_info(pg)
        log(json.dumps(info, ensure_ascii=False, indent=2))
        br.close()


def cmd_shot(args):
    from playwright.sync_api import sync_playwright
    out_dir = ROOT / "projects" / args.project / "photos" / "kakao_rv"
    out_dir.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        br, pg = connect(p)
        info = page_info(pg)
        scene = pg.evaluate(JS_MARK_SCENE)
        if not scene:
            br.close()
            sys.exit("로드뷰 장면(canvas/img)을 찾지 못함 - 로드뷰가 열린 상태인지 확인")
        pg.add_style_tag(content=CSS_HIDE)
        time.sleep(0.4)
        nn = next_nn(out_dir)
        pano = info.get("pano")
        name = f"{nn:02d}_rv_{args.dong}_{args.dir}" + (f"_p{pano}" if pano else "") + ".jpg"
        path = out_dir / name
        pg.screenshot(path=str(path), type="jpeg", quality=92)
        pg.evaluate("() => { const h = document.querySelector('[data-rv-host]'); if (h) h.removeAttribute('data-rv-host'); }")
        br.close()
    cap = " ".join(x for x in [str(args.dong), f"pano {pano}" if pano else "pano ?",
                               info.get("month") or "", args.dir, args.note or ""] if x)
    stamp_caption(path, cap)
    rec = {"file": name, "dong": args.dong, "dir": args.dir, "note": args.note,
           "pano": pano, "month": info.get("month"), "url": info.get("url"),
           "rvMode": info.get("rvMode"), "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    cj = out_dir / "captures.json"
    data = json.loads(cj.read_text(encoding="utf-8")) if cj.exists() else []
    data.append(rec)
    cj.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"[shot] {path.relative_to(ROOT)}  ({cap})")
    if not info.get("rvMode"):
        log("[shot] WARN URL 에 roadview 표시가 없음 - 로드뷰 모드가 맞는지 확인")
    if not pano:
        log("[shot] WARN pano id 를 읽지 못함 (파일명에 p- 생략)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    sp = sub.add_parser("shot")
    sp.add_argument("--project", required=True)
    sp.add_argument("--dong", required=True, help="동 번호 또는 표지 (예: 101, 101-2)")
    sp.add_argument("--dir", required=True, help="바라본 방향 (N/S/E/W/NE...) 또는 면 (S_balcony 등)")
    sp.add_argument("--note", default="", help="캡션·기록용 메모 (입구, 끝벽 등)")
    args = ap.parse_args()
    {"info": cmd_info, "shot": cmd_shot}[args.cmd](args)


if __name__ == "__main__":
    main()
