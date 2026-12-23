<!-- CARROT:GENERATED schema="1" locale="ko" group="STEER_TORQUE_LIMIT" param="SteerSpeedBands" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# HKG 속도 구간 조향 토크

**메뉴:** 주행 제어 \> 차량 조향 \> 고급 토크 \> 조향 제한

---

<!-- CARROT:SETTING:BEGIN SteerSpeedBands -->
<a id="SteerSpeedBands"></a>

## HKG 속도 구간 조향 토크

`SteerSpeedBands`

기본 켜짐. 주차 후 변경하면 다음 시동부터 적용됩니다. CAN-FD 토크 조향 현대·기아·제네시스에 적용됩니다. 토크 상한은 25 km/h까지 384, 40 km/h부터 330이며 그 사이는 부드럽게 바뀝니다. 끄면 270을 사용합니다. 속도별 값은 관리 홈의 고급 메뉴에서 조정합니다. 조향 오류가 나타나면 끄십시오. Panda 안전 검사는 그대로입니다. 실차 검증 전입니다.

<!-- CARROT:AUTO:BEGIN SteerSpeedBands -->
<!-- CARROT:AUTO:SOURCE facts="f652ef907b54129c4dd5947ec1d001715750cddf64805eee2cefda16a7fadce6" semantic="946562e73df82803c24cc24399254e9095a1470a9f0917fbd687d5c262fffd41" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `1`
- **범위:** `0` ~ `1`
- **메뉴:** 주행 제어 \> 차량 조향 \> 고급 토크 \> 조향 제한
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END SteerSpeedBands -->

<!-- CARROT:MANUAL:BEGIN SteerSpeedBands -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END SteerSpeedBands -->

<!-- CARROT:SETTING:END SteerSpeedBands -->
