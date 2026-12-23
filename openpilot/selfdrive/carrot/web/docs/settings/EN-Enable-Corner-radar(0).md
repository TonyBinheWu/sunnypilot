<!-- CARROT:GENERATED schema="1" locale="en" group="VEH_RADAR" param="EnableCornerRadar" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Enable Corner radar(0)

**Menu:** Vehicle & Hardware \> Radar

---

<!-- CARROT:SETTING:BEGIN EnableCornerRadar -->
<a id="EnableCornerRadar"></a>

## Enable Corner radar(0)

`EnableCornerRadar`

1 enables corner tracks. 2 adds cut-in detection on supported cars. For display alone on Kia HDA II, leave this at 0 and enable nearby objects on the Kia cluster.

<!-- CARROT:AUTO:BEGIN EnableCornerRadar -->
<!-- CARROT:AUTO:SOURCE facts="4a6fead27414f7725301420f0e1b91ccf65718b4a15214fcea301763dd5d7a39" semantic="c4c461957c0a073c434bd9542fc050ee7d185f8263be02f94b8068faa033db12" review="needs_review" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Segmented choice
- **Default:** `0`
- **Range:** `0` ~ `2`
- **Step:** `1`
- **Menu:** Vehicle & Hardware \> Radar
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END EnableCornerRadar -->

<!-- CARROT:MANUAL:BEGIN EnableCornerRadar -->
<!-- CARROT:REVIEW reviewed-for="f3344cc43f62d863ecb64a7db5ee5dc1890061598ea1a111001723780943390c" reviewed-at="2026-07-24T16:44:29+09:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### Behavior

- `0` — Does not use corner radar.
- `1` — Uses supported corner-radar tracks.
- `2` — Uses corner-radar tracks and cut-in detection.
On HDA2 EV6, IONIQ 5 (including facelift and 5 N), and IONIQ 6 with compatible factory cluster messages and openpilot longitudinal control, either enabled setting can fill an empty left-front or right-front cluster position with a moving corner-radar track confirmed in the adjacent lane. Rear positions use factory observations. With factory cruise, the instrument cluster receives the factory display.

<!-- CARROT:SECTION:END BEHAVIOR -->

<!-- CARROT:SECTION:BEGIN USAGE -->
### Usage

On a supported radar configuration, change one item at a time and verify detection and tracking under the same lead and cut-in conditions.
<!-- CARROT:SECTION:END USAGE -->

<!-- CARROT:SECTION:BEGIN REFERENCE -->
### Reference

<!-- CARROT:NOTICE level="WARNING" -->
> [!WARNING]
> Physical radar presence alone does not prove support. Verify message reception and tracking on the same vehicle configuration.
<!-- CARROT:NOTICE:END -->

[Related user guide](https://github.com/ajouatom/openpilot/blob/carrot-wip/docs/user/en/radar.md)
<!-- CARROT:SECTION:END REFERENCE -->
<!-- CARROT:MANUAL:END EnableCornerRadar -->

<!-- CARROT:SETTING:END EnableCornerRadar -->
