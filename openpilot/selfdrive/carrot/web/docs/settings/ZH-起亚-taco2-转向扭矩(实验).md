<!-- CARROT:GENERATED schema="1" locale="zh" group="STEER_TORQUE_LIMIT" param="KiaTaco2Torque" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 起亚 taco2 转向扭矩（实验）

**菜单:** 驾驶控制 \> 转向 \> 高级扭矩 \> 转向限制

---

<!-- CARROT:SETTING:BEGIN KiaTaco2Torque -->
<a id="KiaTaco2Torque"></a>

## 起亚 taco2 转向扭矩（实验）

`KiaTaco2Torque`

默认关闭，停车重启后生效。适用于传统 CAN 的扭矩转向起亚车型，按车型设限。CAN-FD 车型请使用 HKG 分段转向扭矩。保留原有安全检查。尚未实车验证。

<!-- CARROT:AUTO:BEGIN KiaTaco2Torque -->
<!-- CARROT:AUTO:SOURCE facts="7831016c0388ebc60b313c9a76f04aeeecf16d4128fea3ae4f4feadb8a28f4ea" semantic="4de4bc724f45c527af1b27bb6c6050eb1a812bc250f14196ab69fb128a57406d" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 开关
- **默认值:** `0`
- **范围:** `0` ~ `1`
- **菜单:** 驾驶控制 \> 转向 \> 高级扭矩 \> 转向限制
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaTaco2Torque -->

<!-- CARROT:MANUAL:BEGIN KiaTaco2Torque -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END KiaTaco2Torque -->

<!-- CARROT:SETTING:END KiaTaco2Torque -->
