<!-- CARROT:GENERATED schema="1" locale="en" group="STEER_TORQUE_LIMIT" param="KiaTaco2Torque" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Kia taco2 steering torque (experimental)

**Menu:** Driving \> Steering \> Advanced Torque \> Steering Limits

---

<!-- CARROT:SETTING:BEGIN KiaTaco2Torque -->
<a id="KiaTaco2Torque"></a>

## Kia taco2 steering torque (experimental)

`KiaTaco2Torque`

Off by default. Restart while parked. Supported Kia torque racks use two CAN-FD scales split at 39.6 km/h or vehicle-specific classic CAN limits. Steering may be stronger even at highway speeds. Existing safety checks remain active. No on-car validation yet.

<!-- CARROT:AUTO:BEGIN KiaTaco2Torque -->
<!-- CARROT:AUTO:SOURCE facts="b9ed16fd25d9bc3fa8e7338c9c82b6bc7e101937005b9c586a6c03e694961464" semantic="2f001544ca3343139cecc02c92ffcac816107c8dd3ea4b8d3729eed3fbab76bf" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Toggle
- **Default:** `0`
- **Range:** `0` ~ `1`
- **Menu:** Driving \> Steering \> Advanced Torque \> Steering Limits
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaTaco2Torque -->

<!-- CARROT:MANUAL:BEGIN KiaTaco2Torque -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END KiaTaco2Torque -->

<!-- CARROT:SETTING:END KiaTaco2Torque -->
