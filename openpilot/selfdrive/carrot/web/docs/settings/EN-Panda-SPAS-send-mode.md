<!-- CARROT:GENERATED schema="1" locale="en" group="VEH_CANFD" param="CanfdBlinkerKickMode" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Panda/SPAS send mode

**Menu:** Vehicle & Hardware \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdBlinkerKickMode -->
<a id="CanfdBlinkerKickMode"></a>

## Panda/SPAS send mode

`CanfdBlinkerKickMode`

Standard asks the parking ECU to pause while signalling and restores it afterwards. Piggyback, Kia EV6 only, leaves it running and sends the signal right behind its messages. Takes effect at the next drive start. Test in P first.

<!-- CARROT:AUTO:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:AUTO:SOURCE facts="0559c5938d139cb466c6ab97513a0acbe12d79a33d5ada1eb6145785dc6edb66" semantic="322fb359be8324cfbc1b552d091dcde012df67513ac293424baba3b46993c6f5" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Select
- **Default:** Standard (`0`)
- **Range:** Standard (`0`) ~ Piggyback (EV6) (`1`)
- **Step:** `1`
- **Options:** `0` Standard, `1` Piggyback (EV6)
- **Menu:** Vehicle & Hardware \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdBlinkerKickMode -->

<!-- CARROT:MANUAL:BEGIN CanfdBlinkerKickMode -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdBlinkerKickMode -->

<!-- CARROT:SETTING:END CanfdBlinkerKickMode -->
