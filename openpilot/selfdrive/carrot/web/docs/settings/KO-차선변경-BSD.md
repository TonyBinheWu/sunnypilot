<!-- CARROT:GENERATED schema="1" locale="ko" group="STEER_LANECHANGE" param="LaneChangeBsd" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 차선변경 BSD

**메뉴:** 주행 제어 \> 차량 조향 \> 차로 변경 (자동 턴)

---

<!-- CARROT:SETTING:BEGIN LaneChangeBsd -->
<a id="LaneChangeBsd"></a>

## 차선변경 BSD

`LaneChangeBsd`

진입할 쪽에 현재 BSD 경고가 있으면 모든 값에서 차로 변경을 기다립니다. 지원되는 코너 레이더를 켠 경우 해당 쪽이 비었다는 최신 확인도 필요합니다. 경고가 꺼진 뒤 -1은 추가 대기 생략, 0은 같은 방향 조향토크로 대기 중 재시도, 1은 대기 해제 후 재시도입니다.

<!-- CARROT:AUTO:BEGIN LaneChangeBsd -->
<!-- CARROT:AUTO:SOURCE facts="4c0848b2460a5f2f71124d0f6f9117e2ba909bafa5e97711a4110747e89b84cb" semantic="20ce0fd44bb2044379d5384c8fd2309462fcf5e44a8ed1acd15c363e66e37a02" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 구간 선택
- **기본값:** `0`
- **범위:** `-1` ~ `1`
- **변경 단위:** `1`
- **메뉴:** 주행 제어 \> 차량 조향 \> 차로 변경 (자동 턴)
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END LaneChangeBsd -->

<!-- CARROT:MANUAL:BEGIN LaneChangeBsd -->
<!-- CARROT:REVIEW reviewed-for="20ce0fd44bb2044379d5384c8fd2309462fcf5e44a8ed1acd15c363e66e37a02" reviewed-at="2026-12-01T14:23:35+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 동작

진입 방향에 BSD 경고가 켜져 있으면 운전자가 조향토크를 가해도 차로 변경을 기다립니다. 지원되는 코너 레이더를 켠 경우 해당 쪽 근접 구역이 비어 있는지 최신 스캔으로 0.3초 동안 확인해야 합니다. 이 설정은 경고가 꺼진 뒤의 추가 대기에 적용됩니다.

- `-1` — BSD 추가 대기를 생략합니다.
- `0` — 대기 중에도 운전자가 진입 방향으로 조향토크를 가해 재시도할 수 있습니다. 다른 진입 조건도 충족해야 합니다.
- `1` — 조향토크로 확인한 경우에도 대기가 해제된 뒤에 재시도합니다.
<!-- CARROT:SECTION:END BEHAVIOR -->

<!-- CARROT:SECTION:BEGIN USAGE -->
### 사용

차선이 명확하고 주변 차량이 없는 구간에서 방향지시등 작동 후 대기·차선 확인·완료 시점을 확인합니다.
<!-- CARROT:SECTION:END USAGE -->

<!-- CARROT:SECTION:BEGIN REFERENCE -->
### 참고

BSD는 운전자의 사각지대와 뒤차 안전 확인을 대신하지 않습니다. 자세한 내용은 [[차로 변경 이해하기|Guide-Lane-Change]]를 참고하세요.
<!-- CARROT:SECTION:END REFERENCE -->
<!-- CARROT:MANUAL:END LaneChangeBsd -->

<!-- CARROT:SETTING:END LaneChangeBsd -->
