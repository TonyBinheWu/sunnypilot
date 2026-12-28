<!-- CARROT:GENERATED schema="1" locale="ko" group="VEH_CANFD" param="Ev6NavSignal" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 경로 회전 자동 방향지시등

**메뉴:** 차량·하드웨어 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN Ev6NavSignal -->
<a id="Ev6NavSignal"></a>

## 경로 회전 자동 방향지시등

`Ev6NavSignal`

Panda/SPAS 방향지시등 출력이 켜진 경우에만 동작합니다. 경로 회전 100m 전부터 회전이 끝날 때까지 자동으로 켜지며, 레버를 쓰면 그 회전에서는 다시 켜지지 않습니다. 기본 켜짐.

<!-- CARROT:AUTO:BEGIN Ev6NavSignal -->
<!-- CARROT:AUTO:SOURCE facts="35d8e262b27e97a4246ad384f0bcbdbf4c7c54ef31cd90799911826c7cd8fd9c" semantic="d7f65943276264d8dd14728fd8e7b39c8e6ed5a89afc863db11a862f42d5ae24" review="needs_review" -->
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
