<!-- CARROT:GENERATED schema="1" locale="ko" group="VEH_CANFD" param="CanfdBlinkerKickMode" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Panda/SPAS 송신 방식

**메뉴:** 차량·하드웨어 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdBlinkerKickMode -->
<a id="CanfdBlinkerKickMode"></a>

## Panda/SPAS 송신 방식

`CanfdBlinkerKickMode`

현재 펌웨어는 ECU 응답이 필요합니다. 피기백을 선택하면 출력이 중지됩니다.

<!-- CARROT:AUTO:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:AUTO:SOURCE facts="554f55a6c8afe57c43aa847afa8fdbba7cbcfd00c3b55c19db742ec1f83fb9a6" semantic="dac64e8717b6beee77b6c2621e583d653bc767bff352e8bf95ce5888f2776341" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 선택
- **기본값:** ECU 응답 필수 (`0`)
- **범위:** ECU 응답 필수 (`0`) ~ 피기백 미지원 (`1`)
- **변경 단위:** `1`
- **선택지:** `0` ECU 응답 필수, `1` 피기백 미지원
- **메뉴:** 차량·하드웨어 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdBlinkerKickMode -->

<!-- CARROT:MANUAL:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdBlinkerKickMode -->

<!-- CARROT:SETTING:END CanfdBlinkerKickMode -->
