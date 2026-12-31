<!-- CARROT:GENERATED schema="1" locale="ko" group="STEER_FEEL" param="Ev6AngleServo" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 조향각 서보

**메뉴:** 주행 제어 \> 차량 조향 \> 조향감

---

<!-- CARROT:SETTING:BEGIN Ev6AngleServo -->
<a id="Ev6AngleServo"></a>

## EV6 조향각 서보

`Ev6AngleServo`

기본 꺼짐. 시동을 끄고 변경하면 다음 시동부터 적용됩니다. 토크 조향 현대·기아·제네시스에 작용합니다. 토크 표는 EV6에서 측정했으며 다른 차량은 토크 값, 축거, 조향비로 환산하고 85 km/h까지만 사용합니다. 먼저 85 km/h까지를 권장합니다. 설정 속도 이상에서는 기존 토크 제어가 이어받습니다. 사용자 조향 토크나 저속 요구 추종과 함께 켜면 60 km/h까지 작동하고 75 km/h부터는 기존 조향을 유지합니다. 85 km/h 이상은 시뮬레이션 위주이며 실차 검증 전입니다.

<!-- CARROT:AUTO:BEGIN Ev6AngleServo -->
<!-- CARROT:AUTO:SOURCE facts="de24a41c5930b01f36a646540595f55632cb2f11c5daed8b80bb71770710ceca" semantic="d04252873a0bb2e64d5d5127974274e4fda747448ca87452baff14059c8b4a63" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 선택
- **기본값:** 끄기 (`0`)
- **범위:** 끄기 (`0`) ~ 125 km/h까지 (`2`)
- **변경 단위:** `1`
- **선택지:** `0` 끄기, `1` 85 km/h까지, `2` 125 km/h까지
- **메뉴:** 주행 제어 \> 차량 조향 \> 조향감
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6AngleServo -->

<!-- CARROT:MANUAL:BEGIN Ev6AngleServo -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6AngleServo -->

<!-- CARROT:SETTING:END Ev6AngleServo -->
