<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="STEER_TORQUE_LIMIT" param="KiaTaco2Torque" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Kia taco2 轉向扭力（實驗）

**選單:** 駕駛控制 \> 轉向 \> 高階扭矩 \> 轉向限制

---

<!-- CARROT:SETTING:BEGIN KiaTaco2Torque -->
<a id="KiaTaco2Torque"></a>

## Kia taco2 轉向扭力（實驗）

`KiaTaco2Torque`

預設關閉，停車重新啟動後生效。適用於傳統 CAN 的扭力轉向 Kia 車型，依車型設限。CAN-FD 車型請使用 HKG 分段轉向扭力。保留原有安全檢查。尚未實車驗證。

<!-- CARROT:AUTO:BEGIN KiaTaco2Torque -->
<!-- CARROT:AUTO:SOURCE facts="ee390e00f76f8d3f6e66cece6fb88cbfffc4f6c3bfe43590f339aa04e4bf81be" semantic="4de4bc724f45c527af1b27bb6c6050eb1a812bc250f14196ab69fb128a57406d" review="needs_review" -->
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
