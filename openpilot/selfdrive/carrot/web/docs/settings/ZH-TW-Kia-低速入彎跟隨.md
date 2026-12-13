<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="STEER_FEEL" param="KiaTurnInAssist" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Kia 低速入彎跟隨

**選單:** 駕駛控制 \> 轉向 \> 轉向手感

---

<!-- CARROT:SETTING:BEGIN KiaTurnInAssist -->
<a id="KiaTurnInAssist"></a>

## Kia 低速入彎跟隨

`KiaTurnInAssist`

預設關閉。支援的 Kia 車型在時速高於 5 且低於 30 公里、模型連續預測同向轉彎時，縮短曲率濾波延遲。車道線規劃、直接輸出、lat2v 或低於車輛最低轉向速度時不生效。不改轉向上限或縱向控制。尚未實車驗證。

<!-- CARROT:AUTO:BEGIN KiaTurnInAssist -->
<!-- CARROT:AUTO:SOURCE facts="54eccf4bfcd1230c149ef372dc668a0c4b2be84203638108c49682717d94614f" semantic="495e1fce6f7aa4b5758dceee66364e4c5a59b474be54011825a6728159cf6691" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 開關
- **預設值:** `0`
- **範圍:** `0` ~ `1`
- **選單:** 駕駛控制 \> 轉向 \> 轉向手感
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaTurnInAssist -->

<!-- CARROT:MANUAL:BEGIN KiaTurnInAssist -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END KiaTurnInAssist -->

<!-- CARROT:SETTING:END KiaTurnInAssist -->
