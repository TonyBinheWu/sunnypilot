<!-- CARROT:GENERATED schema="1" locale="zh" group="VEH_HYUNDAI" param="HyundaiShowStockSigns" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 显示原车交通标志与限速

**菜单:** 车辆与硬件 \> 现代·起亚

---

<!-- CARROT:SETTING:BEGIN HyundaiShowStockSigns -->
<a id="HyundaiShowStockSigns"></a>

## 显示原车交通标志与限速

`HyundaiShowStockSigns`

在支持的 ccNC 仪表显示原车交通标志和限速。2024–25 款无 HDA II 的 Sorento 公制仪表可用当前导航的道路限速补足空白。

<!-- CARROT:AUTO:BEGIN HyundaiShowStockSigns -->
<!-- CARROT:AUTO:SOURCE facts="12ca3acf75c2c95660292bf448d0154e92352757ddf0a94d2d6b19bfa3caabe4" semantic="8836bad5993f2073e25c31e2cfa419913dcdacf53d98da168be949daf11064c3" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **类型:** 开关
- **默认值:** `1`
- **范围:** `0` ~ `1`
- **菜单:** 车辆与硬件 \> 现代·起亚
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END HyundaiShowStockSigns -->

<!-- CARROT:MANUAL:BEGIN HyundaiShowStockSigns -->
<!-- CARROT:REVIEW reviewed-for="8836bad5993f2073e25c31e2cfa419913dcdacf53d98da168be949daf11064c3" reviewed-at="2026-11-29T16:08:03+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 行为

在车辆设置中开启标志识别即可使用原车标志。采用摄像头 SCC 和 openpilot 纵向控制的 2024–25 款无 HDA II 的 Sorento，可在公制仪表的原车限速为空时显示当前导航提供的道路限速。关闭此设置会清除标志、限速和附牌。
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END HyundaiShowStockSigns -->

<!-- CARROT:SETTING:END HyundaiShowStockSigns -->
