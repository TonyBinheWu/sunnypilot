<!-- CARROT:GENERATED schema="1" locale="en" group="VEH_HYUNDAI" param="KiaClusterSceneObjects" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Show nearby objects on the Kia cluster

**Menu:** Vehicle & Hardware \> Hyundai·Kia

---

<!-- CARROT:SETTING:BEGIN KiaClusterSceneObjects -->
<a id="KiaClusterSceneObjects"></a>

## Show nearby objects on the Kia cluster

`KiaClusterSceneObjects`

Fill available positions on compatible Kia clusters with camera and radar observations. Applies on the next drive.

<!-- CARROT:AUTO:BEGIN KiaClusterSceneObjects -->
<!-- CARROT:AUTO:SOURCE facts="42a4fe5f5b8b184953d1099b3de67eecbfc90d174f8101a8595900384dba4c4a" semantic="b11b2d7a9e4b1d1a8c8cc226ade4763a22651b1e2e2e760c14c067f985d4f22c" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Toggle
- **Default:** `1`
- **Range:** `0` ~ `1`
- **Menu:** Vehicle & Hardware \> Hyundai·Kia
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END KiaClusterSceneObjects -->

<!-- CARROT:MANUAL:BEGIN KiaClusterSceneObjects -->
<!-- CARROT:REVIEW reviewed-for="b11b2d7a9e4b1d1a8c8cc226ade4763a22651b1e2e2e760c14c067f985d4f22c" reviewed-at="2026-12-07T12:51:56+08:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### Behavior

With supported Kia CAN-FD hardware and openpilot longitudinal control, fresh observations fill unused cluster positions. Factory objects retain priority. Disable the setting to remove these extra icons on the next drive.
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END KiaClusterSceneObjects -->

<!-- CARROT:SETTING:END KiaClusterSceneObjects -->
