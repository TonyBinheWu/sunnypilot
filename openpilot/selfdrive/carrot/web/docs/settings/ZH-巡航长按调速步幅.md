<!-- CARROT:GENERATED schema="1" locale="zh" group="BUTTON_UNIT" param="CruiseResLongPressStep" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 巡航长按调速步幅

**菜单:** 驾驶控制 \> 按钮·预设 \> 速度单位

---

<!-- CARROT:SETTING:BEGIN CruiseResLongPressStep -->
<a id="CruiseResLongPressStep"></a>

## 巡航长按调速步幅

`CruiseResLongPressStep`

由 openpilot 管理巡航时，按住 RES/+ 上调或 SET/− 下调，每 0.5 秒按所选步幅更新显示的巡航上限。原车巡航使用车辆自身的步幅。

<!-- CARROT:AUTO:BEGIN CruiseResLongPressStep -->
<!-- CARROT:AUTO:SOURCE facts="9060b2bfcde825dda3b02d98b30760b86ad0a4ea52af3855746c3cfe1e2c0ab5" semantic="43dccf451ea6b3e3fbc431885ff77f711c7c189380a552737261098a4fc1e925" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 数值
- **默认值:** `5km/h`
- **范围:** `1km/h` ~ `10km/h`
- **步长:** `1`
- **显示单位:** `km/h`
- **菜单:** 驾驶控制 \> 按钮·预设 \> 速度单位
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CruiseResLongPressStep -->

<!-- CARROT:MANUAL:BEGIN CruiseResLongPressStep -->
<!-- CARROT:REVIEW reviewed-for="43dccf451ea6b3e3fbc431885ff77f711c7c189380a552737261098a4fc1e925" reviewed-at="2026-12-03T07:41:19+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 工作方式

步幅设为 10 km/h 时，按住 RES/+，巡航上限会从 50 跳到 60、70 km/h。按住 SET/− 则从 70 降到 60、50 km/h。每一档都会显示，松开即停止调整。
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END CruiseResLongPressStep -->

<!-- CARROT:SETTING:END CruiseResLongPressStep -->
