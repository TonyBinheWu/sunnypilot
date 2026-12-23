<!-- CARROT:GENERATED schema="1" locale="zh" group="SYS_RECORD_BASIC" param="MaxTimeOffroadMin" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 关机时间 (分钟)

**菜单:** 系统 \> 录制与电源 \> 录制与电源

---

<!-- CARROT:SETTING:BEGIN MaxTimeOffroadMin -->
<a id="MaxTimeOffroadMin"></a>

## 关机时间 (分钟)

`MaxTimeOffroadMin`

发动机熄火且经过指定时间后，comma 设备将关机。0：熄火约 30 秒后直接关机。

<!-- CARROT:AUTO:BEGIN MaxTimeOffroadMin -->
<!-- CARROT:AUTO:SOURCE facts="67bda1fe50ead171caa9e262a63431e7e3a35f14df2e21c7c3ae99332071a2e1" semantic="baeb101c2d2f649aec2b02881b95a7e5fd959fb9048a53309e33281db60eec05" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 数值
- **默认值:** `60min`
- **范围:** `0min` ~ `3000min`
- **步长:** `10`
- **显示单位:** `min`
- **菜单:** 系统 \> 录制与电源 \> 录制与电源
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END MaxTimeOffroadMin -->

<!-- CARROT:MANUAL:BEGIN MaxTimeOffroadMin -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END MaxTimeOffroadMin -->

<!-- CARROT:SETTING:END MaxTimeOffroadMin -->
