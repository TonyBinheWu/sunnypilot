<!-- CARROT:GENERATED schema="1" locale="en" group="VEH_HYUNDAI" param="HyundaiShowStockSigns" -->
<!-- CARROT:AUTHORING guide="https://github.com/ajouatom/openpilot/blob/carrot-wip/tools/docs/wiki_settings/AUTHORING_GUIDE.md" editable="CARROT:MANUAL only" -->
# Show OEM traffic signs and speed limits

**Menu:** Vehicle & Hardware \> Hyundai·Kia

---

<!-- CARROT:SETTING:BEGIN HyundaiShowStockSigns -->
<a id="HyundaiShowStockSigns"></a>

## Show OEM traffic signs and speed limits

`HyundaiShowStockSigns`

Show OEM signs and speed limits on supported ccNC clusters. On the metric Sorento 2024–25 without HDA II, the current navigation provider can fill an empty road speed limit.

<!-- CARROT:AUTO:BEGIN HyundaiShowStockSigns -->
<!-- CARROT:AUTO:SOURCE facts="dac684078a469120b5a1295898cc34fd65f215dd76d2b6c869370d4ad1d98bd0" semantic="8836bad5993f2073e25c31e2cfa419913dcdacf53d98da168be949daf11064c3" review="current" -->
<!-- CARROT:SECTION:BEGIN OVERVIEW -->
- **Type:** Toggle
- **Default:** `1`
- **Range:** `0` ~ `1`
- **Menu:** Vehicle & Hardware \> Hyundai·Kia
<!-- CARROT:SECTION:END OVERVIEW -->
<!-- CARROT:AUTO:END HyundaiShowStockSigns -->

<!-- CARROT:MANUAL:BEGIN HyundaiShowStockSigns -->
<!-- CARROT:REVIEW reviewed-for="8836bad5993f2073e25c31e2cfa419913dcdacf53d98da168be949daf11064c3" reviewed-at="2026-11-29T16:08:03+00:00" -->
<!-- CARROT:SECTION:BEGIN BEHAVIOR -->
### Behavior

Enable sign recognition in the vehicle settings to see factory signs. With camera SCC and openpilot longitudinal control on the Sorento 2024–25 without HDA II, an empty metric cluster speed-limit field can show the current navigation provider’s posted limit. Disabling this setting clears the sign, speed limit and supplementary plate.
<!-- CARROT:SECTION:END BEHAVIOR -->
<!-- CARROT:MANUAL:END HyundaiShowStockSigns -->

<!-- CARROT:SETTING:END HyundaiShowStockSigns -->
