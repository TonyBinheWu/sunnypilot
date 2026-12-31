<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="VEH_CANFD" param="Ev6NavSignal" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 路線轉彎自動方向燈

**選單:** 車輛與硬體 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN Ev6NavSignal -->
<a id="Ev6NavSignal"></a>

## 路線轉彎自動方向燈

`Ev6NavSignal`

需先開啟方向燈輸出。op 啟動且有導航時，路口前 100 公尺自動打燈，轉完自動關閉；自己撥方向燈後，該路口不再自動打。也可在座艙地圖上開關。預設開啟。

<!-- CARROT:AUTO:BEGIN Ev6NavSignal -->
<!-- CARROT:AUTO:SOURCE facts="cfef40da66dfb0e99013a9a001594d6b0a5e9923619bd3faf80e38d3752e8cea" semantic="7b7f604da5da38b6d2ed14cf099da5e484d3ce44bcdfb4fc4f974bd0667b1741" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 開關
- **預設值:** `1`
- **範圍:** `0` ~ `1`
- **選單:** 車輛與硬體 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6NavSignal -->

<!-- CARROT:MANUAL:BEGIN Ev6NavSignal -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6NavSignal -->

<!-- CARROT:SETTING:END Ev6NavSignal -->
