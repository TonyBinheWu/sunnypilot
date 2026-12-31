<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="STEER_FEEL" param="Ev6AngleServo" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 角度伺服

**選單:** 駕駛控制 \> 轉向 \> 轉向手感

---

<!-- CARROT:SETTING:BEGIN Ev6AngleServo -->
<a id="Ev6AngleServo"></a>

## EV6 角度伺服

`Ev6AngleServo`

預設關閉。熄火後變更，下次發動生效。適用於扭力轉向的現代、起亞、捷尼賽思。力道表量測自 EV6，其他車款依扭力參數、軸距與轉向比換算，且只用到 85 km/h。建議先用「到 85」。高於設定車速時由原本的扭力控制接手。與自定義轉向力矩或低速需求跟隨同時開啟時用到 60 km/h，75 km/h 起維持現有轉向。85 km/h 以上以模擬調校為主，尚未實車驗證。

<!-- CARROT:AUTO:BEGIN Ev6AngleServo -->
<!-- CARROT:AUTO:SOURCE facts="57da89e373fe1730e2b30365fea01a792cc55cadb4e527c5dfc19b5502414464" semantic="d04252873a0bb2e64d5d5127974274e4fda747448ca87452baff14059c8b4a63" review="needs_review" -->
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
