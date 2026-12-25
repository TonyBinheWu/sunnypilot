<!-- CARROT:GENERATED schema="1" locale="en" group="VEH_CANFD" param="CanfdHdaFreeway" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Let the EV6 offer stock HDA(1)

**Menu:** Vehicle & Hardware \> CANFD·HDA

---

<!-- CARROT:SETTING:BEGIN CanfdHdaFreeway -->
<a id="CanfdHdaFreeway"></a>

## Let the EV6 offer stock HDA(1)

`CanfdHdaFreeway`

Kia EV6 with the harness at the ADAS ECU and openpilot speed control. While engaged, the stock ADAS ECU is told it is on a freeway, so that it can offer HDA. Not verified on a car. Our steering and speed commands do not change.

<!-- CARROT:AUTO:BEGIN CanfdHdaFreeway -->
<!-- CARROT:AUTO:SOURCE facts="eb23a36c79095d316814033a2175e344dddde39396ee53ed6f8b37aef6b1c657" semantic="3d1bb458ebf1bb1651b564f202e32ead273256cd29e28e0faf55b5d28e2ba37c" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Toggle
- **Default:** `1`
- **Range:** `0` ~ `1`
- **Menu:** Vehicle & Hardware \> CANFD·HDA
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END CanfdHdaFreeway -->

<!-- CARROT:MANUAL:BEGIN CanfdHdaFreeway -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END CanfdHdaFreeway -->

<!-- CARROT:SETTING:END CanfdHdaFreeway -->
