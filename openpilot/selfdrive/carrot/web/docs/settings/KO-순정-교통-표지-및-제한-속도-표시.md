<!-- CARROT:GENERATED schema="1" locale="ko" group="VEH_HYUNDAI" param="HyundaiShowStockSigns" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 순정 교통 표지 및 제한 속도 표시

**메뉴:** 차량·하드웨어 \> 현대·기아

---

<!-- CARROT:SETTING:BEGIN HyundaiShowStockSigns -->
<a id="HyundaiShowStockSigns"></a>

## 순정 교통 표지 및 제한 속도 표시

`HyundaiShowStockSigns`

지원되는 ccNC 계기판에 순정 교통 표지와 제한 속도를 표시합니다. 쏘렌토 2024–25 무 HDA II의 미터법 계기판은 순정 속도 표시가 비어 있으면 현재 내비게이션의 도로 제한 속도를 표시할 수 있습니다.

<!-- CARROT:AUTO:BEGIN HyundaiShowStockSigns -->
<!-- CARROT:AUTO:SOURCE facts="ef283c25a88771cefaac3e3e7c51edb5da174237d8a8b184d0f577d83b76d2e0" semantic="8836bad5993f2073e25c31e2cfa419913dcdacf53d98da168be949daf11064c3" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `1`
- **범위:** `0` ~ `1`
- **메뉴:** 차량·하드웨어 \> 현대·기아
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END HyundaiShowStockSigns -->

<!-- CARROT:MANUAL:BEGIN HyundaiShowStockSigns -->
<!-- CARROT:REVIEW reviewed-for="8836bad5993f2073e25c31e2cfa419913dcdacf53d98da168be949daf11064c3" reviewed-at="2026-11-29T16:08:03+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 동작

순정 표지를 표시하려면 차량에서 표지 인식을 켜세요. 카메라 SCC와 오픈파일럿 종방향 제어를 사용하는 쏘렌토 2024–25 무 HDA II는 미터법 계기판의 순정 제한 속도가 비어 있을 때 현재 내비게이션의 도로 제한 속도를 표시할 수 있습니다. 이 설정을 끄면 표지와 제한 속도, 보조 표지가 사라집니다.
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END HyundaiShowStockSigns -->

<!-- CARROT:SETTING:END HyundaiShowStockSigns -->
