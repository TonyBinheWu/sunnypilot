<!-- CARROT:GENERATED schema="1" locale="ko" group="VEH_CANFD" param="CanfdHDA2" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 현대 CAN-FD 배선

**메뉴:** 차량·하드웨어 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdHDA2 -->
<a id="CanfdHDA2"></a>

## 현대 CAN-FD 배선

`CanfdHDA2`

다음 시작 시 적용. 자동 감지 또는 실제 배선에 맞게 선택하세요.

<!-- CARROT:AUTO:BEGIN CanfdHDA2 -->
<!-- CARROT:AUTO:SOURCE facts="42a584c56d1016fab11b0add111309dd6d114b021496735f22cf50f491d5b096" semantic="2085f4c1dc1180442f86625f3b39cff059bb5f60c1f819977a69ce715c7abe74" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 선택
- **기본값:** 자동 감지 (`2`)
- **범위:** ADAS 카메라 단자 (HDA1 및 HDA2) (`0`) ~ 자동 감지 (`2`)
- **변경 단위:** `1`
- **선택지:** `0` ADAS 카메라 단자 (HDA1 및 HDA2), `1` ADAS ECU 단자 (HDA2, 전용 케이블 필요), `2` 자동 감지
- **메뉴:** 차량·하드웨어 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdHDA2 -->

<!-- CARROT:MANUAL:BEGIN CanfdHDA2 -->
<!-- CARROT:REVIEW reviewed-for="2cd10469d96bc08a71fdfa257929f6cf6790a84cd48e7d2bcc55c07355d65caa" reviewed-at="2026-07-24T16:44:29+09:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 동작

- `0` — HDA1과 HDA2 모두 카메라에 연결할 수 있습니다.
- `1` — HDA2에서 전용 케이블로 ADAS ECU에 연결한 경우에만 선택합니다.
- `2` — 관측한 LKAS 메시지와 길이로 CAN-FD 조향 하네스를 자동 감지합니다.
<!-- CARROT:SECTION:END BEHAVIOR -->

<!-- CARROT:SECTION:BEGIN USAGE -->
### 사용

차량의 HDA·CAN FD 구성을 확인한 뒤 정차 상태에서 설정하고, 다음 주행에서 관련 기능과 오류 유무를 확인합니다.
<!-- CARROT:SECTION:END USAGE -->

<!-- CARROT:SECTION:BEGIN REFERENCE -->
### 참고

<!-- CARROT:NOTICE level="WARNING" -->
> [!WARNING]
> 검증되지 않은 CAN FD 설정은 차량 경고등이나 CAN 오류를 일으킬 수 있습니다.
<!-- CARROT:NOTICE:END -->
<!-- CARROT:SECTION:END REFERENCE -->
<!-- CARROT:MANUAL:END CanfdHDA2 -->

<!-- CARROT:SETTING:END CanfdHDA2 -->
