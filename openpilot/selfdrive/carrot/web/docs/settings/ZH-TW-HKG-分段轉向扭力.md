<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="STEER_TORQUE_LIMIT" param="SteerSpeedBands" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# HKG 分段轉向扭力

**選單:** 駕駛控制 \> 轉向 \> 高階扭矩 \> 轉向限制

---

<!-- CARROT:SETTING:BEGIN SteerSpeedBands -->
<a id="SteerSpeedBands"></a>

## HKG 分段轉向扭力

`SteerSpeedBands`

預設開啟。停車後變更，下次發動生效。適用於 CAN-FD 扭力轉向的現代、起亞、捷尼賽思。扭力上限在 25 km/h 以下為 384，40 km/h 以上為 330，中間平順變化；關閉時使用 270。各車速數值可在管理首頁的進階維護微調。出現轉向故障時請關閉。Panda 安全檢查不變。尚未實車驗證。

<!-- CARROT:AUTO:BEGIN SteerSpeedBands -->
<!-- CARROT:AUTO:SOURCE facts="f04357e98646836383dc005b7b7b323e5b5720ca195defb876a1f947fd2f336d" semantic="946562e73df82803c24cc24399254e9095a1470a9f0917fbd687d5c262fffd41" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 開關
- **預設值:** `1`
- **範圍:** `0` ~ `1`
- **選單:** 駕駛控制 \> 轉向 \> 高階扭矩 \> 轉向限制
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END SteerSpeedBands -->

<!-- CARROT:MANUAL:BEGIN SteerSpeedBands -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END SteerSpeedBands -->

<!-- CARROT:SETTING:END SteerSpeedBands -->
