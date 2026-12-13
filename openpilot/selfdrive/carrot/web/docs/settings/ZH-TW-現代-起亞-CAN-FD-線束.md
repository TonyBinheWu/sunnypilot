<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="VEH_CANFD" param="CanfdHDA2" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 現代／起亞 CAN-FD 線束

**選單:** 車輛與硬體 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdHDA2 -->
<a id="CanfdHDA2"></a>

## 現代／起亞 CAN-FD 線束

`CanfdHDA2`

下次啟動生效。可自動偵測或依實際接線位置選擇。HDA2 也可接鏡頭端，接 ADAS ECU 端需特殊線材。

<!-- CARROT:AUTO:BEGIN CanfdHDA2 -->
<!-- CARROT:AUTO:SOURCE facts="720945b5cecaf2b582d562775f08a35b392db002ddcd2bdb45a287cb74da3a7c" semantic="2085f4c1dc1180442f86625f3b39cff059bb5f60c1f819977a69ce715c7abe74" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 選擇
- **預設值:** 自動偵測 (`2`)
- **範圍:** ADAS 鏡頭端（HDA1&HDA2） (`0`) ~ 自動偵測 (`2`)
- **步長:** `1`
- **選項:** `0` ADAS 鏡頭端（HDA1&HDA2）, `1` ADAS ECU 端（HDA2+需特殊線材）, `2` 自動偵測
- **選單:** 車輛與硬體 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdHDA2 -->

<!-- CARROT:MANUAL:BEGIN CanfdHDA2 -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### 運作方式

- `0` — HDA1 和 HDA2 都可以接在前方鏡頭。
- `1` — 僅限使用特殊線材接到 ADAS ECU 的 HDA2 車輛。
- `2` — 根據實際收到的 LKAS 訊息與長度，自動辨識 CAN-FD 轉向線束。
<!-- CARROT:SECTION:END BEHAVIOR -->

<!-- CARROT:SECTION:BEGIN USAGE -->
### 使用方式

確認車輛的 HDA 及 CAN FD 配置，停妥後設定，並於下次行車檢查相關功能及故障訊息。
<!-- CARROT:SECTION:END USAGE -->

<!-- CARROT:SECTION:BEGIN REFERENCE -->
### 補充說明

<!-- CARROT:NOTICE level="WARNING" -->
> [!WARNING]
> 未經驗證的 CAN FD 配置，可能造成車輛警告或 CAN 故障。
<!-- CARROT:NOTICE:END -->
<!-- CARROT:SECTION:END REFERENCE -->
<!-- CARROT:MANUAL:END CanfdHDA2 -->

<!-- CARROT:SETTING:END CanfdHDA2 -->
