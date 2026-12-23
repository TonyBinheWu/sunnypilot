<!-- CARROT:GENERATED schema="1" locale="ko" group="STEER_FEEL" param="Ev6ServoLearning" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 서보 자동 학습

**메뉴:** 주행 제어 \> 차량 조향 \> 조향감

---

<!-- CARROT:SETTING:BEGIN Ev6ServoLearning -->
<a id="Ev6ServoLearning"></a>

## EV6 서보 자동 학습

`Ev6ServoLearning`

기본 꺼짐. 88 km/h 이하 커브에서 필요한 조향 힘을 저속, 중속, 고속으로 나누어 학습합니다. 구간마다 커브 40초 이상과 일관된 자료가 있어야 하며, 적용 시 초당 1%씩 최대 25%까지만 바꿉니다. 사용자 최대 조향 토크를 설정하면 멈춥니다. 진행 상황은 조향 학습 진행에서 확인합니다. 실차 검증 전입니다.

<!-- CARROT:AUTO:BEGIN Ev6ServoLearning -->
<!-- CARROT:AUTO:SOURCE facts="bbb403deae6e79ceac32d1630eb2c1bc9ff3e98c8486766f52a7fcb3b72a9dec" semantic="dd1fc848d1fea7cd759e9a28b68503ccd1649d161b289b9266cf1a1e12498fb2" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 선택
- **기본값:** 끄기 (`0`)
- **범위:** 끄기 (`0`) ~ 학습 후 적용 (`2`)
- **변경 단위:** `1`
- **선택지:** `0` 끄기, `1` 학습만, `2` 학습 후 적용
- **메뉴:** 주행 제어 \> 차량 조향 \> 조향감
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6ServoLearning -->

<!-- CARROT:MANUAL:BEGIN Ev6ServoLearning -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6ServoLearning -->

<!-- CARROT:SETTING:END Ev6ServoLearning -->
