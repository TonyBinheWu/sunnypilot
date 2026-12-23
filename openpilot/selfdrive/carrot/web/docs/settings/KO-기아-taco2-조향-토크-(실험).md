<!-- CARROT:GENERATED schema="1" locale="ko" group="STEER_TORQUE_LIMIT" param="KiaTaco2Torque" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 기아 taco2 조향 토크 (실험)

**메뉴:** 주행 제어 \> 차량 조향 \> 고급 토크 \> 조향 제한

---

<!-- CARROT:SETTING:BEGIN KiaTaco2Torque -->
<a id="KiaTaco2Torque"></a>

## 기아 taco2 조향 토크 (실험)

`KiaTaco2Torque`

기본 꺼짐. 주차 후 재시작하면 지원되는 기아 토크 조향 차량에 적용됩니다. CAN-FD는 39.6 km/h 기준으로 토크 환산 비율이 달라지고 고속에서도 조향이 강해질 수 있습니다. 일반 CAN은 차종별 한계를 적용합니다. 실차 검증 전입니다.

<!-- CARROT:AUTO:BEGIN KiaTaco2Torque -->
<!-- CARROT:AUTO:SOURCE facts="52caafacd544dcaac6a14e097218839b12d398019b904b5c3160b765f23ef55a" semantic="2f001544ca3343139cecc02c92ffcac816107c8dd3ea4b8d3729eed3fbab76bf" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `0`
- **범위:** `0` ~ `1`
- **메뉴:** 주행 제어 \> 차량 조향 \> 고급 토크 \> 조향 제한
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaTaco2Torque -->

<!-- CARROT:MANUAL:BEGIN KiaTaco2Torque -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END KiaTaco2Torque -->

<!-- CARROT:SETTING:END KiaTaco2Torque -->
