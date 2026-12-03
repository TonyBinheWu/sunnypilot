<!-- CARROT:GENERATED schema="1" locale="en" group="BUTTON_UNIT" param="CruiseResLongPressStep" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Cruise long-press speed step

**Menu:** Driving \> Buttons & Presets \> Speed Units

---

<!-- CARROT:SETTING:BEGIN CruiseResLongPressStep -->
<a id="CruiseResLongPressStep"></a>

## Cruise long-press speed step

`CruiseResLongPressStep`

When openpilot manages cruise, hold RES/+ or SET/− to raise or lower the displayed set speed by this step every 0.5 seconds. Factory cruise uses the vehicle’s own steps.

<!-- CARROT:AUTO:BEGIN CruiseResLongPressStep -->
<!-- CARROT:AUTO:SOURCE facts="3b5ea301406ffc6a0b8abc4da82a8a5f67c320b2a4aa0dc769d7b1ec51e4e073" semantic="43dccf451ea6b3e3fbc431885ff77f711c7c189380a552737261098a4fc1e925" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Number
- **Default:** `5km/h`
- **Range:** `1km/h` ~ `10km/h`
- **Step:** `1`
- **Display unit:** `km/h`
- **Menu:** Driving \> Buttons & Presets \> Speed Units
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CruiseResLongPressStep -->

<!-- CARROT:MANUAL:BEGIN CruiseResLongPressStep -->
<!-- CARROT:REVIEW reviewed-for="43dccf451ea6b3e3fbc431885ff77f711c7c189380a552737261098a4fc1e925" reviewed-at="2026-12-03T07:41:19+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### Behavior

With a 10 km/h step, hold RES/+ to go from 50 to 60 to 70 km/h. Hold SET/− to go from 70 to 60 to 50 km/h. The cruise ceiling updates while the button is held. Release it to stop adjusting.
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END CruiseResLongPressStep -->

<!-- CARROT:SETTING:END CruiseResLongPressStep -->
