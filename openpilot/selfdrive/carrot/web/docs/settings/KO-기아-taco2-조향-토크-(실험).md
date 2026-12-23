<!-- CARROT:GENERATED schema="1" locale="ko" group="STEER_TORQUE_LIMIT" param="KiaTaco2Torque" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 기아 taco2 조향 토크 (실험)

**메뉴:** 주행 제어 \> 차량 조향 \> 고급 토크 \> 조향 제한

---

<!-- CARROT:SETTING:BEGIN KiaTaco2Torque -->
<a id="KiaTaco2Torque"></a>

## 기아 taco2 조향 토크 (실험)

`KiaTaco2Torque`

기본 꺼짐. 주차 후 재시작하면 지원되는 토크 조향 차량(CAN-FD 현대·기아·제네시스, 일반 CAN 기아)에 적용됩니다. CAN-FD 토크 상한은 25 km/h까지 384, 40 km/h부터 330이며 그 사이는 부드럽게 바뀌고 고속에서도 조향이 강해질 수 있습니다. 일반 CAN은 차종별 한계를 적용합니다. 실차 검증 전입니다.

<!-- CARROT:AUTO:BEGIN KiaTaco2Torque -->
<!-- CARROT:AUTO:SOURCE facts="2e2f9ad85cebf5211d9329b1f6a4976fdd324003c95dbb2db99451ca3bb874ca" semantic="84dbfec3f7e0b453bb7e6385f1736141433e0e3476457d7c080361424eb48b49" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `0`
- **범위:** `0` ~ `1`
- **메뉴:** 주행 제어 \> 차량 조향 \> 고급 토크 \> 조향 제한
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaTaco2Torque -->

<!-- CARROT:MANUAL:BEGIN KiaTaco2Torque -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END KiaTaco2Torque -->

<!-- CARROT:SETTING:END KiaTaco2Torque -->
