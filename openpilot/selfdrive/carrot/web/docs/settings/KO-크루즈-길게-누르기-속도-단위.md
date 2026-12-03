<!-- CARROT:GENERATED schema="1" locale="ko" group="BUTTON_UNIT" param="CruiseResLongPressStep" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 크루즈 길게 누르기 속도 단위

**메뉴:** 주행 제어 \> 버튼·프리셋 \> 속도 단위

---

<!-- CARROT:SETTING:BEGIN CruiseResLongPressStep -->
<a id="CruiseResLongPressStep"></a>

## 크루즈 길게 누르기 속도 단위

`CruiseResLongPressStep`

openpilot 크루즈에서 RES/+ 또는 SET/−를 누르고 있으면 0.5초마다 설정속도가 선택한 값만큼 올라가거나 내려갑니다. 바뀐 값은 즉시 표시됩니다. 순정 크루즈의 조절 단위는 차량 설정을 따릅니다.

<!-- CARROT:AUTO:BEGIN CruiseResLongPressStep -->
<!-- CARROT:AUTO:SOURCE facts="a7739bdfebe6fa0aeabc8d1ad673ae80ccca15653dae5692fe21dfcf75302e89" semantic="43dccf451ea6b3e3fbc431885ff77f711c7c189380a552737261098a4fc1e925" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 숫자
- **기본값:** `5km/h`
- **범위:** `1km/h` ~ `10km/h`
- **변경 단위:** `1`
- **표시 단위:** `km/h`
- **메뉴:** 주행 제어 \> 버튼·프리셋 \> 속도 단위
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CruiseResLongPressStep -->

<!-- CARROT:MANUAL:BEGIN CruiseResLongPressStep -->
<!-- CARROT:REVIEW reviewed-for="43dccf451ea6b3e3fbc431885ff77f711c7c189380a552737261098a4fc1e925" reviewed-at="2026-12-03T07:41:19+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 동작

단위를 10 km/h로 설정하면 RES/+를 누르는 동안 50 → 60 → 70 km/h, SET/−를 누르는 동안 70 → 60 → 50 km/h로 설정속도가 바뀝니다. 현재 설정속도가 바로 표시되며 손을 떼면 조절이 멈춥니다.
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END CruiseResLongPressStep -->

<!-- CARROT:SETTING:END CruiseResLongPressStep -->
