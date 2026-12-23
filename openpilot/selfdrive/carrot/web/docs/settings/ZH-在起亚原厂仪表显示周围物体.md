<!-- CARROT:GENERATED schema="1" locale="zh" group="VEH_HYUNDAI" param="KiaClusterSceneObjects" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 在起亚原厂仪表显示周围物体

**菜单:** 车辆与硬件 \> 现代·起亚

---

<!-- CARROT:SETTING:BEGIN KiaClusterSceneObjects -->
<a id="KiaClusterSceneObjects"></a>

## 在起亚原厂仪表显示周围物体

`KiaClusterSceneObjects`

将摄像头与雷达已定位的物体显示在兼容仪表的空位。HDA II 自动检测角雷达信号用于显示。下次点火时生效。

<!-- CARROT:AUTO:BEGIN KiaClusterSceneObjects -->
<!-- CARROT:AUTO:SOURCE facts="cea62eb61666ba50e2c04f3713bd0b9337c5b83009f5ece1be19300ef2f62f04" semantic="25d44ec4ea33ec8880b4b418ddb854d0059ab2dbc8cdbe0e5bcbaa57e0f51b22" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 开关
- **默认值:** `1`
- **范围:** `0` ~ `1`
- **菜单:** 车辆与硬件 \> 现代·起亚
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaClusterSceneObjects -->

<!-- CARROT:MANUAL:BEGIN KiaClusterSceneObjects -->
<!-- CARROT:REVIEW reviewed-for="b11b2d7a9e4b1d1a8c8cc226ade4763a22651b1e2e2e760c14c067f985d4f22c" reviewed-at="2026-12-07T12:51:56+08:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 工作方式

配备兼容仪表的起亚 CAN-FD 车辆使用 openpilot 纵向控制时，会把新检测到的物体显示在空位。原厂目标优先。关闭后，下次行车将停止显示这些额外图标。
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END KiaClusterSceneObjects -->

<!-- CARROT:SETTING:END KiaClusterSceneObjects -->
