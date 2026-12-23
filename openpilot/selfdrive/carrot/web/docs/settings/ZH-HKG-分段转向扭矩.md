<!-- CARROT:GENERATED schema="1" locale="zh" group="STEER_TORQUE_LIMIT" param="SteerSpeedBands" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# HKG 分段转向扭矩

**菜单:** 驾驶控制 \> 转向 \> 高级扭矩 \> 转向限制

---

<!-- CARROT:SETTING:BEGIN SteerSpeedBands -->
<a id="SteerSpeedBands"></a>

## HKG 分段转向扭矩

`SteerSpeedBands`

默认开启。停车后更改，下次启动生效。适用于 CAN-FD 扭矩转向的现代、起亚、捷尼赛思。扭矩上限在 25 km/h 以下为 384，40 km/h 以上为 330，中间平顺变化；关闭时使用 270。各车速数值可在管理首页的高级维护中微调。出现转向故障时请关闭。Panda 安全检查不变。尚未实车验证。

<!-- CARROT:AUTO:BEGIN SteerSpeedBands -->
<!-- CARROT:AUTO:SOURCE facts="31262b19c934d601242e7cc89a09b225438714db936788b1f38df7a05a76a379" semantic="946562e73df82803c24cc24399254e9095a1470a9f0917fbd687d5c262fffd41" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 开关
- **默认值:** `1`
- **范围:** `0` ~ `1`
- **菜单:** 驾驶控制 \> 转向 \> 高级扭矩 \> 转向限制
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END SteerSpeedBands -->

<!-- CARROT:MANUAL:BEGIN SteerSpeedBands -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END SteerSpeedBands -->

<!-- CARROT:SETTING:END SteerSpeedBands -->
