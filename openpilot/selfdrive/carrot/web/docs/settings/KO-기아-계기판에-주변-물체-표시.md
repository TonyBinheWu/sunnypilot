<!-- CARROT:GENERATED schema="1" locale="ko" group="VEH_HYUNDAI" param="KiaClusterSceneObjects" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 기아 계기판에 주변 물체 표시

**메뉴:** 차량·하드웨어 \> 현대·기아

---

<!-- CARROT:SETTING:BEGIN KiaClusterSceneObjects -->
<a id="KiaClusterSceneObjects"></a>

## 기아 계기판에 주변 물체 표시

`KiaClusterSceneObjects`

지원되는 기아 계기판의 빈 위치에 카메라와 레이더가 감지한 물체를 표시합니다. 다음 시동부터 적용됩니다.

<!-- CARROT:AUTO:BEGIN KiaClusterSceneObjects -->
<!-- CARROT:AUTO:SOURCE facts="06150fa815b292f5bfadc76b6913c55b1803aeb99bc6be691ae6b7491562a16a" semantic="b11b2d7a9e4b1d1a8c8cc226ade4763a22651b1e2e2e760c14c067f985d4f22c" review="current" -->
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
