<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="VEH_RADAR" param="EnableCornerRadar" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 開啟角雷達 (0)

**選單:** 車輛與硬體 \> 雷達

---

<!-- CARROT:SETTING:BEGIN EnableCornerRadar -->
<a id="EnableCornerRadar"></a>

## 開啟角雷達 (0)

`EnableCornerRadar`

1 開啟角雷達，2 增加切入偵測。Kia HDA II 只需儀表顯示時可維持 0，開啟「在 Kia 原廠儀表顯示周遭物件」即可。

<!-- CARROT:AUTO:BEGIN EnableCornerRadar -->
<!-- CARROT:AUTO:SOURCE facts="1135bd6a7c60a309c667b848ee5d8efb94825d9d9250608cf907a34e694f1672" semantic="c4c461957c0a073c434bd9542fc050ee7d185f8263be02f94b8068faa033db12" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 分段選擇
- **預設值:** `0`
- **範圍:** `0` ~ `2`
- **步長:** `1`
- **選單:** 車輛與硬體 \> 雷達
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END EnableCornerRadar -->

<!-- CARROT:MANUAL:BEGIN EnableCornerRadar -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 運作方式

- `0` — 不使用角雷達。
- `1` — 使用支援的角雷達追蹤資料。
- `2` — 使用角雷達追蹤資料與切入偵測。
EV6、IONIQ 5（含小改款與 5 N）及 IONIQ 6 的 HDA2 車型收到相容的原廠儀表訊息、並由 openpilot 接管縱向時，兩種啟用選項都能用角雷達連續確認的鄰車道移動目標，補上儀表左前或右前的空位。後方位置採用原廠觀測。使用原廠巡航時，儀表沿用原廠顯示。

<!-- CARROT:SECTION:END BEHAVIOR -->

<!-- CARROT:SECTION:BEGIN USAGE -->
### 使用方式

在支援的雷達配置上，每次調整一項，並在相同前車及切入條件下確認偵測與追蹤。
<!-- CARROT:SECTION:END USAGE -->

<!-- CARROT:SECTION:BEGIN REFERENCE -->
### 補充說明

<!-- CARROT:NOTICE level="WARNING" -->
> [!WARNING]
> 車上有實體雷達，不代表已受支援。請在相同車輛配置下確認訊息接收與追蹤。
<!-- CARROT:NOTICE:END -->

[相關英文操作指南](https://github.com/ajouatom/openpilot/blob/carrot-wip/docs/user/en/radar.md)
<!-- CARROT:SECTION:END REFERENCE -->
<!-- CARROT:MANUAL:END EnableCornerRadar -->

<!-- CARROT:SETTING:END EnableCornerRadar -->
