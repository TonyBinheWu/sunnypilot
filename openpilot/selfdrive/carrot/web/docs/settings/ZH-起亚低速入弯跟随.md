<!-- CARROT:GENERATED schema="1" locale="zh" group="STEER_FEEL" param="KiaTurnInAssist" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 起亚低速入弯跟随

**菜单:** 驾驶控制 \> 转向 \> 转向手感

---

<!-- CARROT:SETTING:BEGIN KiaTurnInAssist -->
<a id="KiaTurnInAssist"></a>

## 起亚低速入弯跟随

`KiaTurnInAssist`

默认关闭。支持的起亚车型在车速高于 5 且低于 30 km/h、模型连续预测同向转弯时，缩短曲率滤波延迟。车道线规划、直接输出、lat2v 或低于车辆最低转向速度时不生效。不改变转向上限或纵向控制。尚未实车验证。

<!-- CARROT:AUTO:BEGIN KiaTurnInAssist -->
<!-- CARROT:AUTO:SOURCE facts="14f78f0eab8de2f9d2cf746ee9c8f7cc57eeb9d354b5ab9fbc98edff0dd95a25" semantic="495e1fce6f7aa4b5758dceee66364e4c5a59b474be54011825a6728159cf6691" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 开关
- **默认值:** `0`
- **范围:** `0` ~ `1`
- **菜单:** 驾驶控制 \> 转向 \> 转向手感
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaTurnInAssist -->

<!-- CARROT:MANUAL:BEGIN KiaTurnInAssist -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END KiaTurnInAssist -->

<!-- CARROT:SETTING:END KiaTurnInAssist -->
