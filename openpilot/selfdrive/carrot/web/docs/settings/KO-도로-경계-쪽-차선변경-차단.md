<!-- CARROT:GENERATED schema="1" locale="ko" group="DAILY_DRIVING" param="RoadEdgeLaneChange" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 도로 경계 쪽 차선변경 차단

**메뉴:** 주행 제어 \> 시작·오토 \> 일상 주행

---

<!-- CARROT:SETTING:BEGIN RoadEdgeLaneChange -->
<a id="RoadEdgeLaneChange"></a>

## 도로 경계 쪽 차선변경 차단

`RoadEdgeLaneChange`

소형 모델이 옆에서 차로 대신 도로 경계나 갓길을 1초 이상 확인하면 그쪽으로 차선변경을 시작하지 않습니다. 대형 모델은 스스로 판단합니다. 다음 주행부터 적용됩니다.

<!-- CARROT:AUTO:BEGIN RoadEdgeLaneChange -->
<!-- CARROT:AUTO:SOURCE facts="8b1f19eb4ca0eca61bdf1e37758a8945be2ca8fad867f40a0aa1ce50af422a0a" semantic="0c3726a0835d83734784802368e57e59b779b2d43aab920f9df88968f6439a99" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `1`
- **범위:** `0` ~ `1`
- **메뉴:** 주행 제어 \> 시작·오토 \> 일상 주행
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END RoadEdgeLaneChange -->

<!-- CARROT:MANUAL:BEGIN RoadEdgeLaneChange -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END RoadEdgeLaneChange -->

<!-- CARROT:SETTING:END RoadEdgeLaneChange -->
