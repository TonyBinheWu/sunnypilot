<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="STEER_FEEL" param="Ev6ServoLearning" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 伺服自動學習

**選單:** 駕駛控制 \> 轉向 \> 轉向手感

---

<!-- CARROT:SETTING:BEGIN Ev6ServoLearning -->
<a id="Ev6ServoLearning"></a>

## EV6 伺服自動學習

`Ev6ServoLearning`

預設關閉。學習 88 km/h 以下過彎需要的力道，分低、中、高速。每段需累積 40 秒且結果一致的彎道資料，套用時每秒最多改 1%，總共最多 25%。設定自定義最大轉向力矩時暫停。進度請看「轉向學習進度」。尚未實車驗證。

<!-- CARROT:AUTO:BEGIN Ev6ServoLearning -->
<!-- CARROT:AUTO:SOURCE facts="eed728f3f1ce931b77cba9aa30b36cd81d6a45b4d5d9cf0e22b016efc25135c0" semantic="dd1fc848d1fea7cd759e9a28b68503ccd1649d161b289b9266cf1a1e12498fb2" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 選擇
- **預設值:** 關閉 (`0`)
- **範圍:** 關閉 (`0`) ~ 自動套用 (`2`)
- **步長:** `1`
- **選項:** `0` 關閉, `1` 只學習, `2` 自動套用
- **選單:** 駕駛控制 \> 轉向 \> 轉向手感
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6ServoLearning -->

<!-- CARROT:MANUAL:BEGIN Ev6ServoLearning -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6ServoLearning -->

<!-- CARROT:SETTING:END Ev6ServoLearning -->
