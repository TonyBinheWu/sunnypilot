<!-- CARROT:GENERATED schema="1" locale="ko" group="SYS_CAMERA" param="FormosaLinkSentry" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 주차 감시

**메뉴:** 시스템 \> 카메라

---

<!-- CARROT:SETTING:BEGIN FormosaLinkSentry -->
<a id="FormosaLinkSentry"></a>

## 주차 감시

`FormosaLinkSentry`

시동을 끄고 주차한 동안 광각·실내 카메라로 가까운 움직임을 살피고, 10초 화면을 FormosaLink 계정으로 보내 알려 줍니다. FormosaLink 등록과 계속 공급되는 전원(예: comma power)이 필요하며 차량 배터리를 사용합니다. 전압이 낮으면 멈춥니다. 저장 중인 주차 후 자동 종료 시간이 지나면 기기가 꺼집니다.

<!-- CARROT:AUTO:BEGIN FormosaLinkSentry -->
<!-- CARROT:AUTO:SOURCE facts="e6df08962f69aa9fd456f0cd6bce8bacfce79c007528eb651ea9dc1c890c6c9e" semantic="3a7c2a6db9e7e6889bb68bb8fff3c5ce59ad8871867abbd9ad0a02587d5beaf1" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 선택
- **기본값:** 0 끄기 (`0`)
- **범위:** 0 끄기 (`0`) ~ 3 민감 (`3`)
- **변경 단위:** `1`
- **선택지:** `0` 0 끄기, `1` 1 아주 가까울 때만, `2` 2 보통, `3` 3 민감
- **메뉴:** 시스템 \> 카메라
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END FormosaLinkSentry -->

<!-- CARROT:MANUAL:BEGIN FormosaLinkSentry -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END FormosaLinkSentry -->

<!-- CARROT:SETTING:END FormosaLinkSentry -->
