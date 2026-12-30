<!-- CARROT:GENERATED schema="1" locale="en" group="SYS_CAMERA" param="FormosaLinkSentry" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Parked guard

**Menu:** System \> Camera

---

<!-- CARROT:SETTING:BEGIN FormosaLinkSentry -->
<a id="FormosaLinkSentry"></a>

## Parked guard

`FormosaLinkSentry`

While parked with the ignition off, watch the wide and cabin cameras for movement close by and send ten seconds of pictures to your FormosaLink account with a notice. Needs FormosaLink pairing and lasting power such as comma power, and uses the car battery. Pauses at low voltage. The device still turns off after its parked shutdown time.

<!-- CARROT:AUTO:BEGIN FormosaLinkSentry -->
<!-- CARROT:AUTO:SOURCE facts="afa6a866199d4fe6ae4f20c95a344ed6688b3376a6ead5b66e3e804e14a8189a" semantic="3a7c2a6db9e7e6889bb68bb8fff3c5ce59ad8871867abbd9ad0a02587d5beaf1" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Select
- **Default:** 0 Off (`0`)
- **Range:** 0 Off (`0`) ~ 3 Sensitive (`3`)
- **Step:** `1`
- **Options:** `0` 0 Off, `1` 1 Very close only, `2` 2 Normal, `3` 3 Sensitive
- **Menu:** System \> Camera
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END FormosaLinkSentry -->

<!-- CARROT:MANUAL:BEGIN FormosaLinkSentry -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END FormosaLinkSentry -->

<!-- CARROT:SETTING:END FormosaLinkSentry -->
