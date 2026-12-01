<!-- CARROT:GENERATED schema="1" locale="zh" group="STEER_LANECHANGE" param="LaneChangeBsd" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 变道盲点监测 (BSD)

**菜单:** 驾驶控制 \> 转向 \> 变道 (自动转向)

---

<!-- CARROT:SETTING:BEGIN LaneChangeBsd -->
<a id="LaneChangeBsd"></a>

## 变道盲点监测 (BSD)

`LaneChangeBsd`

目标侧盲区警示亮起时，各设置都会暂缓变道。已启用且受支持的角雷达还须确认该侧净空。警示解除后，-1 跳过警示延时，0 允许驾驶员在延时期间向同侧施加方向盘力矩重试，1 等延时结束后再尝试。

<!-- CARROT:AUTO:BEGIN LaneChangeBsd -->
<!-- CARROT:AUTO:SOURCE facts="48831885b1c785ac697d72cec09468c8536abbc8fd183d81e85b5fdb80ca2c01" semantic="20ce0fd44bb2044379d5384c8fd2309462fcf5e44a8ed1acd15c363e66e37a02" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 分段选择
- **默认值:** `0`
- **范围:** `-1` ~ `1`
- **步长:** `1`
- **菜单:** 驾驶控制 \> 转向 \> 变道 (自动转向)
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END LaneChangeBsd -->

<!-- CARROT:MANUAL:BEGIN LaneChangeBsd -->
<!-- CARROT:REVIEW reviewed-for="20ce0fd44bb2044379d5384c8fd2309462fcf5e44a8ed1acd15c363e66e37a02" reviewed-at="2026-12-01T14:23:35+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 工作方式

目标侧盲区警示亮起时，即使驾驶员施加方向盘力矩，系统仍会暂缓变道。已启用且受支持的角雷达还须通过连续 0.3 秒的新扫描确认该侧近处净空。此设置调整警示解除后的额外等待。

- `-1` — 跳过额外的警示延时。
- `0` — 驾驶员可在延时期间向目标车道施加方向盘力矩重试。其余变道条件仍须满足。
- `1` — 等延时结束后再重试，包括驾驶员通过方向盘力矩确认的请求。
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END LaneChangeBsd -->

<!-- CARROT:SETTING:END LaneChangeBsd -->
