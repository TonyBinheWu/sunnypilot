<!-- CARROT:GENERATED schema="1" locale="en" group="VEH_CANFD" param="CanfdBlinkerKickMode" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Panda/SPAS send mode

**Menu:** Vehicle & Hardware \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdBlinkerKickMode -->
<a id="CanfdBlinkerKickMode"></a>

## Panda/SPAS send mode

`CanfdBlinkerKickMode`

Requires ECU acknowledgement and stock traffic to stop. Piggyback requires different firmware and inhibits output on this build.

<!-- CARROT:AUTO:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:AUTO:SOURCE facts="f16a0b6b857fb6535a4ad323c49c1454bdbe854e5452f13d5a66492068313cab" semantic="dac64e8717b6beee77b6c2621e583d653bc767bff352e8bf95ce5888f2776341" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Select
- **Default:** ECU acknowledgement required (`0`)
- **Range:** ECU acknowledgement required (`0`) ~ Piggyback unavailable (`1`)
- **Step:** `1`
- **Options:** `0` ECU acknowledgement required, `1` Piggyback unavailable
- **Menu:** Vehicle & Hardware \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdBlinkerKickMode -->

<!-- CARROT:MANUAL:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdBlinkerKickMode -->

<!-- CARROT:SETTING:END CanfdBlinkerKickMode -->
