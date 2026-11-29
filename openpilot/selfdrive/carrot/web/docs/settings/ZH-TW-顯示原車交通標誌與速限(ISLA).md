<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="VEH_HYUNDAI" param="HyundaiShowStockSigns" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 顯示原車交通標誌與速限（ISLA）

**選單:** 車輛與硬體 \> 現代·起亞

---

<!-- CARROT:SETTING:BEGIN HyundaiShowStockSigns -->
<a id="HyundaiShowStockSigns"></a>

## 顯示原車交通標誌與速限（ISLA）

`HyundaiShowStockSigns`

在支援的 ccNC 儀表顯示原廠交通標誌與速限。2024–25 無 HDA II 的 Sorento 公制儀表可用目前導航的道路速限補上空白。

<!-- CARROT:AUTO:BEGIN HyundaiShowStockSigns -->
<!-- CARROT:AUTO:SOURCE facts="62d539435d68c68db09427ee675bc1040332af76e646e51e3ed2838bffe77a1f" semantic="8836bad5993f2073e25c31e2cfa419913dcdacf53d98da168be949daf11064c3" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 開關
- **預設值:** `1`
- **範圍:** `0` ~ `1`
- **選單:** 車輛與硬體 \> 現代·起亞
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END HyundaiShowStockSigns -->

<!-- CARROT:MANUAL:BEGIN HyundaiShowStockSigns -->
<!-- CARROT:REVIEW reviewed-for="8836bad5993f2073e25c31e2cfa419913dcdacf53d98da168be949daf11064c3" reviewed-at="2026-11-29T16:08:03+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 運作方式

在車輛設定開啟標誌辨識即可使用原廠標誌。採用攝影機 SCC 與 openpilot 縱向控制的 Sorento 2024–25 無 HDA II，在公制儀表的原廠速限空白時，可顯示目前導航提供的道路速限。關閉本設定會清除標誌、速限與附牌。
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END HyundaiShowStockSigns -->

<!-- CARROT:SETTING:END HyundaiShowStockSigns -->
