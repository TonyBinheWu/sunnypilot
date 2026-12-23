<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="STEER_TORQUE_LIMIT" param="KiaTaco2Torque" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Kia taco2 轉向扭力（實驗）

**選單:** 駕駛控制 \> 轉向 \> 高階扭矩 \> 轉向限制

---

<!-- CARROT:SETTING:BEGIN KiaTaco2Torque -->
<a id="KiaTaco2Torque"></a>

## Kia taco2 轉向扭力（實驗）

`KiaTaco2Torque`

預設關閉，停車重新啟動後生效。適用於支援的扭力轉向車型：CAN-FD 現代、起亞、捷尼賽思，以及傳統 CAN 起亞。CAN-FD 上限在 25 km/h 以下為 384，40 km/h 以上為 330，中間平順變化，高速轉向也可能增強。傳統 CAN 依車型設限。保留原有安全檢查。尚未實車驗證。

<!-- CARROT:AUTO:BEGIN KiaTaco2Torque -->
<!-- CARROT:AUTO:SOURCE facts="ba5b9660d8e8a462b547b54ad31ac34401b626e1db386251c2d4ff8ee94e3d23" semantic="84dbfec3f7e0b453bb7e6385f1736141433e0e3476457d7c080361424eb48b49" review="needs_review" -->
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
