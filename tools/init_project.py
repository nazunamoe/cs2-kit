#!/usr/bin/env python3
"""
Cities: Skylines II 건물 에셋 프로젝트 스캐폴딩 도구.

사용 예:
    python tools/init_project.py seoul_brick_cafe --asset-name SeoulBrickCafe --lot 2x3 --category commercial
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
PROJECTS_DIR = ROOT_DIR / "projects"

SUBDIRS = [
    "photos",
    "refs",
    "textures",
    "blend",
    "renders",
    "export",
    "output",
]


def to_pascal_case(name: str) -> str:
    parts = re.split(r"[^a-zA-Z0-9]+", name.strip())
    cleaned = "".join(p[:1].upper() + p[1:] for p in parts if p)
    return cleaned or "CS2Building"


def parse_lot(lot_str: str) -> tuple[int, int]:
    m = re.match(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$", lot_str)
    if not m:
        raise ValueError(f"잘못된 대지(lot) 형식입니다: '{lot_str}' (예: 2x3, 4x4)")
    w, d = int(m.group(1)), int(m.group(2))
    if w < 1 or d < 1 or w > 1000 or d > 1000:
        raise ValueError("대지 셀 크기는 1~1000 범위여야 합니다.")
    return w, d


def build_project_task_md(
    project_name: str,
    asset_name: str,
    lot_w: int,
    lot_d: int,
    category: str,
    tex_size: int,
) -> str:
    width_m = lot_w * 8
    depth_m = lot_d * 8
    now = datetime.now().strftime("%Y-%m-%d")

    return f"""# 건물 에셋 제작 사양서 — `{asset_name}`

> 마스터 규격서: [`../../TASK.md`](../../TASK.md)
> 생성일: {now}

---

## 1. 기본 메타데이터

| 항목 | 값 |
| :--- | :--- |
| 프로젝트 폴더 | `projects/{project_name}` |
| CS2 에셋 이름 (`AssetName`) | `{asset_name}` |
| 건물 유형 (Category) | `{category}` |
| 목표 대지 크기 (Lot) | `{lot_w} × {lot_d}` 셀 (`{width_m}m × {depth_m}m`) |
| 메인 텍스처 해상도 | `{tex_size} × {tex_size}` px |
| LOD2 텍스처 해상도 | `512 × 512` 또는 `1024 × 1024` px |

---

## 2. 참고 사진 인벤토리 (`photos/`)

> 사용자가 `photos/` 폴더에 사진을 배치한 뒤 `python tools/analyze_photos.py projects/{project_name}` 실행 후 아래 표를 채웁니다.

| 파일명 | 촬영 각도/대상 | 핵심 관찰 포인트 |
| :--- | :--- | :--- |
| *(사진 배치 후 기입)* | 정면 / 좌측면 / 우측면 / 배면 / 옥상 / 디테일 / 야간 | |

---

## 3. 실측 추정 및 건축 치수 사양

- **건물 본체 풋프린트 (W × D):** `___ m × ___ m` (대지 `{width_m}m × {depth_m}m` 내 배치)
- **총 층수:** 지상 `___`층 (+ 옥탑/지붕층)
- **층별 층고 계획:**
  - 기초 연장(지하): `Z = -2.0m ~ 0.0m`
  - 1층 (상가/로비): `___ m`
  - 기준층 (2층~N층): `___ m × ___층`
  - 파라펫 / 지붕 / 옥탑: `___ m`
  - **총 높이:** `___ m`
- **전면 방향:** Blender `-Y` (도로면)

---

## 4. 파사드 & 3계층 디테일 설계

### 4.1 1차 매스 (Primary Massing)
- 전체 볼륨 형태, 셋백(Setback), 캔틸레버/필로티, 지붕 형태(평지붕/박공/경사):
  - *(사진 분석 후 기입)*

### 4.2 2차 건축 요소 (Secondary Architecture)
- 창호 그리드 및 리세스 깊이(`0.15m ~ 0.30m`), 멀리언/프레임 규격:
  - *(기입)*
- 출입구, 캐노피, 계단/경사로, 발코니, 난간, 코니스/몰딩:
  - *(기입)*
- 간판 구조물(돌출 간판, 파사드 채널 사인 등):
  - *(기입)*

### 4.3 3차 마이크로 디테일 & 옥상 (Tertiary & Roofline)
- 옥상 설비 (HVAC, 옥탑 기계실, 환기구, 난간, 물탱크, 배관):
  - *(기입)*
- 외벽 부속 (우수관, 실외기, 어닝, 조명기구, 우편함):
  - *(기입)*

### 4.4 미촬영면(배면/측면/옥상) 설계 방침
- 사진에 보이지 않는 면은 건축적 일관성을 유지하여 다음 기준으로 보완합니다:
  - *(기입: 예 — 배면은 동일 외장재 + 서비스 출입구/계단실 창/우수관/에어컨 실외기 배치)*

---

## 5. PBR 재질 및 서브메쉬 매핑 계획

| 부위 | 외장재 설명 | BaseColor 톤 | Metallic (R) | Glossiness (A) | ControlMask | Emissive | 서브메쉬 |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| 주 외벽 | | | `0.0` | `0.15~0.30` | Mask 1 (선택) | 없음 | Main |
| 기단부/석재 | | | `0.0` | `0.25~0.45` | 없음 | 없음 | Main |
| 금속 프레임/캐노피 | | | `0.85~1.0` | `0.60~0.85` | Mask 2 (선택) | 없음 | Main |
| 일반 창문 | 실내 패럴랙스 | — | — | — | — | 자동 야간 점등 | `_Win` |
| 1층 쇼윈도/유리난간 | 투명 반사 유리 | — | — | — | — | 로비 내부 조명 | `_Gls` |
| 간판 / 경관조명 | | | `0.0~0.3` | `0.50~0.80` | 없음 | 발광 RGB | Main |

---

## 6. 산출물 및 QA 체크리스트

- [ ] `photos/` 수집 및 `refs/contact_sheet.png` 분석 완료
- [ ] `textures/` 원본 PBR 및 `export/{asset_name}_*.png` 5종 생성 완료
- [ ] `blend/{asset_name}.blend` 모델링 (메인 + `_Win` + `_Gls` + `_LOD1` + `_LOD2`)
- [ ] `renders/` 주간(정면/측면/배면/아이소/옥상) + 야간 + 와이어프레임 검수 완료
- [ ] `export/` FBX 내보내기 완료 (`cs2_blender_export.py`)
- [ ] `python tools/cs2_validate.py projects/{project_name}/export` — **0 Errors** 통과
"""


def main() -> int:
    parser = argparse.ArgumentParser(
        description="새 Cities: Skylines II 건물 에셋 프로젝트 폴더를 초기화합니다."
    )
    parser.add_argument("project_name", help="프로젝트 폴더 이름 (예: seoul_brick_cafe)")
    parser.add_argument(
        "--asset-name",
        help="CS2 FBX/텍스처 기본 이름 (미지정 시 project_name을 PascalCase로 변환)",
    )
    parser.add_argument(
        "--lot",
        default="2x3",
        help="목표 대지 셀 크기 WxD (기본값: 2x3, 1셀=8m)",
    )
    parser.add_argument(
        "--category",
        default="commercial",
        choices=[
            "residential_low",
            "residential_med",
            "residential_high",
            "commercial",
            "office",
            "industrial",
            "service",
            "signature",
            "landmark",
        ],
        help="건물 카테고리 (기본값: commercial)",
    )
    parser.add_argument(
        "--tex-size",
        type=int,
        default=2048,
        choices=[512, 1024, 2048, 4096],
        help="메인 PBR 텍스처 해상도 (기본값: 2048)",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="기존 project.json 및 TASK.md 덮어쓰기 허용",
    )

    args = parser.parse_args()

    safe_name = re.sub(r"[^a-zA-Z0-9_\-]", "_", args.project_name.strip())
    if not safe_name:
        print("오류: 유효한 project_name을 입력하세요.", file=sys.stderr)
        return 1

    asset_name = args.asset_name or to_pascal_case(safe_name)
    if not re.match(r"^[A-Za-z][A-Za-z0-9]*$", asset_name):
        print(
            f"오류: asset-name '{asset_name}'에는 언더스코어(_)를 포함할 수 없습니다! "
            "CS2 AssetPipeline(ParseName)에서 '_'는 예약 구분자이므로 영문/숫자(PascalCase)만 사용하세요.",
            file=sys.stderr,
        )
        return 1

    try:
        lot_w, lot_d = parse_lot(args.lot)
    except ValueError as exc:
        print(f"오류: {exc}", file=sys.stderr)
        return 1

    project_dir = PROJECTS_DIR / safe_name
    project_dir.mkdir(parents=True, exist_ok=True)
    for sub in SUBDIRS:
        (project_dir / sub).mkdir(parents=True, exist_ok=True)

    manifest_path = project_dir / "project.json"
    task_path = project_dir / "TASK.md"

    manifest = {
        "project_name": safe_name,
        "asset_name": asset_name,
        "category": args.category,
        "lot_cells": {"width": lot_w, "depth": lot_d},
        "lot_meters": {"width": lot_w * 8, "depth": lot_d * 8},
        "texture_resolution": args.tex_size,
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }

    if not manifest_path.exists() or args.force:
        manifest_path.write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    if not task_path.exists() or args.force:
        task_path.write_text(
            build_project_task_md(
                project_name=safe_name,
                asset_name=asset_name,
                lot_w=lot_w,
                lot_d=lot_d,
                category=args.category,
                tex_size=args.tex_size,
            ),
            encoding="utf-8",
        )

    print(f"[OK] 프로젝트 생성 완료: {project_dir}")
    print(f"     - CS2 AssetName : {asset_name}")
    print(f"     - Lot Size      : {lot_w}x{lot_d} cells ({lot_w * 8}m x {lot_d * 8}m)")
    print(f"     - 사진 넣을 폴더: {project_dir / 'photos'}")
    print(f"     - 개별 사양서   : {task_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
