<!-- CARROT:GENERATED schema="1" locale="en" group="STEER_FEEL" param="Ev6ServoLearning" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# EV6 servo learning

**Menu:** Driving \> Steering \> Steering Feel

---

<!-- CARROT:SETTING:BEGIN Ev6ServoLearning -->
<a id="Ev6ServoLearning"></a>

## EV6 servo learning

`Ev6ServoLearning`

Off by default. Learns the torque needed in curves below 88 km/h for low, medium and high speed. Each range needs 40 seconds of consistent curves. Applying changes at most 25%, by 1% per second. Paused while a custom maximum steering torque is set. See Steering learning progress for the status. Not road validated.

<!-- CARROT:AUTO:BEGIN Ev6ServoLearning -->
<!-- CARROT:AUTO:SOURCE facts="1c6ae85d72705ac7f29c04fe2e3802dfe8fcfde3c8788e7aa47b1e1368911159" semantic="dd1fc848d1fea7cd759e9a28b68503ccd1649d161b289b9266cf1a1e12498fb2" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Select
- **Default:** Off (`0`)
- **Range:** Off (`0`) ~ Learn and apply (`2`)
- **Step:** `1`
- **Options:** `0` Off, `1` Learn only, `2` Learn and apply
- **Menu:** Driving \> Steering \> Steering Feel
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END Ev6ServoLearning -->

<!-- CARROT:MANUAL:BEGIN Ev6ServoLearning -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END Ev6ServoLearning -->

<!-- CARROT:SETTING:END Ev6ServoLearning -->
