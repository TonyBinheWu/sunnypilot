<!-- CARROT:GENERATED schema="1" locale="zh" group="VEH_CANFD" param="CanfdBlinkerKickMode" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Panda/SPAS 发送方式

**菜单:** 车辆与硬件 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdBlinkerKickMode -->
<a id="CanfdBlinkerKickMode"></a>

## Panda/SPAS 发送方式

`CanfdBlinkerKickMode`

默认需 ECU 应答并确认原车停止发送。本版固件不支持搭载，选用后停止输出。

<!-- CARROT:AUTO:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:AUTO:SOURCE facts="f913265ac3854514aead8819abd2f9e7084c61d0b136115de01e0af318da063c" semantic="dac64e8717b6beee77b6c2621e583d653bc767bff352e8bf95ce5888f2776341" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 选择
- **默认值:** 必须有 ECU 应答 (`0`)
- **范围:** 必须有 ECU 应答 (`0`) ~ 搭载发送（未支持） (`1`)
- **步长:** `1`
- **选项:** `0` 必须有 ECU 应答, `1` 搭载发送（未支持）
- **菜单:** 车辆与硬件 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdBlinkerKickMode -->

<!-- CARROT:MANUAL:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdBlinkerKickMode -->

<!-- CARROT:SETTING:END CanfdBlinkerKickMode -->
