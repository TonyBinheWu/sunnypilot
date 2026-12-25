<!-- CARROT:GENERATED schema="1" locale="zh-tw" group="VEH_CANFD" param="CanfdHdaFreeway" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 讓 EV6 提供原廠 HDA (1)

**選單:** 車輛與硬體 \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdHdaFreeway -->
<a id="CanfdHdaFreeway"></a>

## 讓 EV6 提供原廠 HDA (1)

`CanfdHdaFreeway`

僅限線束接在 ADAS ECU 端並由車機控速的 Kia EV6。啟用中告知原廠 ADAS ECU 正在高速公路，使其可提供 HDA。尚未實車驗證，不改變轉向與加減速指令。

<!-- CARROT:AUTO:BEGIN CanfdHdaFreeway -->
<!-- CARROT:AUTO:SOURCE facts="51579b63aafe2a63d0e8c59ff3153f6bb24b557693931556c9fa06f822a26a76" semantic="3d1bb458ebf1bb1651b564f202e32ead273256cd29e28e0faf55b5d28e2ba37c" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **型別:** 開關
- **預設值:** `1`
- **範圍:** `0` ~ `1`
- **選單:** 車輛與硬體 \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdHdaFreeway -->

<!-- CARROT:MANUAL:BEGIN CanfdHdaFreeway -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdHdaFreeway -->

<!-- CARROT:SETTING:END CanfdHdaFreeway -->
