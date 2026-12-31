<!-- CARROT:GENERATED schema="1" locale="ko" group="VEH_CANFD" param="CanfdBlinkerKickMode" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Panda/SPAS 송신 방식

**메뉴:** 차량·하드웨어 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdBlinkerKickMode -->
<a id="CanfdBlinkerKickMode"></a>

## Panda/SPAS 송신 방식

`CanfdBlinkerKickMode`

표준: 점등하는 동안 주차 ECU를 잠시 멈추고 끝나면 복구합니다. 피기백(Kia EV6 전용): 주차 ECU를 멈추지 않고 그 신호 바로 뒤에 점등 신호를 보냅니다. 다음 주행 시작 시 적용됩니다. 먼저 P단에서 시험하세요.

<!-- CARROT:AUTO:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:AUTO:SOURCE facts="3d85bc42fc8e492f8aa20e8dcf3827106ec03c7fcc2728e42c76752696dfcab5" semantic="322fb359be8324cfbc1b552d091dcde012df67513ac293424baba3b46993c6f5" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 선택
- **기본값:** 표준 (`0`)
- **범위:** 표준 (`0`) ~ 피기백 (EV6) (`1`)
- **변경 단위:** `1`
- **선택지:** `0` 표준, `1` 피기백 (EV6)
- **메뉴:** 차량·하드웨어 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdBlinkerKickMode -->

<!-- CARROT:MANUAL:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdBlinkerKickMode -->

<!-- CARROT:SETTING:END CanfdBlinkerKickMode -->
