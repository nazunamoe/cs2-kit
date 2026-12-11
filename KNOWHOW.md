# Cities: Skylines II 에셋 제작 실전 노하우 & 트러블슈팅 가이드

이 문서는 실제 제작 및 **Cities: Skylines II (CS2)** 인게임 임포트·렌더링 검증 과정에서 겪은 시행착오와 해결책을 정리한 체크리스트입니다. 새 프로젝트를 시작하거나 도구를 수정할 때 반드시 참고하세요.

---

## 1. CS2 Asset Pipeline 치명적 함정 & 해결책

### ① `AssetName`에 언더스코어(`_`) 절대 금지
- **증상:** 인게임 임포트 시 `FormatException: Parsing of '<Asset>_LOD2_BaseColor' failed` 에러 발생.
- **원인:** `Colossal.AssetPipeline.AssetUtils.ParseName`은 `_`를 `<Theme>_<AssetName>_<Level>_<LotSize>_<Module>_<LOD>_<Material>` 파라미터 구분자로 사용합니다. 이름 자체에 `_`가 들어가면 파서가 뒤쪽 `_LOD2` 등을 잘못 해석합니다.
- **규칙:** `AssetName`은 반드시 **영문+숫자만 결합한 PascalCase** (예: `YulhyeonJugongA`, `TheHHonorHillsA`)를 사용합니다. (`init_project.py`, `cs2_validate.py`에서 자동 차단)

### ② Blender FBX `1/100` 스케일 축소 버그 방지
- **증상:** Blender에서 1:1 미터 단위로 모델링했는데 인게임 에디터에서 건물 크기가 `1/100`로 작아짐.
- **원인:** `apply_scale_options="FBX_SCALE_ALL"`로 내보내면 Unity/CS2 임포터(cm 단위 기준)와 단위 변환이 어긋납니다.
- **규칙:** `cs2_blender_export.py`는 반드시 아래 옵션을 유지합니다.
  - `apply_unit_scale=True`
  - `apply_scale_options="FBX_SCALE_NONE"` (정점 좌표를 cm 기준 `×100`으로 기록하고 오브젝트 스케일 `0.01` 부여 → CS2에서 정확한 `1:1` 미터 크기로 임포트)
  - `bake_space_transform=True`, `axis_forward="-Z"`, `axis_up="Y"`

### ③ 낮 시간대 발광(번쩍임) 방지 & CS2 기본 조명 사용
- **증상:** `_Emissive.png`에 로비나 창문 발광 영역을 넣으면 인게임 **낮 시간대에도 환하게 번쩍임**.
- **원인:** CS2 기본 건물 셰이더의 `_Emissive` 맵은 별도 Emissive Properties 컴포넌트/커브 설정 전까지 상시 발광처럼 보일 수 있습니다.
- **규칙:**
  - 일반 아파트/건물의 `_Emissive.png`는 **순흑 `(0, 0, 0)`**으로 유지합니다.
  - 창문 야간 점등과 실내 입체감은 **`_Win.fbx` 서브메쉬**에 맡깁니다. (`_Win`의 UV를 `0~1` 내 `5×5` 룸 타일에 분산 매핑하면 CS2 내장 Interior Parallax 및 주/야간 자동 점등 셰이더가 자연스럽게 동작)

### ④ `LOD1` 텍스처 공유 (`settings.json`) & `LOD` UV `[0, 1]` 엄수
- **규칙:**
  - `_LOD1.fbx`가 메인 4K 텍스처를 공유할 때는 `export/settings.json`에 `"sharedAssets"` 매핑(`"<Asset>_LOD1_<Map>.png": "<Asset>_<Map>.png"`)을 반드시 포함합니다. (`cs2_textures.py downscale-lod --share-lod1` 또는 `cs2_pipeline.py --shared-textures`가 자동 생성)
  - `_LOD1`, `_LOD2`의 UV는 단 `0.001`이라도 `[0, 1]`을 벗어나면 인게임 글로벌 텍스처 아틀라스에서 다른 건물 텍스처가 섞여 나옵니다.

---

## 2. Blender 5.2 & Python/OpenCV/KTX2 파이프라인 주의사항

- **Blender `--python-exit-code 1` 필수!** Blender CLI는 기본값으로 파이썬 스크립트에서 예외(`NameError` 등)가 터져도 종료 코드 `0`을 반환합니다. 이 때문에 이전 `.blend` 파일이 조용히 재내보내기되는 치명적 실수가 생길 수 있으므로, 모든 Blender 배치 호출에는 반드시 `--python-exit-code 1`을 붙입니다. (`cs2_pipeline.py`, `glb_extract_orthos.py` 반영 완료)
- **프리뷰 렌더 엔진 통일 (`CYCLES 840×720`):** `BLENDER_EEVEE`로 프리뷰를 찍으면 창문 유리(`_Win`)와 그림자가 푸르게 뜨고 리세스 암부(AO)가 옅어져 `CYCLES` 프리뷰와 톤이 달라집니다. 최종 8방향 프리뷰는 항상 **`CYCLES` (`--res 840x720 --samples 24`)**로 통일합니다.
- **KTX2 압축 `.glb` 언팩:** 네이버/카카오 지도 등에서 추출한 3D 단지 `.glb`는 `KHR_texture_basisu` (KTX2) 텍스처를 사용해 Blender 5.2에서 바로 열리지 않을 수 있습니다. 먼저 `python tools/glb_ktx2_unpack.py <in.glb> <out_png.glb>`로 PNG 기반 `.glb`로 변환한 뒤 작업합니다.
- **OpenCV `BORDER_WRAP` 크래시 회피:** `cv2.Scharr(..., borderType=cv2.BORDER_WRAP)`는 OpenCV 5.0에서 `Assertion failed` 에러가 발생합니다. `np.pad(..., pad, mode="wrap")`으로 먼저 패딩한 뒤 `BORDER_REPLICATE`로 미분하고 중앙만 크롭하세요. (`cs2_textures.py` 반영 완료)
- **Blender 5.2 Node Tree API 호환:** `mat.use_nodes = True`는 Blender 6.0에서 제거 예정(`DeprecationWarning`)이므로, `if getattr(mat, "node_tree", None) is None: mat.use_nodes = True` 형태로 방어합니다.
- **버텍스 65,536 한도 & 창문 사이 미세 틈(T-Junction) 원천 차단:**
  - 서로 높이가 다른 인접 창문 베이(`wide`, `med`, `stair` 등)를 단순 상·하·좌·우 직사각형 4조각으로 나누면 인접 베이 경계선에 접합되지 않는 **T-Junction 에지**가 생겨 사선 각도나 인게임 래스터라이저에서 창문 사이 미세 틈이 보입니다.
  - 반드시 외벽 테두리 네 모서리(`(a0,z0)..(a1,z1)`)와 창문 개구부 네 모서리(`(wa0,wz0)..(wa1,wz1)`)를 직접 잇는 **4-사다리꼴 액자형(Picture-Frame) 매니폴드 토폴로지** + 리세스 끝단(`in_p`) **암부 차폐 백킹 쿼드(`UV_SHADOW_BASE`, 정점 공유로 추가 버텍스 0개)** + 창틀 완전 밀착 구조를 사용하세요. 오히려 버텍스가 ~2,000개 이상 줄어들면서 외벽 전체가 단 하나의 구멍도 없는 단일 매니폴드 쉘로 용접됩니다. (`cs2_arch_dsl.py` 기본 내장 완료)

---

## 3. 건축 고증 & 퀄리티 기준 (와플 그리드 금지!)

- **균일 복붙 그리드 절대 금지:** 대형 아파트/랜드마크 단지를 균일 그리드 박스로 찍어내면 원본과 전혀 달라 보입니다. 반드시 6면 정사영(`*_6view_ref.png`)과 벽체 좌표(`*_geom.json`)를 확인하고 **8종 비반복 입면 베이(`wide`, `med`, `loggia`, `dark_core`, `stagger`, `slit`, `solid_w`, `solid_d`) + 4면 창틀 프레임**으로 실제 입면 리듬을 그대로 설계합니다.
- **결합동 연결 구조물 & 특수 건축 요소 고증:** 인접 2동이 스카이브리지·연결 코어·필로티 게이트 등으로 이어져 있는 경우 반드시 3D 구조물과 강화유리 난간(`_Gls`), 저층 옥상정원(`_Gra`), 30층 통유리 스카이라운지(`_Win`+`_Gls`), 3D 횡루버 옥상 퍼걸러, 옥탑 태양광 어레이를 실측 좌표 그대로 반영합니다.
- **범용 에셋 원칙:** 사용자가 별도 요청하지 않는 한 **측벽 동 번호(`1304`, `320` 등) 및 브랜드 로고·출입구 동호수 간판 텍스트는 넣지 않고**, 깔끔한 무번호 측벽/투톤 분할/슬레이트 루버 크라운으로 제작해 단지 내 여러 동으로 재사용 가능하게 만듭니다.
- **항공 측량 `.glb`의 1층 필로티 가림 주의 & 교차검증:** 지도용 항공 3D `.glb`는 위에서 촬영된 데이터라 1층 개방형 필로티가 수목 스커트 벽으로 막혀 있는 경우가 많습니다. 현대 한국 아파트는 반드시 지상 실사진·설계 자료와 교차검증하여 **계단실/엘리베이터 코어 구간만 지면까지 내려오는 로비(`lobby_cores`)로 마감하고, 나머지 세대 하부는 개방형 필로티 기둥(측벽 폭 기준 3열 기둥 + 상부 드롭빔 천장 소핏, 각 기둥 개별 `Z = -2.0m` 기초 연장)**으로 뚫어주어야 경사지에서도 필로티 개방감이 살아납니다.
- **지하 기초 연장:** 경사지 배치 시 건물이 공중에 뜨지 않도록 모든 주동·기둥·필로티 기초 하단을 `Z = -2.0m`까지 연장합니다.

---

## 4. 토큰 절약 & 모델 티어별 표준 워크플로우

### A. 3D 단지 모델(`.glb`) 기반 표준 절차 (`arch_dsl` 엔진)
1. **KTX2 언팩 (필요 시 1회):**
   ```powershell
   python tools/glb_ktx2_unpack.py projects/<complex>/model/3dview.glb projects/<complex>/model/3dview_png.glb
   ```
2. **클러스터 조회 & 6면 정사영 + 벽체 좌표 일괄 추출 (1회):**
   ```powershell
   python tools/glb_extract_orthos.py projects/<complex>/model/3dview_png.glb --list-clusters
   python tools/glb_extract_orthos.py projects/<complex>/model/3dview_png.glb --out projects/<complex>/refs --groups "type_a=ID1;type_b=ID2;type_c=ID3+ID4"
   ```
3. **선언형 `spec.json` 작성 (`kit: "arch_dsl"`, 타입당 60~80줄):**
   - 추출된 `*_6view_ref.png`와 `*_geom.json`을 보고 `wings`, `portals`, `facades`(8종 베이 리듬), `solid_walls`, `penthouses`, `pergolas`, `sky_lounges`, `sky_bridges`, `roof_gardens`, `vents`만 JSON으로 선언합니다.
4. **1-커맨드 빌드 + 단지 공유 4K 아틀라스 (`--shared-textures`):**
   ```powershell
   # 첫 동(Type A): 4K 아틀라스 신규 생성 + 풀 파이프라인
   python tools/cs2_pipeline.py projects/<complex>/type_a/spec.json --eight-dir

   # 나머지 동(Type B~E): Type A의 4K+LOD2 텍스처 공유 동기화 (패킹 생략!)
   python tools/cs2_pipeline.py projects/<complex>/type_b/spec.json --shared-textures projects/<complex>/type_a/export --eight-dir
   ```
5. **사진 기반 프로젝트:** `python tools/analyze_photos.py sheet <project_dir> --prefix <type>`로 1장의 컴팩트 시트만 확인 후 동일하게 `spec.json` → `cs2_pipeline.py --eight-dir` 실행.

### B. 모델 티어별 추천 역할 분담 (`neon` / `carbon` / `hydrogen`)
- **`tools/cs2_arch_dsl.py` + `tools/glb_extract_orthos.py` 사용 시** 복잡한 Blender `bmesh` 좌표/법선 코딩이 사라집니다.
- **`carbon` (중급):** 6면 정사영 + `*_geom.json`을 보고 `arch_dsl` JSON 스펙(60~80줄)만 작성 → `cs2_pipeline.py` 실행만으로 최고 퀄리티에 근접한 결과물을 안정적으로 제작 가능.
- **`hydrogen` (경량):** 클러스터/정사영 추출, 배치 빌드, `--shared-textures` 동기화, 검증, `CYCLES` 렌더, `output/` 정리 및 `TASK.md` 문서화 등 실행·반복 워커 작업에 최적.
- **`neon` (상위):** 완전히 새로운 건축 양식의 아틀라스 톤 설계, 난이도 높은 비대칭·결합동 6면 해석, 최종 8방향 프리뷰 미세 QA 검수에 활용.

### C. 최종 산출물 정리 규칙
- 각 프로젝트의 `output/<AssetName>/` 폴더에 바로 CS2 임포트 가능한 파일(`FBX`, `4K 5종 PNG`, `1K LOD2 5종 PNG`, `settings.json`)만 정리하고, `output/previews/`에 8방향 `CYCLES` 프리뷰 시트를 보관합니다.


## 9. 창호 리빌 백페이스 컬링 투과 방지 & 월드-스케일 평면 UV 규칙 (재발 방지 필수)

1. **창문 4면 리빌(Jamb/Sill/Soffit) 노멀 & 창틀 완전 밀착 규칙:**
   - Blender `CYCLES`는 기본적으로 양면(Double-Sided) 렌더링이라 뒤집힌 노멀도 막혀 보이지만, **Cities: Skylines II(Unity HDRP)는 엄격한 백페이스 컬링(Backface Culling)을 수행**합니다.
   - 창문 개구부 4면 리빌(`pos -> in_p`)의 노멀은 반드시 **창문 개구부 안쪽/카메라 방향(`하단 +Z`, `상단 -Z`, `좌측 +tangent`, `우측 -tangent`)**을 향해야 합니다. 좌·우 잼 정점 순서가 뒤집히면 비스듬한 각도에서 건물 내부가 그대로 비쳐 보입니다.
   - 브론즈 창틀(`fp_back`)은 반드시 `in_p` 내벽에 **`0.000m` 완전 밀착**시키고, `_Win`(내부 패럴랙스 룸 메쉬)과 AC 루버 패널은 창틀 내측 채널(`wa0+fw .. wa1-fw`, `wz0+fh .. wz1-fh`) 안에 빈틈없이 안착시켜 창틀 뒤로 `_Win`이나 내부가 새어 보이지 않게 합니다.
2. **월드-스케일 평면 UV 투영(World-Space Planar UV) & 규칙적 주기 아틀라스:**
   - 사다리꼴 창문 주변 쿼드나 크기가 제각각인 벽 패널에 `[u0..u1, v0..v1]`을 쿼드별로 1:1 매핑하면 줄눈이 사선으로 휘어지고 패널 크기가 수십 배씩 달라져 텍스처가 불규칙해집니다.
   - 아틀라스의 외장재 존은 저주파 얼룩 노이즈(`mnoise`) 없이 **정확한 미터 주기(`2.40m × 3.00m` / `1.20m × 1.50m`)**로 타일링되도록 생성하고, 모든 벽체/사다리꼴/박스는 3D 월드 평면 좌표 `(s, z - H_1F)` 기반 선형 UV로 매핑하며, 긴 측벽(`add_wall_panel`)은 층고(`3.0m`) 단위로 분할해 코너 T-정션까지 동시에 제거합니다.
3. **자동 검증 가드레일 (`tools/cs2_validate.py`):**
   - `cs2_validate.py`가 모든 빌드에서 자동으로 **(a) `_Win` 기준 상·하·좌·우 4방향 백페이스 컬링 레이캐스트 투과 검사(1건이라도 누출 시 `ERROR`)** 및 **(b) 외벽 삼각형 UV 야코비안(Jacobian) 왜곡·스케일 균일도 검사(왜곡 `>3%` 또는 스케일 편차 `>2.5x` 시 `ERROR`)**를 수행하여 재발을 원천 차단합니다.
4. **창문 사이 다크 도색 벽체(`paint_pier`)와 실제 유리 개구부 분리 규칙:**
   - 한국 신축 아파트 정사영(6층 이상)에서 두 창문 사이 벽체(`wz0..wz1`)나 루버 옆 벽체가 어두운 차콜색으로 도색되어 있으면, 원거리 정사영에서 `[창문 1] + [다크 도색 벽체] + [창문 2]`가 `4.5~5.5m`짜리 거대한 통창 하나처럼 보입니다.
   - 반드시 **저층 석재 기단(2~5층)의 실제 유리 개구부** 및 실사진과 교차 대조하여 개별 창문(`wide <= 3.36m`, `med <= 1.82m`, `tall_narrow <= 1.12m`, `ac_left/right <= 2.56m`, `ac_wide <= 1.76m`) 크기를 물리적 상한으로 클램핑하고, 창문 사이 도색 구간은 개구부가 없는 평면 다크 도색 벽체(`paint_pier`)로 분리합니다.

## 10. 사진 전용(사진만 있는 건물) 프로젝트 표준 절차 — 도색/창/창살/루버창 판별

1. **원근 보정 먼저:** 사진이 기울어져 있으면 `analyze_photos.py rectify`로 정사영 입면(각 면)부터 만든다. 보정 없이 열 폭(m)을 재면 전부 틀린다.
2. **`photo_facade_analyzer.py analyze`로 열 단위 정량 판별:** 층 피치/슬래브 위상 -> 개구부 밴드 -> 열 분할 -> `glass | louver | dark_paint | ivory`. 눈대중으로 "어두운 사각형 = 창"으로 합치지 말 것 (창문 사이 다크 도색이 거대한 통창처럼 보이는 실수의 원인).
3. **루버창 판정 기준:** 개구부 내부 수직 프로파일이 `0.10~0.20m` 주기로 규칙적(자기상관 >= 0.4)이고 청색 반사가 약하면 루버. 주기성이 약하거나 청색 반사가 있으면 유리창. 해상도가 모자라면 근접 사진 `probe`. 판정이 모호한 열(`review=true`)은 시트(`sheet_N.png`)를 육안 확인.
4. **창간 도색:** 창문 사이 벽체가 창틀에 맞닿은 채 어두우면 아이보리 여백을 두지 말고 `_pl/_pr/_pb` 접미사로 개구부 높이만큼만 다크 도색, 위·아래 슬래브 띠는 아이보리 유지.
5. **창살:** `mullion_x_frac`(세로 분할)와 `transom_y_frac`(가로 분할) 개수/위치를 DSL의 `mullion_fracs`/`glass_transom` 에 반영. 난간(open_bars)은 근접 사진으로 확인.
6. **빌드 후 사진 대조:** 렌더 정면을 같은 도구로 분석해 `diff`로 열 단위 불일치(MISSING/CLASS/WIDTH/EXTRA)를 0으로 만든 뒤 배포.
7. **토큰 절약:** 사진/시트 판독은 `flash` 서브에이전트에 위임하고 메인은 `analysis.json` 요약과 불일치 목록만 본다.
8. **층간 일관성 원칙(건물 외형 변화 시에만 창호 변경):** 건물 매스/셋백/피난층 리세스 등 실제 형태가 바뀌는 층이 아니라면 위·아래 층의 창호·루버창·벽체 배분은 동일하게 유지한다. 특정 층만 루버창이 빠지거나 일반 창이 루버로 바뀌지 않도록, 구간 분할 시 외형 변화가 없는 열은 상·하층과 100% 동일한 `kind`를 유지한다.
