<!-- CARROT:GENERATED schema="1" locale="en" group="DAILY_DRIVING" param="SunnyCruisePlanner" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Cruise speed planner

**Menu:** Driving \> Start & Auto \> Daily driving

---

<!-- CARROT:SETTING:BEGIN SunnyCruisePlanner -->
<a id="SunnyCruisePlanner"></a>

## Cruise speed planner

`SunnyCruisePlanner`

Next drive with openpilot longitudinal control. 0 keeps the existing planner, 1 uses vehicle sensors, 2 uses camera leads. 3 compares the model, lead planner and cruise ceiling every frame without DEC.

<!-- CARROT:AUTO:BEGIN SunnyCruisePlanner -->
<!-- CARROT:AUTO:SOURCE facts="251a8b9da8be3208e5b16de9edfe532d60a34828d2dd2cb8ed508445ece07951" semantic="a23d3b0d601325dbc20b25deeadfd5cf53b0eaecd5daf2d4fd29c380d5beaedd" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Select
- **Default:** Current planner (`0`)
- **Range:** Current planner (`0`) ~ FormosaPilot 1.0 · Autospeed (`3`)
- **Step:** `1`
- **Options:** `0` Current planner, `1` sunnypilot · vehicle sensors, `2` sunnypilot · camera leads, `3` FormosaPilot 1.0 · Autospeed
- **Menu:** Driving \> Start & Auto \> Daily driving
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END SunnyCruisePlanner -->

<!-- CARROT:MANUAL:BEGIN SunnyCruisePlanner -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END SunnyCruisePlanner -->

<!-- CARROT:SETTING:END SunnyCruisePlanner -->
