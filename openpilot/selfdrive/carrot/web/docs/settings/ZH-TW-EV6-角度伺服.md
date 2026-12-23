<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="STEER_FEEL" param="Ev6AngleServo" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 角度伺服

**選單:** 駕駛控制 \> 轉向 \> 轉向手感

---

<!-- CARROT:SETTING:BEGIN Ev6AngleServo -->
<a id="Ev6AngleServo"></a>

## EV6 角度伺服

`Ev6AngleServo`

預設關閉。熄火後變更，下次發動生效。僅對具備 CAN-FD HDA II、鏡頭 SCC 和扭力轉向的 EV6 有作用。建議先用「到 85」。高於設定車速時由原本的扭力控制接手。開啟低速需求跟隨或自定義轉向力矩時不會運作。85 km/h 以上以模擬調校為主，尚未實車驗證。

<!-- CARROT:AUTO:BEGIN Ev6AngleServo -->
<!-- CARROT:AUTO:SOURCE facts="ee1ffd0e591d71ce17e599c2c8afed8d4b72523fa687d3d01e706544b91f229e" semantic="b21fe9eccbb169a7090e49ff7a16e364f03db90ad363b5f673c456acd34fceda" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 選擇
- **預設值:** 關閉 (`0`)
- **範圍:** 關閉 (`0`) ~ 到 125 km/h (`2`)
- **步長:** `1`
- **選項:** `0` 關閉, `1` 到 85 km/h, `2` 到 125 km/h
- **選單:** 駕駛控制 \> 轉向 \> 轉向手感
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6AngleServo -->

<!-- CARROT:MANUAL:BEGIN Ev6AngleServo -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6AngleServo -->

<!-- CARROT:SETTING:END Ev6AngleServo -->
