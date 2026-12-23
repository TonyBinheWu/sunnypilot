<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="VEH_HYUNDAI" param="KiaClusterSceneObjects" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 在 Kia 原廠儀表顯示周遭物件

**選單:** 車輛與硬體 \> 現代·起亞

---

<!-- CARROT:SETTING:BEGIN KiaClusterSceneObjects -->
<a id="KiaClusterSceneObjects"></a>

## 在 Kia 原廠儀表顯示周遭物件

`KiaClusterSceneObjects`

將鏡頭與雷達已定位的物件顯示在相容儀表的空位。HDA II 會自動偵測角雷達訊號供顯示使用。下次點火時生效。

<!-- CARROT:AUTO:BEGIN KiaClusterSceneObjects -->
<!-- CARROT:AUTO:SOURCE facts="3364a5720d9fb426f5b67f299ca9cb4224ef9b6be7b76297008b5b4fddab36cf" semantic="25d44ec4ea33ec8880b4b418ddb854d0059ab2dbc8cdbe0e5bcbaa57e0f51b22" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 開關
- **預設值:** `1`
- **範圍:** `0` ~ `1`
- **選單:** 車輛與硬體 \> 現代·起亞
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaClusterSceneObjects -->

<!-- CARROT:MANUAL:BEGIN KiaClusterSceneObjects -->
<!-- CARROT:REVIEW reviewed-for="b11b2d7a9e4b1d1a8c8cc226ade4763a22651b1e2e2e760c14c067f985d4f22c" reviewed-at="2026-12-07T12:51:56+08:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 運作方式

相容的 Kia CAN-FD 車輛使用 openpilot 縱向控制時，儀表會在空位顯示新偵測到的物件，原廠目標優先。關閉後，下次行車會停止顯示這些額外圖示。
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END KiaClusterSceneObjects -->

<!-- CARROT:SETTING:END KiaClusterSceneObjects -->
