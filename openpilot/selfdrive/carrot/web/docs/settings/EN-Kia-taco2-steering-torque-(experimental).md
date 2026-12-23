<!-- CARROT:GENERATED schema="1" locale="en" group="STEER_TORQUE_LIMIT" param="KiaTaco2Torque" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Kia taco2 steering torque (experimental)

**Menu:** Driving \> Steering \> Advanced Torque \> Steering Limits

---

<!-- CARROT:SETTING:BEGIN KiaTaco2Torque -->
<a id="KiaTaco2Torque"></a>

## Kia taco2 steering torque (experimental)

`KiaTaco2Torque`

Off by default. Restart while parked. For supported torque racks: CAN-FD Hyundai, Kia and Genesis, and classic CAN Kia. The CAN-FD limit is 384 up to 25 km/h and 330 from 40 km/h, with a smooth change in between. Classic CAN uses vehicle-specific limits. Steering may be stronger even at highway speeds. Existing safety checks remain active. No on-car validation yet.

<!-- CARROT:AUTO:BEGIN KiaTaco2Torque -->
<!-- CARROT:AUTO:SOURCE facts="137b7cc82fd391b282244f0f5cd6aa269629ce369449d9b975d18948a6dbf0d7" semantic="84dbfec3f7e0b453bb7e6385f1736141433e0e3476457d7c080361424eb48b49" review="needs_review" -->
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
