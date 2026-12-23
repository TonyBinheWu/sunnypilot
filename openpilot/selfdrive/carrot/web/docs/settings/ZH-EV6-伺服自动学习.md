<!-- CARROT:GENERATED schema="1" locale="zh" group="STEER_FEEL" param="Ev6ServoLearning" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 伺服自动学习

**菜单:** 驾驶控制 \> 转向 \> 转向手感

---

<!-- CARROT:SETTING:BEGIN Ev6ServoLearning -->
<a id="Ev6ServoLearning"></a>

## EV6 伺服自动学习

`Ev6ServoLearning`

默认关闭。学习 88 km/h 以下过弯所需力度，分低、中、高速。每段需累计 40 秒且结果一致的弯道资料，套用时每秒最多改 1%，总共最多 25%。设置自定义最大转向力矩时暂停。进度请看转向学习进度。尚未实车验证。

<!-- CARROT:AUTO:BEGIN Ev6ServoLearning -->
<!-- CARROT:AUTO:SOURCE facts="2b39df465ac315a08d5c3a18969e35585513ffb712e70094b8ab4ee061e41dc6" semantic="dd1fc848d1fea7cd759e9a28b68503ccd1649d161b289b9266cf1a1e12498fb2" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 选择
- **默认值:** 关闭 (`0`)
- **范围:** 关闭 (`0`) ~ 自动套用 (`2`)
- **步长:** `1`
- **选项:** `0` 关闭, `1` 只学习, `2` 自动套用
- **菜单:** 驾驶控制 \> 转向 \> 转向手感
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6ServoLearning -->

<!-- CARROT:MANUAL:BEGIN Ev6ServoLearning -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6ServoLearning -->

<!-- CARROT:SETTING:END Ev6ServoLearning -->
