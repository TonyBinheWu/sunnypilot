<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="VEH_CANFD" param="CanfdBlinkerKickMode" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Panda/SPAS 發送方式

**選單:** 車輛與硬體 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdBlinkerKickMode -->
<a id="CanfdBlinkerKickMode"></a>

## Panda/SPAS 發送方式

`CanfdBlinkerKickMode`

預設需 ECU 確認且原廠停止傳送。本版韌體尚未支援搭載發送，選用後會停止輸出。

<!-- CARROT:AUTO:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:AUTO:SOURCE facts="0655b0921375b7968eee6e2981afd08de24d8e1b7b58967c9204321a4c8f84af" semantic="dac64e8717b6beee77b6c2621e583d653bc767bff352e8bf95ce5888f2776341" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 選擇
- **預設值:** 需 ECU 回應 (`0`)
- **範圍:** 需 ECU 回應 (`0`) ~ 搭載發送（尚未支援） (`1`)
- **步長:** `1`
- **選項:** `0` 需 ECU 回應, `1` 搭載發送（尚未支援）
- **選單:** 車輛與硬體 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdBlinkerKickMode -->

<!-- CARROT:MANUAL:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdBlinkerKickMode -->

<!-- CARROT:SETTING:END CanfdBlinkerKickMode -->
