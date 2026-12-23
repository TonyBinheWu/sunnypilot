<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="SYS_RECORD_BASIC" param="MaxTimeOffroadMin" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 關機時間 (分鐘)

**選單:** 系統 \> 錄製與電源 \> 錄製與電源

---

<!-- CARROT:SETTING:BEGIN MaxTimeOffroadMin -->
<a id="MaxTimeOffroadMin"></a>

## 關機時間 (分鐘)

`MaxTimeOffroadMin`

發動機熄火且經過指定時間後，comma 裝置將關機。0：熄火約 30 秒後直接關機。

<!-- CARROT:AUTO:BEGIN MaxTimeOffroadMin -->
<!-- CARROT:AUTO:SOURCE facts="2571537fd6fd2b6edd0e29d904cef3a19f44688b0da8094a917463d3d8030830" semantic="baeb101c2d2f649aec2b02881b95a7e5fd959fb9048a53309e33281db60eec05" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 數值
- **預設值:** `60min`
- **範圍:** `0min` ~ `3000min`
- **步長:** `10`
- **顯示單位:** `min`
- **選單:** 系統 \> 錄製與電源 \> 錄製與電源
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END MaxTimeOffroadMin -->

<!-- CARROT:MANUAL:BEGIN MaxTimeOffroadMin -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 運作方式

引擎關閉並經過指定時間後，comma 裝置會關機。

- **調高：** 增加適用的時間或延遲。
- **調低：** 減少時間或延遲。
<!-- CARROT:SECTION:END BEHAVIOR -->

<!-- CARROT:SECTION:BEGIN USAGE -->
### 使用方式

檢查儲存空間及電源條件，並於下次錄影或轉為停車狀態時確認結果。
<!-- CARROT:SECTION:END USAGE -->
<!-- CARROT:MANUAL:END MaxTimeOffroadMin -->

<!-- CARROT:SETTING:END MaxTimeOffroadMin -->
