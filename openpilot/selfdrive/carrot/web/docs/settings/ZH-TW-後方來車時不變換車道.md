<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="STEER_LANECHANGE" param="LaneChangeRearGuard" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 後方來車時不變換車道

**選單:** 駕駛控制 \> 轉向 \> 變道 (自動轉向)

---

<!-- CARROT:SETTING:BEGIN LaneChangeRearGuard -->
<a id="LaneChangeRearGuard"></a>

## 後方來車時不變換車道

`LaneChangeRearGuard`

角雷達量到目標車道後方的車太近或快速接近時，先不開始變換車道。已經開始的會繼續完成。只在有 HDA2 的 EV6 上驗證過，其他車款不受影響。雷達可能漏掉車輛，請自行確認。

<!-- CARROT:AUTO:BEGIN LaneChangeRearGuard -->
<!-- CARROT:AUTO:SOURCE facts="48dcb485f87d31920c4fde71e4034dc38d287a1f57521c93d52159ff0d026b21" semantic="14b03a841a2c3fe21d7e1fe573d100d680b502420e3442c152ef07b41681c5db" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 開關
- **預設值:** `0`
- **範圍:** `0` ~ `1`
- **選單:** 駕駛控制 \> 轉向 \> 變道 (自動轉向)
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END LaneChangeRearGuard -->

<!-- CARROT:MANUAL:BEGIN LaneChangeRearGuard -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END LaneChangeRearGuard -->

<!-- CARROT:SETTING:END LaneChangeRearGuard -->
