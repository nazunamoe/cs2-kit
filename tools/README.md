# CS2 초고퀄리티 에셋 제작 도구 모음 (`tools/`)

루트 `tools/` 폴더에는 `.glb` 3D 단지 모델 언팩/6면 정사영 추출, 사진 원근 보정, 선언형 비반복 3D 건축 엔진(`cs2_arch_dsl.py`), CS2 공식 5종 PBR 패킹, Blender 5.2 1:1 cm FBX 내보내기, `CYCLES` 8방향 QA 렌더링, 최종 규격 검증까지 전 과정을 자동화하는 CLI 도구들이 들어 있습니다.

> **실행 환경:** Python 3.14+ (`pillow`, `numpy`, `opencv-python`), Blender 5.2 LTS (`C:\Program Files\Blender Foundation\Blender 5.2\blender.exe`), Node.js (KTX2 언팩 시에만 필요)
> **실전 노하우:** [`../KNOWHOW.md`](../KNOWHOW.md)

---

## 0. 토큰 절약형 원스톱 파이프라인 (`cs2_pipeline.py` + `cs2_arch_dsl.py`)

매 건물마다 수백 줄의 Blender `bmesh`/텍스처 스크립트를 직접 짜지 않고, **6면 정사영 시트 + 벽체 좌표 자동 추출 → 60~80줄 선언형 `spec.json` (`kit: "arch_dsl"`) → 1-커맨드 빌드**로 토큰을 대폭 절약하면서도 수작업급 비반복 디테일(8종 입면 베이, 4면 다크 브론즈 창틀, 30층 통유리 스카이라운지, 2동 연결 스카이브리지, 3D 루버 퍼걸러, 옥상정원 `_Gra`)을 그대로 구현합니다.

```powershell
# 1) 3D 단지 .glb에 KTX2 텍스처가 포함된 경우 PNG 기반 .glb로 언팩 (1회)
python tools/glb_ktx2_unpack.py projects/my_complex/model/3dview.glb projects/my_complex/model/3dview_png.glb

# 2) 단지 내 건물 클러스터 조회 & 원하는 타입들의 6면 정사영 + 벽체 좌표 일괄 추출
python tools/glb_extract_orthos.py projects/my_complex/model/3dview_png.glb --list-clusters
python tools/glb_extract_orthos.py projects/my_complex/model/3dview_png.glb `
  --out projects/my_complex/refs `
  --groups "type_a=764576;type_b=764580;type_c=764596+764597"

# 3) 첫 동(Type A): 4K 12-Zone 아틀라스 -> 5종 PNG -> Blender 3D -> FBX -> 검증 -> CYCLES 8방향 -> output/ 배포
python tools/cs2_pipeline.py projects/my_complex/type_a/spec.json --eight-dir

# 4) 나머지 동(Type B~E): Type A의 4K+LOD2 텍스처를 공유 동기화해 패킹 생략 (3배 빠름!)
python tools/cs2_pipeline.py projects/my_complex/type_b/spec.json `
  --shared-textures projects/my_complex/type_a/export --eight-dir
```

> **지원 건축 엔진 (`--kit` 또는 `spec.json`의 `"kit"` 필드):**
> - `arch_dsl` (**추천**, `cs2_arch_dsl.py`): 비반복 8종 입면 베이, 4면 브론즈 창틀, 비대칭 다중 날개, 스카이라운지, 2동 연결 스카이브리지, 3D 루버 퍼걸러, 옥상정원(`_Gra`), 커스텀 LOD1/LOD2
> - `apt` (`cs2_apt_kit.py`): 한국 전통 복도식/판상형 아파트 전용 (경사 박공지붕, 실외기 거치대, 1층 적벽돌 필로티)
> - `luxury` (`cs2_luxury_kit.py`): 초기 단순 프로토타입용 (비반복 고증이 필요할 때는 `arch_dsl` 사용 권장)

---

## 1. `.glb` KTX2 언팩 & 6면 정사영/벽체 좌표 추출

### 1.1 KTX2 → PNG `.glb` 변환 (`glb_ktx2_unpack.py`)
```powershell
python tools/glb_ktx2_unpack.py input.glb output_png.glb
```
- `tools/ktx2_node/decode_ktx2.mjs` (`three` `basis_transcoder.wasm`)로 `KHR_texture_basisu` 텍스처를 PNG로 무손실 디코딩해 Blender 5.2 호환 `.glb`를 생성합니다.

### 1.2 자동 정렬·6면 정사영·벽체 좌표 추출 (`glb_extract_orthos.py`)
```powershell
python tools/glb_extract_orthos.py projects/my_complex/model/3dview_png.glb --list-clusters
python tools/glb_extract_orthos.py projects/my_complex/model/3dview_png.glb --out projects/my_complex/refs --groups "type_a=764576"
```
- 출력 (`refs/<tag>_analysis/`): `<tag>_6view_ref.png` (정·후·우·좌·상·3/4 통합 시트), `<tag>_geom.json` (정렬된 벽체/옥상 실측 좌표), `<tag>_aligned.blend`

---

## 2. 새 건물 프로젝트 생성 (`init_project.py`)

`projects/<project_name>/` 아래 표준 폴더(`photos/`, `refs/`, `textures/`, `blend/`, `renders/`, `export/`)와 `project.json`, 개별 건물 사양서 `TASK.md`를 자동 생성합니다.

```powershell
python tools/init_project.py seoul_brick_cafe --asset-name SeoulBrickCafe --lot 2x3 --category commercial --tex-size 2048
```

---

## 3. 참고 사진 분석 및 파사드 원근 보정 (`analyze_photos.py`)

```powershell
# photos/ 전체 분석 + 연락 시트
python tools/analyze_photos.py inspect projects/seoul_brick_cafe

# 특정 접두사 사진만 1장의 컴팩트 시트로 결합
python tools/analyze_photos.py sheet projects/yulhyeon_jugong13 --prefix etype

# 기울어진 건물 사진 원근 보정(정사 파사드 추출) + 디라이팅
python tools/analyze_photos.py rectify projects/seoul_brick_cafe/photos/front.jpg `
  --points "120,80;980,95;1010,1320;90,1310" `
  --out projects/seoul_brick_cafe/refs/front_rectified.png `
  --width 2048 --height 2048 --delight
```

---

## 3-b. 사진 전용 프로젝트: 입면 정밀 분석 (`photo_facade_analyzer.py`)

3D 단지 `.glb` 없이 **사진만** 있는 건물에서 도색 / 유리창 / 창살 / 루버창을 정량 판별하고 DSL 베이 열 목록을 제안합니다.

```powershell
# 1) 원근 보정 (정사영 입면 확보)
python tools/analyze_photos.py rectify projects/x/photos/front.jpg --points "x,y;x,y;x,y;x,y" --out projects/x/refs/front.png --width 3000 --height 3000 --delight

# 2) 입면 전체 분석: 층 피치/위상 자동 보정(층 수는 대략값이어도 ±18% 보정), 열 분할, 라벨링, 개구부 상·하단 높이
python tools/photo_facade_analyzer.py analyze projects/x/refs/front.png --width-m 47.2 --floors 20 --x0-m -23.6 --crop 0.05,0.15,0.95,0.7 --out projects/x/refs/front_an

# 3) 의심 열(REVIEW)은 근접 사진으로 단독 판정: 루버(슬랫 피치/규칙성) vs 유리(청색 반사, 멀리언/트랜섬) vs 도색
python tools/photo_facade_analyzer.py probe projects/x/photos/bay03.jpg --px-per-m 120

# 4) 빌드 후 렌더 정면을 같은 방식으로 분석해 사진과 열 단위로 대조 (불일치 시 exit 1)
python tools/photo_facade_analyzer.py diff projects/x/refs/front_an/analysis.json projects/x/renders/front_an/analysis.json
```

- 출력: `analysis.json`(열별 `label`=glass/louver/dark_paint/ivory, `confidence`, `review`, `sill_m/head_m`, 슬랫 `blade_pitch_m`·`blade_autocorr`, `mullion_x_frac`, `transom_y_frac`, `floor_agreement`), `overlay.png`(층별 라벨 오버레이), `sheet_N.png`(열별 평균 패치+개별 층 패치 육안 검수 시트, 폭 <= 650px), `suggested_cols.py`(`_pl/_pr/_pb` 창간 도색 접미사, `louver`/`ac_left`/`ac_right`/`dark_win` 포함 DSL 열 제안).
- 해상도 `px/m < 45`면 경고: 슬랫 피치(0.10~0.20m) 판별을 위해 개구부 근접 사진 + `probe` 사용.
- `review=true`(루버 의심/신뢰도<0.6/층 간 일치도<0.6) 열은 **반드시** `sheet_N.png`를 육안 확인(토큰 절약: `flash` 서브에이전트에 시트 판독 위임)하고 `suggested_cols.py`를 수정한 뒤 빌드에 사용하세요.

---

## 4. CS2 5종 PBR 텍스처 패킹/변환 (`cs2_textures.py`)

```powershell
# 소스 텍스처 폴더 -> CS2 공식 5종 PNG 패킹
python tools/cs2_textures.py pack `
  --asset-name SeoulBrickCafe `
  --from-dir projects/seoul_brick_cafe/textures `
  --out-dir projects/seoul_brick_cafe/export `
  --size 4096 --clamp-albedo

# 높이맵 -> OpenGL 노멀맵 단독 변환
python tools/cs2_textures.py height-to-normal textures/brick_height.png textures/brick_normal.png --strength 3.0

# LOD2 다운스케일 + LOD1 텍스처 공유 settings.json 생성
python tools/cs2_textures.py downscale-lod projects/seoul_brick_cafe/export SeoulBrickCafe --size 1024 --lod-suffix LOD2 --share-lod1
```

---

## 5. Blender 5.2 FBX 내보내기 (`cs2_blender_export.py`)

`.blend` 파일의 메인 메쉬(`<AssetName>`)와 서브메쉬(`_Win`, `_Gls`, `_Gra`, `_LOD1`, `_LOD2`)를 CS2/Unity 1:1 cm 규격(`FBX_SCALE_NONE`, 피벗 `(0,0,0)`, 단일 머티리얼, `-Z Forward / Y Up`, 삼각화)으로 내보냅니다.

```powershell
python tools/cs2_blender_export.py projects/seoul_brick_cafe
```

---

## 6. 다각도·8방향 `CYCLES` QA 프리뷰 렌더링 (`cs2_render_qa.py`)

```powershell
# 8방향 45도 간격 통합 프리뷰 시트 (renders/preview_8dir.png, 기본 CYCLES)
python tools/cs2_render_qa.py projects/seoul_brick_cafe --eight-dir --engine CYCLES --res 840x720 --samples 24
```

---

## 7. 최종 CS2 규격 자동 검증 (`cs2_validate.py`)

`export/` 폴더의 파일명(`_` 금지), 5종 텍스처 해상도/채널(`MaskMap B=0`, OpenGL Normal, `_Emissive` 순흑), 그리고 Blender 재임포트 정밀 검사(정점 `<= 65,536`, 1:1 미터 크기, 단일 머티리얼, LOD UV `[0, 1]` 범위, 지하 기초 연장, **창호 4면 백페이스 컬링 내부 투과 레이캐스트 검사**, **외벽 평면 UV 왜곡 및 스케일 균일도 검사**)를 일괄 검증합니다.

```powershell
python tools/cs2_validate.py projects/seoul_brick_cafe
```

---

## 8. Paradox Mods 설명서(.md) & 256×256 인게임 썸네일 생성

```powershell
# Paradox Mods 긴 설명 마크다운 생성 (단일 에셋 또는 단지형 멀티 에셋 자동 스캔)
python tools/cs2_paradox_desc.py projects/theh_honorhills --title "THE H Honor Hills" --lang both

# 256x256 RGBA 인게임 썸네일 아이콘 생성 (단일 또는 --batch 일괄 생성, transparent/card 배경 선택)
python tools/cs2_thumbnail.py projects/seoul_brick_cafe --bg transparent
python tools/cs2_thumbnail.py projects/theh_honorhills --batch --bg transparent
```

---

## 9. 표준 배포 구조 (`cs2_publish.py`)

```powershell
python tools/cs2_publish.py projects/<단지>/<동>     # -> projects/<단지>/output/<동>/
python tools/cs2_publish.py projects/<단일건물>       # -> projects/<단일건물>/output/<에셋명>/
```
- 매번 대상 폴더를 지우고 다시 만든다: `<에셋명>/`(인게임 파일+썸네일), `<에셋명>.zip`, `previews/`, `thumbnails/`, `README.md`, `PARADOX_MODS_DESC.md`.
- 설명서는 `cs2_paradox_desc.py P --out P/export/PARADOX_MODS_DESC.md`, README는 `P/README.md`에 둔다.
