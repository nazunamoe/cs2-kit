# CS2-Kit — Cities: Skylines II High-Quality Architectural Asset Pipeline

Cities: Skylines II (CS2) 공식 에셋 파이프라인 규격에 맞춰 실제 건축물·아파트 단지를 정밀 3D 메쉬(`Main`, `_Win`, `_Gls`, `_Gra`, `_LOD1`, `_LOD2`)와 5종 4K PBR 텍스처(`_BaseColor`, `_ControlMask`, `_MaskMap`, `_Normal`, `_Emissive`)로 제작·검증·렌더링하는 자동화 툴킷입니다.

## 주요 문서

- **[`TASK.md`](TASK.md)** — CS2 에셋 마스터 규격 사양서 (1:1 미터/센티미터 스케일, 서브메쉬 명명 규칙, 5종 PBR 채널 규격)
- **[`KNOWHOW.md`](KNOWHOW.md)** — 실전 트러블슈팅 및 품질 가드레일 (1/100 스케일 방지, 주간 발광 방지, 창호 백페이스 컬링 투과 차단, 월드-스케일 평면 UV 매핑, 창문 사이 다크 도색 분리 규칙)
- **[`tools/README.md`](tools/README.md)** — `tools/` CLI 도구별 상세 사용법 및 토큰 절약형 선언형 파이프라인(`cs2_pipeline.py` + `cs2_arch_dsl.py`) 안내

## 핵심 도구 (`tools/`)

| 스크립트 | 역할 |
| :--- | :--- |
| `tools/cs2_pipeline.py` | 선언형 `spec.json` 기반 텍스처 생성 → 패킹 → Blender 빌드 → FBX 내보내기 → 규격 검증 → 8방향 프리뷰 원스톱 실행 |
| `tools/cs2_arch_dsl.py` | 현대 하이엔드 아파트용 선언형 3D 건축 엔진 (15종 입면 베이, 월드-스케일 평면 UV, 1층 오픈 필로티, 스카이라운지, 스카이브리지, 3D 루버 퍼걸러) |
| `tools/cs2_apt_kit.py` | 한국 판상형/복도식 아파트 전용 절차적 3D·PBR 빌더 |
| `tools/glb_ktx2_unpack.py` | `KHR_texture_basisu` KTX2 압축 `.glb`를 Blender 호환 PNG `.glb`로 무손실 디코딩 |
| `tools/glb_extract_orthos.py` | 단지 `.glb` 클러스터 분리, 축 자동 정렬, 6면 정사영 시트 및 벽체 실측 좌표(`*_geom.json`) 추출 |
| `tools/cs2_textures.py` | CS2 공식 5종 PBR 패킹(`MaskMap B=0`, `Alpha=Gloss`, OpenGL Normal) 및 `LOD2` 다운스케일 + `settings.json` 생성 |
| `tools/cs2_blender_export.py` | Blender 5.2 헤드리스 1:1 cm(`FBX_SCALE_NONE`) FBX 일괄 내보내기 |
| `tools/cs2_validate.py` | FBX·텍스처 규격, **창호 4면 백페이스 컬링 내부 투과 레이캐스트 검사**, **외벽 UV 왜곡·스케일 균일도 검사** 자동 수행 |
| `tools/cs2_render_qa.py` | Blender `CYCLES` 8방향 45° 통합 QA 프리뷰 렌더러 |
