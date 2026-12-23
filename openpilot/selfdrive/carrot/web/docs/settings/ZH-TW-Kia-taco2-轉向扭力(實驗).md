<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="STEER_TORQUE_LIMIT" param="KiaTaco2Torque" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Kia taco2 轉向扭力（實驗）

**選單:** 駕駛控制 \> 轉向 \> 高階扭矩 \> 轉向限制

---

<!-- CARROT:SETTING:BEGIN KiaTaco2Torque -->
<a id="KiaTaco2Torque"></a>

## Kia taco2 轉向扭力（實驗）

`KiaTaco2Torque`

預設關閉，停車重新啟動後生效。僅限支援扭力轉向的 Kia 車型。CAN-FD 以 39.6 km/h 分段換算扭力，高速轉向也可能增強。傳統 CAN 依車型設限。保留原有安全檢查。尚未實車驗證。

<!-- CARROT:AUTO:BEGIN KiaTaco2Torque -->
<!-- CARROT:AUTO:SOURCE facts="b01389fe01fe0e07760a46782c0d52e4c5da22989845ad8c2ddd29156f5c6551" semantic="2f001544ca3343139cecc02c92ffcac816107c8dd3ea4b8d3729eed3fbab76bf" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 開關
- **預設值:** `0`
- **範圍:** `0` ~ `1`
- **選單:** 駕駛控制 \> 轉向 \> 高階扭矩 \> 轉向限制
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaTaco2Torque -->

<!-- CARROT:MANUAL:BEGIN KiaTaco2Torque -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END KiaTaco2Torque -->

<!-- CARROT:SETTING:END KiaTaco2Torque -->
