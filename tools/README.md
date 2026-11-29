# 에셋 도구

프로젝트 경로를 인자로 전달한다. 프로젝트는 `projects/단지명/유형명`에 두며 Git 추적에서 제외한다. 시스템 Python에는 NumPy, OpenCV, Pillow가 필요하고 `blender`가 PATH에 있어야 한다.

```powershell
python tools/build_asset.py 'projects/대동토월한마음타운/A형' --view full
python tools/build_asset.py 'projects/대동토월한마음타운/A형' --view windows
python tools/build_asset.py 'projects/대동토월한마음타운/A형' --status --json
python tools/build_asset.py 'projects/대동토월한마음타운/A형' --validate --json
```

입력과 출력 해시가 같으면 빌드와 렌더링을 생략한다. `--force`로 다시 실행할 수 있다. `--preview-only --force --view entrance`는 현재 출력 파일에서 입구 이미지만 다시 만든다. 출력에 영향을 주는 입력이 바뀌었으면 일반 빌드를 먼저 실행한다.

`--json`은 에셋명, 빌드 ID, 바뀐 입력 단계, 출력 일치 여부, 오래된 프리뷰, 단계별 시간과 이번 명령의 실행 시간을 한 줄로 출력한다. 실패 로그는 해당 프로젝트의 `.asset-logs`에 남는다. `--symbol window`는 생성 코드의 함수 하나만 표시한다.

## 공통 설정

`Source/asset.json`의 `asset`, `geometry`, `appearance`, `views`, `validation`을 생성기·내보내기·프리뷰에서 함께 읽는다. 생성기는 `asset_config.load_config(root)`를 호출하고 설정을 실제 형상과 도색에 반영해야 한다. 카메라는 방위각, 고도각, 중심 좌표, 배율, 이미지 폭과 높이 순서다.

기존 프로젝트에 설정 파일이 없으면 `Source/build.py`의 문자열 상수 `ASSET`과 기존 카메라를 사용한다. 프로젝트별 생성 방식과 검사 프로필은 해당 프로젝트가 관리한다. `validation.profile`이 없으면 형상 관련 프로젝트 검사는 `pending`으로 기록한다.

부분 생성을 지원하는 생성기는 `ASSET_BUILD_STAGE`의 `all`, `geometry`, `textures`를 처리하고 `build.partial`을 `true`로 설정한다. `build.texture_geometry`에는 도색 생성에 영향을 주는 모든 형상 설정 키를 나열한다. 이 목록이 없으면 모든 형상 설정 변화가 텍스처를 갱신한다. 생성 코드가 바뀌면 두 단계를 모두 갱신한다.

현재 A형 검사는 계단실 창의 동일 크기·반 층 정렬, 경사면, 입구 지붕 높이, 층 사이 가로줄과 추가 슬래브의 부재를 출력 FBX에서 추출한 삼각형 및 출력 PNG로 확인한다. `Source/export.py`는 본체와 창의 FBX를 파싱한 삼각형을 `Preview/<에셋명>.json`, `Preview/<에셋명>_Win.json`에 기록한다. 검사 결과는 `Documentation/validation.json`에 남는다. 야간 프리뷰는 오프라인 추정이며 게임 셰이더의 검증은 별도로 수행한다.

## 프리뷰와 파일 교체

프리뷰의 빌드 ID, 렌더 설정과 이미지 해시를 `Documentation/build-state.json`에 기록한다. 일부 시점만 다시 만들면 이전 빌드의 다른 이미지들은 오래된 프리뷰로 표시한다. 전체 프리뷰 스크립트는 최신으로 유지할 이미지를 모두 저장해야 한다. 예전 비교 이미지처럼 도구가 생성 기록을 갖지 않은 PNG는 최신 여부를 보증하지 않는다.

프로젝트별 OS 파일 잠금으로 동시 쓰기를 막는다. 빌드는 임시 프로젝트에서 수행하고, 검사가 통과한 폴더를 교체한다. 폴더 이동 권한이 없고 기존 파일에 쓰기 권한이 있으면, 변경 파일을 모두 백업한 뒤 갱신한다. 교체 도중 예외가 발생하면 이전 폴더 또는 파일을 복구한다. 복구 자체가 실패하면 임시 경로에 복구용 파일을 보존하고 오류에 경로를 표시한다. 실행 중 원본 입력이 바뀌어도 결과를 게시하지 않는다.

## 이름 변경

```powershell
python tools/build_asset.py '프로젝트 경로' --rename 새에셋명 --view full
```

활성 Source·Deliverables·Preview·Documentation의 이름과 참조를 변경하고 FBX 내부 ID를 재생성한다. 프로젝트 폴더명과 보관 폴더는 사용자가 정한 구조를 따른다. 이름 충돌이나 빌드 실패 시 기존 활성 파일을 유지한다. 에셋명은 영문 대문자로 시작하는 영문·숫자를 사용하고 버전 접미사는 붙이지 않는다.

## 도구 검사

```powershell
python -m unittest discover -s tools/tests -v
```

테스트는 창문 크기·배치, 가로줄 재발, 낮은 입구 지붕, 프리뷰 캐시 갱신, 이미지 최신 여부, 동시 실행과 교체 실패 시 복구를 다룬다.
