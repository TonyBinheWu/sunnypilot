<!-- CARROT:GENERATED schema="1" locale="zh" group="VEH_CANFD" param="CanfdHdaFreeway" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 让 EV6 提供原厂 HDA (1)

**菜单:** 车辆与硬件 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdHdaFreeway -->
<a id="CanfdHdaFreeway"></a>

## 让 EV6 提供原厂 HDA (1)

`CanfdHdaFreeway`

仅限线束接在 ADAS ECU 端并由车机控速的 Kia EV6。启用中告知原厂 ADAS ECU 正在高速公路，使其可提供 HDA。尚未实车验证，不改变转向与加减速指令。

<!-- CARROT:AUTO:BEGIN CanfdHdaFreeway -->
<!-- CARROT:AUTO:SOURCE facts="e86a4497eb6871c56ecbce8b848cb32421ad3b3801319b36844f4c7254201699" semantic="3d1bb458ebf1bb1651b564f202e32ead273256cd29e28e0faf55b5d28e2ba37c" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 开关
- **默认值:** `1`
- **范围:** `0` ~ `1`
- **菜单:** 车辆与硬件 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdHdaFreeway -->

<!-- CARROT:MANUAL:BEGIN CanfdHdaFreeway -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdHdaFreeway -->

<!-- CARROT:SETTING:END CanfdHdaFreeway -->
