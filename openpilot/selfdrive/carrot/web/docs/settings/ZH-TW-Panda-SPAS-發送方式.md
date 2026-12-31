<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="VEH_CANFD" param="CanfdBlinkerKickMode" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Panda/SPAS 發送方式

**選單:** 車輛與硬體 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdBlinkerKickMode -->
<a id="CanfdBlinkerKickMode"></a>

## Panda/SPAS 發送方式

`CanfdBlinkerKickMode`

標準：打燈時先請停車電腦暫停，結束後恢復。搭載發送（僅 Kia EV6）：不打斷停車電腦，緊跟在它的訊號後面送。下次行車啟動生效，請先在 P 檔測試。

<!-- CARROT:AUTO:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:AUTO:SOURCE facts="2e02fc5941e8cce23b6b9148a5f99da2183491c6b40355f0a48406af260ab894" semantic="322fb359be8324cfbc1b552d091dcde012df67513ac293424baba3b46993c6f5" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 選擇
- **預設值:** 標準 (`0`)
- **範圍:** 標準 (`0`) ~ 搭載發送（EV6） (`1`)
- **步長:** `1`
- **選項:** `0` 標準, `1` 搭載發送（EV6）
- **選單:** 車輛與硬體 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdBlinkerKickMode -->

<!-- CARROT:MANUAL:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdBlinkerKickMode -->

<!-- CARROT:SETTING:END CanfdBlinkerKickMode -->
