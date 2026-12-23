<!-- CARROT:GENERATED schema="1" locale="en" group="STEER_TORQUE_LIMIT" param="SteerSpeedBands" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# HKG speed-based steering torque

**Menu:** Driving \> Steering \> Advanced Torque \> Steering Limits

---

<!-- CARROT:SETTING:BEGIN SteerSpeedBands -->
<a id="SteerSpeedBands"></a>

## HKG speed-based steering torque

`SteerSpeedBands`

On by default. Change while parked; applies at the next start. For CAN-FD Hyundai, Kia and Genesis cars with torque steering. The torque limit is 384 up to 25 km/h and 330 from 40 km/h, with a smooth change in between. Off uses 270. Adjust the values per speed in the Advanced section of the management home. Turn it off if a steering fault appears. Panda safety checks stay the same. Not road validated.

<!-- CARROT:AUTO:BEGIN SteerSpeedBands -->
<!-- CARROT:AUTO:SOURCE facts="5bccd4895e54922e6bafa3c06419b5071d59b63807bccd29c28dda26c5a0d7bd" semantic="946562e73df82803c24cc24399254e9095a1470a9f0917fbd687d5c262fffd41" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Toggle
- **Default:** `1`
- **Range:** `0` ~ `1`
- **Menu:** Driving \> Steering \> Advanced Torque \> Steering Limits
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END SteerSpeedBands -->

<!-- CARROT:MANUAL:BEGIN SteerSpeedBands -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END SteerSpeedBands -->

<!-- CARROT:SETTING:END SteerSpeedBands -->
