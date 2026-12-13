<!-- CARROT:GENERATED schema="1" locale="en" group="STEER_FEEL" param="KiaTurnInAssist" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Kia low-speed turn response

**Menu:** Driving \> Steering \> Steering Feel

---

<!-- CARROT:SETTING:BEGIN KiaTurnInAssist -->
<a id="KiaTurnInAssist"></a>

## Kia low-speed turn response

`KiaTurnInAssist`

Off by default. On eligible Kia platforms, reduce steering filter lag between 5 and 30 km/h only during sustained model turns. Excludes lane plans, direct output, lat2v and speeds below the vehicle steering minimum. Does not change steering limits or longitudinal control. Not road validated.

<!-- CARROT:AUTO:BEGIN KiaTurnInAssist -->
<!-- CARROT:AUTO:SOURCE facts="60b2b8f4a7382d83df4a42477580cae1d098ae324c6e8897bd4dfc88dabadb60" semantic="495e1fce6f7aa4b5758dceee66364e4c5a59b474be54011825a6728159cf6691" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Toggle
- **Default:** `0`
- **Range:** `0` ~ `1`
- **Menu:** Driving \> Steering \> Steering Feel
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaTurnInAssist -->

<!-- CARROT:MANUAL:BEGIN KiaTurnInAssist -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END KiaTurnInAssist -->

<!-- CARROT:SETTING:END KiaTurnInAssist -->
