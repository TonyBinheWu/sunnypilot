<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="SYS_CAMERA" param="FormosaLinkSentry" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 停車哨兵

**選單:** 系統 \> 攝影機

---

<!-- CARROT:SETTING:BEGIN FormosaLinkSentry -->
<a id="FormosaLinkSentry"></a>

## 停車哨兵

`FormosaLinkSentry`

熄火停車時，用廣角與車內鏡頭偵測近處動靜，將 10 秒畫面傳到你的 FormosaLink 帳號並通知。需已配對 FormosaLink 並有持續供電（例如 comma power），會使用車輛電瓶。電壓過低時暫停。到達停車自動關機時間後，車機仍會關機。

<!-- CARROT:AUTO:BEGIN FormosaLinkSentry -->
<!-- CARROT:AUTO:SOURCE facts="2282b86967bb0406d8d1e6db8438f4268b37a1fdb5a58af4d80fcabfea470522" semantic="3a7c2a6db9e7e6889bb68bb8fff3c5ce59ad8871867abbd9ad0a02587d5beaf1" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 選擇
- **預設值:** 0 關閉 (`0`)
- **範圍:** 0 關閉 (`0`) ~ 3 靈敏 (`3`)
- **步長:** `1`
- **選項:** `0` 0 關閉, `1` 1 僅非常靠近, `2` 2 標準, `3` 3 靈敏
- **選單:** 系統 \> 攝影機
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END FormosaLinkSentry -->

<!-- CARROT:MANUAL:BEGIN FormosaLinkSentry -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END FormosaLinkSentry -->

<!-- CARROT:SETTING:END FormosaLinkSentry -->
