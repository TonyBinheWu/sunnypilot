<!-- CARROT:GENERATED schema="1" locale="en" group="DAILY_DRIVING" param="FormosaCameraLimit" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Camera speed sign ceiling (experimental)

**Menu:** Driving \> Start & Auto \> Daily driving

---

<!-- CARROT:SETTING:BEGIN FormosaCameraLimit -->
<a id="FormosaCameraLimit"></a>

## Camera speed sign ceiling (experimental)

`FormosaCameraLimit`

1.0 only, next drive. Repeated C3X/C4 sign readings may lower the planned ceiling in km/h. Set cruise at or below the cap or disengage to clear. Misreads are possible. Closed-course testing only.

<!-- CARROT:AUTO:BEGIN FormosaCameraLimit -->
<!-- CARROT:AUTO:SOURCE facts="8a4d5a91b860f240f2f29f7a118908ef342088c49462a24cad4fc06e1def2307" semantic="df4fa25b34665119fca6d34d64e669f40d8de0968b541693ba9eb77cfcc46e75" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Toggle
- **Default:** `0`
- **Range:** `0` ~ `1`
- **Menu:** Driving \> Start & Auto \> Daily driving
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END FormosaCameraLimit -->

<!-- CARROT:MANUAL:BEGIN FormosaCameraLimit -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END FormosaCameraLimit -->

<!-- CARROT:SETTING:END FormosaCameraLimit -->
