<!-- CARROT:GENERATED schema="1" locale="en" group="DAILY_DRIVING" param="RoadEdgeLaneChange" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# No lane change towards a road edge

**Menu:** Driving \> Start & Auto \> Daily driving

---

<!-- CARROT:SETTING:BEGIN RoadEdgeLaneChange -->
<a id="RoadEdgeLaneChange"></a>

## No lane change towards a road edge

`RoadEdgeLaneChange`

With the small model on the device, a lane change does not start while it clearly sees a road edge instead of a lane on that side for a second. Large models judge by themselves. Applies on the next drive.

<!-- CARROT:AUTO:BEGIN RoadEdgeLaneChange -->
<!-- CARROT:AUTO:SOURCE facts="6eae6d25b8ac12a18015f2ec4ab453e02cf69aae057855115d363a99d54c4072" semantic="0c3726a0835d83734784802368e57e59b779b2d43aab920f9df88968f6439a99" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Toggle
- **Default:** `1`
- **Range:** `0` ~ `1`
- **Menu:** Driving \> Start & Auto \> Daily driving
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END RoadEdgeLaneChange -->

<!-- CARROT:MANUAL:BEGIN RoadEdgeLaneChange -->
<!-- CARROT:REVIEW reviewed-for="" -->
<!-- CARROT:MANUAL:END RoadEdgeLaneChange -->

<!-- CARROT:SETTING:END RoadEdgeLaneChange -->
