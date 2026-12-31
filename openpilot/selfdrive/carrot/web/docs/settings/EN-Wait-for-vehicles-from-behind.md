<!-- CARROT:GENERATED schema="1" locale="en" group="STEER_LANECHANGE" param="LaneChangeRearGuard" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Wait for vehicles from behind

**Menu:** Driving \> Steering \> Lane Change (Auto Turn)

---

<!-- CARROT:SETTING:BEGIN LaneChangeRearGuard -->
<a id="LaneChangeRearGuard"></a>

## Wait for vehicles from behind

`LaneChangeRearGuard`

A lane change waits while the corner radars measure a vehicle in that lane that is too close behind or comes up fast. One that has started goes on. Checked on the EV6 with HDA2 only, other cars are not affected. The radars miss some vehicles, so look yourself.

<!-- CARROT:AUTO:BEGIN LaneChangeRearGuard -->
<!-- CARROT:AUTO:SOURCE facts="ea4433c5d7553bcff372d306a3bf2bca39f71b0c517342a5c23cb5c7aa5b2c5d" semantic="14b03a841a2c3fe21d7e1fe573d100d680b502420e3442c152ef07b41681c5db" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Toggle
- **Default:** `0`
- **Range:** `0` ~ `1`
- **Menu:** Driving \> Steering \> Lane Change (Auto Turn)
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END LaneChangeRearGuard -->

<!-- CARROT:MANUAL:BEGIN LaneChangeRearGuard -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END LaneChangeRearGuard -->

<!-- CARROT:SETTING:END LaneChangeRearGuard -->
