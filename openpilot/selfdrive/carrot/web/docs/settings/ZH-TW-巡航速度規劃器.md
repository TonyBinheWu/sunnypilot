<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="DAILY_DRIVING" param="SunnyCruisePlanner" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 巡航速度規劃器

**選單:** 駕駛控制 \> 啟動·自動 \> 日常駕駛

---

<!-- CARROT:SETTING:BEGIN SunnyCruisePlanner -->
<a id="SunnyCruisePlanner"></a>

## 巡航速度規劃器

`SunnyCruisePlanner`

下次行程生效。0 原規劃器，1 車輛感測器，2 攝影機跟車。3 需 openpilot 縱向控制，每幀比較模型、前車和巡航上限，不使用 DEC。

<!-- CARROT:AUTO:BEGIN SunnyCruisePlanner -->
<!-- CARROT:AUTO:SOURCE facts="52cdd6ab86f78f1e7732fcac498b6c699b42869a37da7b61805c116299247d29" semantic="a23d3b0d601325dbc20b25deeadfd5cf53b0eaecd5daf2d4fd29c380d5beaedd" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 選擇
- **預設值:** 原規劃器 (`0`)
- **範圍:** 原規劃器 (`0`) ~ FormosaPilot 1.0 · Autospeed (`3`)
- **步長:** `1`
- **選項:** `0` 原規劃器, `1` sunnypilot · 車輛感測器, `2` sunnypilot · 攝影機跟車, `3` FormosaPilot 1.0 · Autospeed
- **選單:** 駕駛控制 \> 啟動·自動 \> 日常駕駛
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END SunnyCruisePlanner -->

<!-- CARROT:MANUAL:BEGIN SunnyCruisePlanner -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END SunnyCruisePlanner -->

<!-- CARROT:SETTING:END SunnyCruisePlanner -->
