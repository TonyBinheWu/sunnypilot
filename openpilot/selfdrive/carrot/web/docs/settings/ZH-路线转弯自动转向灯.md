<!-- CARROT:GENERATED schema="1" locale="zh" group="VEH_CANFD" param="Ev6NavSignal" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 路线转弯自动转向灯

**菜单:** 车辆与硬件 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN Ev6NavSignal -->
<a id="Ev6NavSignal"></a>

## 路线转弯自动转向灯

`Ev6NavSignal`

需先开启转向灯输出。op 启动且有导航时，路口前 100 米自动打灯，转完自动关闭；自己拨转向灯后，该路口不再自动打。也可在座舱地图上开关。默认开启。

<!-- CARROT:AUTO:BEGIN Ev6NavSignal -->
<!-- CARROT:AUTO:SOURCE facts="263cdc6b12d6d1ef1f1f98b4936d51fb1cdee9331b00ed4889527ecff218c648" semantic="7b7f604da5da38b6d2ed14cf099da5e484d3ce44bcdfb4fc4f974bd0667b1741" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 开关
- **默认值:** `1`
- **范围:** `0` ~ `1`
- **菜单:** 车辆与硬件 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6NavSignal -->

<!-- CARROT:MANUAL:BEGIN Ev6NavSignal -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6NavSignal -->

<!-- CARROT:SETTING:END Ev6NavSignal -->
