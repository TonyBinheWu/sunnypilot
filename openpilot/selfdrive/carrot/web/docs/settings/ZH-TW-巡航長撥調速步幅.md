<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="BUTTON_UNIT" param="CruiseResLongPressStep" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 巡航長撥調速步幅

**選單:** 駕駛控制 \> 按鈕·預設 \> 速度單位

---

<!-- CARROT:SETTING:BEGIN CruiseResLongPressStep -->
<a id="CruiseResLongPressStep"></a>

## 巡航長撥調速步幅

`CruiseResLongPressStep`

由 openpilot 管理巡航時，長撥 RES/+ 上調或 SET/− 下調，每 0.5 秒依設定步幅更新畫面的巡航上限。原車巡航使用車輛本身的步幅。

<!-- CARROT:AUTO:BEGIN CruiseResLongPressStep -->
<!-- CARROT:AUTO:SOURCE facts="84fd48140897d000349eacd8f714e000888ca8a81dcb2ee94b859fa3e9118e2d" semantic="43dccf451ea6b3e3fbc431885ff77f711c7c189380a552737261098a4fc1e925" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 數值
- **預設值:** `5km/h`
- **範圍:** `1km/h` ~ `10km/h`
- **步長:** `1`
- **顯示單位:** `km/h`
- **選單:** 駕駛控制 \> 按鈕·預設 \> 速度單位
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CruiseResLongPressStep -->

<!-- CARROT:MANUAL:BEGIN CruiseResLongPressStep -->
<!-- CARROT:REVIEW reviewed-for="43dccf451ea6b3e3fbc431885ff77f711c7c189380a552737261098a4fc1e925" reviewed-at="2026-12-03T07:41:19+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 運作方式

步幅設為 10 km/h 時，長撥 RES/+，巡航上限會從 50 跳到 60、70 km/h。長撥 SET/− 則從 70 降到 60、50 km/h。每一跳都會顯示，放開即停止調整。
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END CruiseResLongPressStep -->

<!-- CARROT:SETTING:END CruiseResLongPressStep -->
