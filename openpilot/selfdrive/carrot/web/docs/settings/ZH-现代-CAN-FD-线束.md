<!-- CARROT:GENERATED schema="1" locale="zh" group="VEH_CANFD" param="CanfdHDA2" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 现代 CAN-FD 线束

**菜单:** 车辆与硬件 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdHDA2 -->
<a id="CanfdHDA2"></a>

## 现代 CAN-FD 线束

`CanfdHDA2`

启动时生效。可自动检测或选择实际连接的线束。

<!-- CARROT:AUTO:BEGIN CanfdHDA2 -->
<!-- CARROT:AUTO:SOURCE facts="ba16338e6a2c3f8c2443bb25c9da43e7db25941feeb6bc7b35dc3c3b555f34d3" semantic="2085f4c1dc1180442f86625f3b39cff059bb5f60c1f819977a69ce715c7abe74" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 选择
- **默认值:** 自动检测 (`2`)
- **范围:** ADAS 摄像头端（HDA1&HDA2） (`0`) ~ 自动检测 (`2`)
- **步长:** `1`
- **选项:** `0` ADAS 摄像头端（HDA1&HDA2）, `1` ADAS ECU 端（HDA2+需特殊线材）, `2` 自动检测
- **菜单:** 车辆与硬件 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdHDA2 -->

<!-- CARROT:MANUAL:BEGIN CanfdHDA2 -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdHDA2 -->

<!-- CARROT:SETTING:END CanfdHDA2 -->
