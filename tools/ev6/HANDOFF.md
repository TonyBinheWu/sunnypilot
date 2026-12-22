# EV6 passive handoff audit

Run from the project root with one drive in segment order.

    python -m tools.ev6.export_handoff /path/to/rlog.zst > handoff.csv

The EV6 research process stores handoff_v2 under the existing EV6_XY_V1 envelope. Snapshots repeat events for two seconds so later transmit echoes can update earlier records. Export keeps one record per entry timestamp, side and corner ID. Times use the device monotonic clock in nanoseconds.

- prior_ms is the time since a five-sample run in the provisional side sector group 14–20 under same-side BCW within two seconds. range_m is the last estimated radial range in that run, not longitudinal position.
- echo_ms is the delay to a same-side near-front transmit echo within 500 ms and 1.5 m of the constant-speed prediction. It cannot verify the physical display.
- Empty values mean evidence was missing. A zero delay is valid. object_id belongs only to the corner entry. No shared rear identifier is assumed.

These are timing correlations. They do not establish continuous tracking. No cluster messages or vehicle control outputs are produced by this monitor.

The passive monitor also records id8 (experimental bits 44..51) alongside the original seven-bit object_id. Its short-motion branch accepts three increasing positions over at least 50 ms with a 0.15 m advance and a velocity consistency check. This branch is disabled in the normal display detector.

sweep contains [milliseconds relative to entry, sector index, raw range] for each complete group of sectors 14..48. sweep_ok is a continuity screen for the nearest return, not a vehicle classification or proof of a shared ID. A missing sweep means no eligible prior run. A false result includes gaps, short runs and jumps. A true result can still switch reflectors.

The independent pair_trace stores ten [sector, raw range] samples from complete cycles. Each minimum needs an adjacent sector within 75 raw units, both FLAG=2, code other than 13 and range 100..1000. Steps allow 0..7 sectors forward, at most 100 range units and at most 85 ms between cycles. Net advance must reach ten sectors. These are experimental thresholds.

pair_ms is window end minus same-side entry in ms (within ±250 ms). The latest pending window before entry takes priority, otherwise the first qualifying window after entry is used. pair_bcw means same-side BCW was active sometime in the two seconds ending at window end. A blank means no associated window. Overlapping windows may describe the same movement. Echo timing alone cannot confirm a visible cluster icon.

EV6_XY_V1.echo_1ea counts 32-byte 0x1EA transmit echoes on source 128 since monitor start or clock reset. total counts frames. lf72, rf96, lr160 and rr184 count nonzero three-bit fields at those little-endian offsets, including values other than 1. Rear bit locations agree with the Carrot companion DBC at opendbc 4c383ff. Their physical display effect has not been established. These cumulative counters include frames outside handoff events. Do not sum snapshots or interpret them as vehicle counts or display acknowledgements.

## Replaying the left scan zone

    python -m tools.ev6.left_review segment0/rlog.zst segment1/rlog.zst > comparisons.csv
    python -m tools.ev6.left_review --zones segment0/rlog.zst segment1/rlog.zst > zones.csv

Supply one drive in order. Both modes replay original CAN with the current tracker and V3 geometry, including logs without any research fields. The zone file records fresh BCW or follow samples before the C4 publication rate limit. Group by start, then compare observed and stable in time order. Ignore blank classifications when counting switches. The 250 ms switch delay and 250 ms sample expiry are independent.

The left C4 cue stays a dot until the first 250 ms rolling window with at least four distinct BCW or follow measurements spanning 180 ms or more. The ready flag stays true for the rest of that active track. Only fresh measurements advance acquisition. A held sample cannot promote itself. The switch timer runs in parallel. To replay C4, show the stable zone only when ready. The raw track state is preserved for analysis.

The comparisons file keeps one row per left front entry. The most recent track before entry must be younger than 250 ms and have already seen same-side BCW. Search back up to 600 ms within that track, starting no earlier than the first BCW observation. Use the latest scan with a quality-positive left front sample within 40 ms for the entry's front id8. Exclude front samples after entry. dt_ms is front time minus scan time. The rear scan has no matching ID.

- overlap marks a BCW or follow sample with front X above 0.2 m. This is only a timing match.
- dot_only marks a sample after BCW follow ended. Keep it separate from active comparisons.
- near_zero excludes front X at or below 0.2 m from differences. A small unsigned value cannot locate the origin.
- unpaired means no comparison qualified.

dx and dy are scan minus front in metres. dy_plus_091 tests adding 0.91 m to the left scan Y offline. None of these differences are corrections to live coordinates. They include differences in timing, reflection points and potentially object identity.

For comparisons, filter time_gate to pass. A pass requires overlap, a ready scan and at most 15 ms of absolute timestamp skew. The 15 ms bound is half a nominal 30 ms front sampling period. short_track and wide_skew retain raw values for inspection. Other statuses leave the field blank. This time filter does not establish target identity or calibrate the scan origin.
