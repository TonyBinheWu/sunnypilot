<!-- CARROT:GENERATED schema="1" locale="zh" group="VEH_CANFD" param="CanfdBlinkerKickMode" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Panda/SPAS 发送方式

**菜单:** 车辆与硬件 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdBlinkerKickMode -->
<a id="CanfdBlinkerKickMode"></a>

## Panda/SPAS 发送方式

`CanfdBlinkerKickMode`

标准：打灯时先让驻车 ECU 暂停，结束后恢复。搭载发送（仅 Kia EV6）：不打断驻车 ECU，紧跟在它的信号后面发送。下次行车启动生效，请先在 P 挡测试。

<!-- CARROT:AUTO:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:AUTO:SOURCE facts="894d49b956a5f71d88f8e1a039d33068a0c5ea5ffcce1469fb008e81468161d2" semantic="322fb359be8324cfbc1b552d091dcde012df67513ac293424baba3b46993c6f5" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 选择
- **默认值:** 标准 (`0`)
- **范围:** 标准 (`0`) ~ 搭载发送（EV6） (`1`)
- **步长:** `1`
- **选项:** `0` 标准, `1` 搭载发送（EV6）
- **菜单:** 车辆与硬件 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdBlinkerKickMode -->

<!-- CARROT:MANUAL:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdBlinkerKickMode -->

<!-- CARROT:SETTING:END CanfdBlinkerKickMode -->
