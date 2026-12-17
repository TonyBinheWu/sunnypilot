<!-- CARROT:GENERATED schema="1" locale="ko" group="DAILY_DRIVING" param="FormosaCameraLimit" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 전방 카메라 제한속도 표지 (실험)

**메뉴:** 주행 제어 \> 시작·오토 \> 일상 주행

---

<!-- CARROT:SETTING:BEGIN FormosaCameraLimit -->
<a id="FormosaCameraLimit"></a>

## 전방 카메라 제한속도 표지 (실험)

`FormosaCameraLimit`

1.0 전용, 다음 주행 적용. C3X/C4가 여러 번 읽은 표지로 계획 상한만 낮춥니다. 표지 이하로 설정하거나 해제하면 초기화됩니다. 오인식 위험이 있어 폐쇄 시험장에서만 확인하세요.

<!-- CARROT:AUTO:BEGIN FormosaCameraLimit -->
<!-- CARROT:AUTO:SOURCE facts="6bfdedc6e06097443191dba9eb2286943533a2f44d94c9ceb8e71d5ff31ec2ec" semantic="df4fa25b34665119fca6d34d64e669f40d8de0968b541693ba9eb77cfcc46e75" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `0`
- **범위:** `0` ~ `1`
- **메뉴:** 주행 제어 \> 시작·오토 \> 일상 주행
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END FormosaCameraLimit -->

<!-- CARROT:MANUAL:BEGIN FormosaCameraLimit -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END FormosaCameraLimit -->

<!-- CARROT:SETTING:END FormosaCameraLimit -->
