<!-- CARROT:GENERATED schema="1" locale="ko" group="STEER_LANECHANGE" param="LaneChangeRearGuard" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 뒤에서 오는 차가 있으면 차선변경 대기

**메뉴:** 주행 제어 \> 차량 조향 \> 차로 변경 (자동 턴)

---

<!-- CARROT:SETTING:BEGIN LaneChangeRearGuard -->
<a id="LaneChangeRearGuard"></a>

## 뒤에서 오는 차가 있으면 차선변경 대기

`LaneChangeRearGuard`

옮겨 갈 차로 뒤쪽에서 코너레이더가 측정한 차량이 너무 가깝거나 빠르게 다가오면 차선변경을 시작하지 않고 기다립니다. 이미 시작한 차선변경은 계속됩니다. HDA2가 있는 EV6에서만 확인했습니다. 레이더가 놓치는 차량이 있으므로 직접 확인하세요.

<!-- CARROT:AUTO:BEGIN LaneChangeRearGuard -->
<!-- CARROT:AUTO:SOURCE facts="1b2d5f1d973d2f6c2c736437301e75e98caeab6386fe2afc03769fe859fbd7c0" semantic="14b03a841a2c3fe21d7e1fe573d100d680b502420e3442c152ef07b41681c5db" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `0`
- **범위:** `0` ~ `1`
- **메뉴:** 주행 제어 \> 차량 조향 \> 차로 변경 (자동 턴)
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END LaneChangeRearGuard -->

<!-- CARROT:MANUAL:BEGIN LaneChangeRearGuard -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END LaneChangeRearGuard -->

<!-- CARROT:SETTING:END LaneChangeRearGuard -->
