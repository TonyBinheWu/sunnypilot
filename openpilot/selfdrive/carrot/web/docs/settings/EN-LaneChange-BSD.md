<!-- CARROT:GENERATED schema="1" locale="en" group="STEER_LANECHANGE" param="LaneChangeBsd" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# LaneChange BSD

**Menu:** Driving \> Steering \> Lane Change (Auto Turn)

---

<!-- CARROT:SETTING:BEGIN LaneChangeBsd -->
<a id="LaneChangeBsd"></a>

## LaneChange BSD

`LaneChangeBsd`

An active blind-spot warning on the requested side always holds entry. An enabled, supported corner radar must also confirm that side is clear. After the warning ends, -1 skips the BSD hold, 0 allows a same-direction steering-torque retry during the hold, and 1 waits until the hold clears.

<!-- CARROT:AUTO:BEGIN LaneChangeBsd -->
<!-- CARROT:AUTO:SOURCE facts="486e646969ef8402bba67170483cfd7274461dcaf04d4e69686808c3a75a10cf" semantic="20ce0fd44bb2044379d5384c8fd2309462fcf5e44a8ed1acd15c363e66e37a02" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Segmented choice
- **Default:** `0`
- **Range:** `-1` ~ `1`
- **Step:** `1`
- **Menu:** Driving \> Steering \> Lane Change (Auto Turn)
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END LaneChangeBsd -->

<!-- CARROT:MANUAL:BEGIN LaneChangeBsd -->
<!-- CARROT:REVIEW reviewed-for="20ce0fd44bb2044379d5384c8fd2309462fcf5e44a8ed1acd15c363e66e37a02" reviewed-at="2026-12-01T14:23:35+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### Behavior

A blind-spot warning on the requested side holds entry even when the driver applies steering torque. An enabled, supported corner radar must also show the nearby area on that side clear for 0.3 seconds on fresh scans. This setting controls the extra wait after the warning ends.

- `-1` — Skip the additional BSD hold.
- `0` — The driver can retry during the hold with steering torque toward the requested lane. Other entry checks still apply.
- `1` — Wait for the hold to clear before retrying, including with steering torque.
<!-- CARROT:SECTION:END BEHAVIOR -->

<!-- CARROT:SECTION:BEGIN USAGE -->
### Usage

Test where lane markings are clear and nearby traffic is absent, checking the wait, lane validation, and completion timing after signaling.
<!-- CARROT:SECTION:END USAGE -->

<!-- CARROT:SECTION:BEGIN REFERENCE -->
### Reference

BSD does not replace the driver's blind-spot and rear-traffic checks. See [Understanding Lane Changes](https://github.com/ajouatom/openpilot/blob/carrot-wip/docs/user/en/lane-change.md).
<!-- CARROT:SECTION:END REFERENCE -->
<!-- CARROT:MANUAL:END LaneChangeBsd -->

<!-- CARROT:SETTING:END LaneChangeBsd -->
