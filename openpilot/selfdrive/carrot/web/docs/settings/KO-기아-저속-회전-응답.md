<!-- CARROT:GENERATED schema="1" locale="ko" group="STEER_FEEL" param="KiaTurnInAssist" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 기아 저속 회전 응답

**메뉴:** 주행 제어 \> 차량 조향 \> 조향감

---

<!-- CARROT:SETTING:BEGIN KiaTurnInAssist -->
<a id="KiaTurnInAssist"></a>

## 기아 저속 회전 응답

`KiaTurnInAssist`

기본 꺼짐. 지원 기아 차량에서 5~30 km/h 사이에 모델이 같은 방향 회전을 연속 예측할 때만 곡률 필터 지연을 줄입니다. 차선 계획, 직접 출력, lat2v 및 차량의 최소 조향 속도 미만에서는 적용하지 않습니다. 조향 한계나 종방향 제어를 변경하지 않습니다. 실차 검증 전입니다.

<!-- CARROT:AUTO:BEGIN KiaTurnInAssist -->
<!-- CARROT:AUTO:SOURCE facts="81bd24d9c303ff6564ba41386792d6f8364466cadce17d3de6b6f6fdf3de8f8f" semantic="495e1fce6f7aa4b5758dceee66364e4c5a59b474be54011825a6728159cf6691" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `0`
- **범위:** `0` ~ `1`
- **메뉴:** 주행 제어 \> 차량 조향 \> 조향감
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaTurnInAssist -->

<!-- CARROT:MANUAL:BEGIN KiaTurnInAssist -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END KiaTurnInAssist -->

<!-- CARROT:SETTING:END KiaTurnInAssist -->
