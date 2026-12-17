<!-- CARROT:GENERATED schema="1" locale="zh" group="DAILY_DRIVING" param="SunnyCruisePlanner" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 巡航速度规划器

**菜单:** 驾驶控制 \> 启动·自动 \> 日常驾驶

---

<!-- CARROT:SETTING:BEGIN SunnyCruisePlanner -->
<a id="SunnyCruisePlanner"></a>

## 巡航速度规划器

`SunnyCruisePlanner`

下次行程生效。0 原规划器，1 车辆传感器，2 摄像头跟车。3 需 openpilot 纵向控制，逐帧比较模型、前车和巡航上限，不使用 DEC。

<!-- CARROT:AUTO:BEGIN SunnyCruisePlanner -->
<!-- CARROT:AUTO:SOURCE facts="4cab261db6fc1ade8e1a63223880d29d3d05861f33a2cd891f35a09b7f7b0251" semantic="a23d3b0d601325dbc20b25deeadfd5cf53b0eaecd5daf2d4fd29c380d5beaedd" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 选择
- **默认值:** 原规划器 (`0`)
- **范围:** 原规划器 (`0`) ~ FormosaPilot 1.0 · Autospeed (`3`)
- **步长:** `1`
- **选项:** `0` 原规划器, `1` sunnypilot · 车辆传感器, `2` sunnypilot · 摄像头跟车, `3` FormosaPilot 1.0 · Autospeed
- **菜单:** 驾驶控制 \> 启动·自动 \> 日常驾驶
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END SunnyCruisePlanner -->

<!-- CARROT:MANUAL:BEGIN SunnyCruisePlanner -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END SunnyCruisePlanner -->

<!-- CARROT:SETTING:END SunnyCruisePlanner -->
