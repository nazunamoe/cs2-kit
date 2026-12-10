# Cities: Skylines II 초고퀄리티 건물 에셋 제작 사양서 (Master SPEC)

이 문서는 사용자가 제공하는 실제 건물 사진을 기반으로 **Cities: Skylines II (CS2)** 공식 Asset Pipeline에 완벽히 부합하는 **초고퀄리티(Ultra-High-Quality) 3D 건물 에셋**을 제작하기 위한 마스터 규격 및 표준 워크플로우입니다.

> **실전 트러블슈팅 & 노하우 (필독):** [`KNOWHOW.md`](KNOWHOW.md) — FBX `1/100` 스케일 방지, `AssetName` 언더스코어 금지, 낮 발광 방지, 토큰 절약형 원스톱 파이프라인(`cs2_pipeline.py`) 정리.

개별 건물 프로젝트는 `projects/<project_name>/` 아래에 생성되며, 각 프로젝트 폴더 내부에도 해당 건물의 실측/비율/재질/디테일 분석을 담은 개별 `TASK.md`가 생성됩니다.

---

## 1. 워크스페이스 표준 폴더 구조

```text
D:\antigravity2_cities\
├── TASK.md                              # 마스터 CS2 에셋 사양서 (현재 문서)
├── tools\                               # 루트 공용 제작/변환/렌더/검증 도구
│   ├── README.md                        # 도구별 CLI 사용법 안내
│   ├── init_project.py                  # 새 건물 프로젝트 폴더 & TASK.md 스캐폴딩
│   ├── analyze_photos.py                # 사진 인벤토리 분석, EXIF/비율 리포트, 파사드 원근 보정
│   ├── cs2_textures.py                  # CS2 5종 PBR 텍스처 패킹/변환/다운스케일
│   ├── cs2_blender_export.py            # Blender 5.2 헤드리스 메쉬 정규화/LOD 생성/FBX 내보내기
│   ├── cs2_render_qa.py                 # Blender 5.2 다각도·야간·와이어프레임 QA 프리뷰 렌더러
│   └── cs2_validate.py                  # 최종 export/ 폴더 CS2 규격 자동 검증기
└── projects\
    └── <project_name>\                  # 개별 건물 에셋 프로젝트 (예: seoul_cafe_01)
        ├── TASK.md                      # 해당 건물의 사진 기반 분석 및 개별 제작 사양서
        ├── photos\                      # [사용자 입력] 건물 참고 사진 (정면/측면/배면/디테일/야간)
        ├── refs\                        # 원근 보정된 파사드, 연락 시트(contact sheet), 치수 분석
        ├── textures\                    # 원본 PBR 레이어(Albedo/Roughness/Height/Metal/Emissive)
        ├── blend\                       # Blender 프로젝트(.blend) 및 모델링 스크립트
        ├── renders\                     # QA 렌더 이미지 (정면/아이소메트릭/야간/와이어프레임)
        ├── export\                      # 개별 타입 중간/검증용 export 폴더
        └── output\                      # [최종 산출물] CS2 Asset Editor로 바로 복사할 완성 에셋 패키지 및 8방향 프리뷰 모음
```

---

## 2. Cities: Skylines II 공식 스케일, 그리드 및 좌표계 규격

### 2.1 셀 크기 및 실측 스케일
- **1 셀(Cell) 크기:** `8m × 8m` (CS2 표준 존/그리드 단위)
- **실측 비율:** **1:1 실제 미터(m) 스케일** 준수
  - 표준 출입문 폭: `1.8m ~ 2.2m`, 높이 `2.1m ~ 2.4m`
  - 1층 상가/로비 층고: `3.6m ~ 4.8m`
  - 일반 주거 층고: `2.8m ~ 3.2m`
  - 오피스/상업 기준층 층고: `3.4m ~ 4.2m`
  - 차량 출입구/주차장 진입 폭: 최소 `3.0m` 이상
- **대지(Lot) 규격:**
  - **Zoned (Growable) 건물:** 최소 `1×2` ~ 최대 `6×6` 셀 (`48m × 48m`)
  - **Service / Signature / Landmark 건물:** 커스텀 셀 크기 가능 (실용적 배치 고려, 대지 경계 내부로 주 구조물 정렬, 돌출 캐노피/간판은 도로 침범 주의)
  - 대지 경계 대비 여백: 인접 건물과 붙는 벽면(Rowhouse/도심 상가)은 정확히 셀 경계(`±Width/2`)에 맞추고, 독립 건물은 보행/조경 여백(`0.5m ~ 2.0m`) 확보.

### 2.2 좌표계, 방향 및 피벗 규칙
- **Blender 작업 좌표계:** `Z-Up`, 건물 정면(도로를 바라보는 파사드) = **`-Y` 방향**
- **Unity / CS2 엔진 좌표계:** `Y-Up`, `+Z` 또는 `-Z` (Blender FBX 내보내기 시 `cs2_blender_export.py`가 `Apply All Transforms` 및 축 변환을 일관되게 처리)
- **피벗(Origin):**
  - 메인 메쉬, 모든 서브메쉬(`_Win`, `_Gls`, `_Gra`), 모든 LOD(`_LOD1`, `_LOD2`)는 **반드시 월드 원점 `(0, 0, 0)`을 동일하게 공유**해야 합니다.
  - 지면 레벨은 **`Z = 0.0m`**.
  - 경사지 배치 시 건물이 공중에 뜨지 않도록 기초(Foundation/Plinth) 하단을 **`Z = -1.5m ~ -2.0m`**까지 지하로 연장하여 모델링합니다.
- **트랜스폼 적용:** 내보내기 전 모든 오브젝트에 `Location = (0,0,0)`, `Rotation = (0,0,0)`, `Scale = (1,1,1)` 적용 필수.

---

## 3. 3D 지오메트리, 서브메쉬 및 LOD 사양

### 3.1 메쉬 하드 리밋 및 트라이앵글 예산
- **절대 상한(Hard Limit):** 단일 메쉬당 **`65,536 vertices`** 이하 (초과 시 임포트 오류/분할 발생)
- **권장 트라이앵글(Tris) 예산 (초고퀄리티 기준):**

| 건물 유형 | LOD0 권장 범위 | LOD0 소프트 맥스 | LOD1 목표 | LOD2 목표 |
| :--- | :---: | :---: | :---: | :---: |
| 저밀도 단독/소형 상가 (`1×2 ~ 2×3`) | `4,000 ~ 12,000` | `18,000` | `1,000 ~ 2,500` | `60 ~ 200` |
| 중밀도 상가/다가구/연립 (`2×3 ~ 4×4`) | `15,000 ~ 35,000` | `55,000` | `2,500 ~ 6,000` | `100 ~ 300` |
| 고밀도 주거/오피스 (`4×4 ~ 6×6`) | `30,000 ~ 65,000` | `95,000` | `4,000 ~ 10,000` | `150 ~ 400` |
| 시그니처 / 랜드마크 / 대형 시설 | `50,000 ~ 100,000+` | `150,000` (단, 정점 65k/메쉬 준수) | `6,000 ~ 15,000` | `200 ~ 500` |

### 3.2 초고퀄리티 건축 디테일 계층 (3-Tier Detail Standard)
단순 박스 + 텍스처 매핑을 금지하며, 모든 에셋은 다음 3계층 디테일을 모두 구현합니다:
1. **1차 매스(Primary Massing):** 사진 기준 층별 비율, 셋백(Setback), 지붕 기울기, 돌출부, 코너 라운딩/챔퍼의 정확한 실루엣.
2. **2차 건축 구조(Secondary Architecture):**
   - 실제 깊이(`0.10m ~ 0.35m`)로 안쪽으로 들어간 창호 리세스(Recess) 및 창틀/멀리언/창대석(Sill)/인방(Lintel)
   - 기단부(Plinth), 층간 몰딩/벨트코스, 코니스(Cornice), 파라펫(Parapet) 및 두겁석(Coping)
   - 발코니 슬래브, 난간(프레임+유리 또는 살대), 필로티 기둥, 출입구 캐노피, 계단/경사로
   - 외벽 패널 줄눈(Reveal) 및 입체 간판 프레임/브래킷
3. **3차 마이크로 디테일(Tertiary Props & Roofline):**
   - 옥상 설비: HVAC 실외기, 냉각탑, 엘리베이터 기계실(옥탑), 환기구/덕트, 물탱크, 배관, 안전난간, 안테나/피뢰침
   - 입면 디테일: 우수관(Downspout), 에어컨 실외기 거치대, 어닝(Awning), 벽부등/스포트라이트, 도어 핸들, 우편함/인터폰
   - 엣지 셰이딩: 주요 외곽 모서리에 마이크로 베벨(Bevel) 또는 Weighted Normals 적용하여 빛 반사가 자연스럽게 떨어지도록 처리.

### 3.3 서브메쉬 및 파일 명명 규칙 (대소문자 및 언더스코어 규칙 엄수)
메인 에셋 이름을 `<AssetName>`(예: `SeoulBrickCafe`, `YulhyeonJugong1304`)이라 할 때, `export/` 폴더 내 모든 파일은 다음 규칙을 따릅니다.
- **⚠️ `<AssetName>` 언더스코어(`_`) 절대 금지:** `Colossal.AssetPipeline.AssetUtils.ParseName`은 `_`를 파라미터 구분자(`<Theme>_<AssetName>_<Level>_<LotSize>_<Module>_<LOD>_<Material>`)로 파싱합니다. `<AssetName>` 자체에 `_`(예: `Building_1304`)가 들어가면 `_LOD2` 등에서 `FormatException`이 발생하므로 반드시 **영문+숫자만 결합한 PascalCase(`YulhyeonJugong1304`)**를 사용합니다.
- **LOD1 텍스처 공유 (`settings.json`):** `_LOD1.fbx`가 메인 텍스처를 공유할 경우 `export/settings.json`의 `"sharedAssets"`에 `<AssetName>_LOD1_<Map>.png` → `<AssetName>_<Map>.png` 매핑을 함께 생성합니다.
- **내부 오브젝트 이름:** Blender 내 메쉬 오브젝트 이름과 `.fbx` 파일명이 정확히 일치해야 합니다.
- **머티리얼 규칙:**
  - 메인 메쉬(`<AssetName>.fbx`)는 **정확히 1개의 머티리얼**만 할당합니다.
  - 서브메쉬(`_Win`, `_Gls`, `_Gra`)는 CS2 내장 셰이더 및 메인 텍스처를 참조하므로 별도 멀티 머티리얼을 두지 않습니다(공식 파이프라인 기준 머티리얼 미할당 또는 단일 기본 슬롯).

| 파일명 | 용도 | UV 규칙 |
| :--- | :--- | :--- |
| `<AssetName>.fbx` | 메인 불투명 건물 메쉬 (LOD0) | `0~1` 외부 타일링 허용 (트림시트/타일 텍스처 활용 가능) |
| `<AssetName>_Win.fbx` | 실내 패럴랙스/야간 자동 점등 창문 서브메쉬 | 창문별 정규 UV 매핑 (내장 Interior Mapping 셰이더 연동) |
| `<AssetName>_Gls.fbx` | 투명/반사 유리 (로비 통유리, 유리 난간, 캐노피 등) | `0~1` 내부 권장 |
| `<AssetName>_Gra.fbx` | 지형 잔디 투영 표면 (옥상 녹지, 화단 등, 선택) | `0~1` 내부 |
| `<AssetName>_LOD1.fbx` | 중거리 LOD 메쉬 (선택/권장) | **반드시 `0~1` 내부, 겹침·타일링 금지** |
| `<AssetName>_LOD2.fbx` | 원거리 극저폴리곤 LOD 메쉬 (권장) | **반드시 `0~1` 내부, 겹침·타일링 금지** |

> **중요 (LOD UV 규칙):** CS2 엔진은 모든 LOD 텍스처를 글로벌 텍스처 아틀라스로 합칩니다. LOD 메쉬의 UV가 `[0, 1]` 범위를 단 `0.001`이라도 벗어나면 인게임에서 다른 건물의 텍스처가 깨져 보입니다.

---

## 4. PBR 텍스처 사양 (Cities: Skylines II 5종 맵)

### 4.1 공통 규격
- **파일 포맷:** 8-bit/channel `.png` (RGBA 또는 RGB, 필요 채널 준수)
- **해상도:** 2의 거듭제곱 (`512`, `1024`, `2048`, 최대 `4096 × 4096`)
  - 초고퀄리티 메인 에셋 기본 권장: **`2048×2048`** (소형/중형) 또는 **`4096×4096`** (대형/복합 파사드/랜드마크)
  - LOD2 전용 텍스처: **`512×512`** 또는 **`1024×1024`**
- **해상도 일치:** 동일 메쉬에 속한 5종 텍스처(`_BaseColor`, `_ControlMask`, `_MaskMap`, `_Normal`, `_Emissive`)는 **모두 동일한 가로×세로 해상도**여야 합니다.
- **대소문자 엄수:** 접미사는 정확히 아래와 같이 작성합니다.

### 4.2 5종 텍스처 채널 매핑표

| 파일명 | 포맷 | R 채널 | G 채널 | B 채널 | A 채널 | 비고 |
| :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| `<AssetName>_BaseColor.png` | RGBA | Albedo R | Albedo G | Albedo B | Opacity (`>128` 불투명, `<128` 투명) | 조명/그림자 제거(De-lit), sRGB `30~235` 권장 |
| `<AssetName>_ControlMask.png` | RGBA | Color Mask 1 | Color Mask 2 | Color Mask 3 | **Snow Remove** (`255`=눈 방지, `0`=적설) | R/G/B 마스크 상호 비중첩, 처마·수직벽 A=`255` |
| `<AssetName>_MaskMap.png` | RGBA | **Metallic** (`255`=금속, `0`=비금속) | **Coat** (클리어코트) | **고정 `0` (순흑)** | **Glossiness** (`1 - Roughness`, `255`=고광택, `0`=무광) | ⚠️ Roughness를 반드시 반전하여 Alpha에 저장 |
| `<AssetName>_Normal.png` | RGB | Normal X | **Normal +Y (OpenGL)** | Normal Z | (미사용/255) | 평면 기본값 `(128, 128, 255)`, DirectX 사용 시 G 반전 |
| `<AssetName>_Emissive.png` | RGB | Emissive R | Emissive G | Emissive B | (미사용/255) | 간판/조명/점등 창문, 비발광 영역은 순흑 `(0,0,0)` |

### 4.3 초고퀄리티 텍스처링 원칙
- **사진 텍스처 디라이팅(De-lighting):** 사진에서 추출한 파사드/재질 텍스처는 강한 직사광선 하이라이트와 짙은 그림자 캐스트를 반드시 중화합니다.
- **물리 기반 알베도 범위:** 콘크리트/벽돌/도장면의 알베도는 과포화·과명도를 피합니다 (화이트 페인트 최대 sRGB `225~235`, 짙은 아스팔트/다크 메탈 최소 sRGB `30~45`).
- **미세 웨더링(Weathering):** 기단부 빗물 튀김/오염, 창대석 아래 빗물 줄기(Streak), 옥상 파라펫 안쪽 물때, 모서리 미세 마모를 BaseColor 및 Glossiness에 자연스럽게 반영하여 CG 플라스틱 느낌을 제거합니다.
- **텍셀 밀도(Texel Density):** 건물 주요 입면 기준 최소 `256 ~ 512 px/m` 이상 확보(타일링/트림시트 적극 활용).

---

## 5. 사진 기반 제작 표준 워크플로우 (6단계)

1. **Step 1 — 프로젝트 생성 및 사진 배치**
   - `python tools/init_project.py <project_name> --asset-name <AssetName>` 실행
   - 사용자가 `projects/<project_name>/photos/` 폴더에 참고 사진 배치
2. **Step 2 — 사진 분석 및 건물 사양서(`projects/<project_name>/TASK.md`) 확정**
   - `python tools/analyze_photos.py projects/<project_name>` 실행하여 사진 목록, 해상도, EXIF, 연락 시트(`refs/contact_sheet.png`) 생성
   - 사진을 정밀 분석해 개별 `TASK.md`에 건물 크기(셀×셀), 층수, 층고, 외장재, 창호 패턴, 옥상/간판 디테일, 추정 치수 및 미촬영면(배면/옥상) 설계 방침 기록
3. **Step 3 — 파사드 보정 및 PBR 텍스처 세트 제작**
   - 필요 시 `analyze_photos.py rectify`로 원근 보정된 정사 파사드 텍스처 추출
   - 알베도/러프니스/메탈릭/높이/이미시브/마스크 레이어 제작 후 `tools/cs2_textures.py`로 CS2 공식 5종 PNG 패킹
4. **Step 4 — Blender 3D 정밀 모델링 (메인 + 서브메쉬 + LOD)**
   - 1:1 실측 기반 3계층 디테일 모델링 (`blend/<AssetName>.blend` 또는 절차적 생성 스크립트)
   - `_Win`, `_Gls`, `_Gra` 서브메쉬 분리, UV 매핑, Weighted Normals/베벨 적용
5. **Step 5 — 다각도 QA 렌더링 및 사진 대조 검수**
   - `python tools/cs2_render_qa.py ...`로 정면/좌우/배면/아이소메트릭/옥상/야간(Emissive)/와이어프레임 렌더 생성 (`renders/`)
   - 원본 사진과 실루엣·비율·창호 간격·재질 광택·야간 조명 비교 검수 후 수정 반복
6. **Step 6 — CS2 규격 FBX 내보내기 및 최종 자동 검증**
   - `python tools/cs2_blender_export.py ...`로 `export/`에 FBX(메인/서브메쉬/LOD) 출력
   - `python tools/cs2_validate.py projects/<project_name>/export` 실행하여 **0 Errors** 통과 확인

---

## 6. 최종 합격 기준 (Quality Gate Checklist)

- [ ] `cs2_validate.py` 검사 결과 **Error 0건**
- [ ] 모든 메쉬 원점 `(0, 0, 0)` 일치, `Scale = (1, 1, 1)`, `Rotation = (0, 0, 0)`
- [ ] 지하 기초 연장(`Z = -1.5m` 이하) 및 정상 노멀 방향(뒤집힌 면 없음)
- [ ] 모든 메쉬 정점 수 `65,536` 이하 및 예산 내 트라이앵글 최적화
- [ ] 메인 메쉬 단일 머티리얼, 오브젝트명 = FBX 파일명 일치
- [ ] 5종 텍스처 해상도 2의 거듭제곱 & 상호 일치, MaskMap B=`0`, Normal=OpenGL
- [ ] LOD1 / LOD2 UV `0~1` 내부 무중복 검증 완료
- [ ] 주간/야간/와이어프레임 QA 렌더에서 원본 사진 대비 비율·실루엣·재질감 일치 확인
