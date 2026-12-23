<!-- CARROT:GENERATED schema="1" locale="en" group="STEER_FEEL" param="Ev6AngleServo" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 angle servo

**Menu:** Driving \> Steering \> Steering Feel

---

<!-- CARROT:SETTING:BEGIN Ev6AngleServo -->
<a id="Ev6AngleServo"></a>

## EV6 angle servo

`Ev6AngleServo`

Off by default. Change with the ignition off; applies at the next start. Only for the EV6 with CAN-FD HDA II, camera SCC and torque steering. Start with up to 85 km/h. Above the chosen speed the original torque controller takes over. Low-speed demand follow or custom steering torque keep it inactive. Above 85 km/h it is tuned mostly in simulation. Not road validated.

<!-- CARROT:AUTO:BEGIN Ev6AngleServo -->
<!-- CARROT:AUTO:SOURCE facts="3e24851a5b79b091e2abe2ee16e7cdc649668e4091f9bcea45fd29b612aa7d40" semantic="b21fe9eccbb169a7090e49ff7a16e364f03db90ad363b5f673c456acd34fceda" review="needs_review" -->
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
