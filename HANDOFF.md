# Cities: Skylines II 건물 에셋 제작 — 인수인계 문서

다른 AI/작업자가 이어서 작업할 수 있도록 정리한 문서입니다. 사실로 확인된 것과 확인 못한 것을 구분해 적었습니다.

## 2026-12-14 수정 대기 목록

- [x] [thesharp_centumstar](projects/thesharp_centumstar/STATUS.md) — 입구 차양의 천장 유리를 맑고 깔끔한 투명 유리로 교체한다.
- [x] [bnk_busanbank](projects/bnk_busanbank/STATUS.md) — 부속건물 유리의 채도를 현재보다 조금 더 낮춘다.
- [x] [bnk_gyeongnambank](projects/bnk_gyeongnambank/STATUS.md) — 유리가 주변과 이질적으로 보이므로 인접 외벽과 창호 색에 맞춰 유리 색을 조정한다.

## 1. 작업 개요

앞으로 제작하는 아파트에는 동 번호와 아파트 로고(브랜드 글자 포함)를 넣지 않는다. 파일명과 에셋명에는 식별용 번호를 유지한다.
- 워크스페이스: `D:\antigravity2_cities` (Windows, PowerShell 5.1 — `&&` 불가, `;` 사용)
- 목적: 실제 건물 사진(로드뷰/위성/조감도)을 보고 Blender 스크립트로 CS2용 3D 에셋(FBX + 4K PBR)을 만든다.
- Blender: `C:\Program Files\Blender Foundation\Blender 5.2\blender.exe`
- 산출물은 반드시 각 프로젝트의 `output/` 폴더에 정리한다.

## 2. 디렉터리 구조
```
D:\antigravity2_cities
├─ tools\                      공통 도구 (프로젝트별 파일 제외)
│  ├─ cs2_blender_export.py    blend → FBX 내보내기      (인자: 프로젝트 폴더)
│  ├─ cs2_validate.py          규격 검증                  (인자: 프로젝트 폴더)
│  ├─ cs2_render_qa.py         CYCLES 8방향 프리뷰         (인자: 프로젝트 폴더 + 옵션)
│  ├─ cs2_thumbnail.py         256x256 인게임 썸네일       (인자: 프로젝트 폴더 --bg transparent)
│  ├─ cs2_paradox_desc.py      Paradox Mods 설명 md        (인자: 프로젝트 폴더 --out 경로)
│  ├─ cs2_arch_dsl.py, photo_facade_analyzer.py, ...
│  └─ README.md, KNOWHOW.md    (도구 사용법/노하우 — 먼저 읽을 것)
└─ projects\
   ├─ theh_honorhills\         완료 (Type A–E)
   ├─ bnk_gyeongnambank\       BNK경남은행 본점 (구 bnkbank, 에셋명 BNKBank)
   └─ bnk_busanbank\           BNK부산은행 본점 (에셋명 BNKBusanBank)
```
프로젝트 폴더 공통: `photos/`(참고사진) · `blend/build_*.py`(모델 빌드 스크립트) · `textures/`(아틀라스 생성) · `export/`(FBX·텍스처) · `renders/` · `output/`(최종 산출물).

공통 도구는 `https://github.com/nazunamoe/cs2-kit` 의 `antigravity` 브랜치에 푸시되어 있다(마지막으로 확인한 커밋 `259a4db`). 이후 `cs2_render_qa.py`의 `_Gls` 재질 수정 등 로컬 변경이 푸시되었는지는 확인하지 못했다.

## 3. 표준 파이프라인 (프로젝트 폴더를 `P`라고 할 때)
```powershell
$B = 'C:\Program Files\Blender Foundation\Blender 5.2\blender.exe'
& $B --background --python P\blend\build_<이름>.py
python tools\cs2_blender_export.py P
python tools\cs2_validate.py P
python tools\cs2_render_qa.py P --eight-dir --engine CYCLES --res 840x720 --samples 24
python tools\cs2_thumbnail.py P --bg transparent
python tools\cs2_paradox_desc.py P --out P\export\PARADOX_MODS_DESC.md
python tools\cs2_publish.py P
```
- 도구는 `--project` 옵션이 **없다**. 프로젝트 폴더를 위치 인자로 준다. (`cs2_export_fbx.py` 같은 이름도 존재하지 않는다 → `cs2_blender_export.py`)
- 내보내기 결과는 `P\export\`, 렌더는 `P\renders\`. **배포는 손으로 복사하지 않고 항상 `python tools\cs2_publish.py P`로 한다**(마지막 단계).
  - 여러 동 단지(`projects\<단지>\<동>\`) → `projects\<단지>\output\<동>\`, 단일 건물 → `P\output\<에셋명>\`.
  - 구조: `<에셋명>\`(인게임 FBX·텍스처·settings.json·썸네일), `<에셋명>.zip`, `previews\`(8방향 시트+개별), `thumbnails\`, `README.md`(P\README.md), `PARADOX_MODS_DESC.md`(P\export\).
  - 동마다 처음부터 `P\project.json`·`P\README.md`를 두고, 빌드 체인 전체를 한 명령으로 묶는다(예: `projects\greencore_edupark\build.py <동>`).
- `output\` 하위 폴더가 없으면 복사가 실패하므로 `New-Item -ItemType Directory -Force`로 먼저 만든다.
- `project.json`의 `lot_cells`/`lot_meters`는 `{"width":.., "depth":..}` 딕셔너리여야 한다. 리스트로 쓰면 `cs2_validate.py`와 `cs2_paradox_desc.py`가 `TypeError`로 죽는다.

## 4. CS2 규격 (cs2_validate.py가 강제)
- 메인 메시 정점 ≤ **65,536** (초과 시 하드 에러)
- MaskMap의 B 채널 = 0, 텍스처 5종(BaseColor/ControlMask/MaskMap/Normal/Emissive) 해상도 동일(4096)
- 외벽 UV 왜곡 ≤ 3%
- **창문 4면 백페이스 투과 0건**: `_Win` 면 중심에서 좌/우/상/하 jamb 방향으로 레이를 쏴서 메인 메시의 "레이를 마주보는 면"에 막히는지 검사한다. 면 노멀 방향이 틀리면 실패한다.
- LOD1/LOD2는 `export/settings.json`의 `sharedAssets`로 텍스처를 공유 (`<에셋>_LOD1_*.png` → `<에셋>_*.png`)

## 5. 프로젝트 현황
| 프로젝트 | 상태 | 비고 |
|---|---|---|
| theh_honorhills | 완료 | Type A–E, 검증/렌더/썸네일/설명서 발행됨 |
| bnk_gyeongnambank | 완료(마지막 빌드 기준 검증 통과) | 폴더명을 바꾼 뒤 빌드·렌더는 **다시 돌리지 않음** |
| bnk_busanbank | 진행 중 | 아래 참조 |

### bnk_busanbank (BNK부산은행 본점) 상태
- 스크립트: `blend/build_bnkbusanbank.py`, 텍스처: `textures/generate_atlas_bnkbusan.py` (4K 8존 아틀라스)
- 건축 개요(웹 검색으로 확인): 지하3~지상23층, 높이 약 121m, 설계 일신설계, 컨셉 "The Gate", 대지 10,959㎡
- 마지막 검증: `PASS 16 | WARNING 0 | ERROR 0`, 메인 `56,848 verts`
- 모델 구성: 2블레이드 절곡 타워(전/후/좌/우 입면 각 5조각) + 4층 유리 링크 + 6층 사다리꼴 별관(필로티, 화이트 지붕) + 전면 광장
- 사진 폴더: `photos/` (satellite.png, side (1)~(11).png). 공식 조감도 1장은 네이버 뉴스 이미지에서 받아 참고했다(레포에는 미저장, scratch에 있음).
- **알려진 미해결/주의**
  - 각 입면 조각 좌우 끝의 굵은 실버 리브는 지그재그 경계를 따라 **사선**이다. 사용자가 "흰 세로선은 지면과 수직이어야 한다"고 했는데, 안쪽 핀은 수직으로 고쳤지만 이 경계 리브는 그대로다. 사용자 의도 재확인 필요.
  - 정점 한도 때문에 핀을 3개 층 단위로 끊어 경계에 맞춰 잘랐다. 경계가 꺾이는 높이 근처에서 핀 끝이 경계와 어긋날 수 있다.
  - 사선 크라운(돛 형태) 높이와 건물 비율은 로드뷰·조감도 기준 눈대중이며 실측이 아니다.
  - `output/PARADOX_MODS_DESC.md`는 최신 빌드 수치로 재생성하지 않았다.

## 6. 반복해서 겪은 실수와 해결 (먼저 읽을 것)
1. **사진을 축소 썸네일로만 보지 말 것.** 여러 장을 한 시트로 묶어 작게 보면 핵심 구조(경사 크라운, 필로티, 지그재그 경계)를 놓친다. 핵심 사진은 960px 이상으로 한 장씩 본다. 대신 토큰 절약을 위해 확인용 이미지는 1200px 이하 1장으로 합친다.
2. **조감도/공식 사진을 실제로 받아서 눈으로 확인할 것.** 텍스트 검색 요약만으로는 외관을 알 수 없다. 이미지 다운로드는 네트워크가 필요해 `BypassSandbox: true`가 필요했다. Bing 이미지 검색 결과에는 무관한 이미지가 많이 섞이므로 받은 뒤 반드시 확인한다. 네이버 뉴스 검색 결과의 `imgnews.pstatic.net` 이미지가 건물 조감도에 가까웠다.
3. **격자선 간격이 줄어들면 안 된다.** 핀/멀리온을 입면 폭의 비율(u)로 배치하면 입면이 좁아질 때 선 간격이 같이 좁아진다. 월드 좌표에 고정한 간격으로 배치하고, 경계에 닿으면 잘라서 사라지게 한다. 또한 핀을 벽 법선 방향으로 돌출시키면 높이에 따라 옆으로 밀려 휘어 보인다 → 격자축 좌표는 고정하고 깊이만 다른 월드축으로 준다(`build_faceted_strip`의 `_pw`).
4. **잘린 창문 조각은 만들지 않는다.** 경계에서 잘린 좁은/사다리꼴 창은 투과 검증 실패의 원인이었다. 한 칸이 온전히 들어가는 창만 만든다(폭 ≥ 0.88 × 칸폭).
5. **면 노멀 방향.** 지붕 가장자리 아래면(soffit)처럼 아래를 보는 면이 위를 보도록 만들어져 있으면 위쪽 투과 검사에 실패한다. quad 꼭짓점 순서로 노멀이 정해지니 감김 방향을 확인한다.
6. **정점 한도.** 층마다 핀/멀리온을 따로 만들면 78k까지 올라간다. 클립 구간을 층 단위가 아니라 3층 단위 등으로 키우거나, 면 수를 줄인다.
7. **`_Gls`(유리) 프리뷰 재질.** 단면 메시에 굴절(IOR 1.52)을 주면 불투명하게 보인다. `cs2_render_qa.py`에서 Alpha 0.38, IOR 1.05로 수정했다.
8. 옥상 정원의 3D 나무/생울타리는 넣지 않는다(사용자가 게임 내 에디터에서 배치). 바닥면·연석·산책로만 만든다.
9. `Edit` 도구는 대상 문자열이 정확히 일치해야 한다. 실패하면 해당 줄 범위만 다시 읽고 고친다. 큰 블록은 통째로 교체하는 편이 안전했다.
10. Blender 실행 시 `C:\Users\...\.thumbnails ... access denied` 로그는 무시해도 된다.

## 7. 사용자 선호 / 작업 규칙
- 한국어로 간결하게 답한다. 파일은 `file:///D:/...` 링크로 건다.
- **토큰을 아껴 달라는 요청이 반복됐다.** 큰 PNG를 그대로 읽지 말고, 확인용 이미지는 합쳐서 1장으로, 장황한 요약은 피한다.
- 확인하지 않은 것을 확인했다고 말하지 않는다. 검증기 통과는 "기하가 막혀 있다"는 뜻이지 "사진처럼 보인다"는 뜻이 아니다. 렌더를 직접 보고 말한다.
- 산출물 위치: 각 프로젝트의 `output/`.

## 8. 아직 하지 않았거나 확인 못한 것
- `bnk_gyeongnambank`로 이름을 바꾼 뒤 빌드/렌더 재실행 (스크립트 경로는 자기 위치 기준이라 문제없을 것으로 코드상 판단했지만 실행 확인은 안 함)
- `bnk_busanbank` 경계 리브 사선 처리 방향, Paradox 설명서 재생성
- 로컬 도구 변경분의 GitHub(`antigravity` 브랜치) 푸시 여부 확인
