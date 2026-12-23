<!-- CARROT:GENERATED schema="1" locale="zh" group="VEH_RADAR" param="EnableCornerRadar" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 开启角雷达 (0)

**菜单:** 车辆与硬件 \> 雷达

---

<!-- CARROT:SETTING:BEGIN EnableCornerRadar -->
<a id="EnableCornerRadar"></a>

## 开启角雷达 (0)

`EnableCornerRadar`

1 开启角雷达，2 增加切入检测。起亚 HDA II 只需仪表显示时可保持 0，开启「在起亚原厂仪表显示周围物体」即可。

<!-- CARROT:AUTO:BEGIN EnableCornerRadar -->
<!-- CARROT:AUTO:SOURCE facts="694518eb40809ecf819f4b56e0b8374a24a5dfb33a5f60d13aadda258b11ea3d" semantic="c4c461957c0a073c434bd9542fc050ee7d185f8263be02f94b8068faa033db12" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 分段选择
- **默认值:** `0`
- **范围:** `0` ~ `2`
- **步长:** `1`
- **菜单:** 车辆与硬件 \> 雷达
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END EnableCornerRadar -->

<!-- CARROT:MANUAL:BEGIN EnableCornerRadar -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 工作方式

EV6、IONIQ 5（含改款和 5 N）及 IONIQ 6 的 HDA2 车型收到兼容的原厂仪表消息并由 openpilot 控制纵向时，两种启用选项都能用角雷达连续确认的相邻车道移动目标补上仪表左前或右前的空位。后方位置采用原厂观测。使用原厂巡航时，仪表沿用原厂显示。

<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END EnableCornerRadar -->

<!-- CARROT:SETTING:END EnableCornerRadar -->
