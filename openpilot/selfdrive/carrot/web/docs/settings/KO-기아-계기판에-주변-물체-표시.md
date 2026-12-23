<!-- CARROT:GENERATED schema="1" locale="ko" group="VEH_HYUNDAI" param="KiaClusterSceneObjects" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 기아 계기판에 주변 물체 표시

**메뉴:** 차량·하드웨어 \> 현대·기아

---

<!-- CARROT:SETTING:BEGIN KiaClusterSceneObjects -->
<a id="KiaClusterSceneObjects"></a>

## 기아 계기판에 주변 물체 표시

`KiaClusterSceneObjects`

지원되는 기아 계기판의 빈 위치에 주변 물체를 표시합니다. HDA II는 표시용 코너 레이더 신호를 자동 감지합니다. 다음 시동부터 적용됩니다.

<!-- CARROT:AUTO:BEGIN KiaClusterSceneObjects -->
<!-- CARROT:AUTO:SOURCE facts="625dcd54540abb4fa1e0f88fe79bb650b07210313ecb98d46e545b8c01ae37f4" semantic="25d44ec4ea33ec8880b4b418ddb854d0059ab2dbc8cdbe0e5bcbaa57e0f51b22" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `1`
- **범위:** `0` ~ `1`
- **메뉴:** 차량·하드웨어 \> 현대·기아
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaClusterSceneObjects -->

<!-- CARROT:MANUAL:BEGIN KiaClusterSceneObjects -->
<!-- CARROT:REVIEW reviewed-for="b11b2d7a9e4b1d1a8c8cc226ade4763a22651b1e2e2e760c14c067f985d4f22c" reviewed-at="2026-12-07T12:51:56+08:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 동작

지원되는 기아 CAN-FD 차량에서 오픈파일럿 종방향 제어를 사용할 때 최신 관측값을 계기판의 빈 위치에 표시합니다. 순정 물체 표시가 우선합니다. 설정을 끄면 다음 주행부터 추가 아이콘이 사라집니다.
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END KiaClusterSceneObjects -->

<!-- CARROT:SETTING:END KiaClusterSceneObjects -->
