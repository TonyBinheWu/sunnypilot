<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="DAILY_DRIVING" param="FormosaCameraLimit" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 前鏡頭速限牌自動限速（實驗）

**選單:** 駕駛控制 \> 啟動·自動 \> 日常駕駛

---

<!-- CARROT:SETTING:BEGIN FormosaCameraLimit -->
<a id="FormosaCameraLimit"></a>

## 前鏡頭速限牌自動限速（實驗）

`FormosaCameraLimit`

限 1.0 模式與公制，下次行程生效。C3X／C4 多幀確認後只降低規劃上限，將巡航調到上限或更低，或解除後清除。可能誤讀，僅供封閉場地驗證。

<!-- CARROT:AUTO:BEGIN FormosaCameraLimit -->
<!-- CARROT:AUTO:SOURCE facts="9099facfd1fafba8289944d9d39d157c9fa382ed6c6dbf94b3f9431568778f51" semantic="df4fa25b34665119fca6d34d64e669f40d8de0968b541693ba9eb77cfcc46e75" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 開關
- **預設值:** `0`
- **範圍:** `0` ~ `1`
- **選單:** 駕駛控制 \> 啟動·自動 \> 日常駕駛
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END FormosaCameraLimit -->

<!-- CARROT:MANUAL:BEGIN FormosaCameraLimit -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END FormosaCameraLimit -->

<!-- CARROT:SETTING:END FormosaCameraLimit -->
