<!-- CARROT:GENERATED schema="1" locale="ko" group="VEH_CANFD" param="CanfdBlinkerKick" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Panda/SPAS 방향지시등 출력

**메뉴:** 차량·하드웨어 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdBlinkerKick -->
<a id="CanfdBlinkerKick"></a>

## Panda/SPAS 방향지시등 출력

`CanfdBlinkerKick`

방향지시등을 켜는 데 필요한 기본 스위치입니다. 개조 배선(특수 SCC 배선 설정)과 원래 주차 ECU·레버 신호가 필요합니다. 기본 꺼짐이며 다음 주행 시작 시 적용됩니다. 레버가 항상 우선합니다.

<!-- CARROT:AUTO:BEGIN CanfdBlinkerKick -->
<!-- CARROT:AUTO:SOURCE facts="eb0dababa20f93932544d093653c0c08a4bf94fbb05a918b721047dfb4857bb0" semantic="5cd32d697ac6e9ef45f0548e46af3ccf78cadb20f71e13dc296e82c4b22c9dec" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `0`
- **범위:** `0` ~ `1`
- **메뉴:** 차량·하드웨어 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdBlinkerKick -->

<!-- CARROT:MANUAL:BEGIN CanfdBlinkerKick -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdBlinkerKick -->

<!-- CARROT:SETTING:END CanfdBlinkerKick -->
