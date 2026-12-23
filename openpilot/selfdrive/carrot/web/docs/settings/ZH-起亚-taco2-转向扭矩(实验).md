<!-- CARROT:GENERATED schema="1" locale="zh" group="STEER_TORQUE_LIMIT" param="KiaTaco2Torque" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 起亚 taco2 转向扭矩（实验）

**菜单:** 驾驶控制 \> 转向 \> 高级扭矩 \> 转向限制

---

<!-- CARROT:SETTING:BEGIN KiaTaco2Torque -->
<a id="KiaTaco2Torque"></a>

## 起亚 taco2 转向扭矩（实验）

`KiaTaco2Torque`

默认关闭，停车重启后生效。适用于支持的扭矩转向车型：CAN-FD 现代、起亚、捷尼赛思，以及传统 CAN 起亚。CAN-FD 上限在 25 km/h 以下为 384，40 km/h 以上为 330，中间平顺变化，高速转向也可能增强。传统 CAN 按车型设限。保留原有安全检查。尚未实车验证。

<!-- CARROT:AUTO:BEGIN KiaTaco2Torque -->
<!-- CARROT:AUTO:SOURCE facts="402feabf0cd18e3c664847be38364d4aa80218a9b0cdc109ffcf4cff013bcda1" semantic="84dbfec3f7e0b453bb7e6385f1736141433e0e3476457d7c080361424eb48b49" review="needs_review" -->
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
