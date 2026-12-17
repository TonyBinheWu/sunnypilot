<!-- CARROT:GENERATED schema="1" locale="ko" group="DAILY_DRIVING" param="SunnyCruisePlanner" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 순항 속도 계획

**메뉴:** 주행 제어 \> 시작·오토 \> 일상 주행

---

<!-- CARROT:SETTING:BEGIN SunnyCruisePlanner -->
<a id="SunnyCruisePlanner"></a>

## 순항 속도 계획

`SunnyCruisePlanner`

다음 주행부터 적용. 0 기존, 1 차량 센서, 2 카메라 선행차, 3 FormosaPilot 1.0. 3은 오픈파일럿 가감속에서 모델, 선행차와 설정 속도를 매번 비교하며 DEC를 사용하지 않습니다.

<!-- CARROT:AUTO:BEGIN SunnyCruisePlanner -->
<!-- CARROT:AUTO:SOURCE facts="48549093190a279228b3f73a5e198e40d9e022e6bc206c09b99439fd2f0707c8" semantic="a23d3b0d601325dbc20b25deeadfd5cf53b0eaecd5daf2d4fd29c380d5beaedd" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 선택
- **기본값:** 기존 계획기 (`0`)
- **범위:** 기존 계획기 (`0`) ~ FormosaPilot 1.0 · Autospeed (`3`)
- **변경 단위:** `1`
- **선택지:** `0` 기존 계획기, `1` sunnypilot · 차량 센서, `2` sunnypilot · 카메라 선행차, `3` FormosaPilot 1.0 · Autospeed
- **메뉴:** 주행 제어 \> 시작·오토 \> 일상 주행
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END SunnyCruisePlanner -->

<!-- CARROT:MANUAL:BEGIN SunnyCruisePlanner -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END SunnyCruisePlanner -->

<!-- CARROT:SETTING:END SunnyCruisePlanner -->
