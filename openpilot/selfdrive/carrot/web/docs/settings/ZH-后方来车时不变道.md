<!-- CARROT:GENERATED schema="1" locale="zh" group="STEER_LANECHANGE" param="LaneChangeRearGuard" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 后方来车时不变道

**菜单:** 驾驶控制 \> 转向 \> 变道 (自动转向)

---

<!-- CARROT:SETTING:BEGIN LaneChangeRearGuard -->
<a id="LaneChangeRearGuard"></a>

## 后方来车时不变道

`LaneChangeRearGuard`

角雷达测到目标车道后方的车太近或快速接近时，暂不开始变道。已开始的变道会继续完成。仅在配备 HDA2 的 EV6 上验证，不影响其他车型。雷达可能漏掉车辆，请自行确认。

<!-- CARROT:AUTO:BEGIN LaneChangeRearGuard -->
<!-- CARROT:AUTO:SOURCE facts="471e912a937bcd8c0f8bfc7c2c03d15ab02e7874fce4fe63a46de921ed9be3aa" semantic="14b03a841a2c3fe21d7e1fe573d100d680b502420e3442c152ef07b41681c5db" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 开关
- **默认值:** `0`
- **范围:** `0` ~ `1`
- **菜单:** 驾驶控制 \> 转向 \> 变道 (自动转向)
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END LaneChangeRearGuard -->

<!-- CARROT:MANUAL:BEGIN LaneChangeRearGuard -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END LaneChangeRearGuard -->

<!-- CARROT:SETTING:END LaneChangeRearGuard -->
