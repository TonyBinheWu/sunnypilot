<!-- CARROT:GENERATED schema="1" locale="ko" group="DAILY_DRIVING" param="SunnyVisionCurve" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# 비전 커브 감속

**메뉴:** 주행 제어 \> 시작·오토 \> 일상 주행

---

<!-- CARROT:SETTING:BEGIN SunnyVisionCurve -->
<a id="SunnyVisionCurve"></a>

## 비전 커브 감속

`SunnyVisionCurve`

SCC-V. 기기 내장 소형 모델로 주행할 때 모델이 예측한 커브 전에 미리 감속합니다. 외장 GPU 모델에는 적용되지 않습니다. 다음 주행부터 적용됩니다.

<!-- CARROT:AUTO:BEGIN SunnyVisionCurve -->
<!-- CARROT:AUTO:SOURCE facts="5f7d89080e6d3f18b0d4eade48c682332b7c130e756b8c5e7cb6d958cef4c411" semantic="ad6c1089daa71cb62ccd95d188a2610cc776ceb298fb8f6453afe65e6e740deb" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **종류:** 토글
- **기본값:** `0`
- **범위:** `0` ~ `1`
- **메뉴:** 주행 제어 \> 시작·오토 \> 일상 주행
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END SunnyVisionCurve -->

<!-- CARROT:MANUAL:BEGIN SunnyVisionCurve -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END SunnyVisionCurve -->

<!-- CARROT:SETTING:END SunnyVisionCurve -->
