<!-- CARROT:GENERATED schema="1" locale="zh" group="STEER_FEEL" param="Ev6AngleServo" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 角度伺服

**菜单:** 驾驶控制 \> 转向 \> 转向手感

---

<!-- CARROT:SETTING:BEGIN Ev6AngleServo -->
<a id="Ev6AngleServo"></a>

## EV6 角度伺服

`Ev6AngleServo`

默认关闭。熄火后更改，下次启动生效。适用于扭矩转向的现代、起亚、捷尼赛思。力度表测量自 EV6，其他车款按扭矩参数、轴距与转向比换算，且只用到 85 km/h。建议先用到 85。高于设定车速时由原扭矩控制接手。开启低速需求跟随或自定义转向力矩时不工作。85 km/h 以上以模拟调校为主，尚未实车验证。

<!-- CARROT:AUTO:BEGIN Ev6AngleServo -->
<!-- CARROT:AUTO:SOURCE facts="8cb8fa88ad6e3349f9e799b767657de8fe31decf2c4af7408bfbe2e39452733c" semantic="a2d6709d044e3aacb335d848b72d628aafa6c2d589d192f21503a5f1ff16476d" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 选择
- **默认值:** 关闭 (`0`)
- **范围:** 关闭 (`0`) ~ 到 125 km/h (`2`)
- **步长:** `1`
- **选项:** `0` 关闭, `1` 到 85 km/h, `2` 到 125 km/h
- **菜单:** 驾驶控制 \> 转向 \> 转向手感
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6AngleServo -->

<!-- CARROT:MANUAL:BEGIN Ev6AngleServo -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6AngleServo -->

<!-- CARROT:SETTING:END Ev6AngleServo -->
