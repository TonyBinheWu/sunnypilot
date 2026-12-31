<!-- CARROT:GENERATED schema="1" locale="ko" group="VEH_CANFD" param="Ev6NavSignal" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 경로 회전 자동 방향지시등

**메뉴:** 차량·하드웨어 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN Ev6NavSignal -->
<a id="Ev6NavSignal"></a>

## 경로 회전 자동 방향지시등

`Ev6NavSignal`

방향지시등 출력이 켜져 있어야 합니다. op가 작동 중이고 경로가 있으면 회전 100m 전에 켜고 회전이 끝나면 끕니다. 레버를 쓰면 그 교차로에서는 다시 켜지 않습니다. 콕핏 지도에서도 켜고 끌 수 있습니다. 기본 켜짐.

<!-- CARROT:AUTO:BEGIN Ev6NavSignal -->
<!-- CARROT:AUTO:SOURCE facts="11fe8b551e9537f6e380c17a4f479992326285c178fc31b6648b4fce2d9a265f" semantic="7b7f604da5da38b6d2ed14cf099da5e484d3ce44bcdfb4fc4f974bd0667b1741" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `1`
- **범위:** `0` ~ `1`
- **메뉴:** 차량·하드웨어 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6NavSignal -->

<!-- CARROT:MANUAL:BEGIN Ev6NavSignal -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6NavSignal -->

<!-- CARROT:SETTING:END Ev6NavSignal -->
