<!-- CARROT:GENERATED schema="1" locale="en" group="STEER_FEEL" param="Ev6AngleServo" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 angle servo

**Menu:** Driving \> Steering \> Steering Feel

---

<!-- CARROT:SETTING:BEGIN Ev6AngleServo -->
<a id="Ev6AngleServo"></a>

## EV6 angle servo

`Ev6AngleServo`

Off by default. Change with the ignition off; applies at the next start. For Hyundai, Kia and Genesis cars with torque steering. The torque table was measured on an EV6. Other cars use values converted from their torque tune, wheelbase and steering ratio, up to 85 km/h only. Start with up to 85 km/h. Above the chosen speed the original torque controller takes over. Next to custom steering torque or low-speed demand follow it works up to 60 km/h, and from 75 km/h the present steering stays. Above 85 km/h it is tuned mostly in simulation. Not road validated.

<!-- CARROT:AUTO:BEGIN Ev6AngleServo -->
<!-- CARROT:AUTO:SOURCE facts="59891d7472cf3d9b1eabe3c8d9b655c94d38d4367fdf2284d94ecb4422b19ac1" semantic="d04252873a0bb2e64d5d5127974274e4fda747448ca87452baff14059c8b4a63" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Select
- **Default:** Off (`0`)
- **Range:** Off (`0`) ~ Up to 125 km/h (`2`)
- **Step:** `1`
- **Options:** `0` Off, `1` Up to 85 km/h, `2` Up to 125 km/h
- **Menu:** Driving \> Steering \> Steering Feel
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6AngleServo -->

<!-- CARROT:MANUAL:BEGIN Ev6AngleServo -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6AngleServo -->

<!-- CARROT:SETTING:END Ev6AngleServo -->
