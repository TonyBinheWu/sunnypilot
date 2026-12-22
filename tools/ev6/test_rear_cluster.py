import json
import unittest

from types import SimpleNamespace

from openpilot.system.manager.ev6_research.radar_interface import (
  CornerClusterSmoother, RearClusterSmoother, SideLaneTracker, bcw_flags_from_frame,
  nominal_cluster_points, parser_rear_cluster_points, read_display, read_rear_cluster,
  rear_cluster_points,
  rear_radar_track_points)


def track(state="bcw", x=-3.0, y=3.6, **extra):
  return dict(state=state, scan_x_est_m=x, scan_y_est_m=y, **extra)


class TestRearClusterPoints(unittest.TestCase):
  def test_bcw_and_follow_both_sides_calibrated(self):
    points = rear_cluster_points({"L": track("bcw", -3.0, 3.6), "R": track("follow", -5.0, -3.6)})
    self.assertEqual([(p.trackId, p.radarSource, p.dRel, p.yRel, p.measured) for p in points],
                     [(2000, "rearScan", -3.5, 4.1, True), (2001, "rearScan", -5.5, -4.1, True)])

  def test_front_handoff_and_deadband(self):
    # Side-front passes through for LF/RF; near the origin the rear slot holds.
    self.assertEqual(rear_cluster_points({"L": track(x=3.0)} )[0].dRel, 3.5)
    self.assertEqual(rear_cluster_points({"L": track(x=15.0)} )[0].dRel, 15.0)  # capped
    for x in (-0.2, 0.0, 0.2):
      self.assertEqual(rear_cluster_points({"L": track(x=x)})[0].dRel, -0.7, x)
    self.assertEqual(rear_cluster_points({"L": track(x=0.21)})[0].dRel, 0.71)

  def test_bcw_nominal_until_track_acquires(self):
    # Fresh BCW with no usable track: nominal entry far behind, both sides,
    # so the icon drives forward gradually instead of appearing alongside.
    points = rear_cluster_points({"L": track("dot"), "R": None}, {"L": True, "R": True})
    self.assertEqual([(p.trackId, p.dRel, p.yRel) for p in points],
                     [(2000, -9.0, 3.3), (2001, -9.0, -3.3)])
    # A usable track wins over the nominal point; stale BCW gives nothing.
    points = rear_cluster_points({"L": track(x=-1.75, y=2.76)}, {"L": True})
    self.assertEqual([(p.dRel, p.yRel) for p in points], [(-2.25, 3.26)])
    self.assertEqual(rear_cluster_points({}, {"L": False, "R": 1}), ())
    self.assertEqual(rear_cluster_points(None, {"L": True})[0].trackId, 2000)

  def test_dot_and_missing_never_fill_without_bcw(self):
    self.assertEqual(rear_cluster_points({"L": track("dot"), "R": None}), ())
    self.assertEqual(rear_cluster_points(None), ())
    self.assertEqual(rear_cluster_points({}), ())

  def test_over_lateral_track_clamped_not_nominal(self):
    # Second-lane track beyond the 6.3 m field limit: keep its real x and
    # clamp lateral to the edge instead of the fixed BCW nominal point.
    points = rear_cluster_points({"R": track(x=-1.25, y=-6.5)}, {"R": True})
    self.assertEqual([(p.dRel, p.yRel) for p in points], [(-1.75, -6.3)])
    point = rear_cluster_points({"L": track(x=3.0, y=9.0)})[0]
    self.assertEqual((point.dRel, point.yRel), (3.5, 6.3))

  def test_geometry_gates(self):
    for row in (track(x=15.1), track(x=-25.6), track(y=1.3), track(y=9.1),
                track(y=-3.6),  # left track with right-side lateral sign
                track(x=float("nan")), track(y=float("inf")), track(x="-3.0"), track(x=True),
                {"state": "bcw"}, "bcw"):
      self.assertEqual(rear_cluster_points({"L": row}), (), row)
    point = rear_cluster_points({"L": track(x=-25.5, y=6.3)})[0]
    self.assertEqual((point.dRel, point.yRel), (-25.5, 6.3))  # both clamped

  def test_left_scan_zone_not_required(self):
    # C4 left-zone readiness is a display gate; BCW state is the cluster gate.
    self.assertEqual(len(rear_cluster_points({"L": track(scan_zone={"ready": False})})), 1)

  def test_payload_round_trip_and_malformed(self):
    payload = json.dumps(dict(schema="EV6_XY_V1", rows=[], bcw_sides={"L": True, "R": False},
                              rear_tracks={"L": track(), "R": track("dot", -4.0, -3.6)})).encode()
    _, _, tracks = read_display(payload)
    self.assertEqual([p.trackId for p in rear_cluster_points(tracks)], [2000])
    self.assertEqual([p.trackId for p in read_rear_cluster(payload)], [2000])
    for bad in (b"", b"not json", b"{}", json.dumps(dict(schema="EV6_XY_V1", rows=[], rear_tracks=[])).encode()):
      _, _, tracks = read_display(bad)
      self.assertEqual(rear_cluster_points(tracks), ())
      self.assertEqual(read_rear_cluster(bad), ())


def point(track_id=2001, x=-2.0, y=-3.3, nominal=False):
  return SimpleNamespace(measured=True, trackId=track_id, radarSource="rearScan", dRel=x, yRel=y,
                         nominal=nominal)


class TestRearClusterSmoother(unittest.TestCase):
  def feed(self, smoother, xs, t0=0.0, track_id=2001, y=-3.3):
    return [smoother.update((point(track_id, x, y),), t0 + 0.04 * i)[0].dRel
            for i, x in enumerate(xs)]

  def test_boundary_jitter_no_flicker(self):
    # x jittering across the quadrant boundary never switches the slot.
    smoother = RearClusterSmoother()
    out = self.feed(smoother, [-1.5, -0.7, 0.71, -0.7, 0.8, -0.75, 0.71, -1.2])
    self.assertTrue(all(x < 0 for x in out), out)
    self.assertTrue(all(x <= -0.4 for x in out), out)  # outside opendbc deadband

  def test_switch_after_sustained_crossing(self):
    smoother = RearClusterSmoother()
    out = self.feed(smoother, [-2.0, -1.2, 1.2, 1.6, 2.0, 2.4, 2.8, 3.2])
    self.assertTrue(all(x < 0 for x in out[:6]), out)   # held rear while pending/blending
    self.assertGreater(out[6], 0)                        # switches once filtered x crosses
    self.assertTrue(all(b > a for a, b in zip(out[6:], out[7:])), out)

  def test_low_pass_convergence(self):
    smoother = RearClusterSmoother()
    out = self.feed(smoother, [-4.5, -3.5, -3.5, -3.5, -3.5, -3.5])
    self.assertEqual(out[0], -4.5)
    self.assertAlmostEqual(out[1], -4.05)                # capped correction step
    self.assertTrue(all(b > a for a, b in zip(out[1:], out[2:])), out)
    self.assertAlmostEqual(out[-1], -3.5, delta=0.05)

  def test_nominal_to_track_blends_not_snaps(self):
    # Nominal point -> acquired track: glide forward over ~0.5 s, no snap.
    smoother = RearClusterSmoother()
    for i in range(3):
      smoother.update((point(x=-4.5, nominal=True),), 0.04 * i)
    out = [smoother.update((point(x=-0.71),), 0.12 + 0.04 * i)[0].dRel for i in range(20)]
    steps = [b - a for a, b in zip(out, out[1:])]
    self.assertTrue(all(0 < s <= 0.6 for s in steps[:6]), out)  # continuous forward glide
    self.assertAlmostEqual(out[-1], -0.71, delta=0.12)  # alpha-beta steady-state offset

  def test_genuinely_new_track_jump_snaps(self):
    smoother = RearClusterSmoother()
    out = self.feed(smoother, [-12.0, 3.5])
    self.assertEqual(out[1], 3.5)

  def test_dropout_hold_and_expiry(self):
    smoother = RearClusterSmoother()
    smoother.update((point(x=-2.0),), 0.0)
    held = smoother.update((), 0.2)
    self.assertEqual([(p.trackId, p.dRel) for p in held], [(2001, -2.0)])
    self.assertEqual(smoother.update((), 0.31), ())
    # After expiry a returning point starts fresh (no stale quadrant hold).
    out = smoother.update((point(x=1.2),), 0.4)
    self.assertEqual(out[0].dRel, 1.2)

  def test_per_side_independence(self):
    smoother = RearClusterSmoother()
    smoother.update((point(2000, -2.0, 3.3), point(2001, -2.0, -3.3)), 0.0)
    # Right side crosses clearly; left side keeps jittering at the boundary.
    for i, (lx, rx) in enumerate([(0.71, 1.2), (-0.7, 1.6), (0.71, 2.0),
                                  (-0.7, 2.4), (0.71, 2.8), (-0.7, 3.2)]):
      out = smoother.update((point(2000, lx, 3.3), point(2001, rx, -3.3)), 0.04 * (i + 1))
    by_id = {p.trackId: p.dRel for p in out}
    self.assertLess(by_id[2000], 0)
    self.assertGreater(by_id[2001], 0)

  def test_velocity_estimation_and_extrapolation(self):
    # Vehicle closing at 2 m/s: vx estimate converges and output() between
    # payload frames advances monotonically (continuous forward motion).
    smoother = RearClusterSmoother()
    out = self.feed(smoother, [-4.5 + 0.08 * i for i in range(40)])
    self.assertTrue(all(b > a for a, b in zip(out, out[1:])), out)
    self.assertAlmostEqual(smoother._state[2001]["vx"], 2.0, delta=0.3)
    t_last = 0.04 * 39
    extrap = [smoother.output(t_last + 0.05 * i)[0].dRel for i in range(5)]
    self.assertTrue(all(b > a for a, b in zip(extrap, extrap[1:])), extrap)
    self.assertAlmostEqual(extrap[-1] - extrap[0], 2.0 * 0.2, delta=0.1)

  def test_nominal_point_drifts_forward_and_caps(self):
    smoother = RearClusterSmoother()
    out = [smoother.update((point(x=-9.0, nominal=True),), 0.04 * i)[0].dRel
           for i in range(200)]  # 8 s of BCW with no track
    self.assertTrue(all(b >= a for a, b in zip(out, out[1:])), out)
    self.assertGreater(out[25], -9.0)                    # driving in, not fixed
    # Accelerating entry: later steps are larger than early steps.
    self.assertGreater(out[100] - out[75], out[25] - out[0])
    self.assertAlmostEqual(out[-1], RearClusterSmoother.NOMINAL_CAP_X, delta=0.01)

  def test_nominal_entry_timing_matches_rlog_pass(self):
    # rlog_2: BCW on, adjacent-lane track acquired 5.14 s later at
    # calibrated x=-2.25. The nominal icon should be near the side by
    # then, having driven in from far behind the whole time.
    smoother = RearClusterSmoother()
    out = [smoother.update((point(x=-9.0, nominal=True),), 0.04 * i)[0].dRel
           for i in range(129)]  # ~5.14 s
    self.assertEqual(out[0], -9.0)
    self.assertTrue(all(b > a for a, b in zip(out, out[1:])), out)
    self.assertAlmostEqual(out[-1], -2.25, delta=0.75)

  def test_track_lost_to_nominal_keeps_position(self):
    # Track near the side, then BCW-only nominal measurements: the icon
    # must not snap back to the fixed nominal rear position.
    smoother = RearClusterSmoother()
    self.feed(smoother, [-2.5 + 0.08 * i for i in range(15)])
    out = [smoother.update((point(x=-4.5, nominal=True),), 0.6 + 0.04 * i)[0].dRel
           for i in range(10)]
    self.assertTrue(all(x > -2.0 for x in out), out)

  def test_far_front_track_lost_restarts_nominal(self):
    # Second-lane vehicle tracked well front, then BCW-only nominal: the
    # icon restarts at the nominal rear point instead of freezing front.
    smoother = RearClusterSmoother()
    self.feed(smoother, [6.0 + 0.08 * i for i in range(10)])
    out = smoother.update((point(x=-4.5, nominal=True),), 0.4)[0].dRel
    self.assertEqual(out, -4.5)

  def test_front_hold_extrapolates_then_expires(self):
    # Passing vehicle, measurements stop alongside: extrapolated hold
    # bridges up to 1.0 s toward corner takeover, then the icon drops.
    smoother = RearClusterSmoother()
    self.feed(smoother, [-2.5 + 0.08 * i for i in range(40)])  # ends x ~0.6, vx ~2
    t_last = 0.04 * 39
    held = smoother.output(t_last + 0.9)
    self.assertEqual(len(held), 1)
    self.assertGreater(held[0].dRel, 0.6)                # kept moving forward
    self.assertEqual(smoother.output(t_last + 1.05), ())

  def test_slow_rear_dropout_hold_stays_short(self):
    # Pacing vehicle behind (vx ~0): only the 0.3 s dropout hold applies.
    smoother = RearClusterSmoother()
    self.feed(smoother, [-4.5] * 10)
    self.assertEqual(len(smoother.output(0.36 + 0.25)), 1)
    self.assertEqual(smoother.output(0.36 + 0.35), ())

  def test_read_rear_cluster_with_smoother(self):
    smoother = RearClusterSmoother()
    payload = json.dumps(dict(schema="EV6_XY_V1", rows=[], bcw_sides={"R": True},
                              rear_tracks={"R": track("dot", -4.0, -3.6)})).encode()
    points = read_rear_cluster(payload, smoother, 0.0)
    self.assertEqual([(p.trackId, p.dRel, p.yRel) for p in points], [(2001, -9.0, -3.3)])
    # Malformed payload still returns () and does not raise; it also clears
    # the smoother so no stale nominal icon keeps drifting.
    self.assertEqual(read_rear_cluster(b"not json", smoother, 0.04), ())
    self.assertEqual(smoother.output(0.08), ())


def corner(track_id=2407, x=5.0, y=-3.3, vx=0.0, vy=0.0, source="corner180"):
  return SimpleNamespace(measured=True, trackId=track_id, radarSource=source,
                         dRel=x, yRel=y, vRel=vx, yvRel=vy)


class TestCornerClusterSmoother(unittest.TestCase):
  def test_overtaken_vehicle_slides_backward_through_quadrants(self):
    # Ego overtakes a right-side vehicle: relative vx=-3 m/s, measured XY
    # moves front -> side -> rear; output must glide backward continuously
    # and keep displaying in the rear quadrant, not vanish alongside.
    smoother = CornerClusterSmoother()
    out = []
    for i in range(100):  # 4 s at 25 Hz, x: 5 -> -7
      x = 5.0 - 0.12 * i
      pts = smoother.update((corner(x=x, vx=-3.0),), 0.04 * i)
      self.assertEqual(len(pts), 1)
      out.append(pts[0].dRel)
    self.assertTrue(all(b <= a for a, b in zip(out, out[1:])), out)
    self.assertGreater(out[0], 0)
    self.assertLess(out[-1], -5.0)                       # rear quadrant, still shown
    steps = [abs(b - a) for a, b in zip(out, out[1:])]
    # Only the front/rear slot mirror at the ego centre steps ~0.7 m;
    # every other frame glides by the relative-motion increment.
    self.assertLess(max(steps), 0.8, out)
    self.assertLess(sorted(steps)[-2], 0.35, out)

  def test_passing_vehicle_slides_forward_continuously(self):
    smoother = CornerClusterSmoother()
    out = []
    for i in range(75):  # x: -6 -> 3 at vx=+3 m/s
      pts = smoother.update((corner(x=-6.0 + 0.12 * i, vx=3.0),), 0.04 * i)
      out.append(pts[0].dRel)
    self.assertTrue(all(b >= a for a, b in zip(out, out[1:])), out)
    self.assertLess(out[0], 0)
    self.assertGreater(out[-1], 0)
    # Extrapolation between measurement frames keeps gliding forward.
    extrap = [smoother.output(0.04 * 74 + 0.05 * i)[0].dRel for i in range(4)]
    self.assertTrue(all(b > a for a, b in zip(extrap, extrap[1:])), extrap)

  def test_gradual_appearance_near_ego(self):
    # First seen alongside moving forward: icon starts behind the measured
    # spot and drives into place instead of popping in beside ego.
    smoother = CornerClusterSmoother()
    first = smoother.update((corner(x=0.5, vx=2.0),), 0.0)[0]
    self.assertLess(first.dRel, -1.0)
    out = [smoother.update((corner(x=0.5 + 0.08 * i, vx=2.0),), 0.04 * i)[0].dRel
           for i in range(1, 40)]
    self.assertTrue(all(b >= a for a, b in zip(out, out[1:])), out)
    self.assertAlmostEqual(out[-1], 0.5 + 0.08 * 39, delta=0.6)
    # Overtaken vehicle first seen alongside: starts ahead, slides back.
    smoother = CornerClusterSmoother()
    first = smoother.update((corner(x=-0.5, vx=-2.0),), 0.0)[0]
    self.assertGreater(first.dRel, 1.0)
    # First seen far away: no offset, it is already entering gradually.
    smoother = CornerClusterSmoother()
    first = smoother.update((corner(x=20.0, vx=-2.0),), 0.0)[0]
    self.assertEqual(first.dRel, 20.0)

  def test_measurement_loss_extrapolates_then_expires(self):
    # Overtaken vehicle measurement drops alongside: extrapolated hold
    # keeps it sliding backward up to 1.0 s, then it expires.
    smoother = CornerClusterSmoother()
    for i in range(25):
      smoother.update((corner(x=3.0 - 0.12 * i, vx=-3.0),), 0.04 * i)
    t_last = 0.04 * 24
    held = smoother.output(t_last + 0.8)
    self.assertEqual(len(held), 1)
    self.assertLess(held[0].dRel, 0)                     # slid into rear quadrant
    self.assertEqual(smoother.output(t_last + 1.05), ())
    # Slow pacing vehicle: only the short hold applies.
    smoother = CornerClusterSmoother()
    smoother.update((corner(x=5.0, vx=0.0),), 0.0)
    self.assertEqual(len(smoother.output(0.25)), 1)
    self.assertEqual(smoother.output(0.35), ())

  def test_velocity_from_vrel_and_xy_derivative(self):
    # vRel carried on the point seeds vx immediately.
    smoother = CornerClusterSmoother()
    smoother.update((corner(x=10.0, vx=-4.0),), 0.0)
    self.assertAlmostEqual(smoother._state[("corner180", 2407)]["vx"], -4.0)
    # Without vRel, vx is derived from XY progression.
    smoother = CornerClusterSmoother()
    for i in range(40):
      p = corner(x=8.0 - 0.08 * i, vx=0.0)
      del p.vRel
      smoother.update((p,), 0.04 * i)
    self.assertAlmostEqual(smoother._state[("corner180", 2407)]["vx"], -2.0, delta=0.4)

  def test_malformed_and_gated_points_ignored(self):
    smoother = CornerClusterSmoother()
    bad = [corner(track_id=999),                         # trackId gate
           corner(y=-1.0),                               # lateral gate
           corner(x=float("nan")),
           corner(source="frontRadar"),
           SimpleNamespace(measured=True, trackId=2407, radarSource="corner180"),
           None, "junk"]
    self.assertEqual(smoother.update(bad, 0.0), ())
    self.assertEqual(smoother.update(None, 0.0), ())
    # A valid point afterwards still works; clear() drops all state.
    self.assertEqual(len(smoother.update((corner(),), 0.04)), 1)
    smoother.clear()
    self.assertEqual(smoother.output(0.08), ())

  def test_per_object_independence(self):
    # Left overtaken vehicle slides back while right passing vehicle
    # slides forward; neither disturbs the other.
    smoother = CornerClusterSmoother()
    for i in range(75):
      pts = smoother.update((corner(2401, 4.0 - 0.08 * i, 3.3, -2.0),
                             corner(2402, -4.0 + 0.08 * i, -3.3, 2.0)), 0.04 * i)
    by_id = {p.trackId: p.dRel for p in pts}
    self.assertLess(by_id[2401], 0)
    self.assertGreater(by_id[2402], 0)


class TestRearRadarTrackPoints(unittest.TestCase):
  def test_nominal_excluded_track_included_with_vrel(self):
    # BCW nominal point is cluster display fiction: never published as a
    # radar track. A real scan track is, carrying estimated vRel.
    smoother = RearClusterSmoother()
    nominal = rear_cluster_points({}, {"L": True})
    smoother.update(nominal, 0.0)
    self.assertEqual(rear_radar_track_points(smoother.output(0.0)), ())
    for i in range(1, 30):
      pts = smoother.update(rear_cluster_points({"L": track(x=-4.0 + 0.08 * i)}), 0.04 * i)
    published = rear_radar_track_points(pts)
    self.assertEqual(len(published), 1)
    self.assertEqual((published[0].trackId, published[0].radarSource), (2000, "rearScan"))
    self.assertGreater(published[0].vRel, 0.5)  # closing from behind
    self.assertLess(published[0].dRel, 0)

  def test_malformed_filtered(self):
    bad = [SimpleNamespace(nominal=False, dRel=float("nan"), yRel=3.0, vRel=1.0),
           SimpleNamespace(nominal=True, dRel=-4.0, yRel=3.0, vRel=1.0)]
    self.assertEqual(rear_radar_track_points(bad), ())
    self.assertEqual(rear_radar_track_points(None), ())



def rear_pt(x, y=-3.3, vx=0.0, nominal=False, track_id=2001):
  return SimpleNamespace(measured=True, trackId=track_id, radarSource="rearScan",
                         dRel=x, yRel=y, vRel=vx, yvRel=0.0, nominal=nominal)


class TestSideLaneTracker(unittest.TestCase):
  def run_seq(self, tracker, frames, dt=0.04):
    """frames: list of (rear_tuple, corner_tuple); returns last outputs."""
    out = None
    for i, (rear, corners) in enumerate(frames):
      out = tracker.update(rear, corners, dt * i)
    return out

  def test_passing_vehicle_state_progression(self):
    # Right vehicle approaches from behind, passes, pulls away front:
    # approaching -> passing -> leaving, one continuous fused track.
    tracker = SideLaneTracker()
    states = []
    xs = []
    for i in range(150):  # x: -10 -> +11.9 at vx=+3.65 m/s
      x = -10.0 + 0.146 * i
      cluster, radar, _ = tracker.update((rear_pt(x, vx=3.65),), (), 0.04 * i)
      self.assertEqual(len(cluster), 1)
      states.append(cluster[0].side_lane_state)
      xs.append(cluster[0].dRel)
    self.assertEqual(states[0], "approaching")
    self.assertIn("passing", states)
    self.assertEqual(states[-1], "leaving")
    order = [s for j, s in enumerate(states) if j == 0 or s != states[j - 1]]
    self.assertEqual(order, ["approaching", "passing", "leaving"], order)
    self.assertTrue(all(b >= a - 0.75 for a, b in zip(xs, xs[1:])), xs)  # slot mirror only
    snap = tracker.snapshot(0.04 * 149)["R"]
    self.assertEqual(snap["state"], "leaving")
    self.assertGreater(len(snap["history"]), 10)
    self.assertGreater(snap["prediction"][1][0], snap["x"])  # heading front

  def test_overtaken_vehicle_falling_behind(self):
    # Corner-only right vehicle ego overtakes: alongside -> falling_behind,
    # slides into rear quadrant as one track, never injected to radarTracks
    # (corner object already there).
    tracker = SideLaneTracker()
    states = []
    for i in range(145):  # x: 3 -> -14.3 at vx=-3 m/s
      x = 3.0 - 0.12 * i
      cluster, radar, consumed = tracker.update((), (corner(x=x, vx=-3.0),), 0.04 * i)
      self.assertEqual(len(cluster), 1)
      self.assertEqual(radar, ())
      self.assertEqual(len(consumed), 1)
      states.append(cluster[0].side_lane_state)
    self.assertIn("falling_behind", states)
    self.assertEqual(states[-1], "leaving")
    snap = tracker.snapshot(0.04 * 144)["R"]
    self.assertLess(snap["x"], -10)
    self.assertLess(snap["prediction"][1][0], snap["x"])  # heading rear

  def test_alongside_pacing_no_flap(self):
    tracker = SideLaneTracker()
    states = set()
    for i in range(75):  # pacing beside ego, vx jitter around 0
      vx = 0.4 if i % 2 else -0.4
      cluster, _, _ = tracker.update((rear_pt(0.8, vx=vx),), (), 0.04 * i)
      states.add(cluster[0].side_lane_state)
    self.assertEqual(states, {"alongside"})

  def test_fusion_same_vehicle_single_point(self):
    # Scan + corner see the same right vehicle near each other: one fused
    # cluster point, corner consumed, fused point published to radarTracks.
    tracker = SideLaneTracker()
    for i in range(30):
      x = -3.0 + 0.08 * i
      c = corner(x=x + 0.6, y=-3.1, vx=2.0)
      cluster, radar, consumed = tracker.update((rear_pt(x, vx=2.0),), (c,), 0.04 * i)
    self.assertEqual(len(cluster), 1)
    self.assertEqual(cluster[0].trackId, 2001)
    self.assertEqual(len(radar), 1)
    self.assertEqual(consumed, {id(c)})
    snap = tracker.snapshot(0.04 * 29)["R"]
    self.assertEqual(snap["sources"], ["corner180", "rearScan"])
    self.assertEqual(snap["quality"], 1.0)
    # Fused x sits between scan and corner measurements.
    self.assertTrue(-3.0 + 0.08 * 29 - 0.3 <= cluster[0].dRel <= -3.0 + 0.08 * 29 + 0.9)

  def test_separate_vehicles_not_fused(self):
    # Corner object far from the scan vehicle (different car ahead):
    # not absorbed; side track follows the scan vehicle.
    tracker = SideLaneTracker()
    c = corner(x=12.0, y=-3.3, vx=0.0)
    cluster, radar, consumed = tracker.update((rear_pt(-4.0, vx=2.0),), (c,), 0.0)
    self.assertEqual(consumed, set())
    self.assertEqual(len(cluster), 1)
    self.assertLess(cluster[0].dRel, 0)
    self.assertEqual(len(radar), 1)

  def test_nominal_display_only_never_radar(self):
    tracker = SideLaneTracker()
    for i in range(25):  # nominal entry driving in from -9 m
      cluster, radar, _ = tracker.update(
        (rear_pt(-9.0 + 0.1 * i, vx=1.0, nominal=True),), (), 0.04 * i)
      self.assertEqual(len(cluster), 1)
      self.assertEqual(radar, ())
    snap = tracker.snapshot(0.04 * 24)["R"]
    self.assertTrue(snap["nominal"])
    self.assertEqual(snap["quality"], 0.0)
    self.assertEqual(snap["state"], "approaching")

  def test_expiry_and_history_bounds(self):
    tracker = SideLaneTracker()
    for i in range(100):  # pacing rear vehicle, vx ~0: short hold only
      tracker.update((rear_pt(-4.0, vx=0.0),), (), 0.04 * i)
    snap = tracker.snapshot(0.04 * 99)["R"]
    self.assertTrue(all(h[0] >= -3.01 for h in snap["history"]))
    cluster, radar, _ = tracker.update((), (), 0.04 * 99 + 0.2)
    self.assertEqual(len(cluster), 1)  # dropout hold
    cluster, radar, _ = tracker.update((), (), 0.04 * 99 + 0.35)
    self.assertEqual(cluster, ())
    self.assertEqual(tracker.snapshot(0.04 * 99 + 0.35)["R"], {"state": "none"})

  def test_both_sides_independent(self):
    tracker = SideLaneTracker()
    for i in range(60):
      left = rear_pt(-6.0 + 0.12 * i, y=3.3, vx=3.0, track_id=2000)   # passing left
      right = corner(x=4.0 - 0.12 * i, y=-3.3, vx=-3.0)               # overtaken right
      cluster, radar, _ = tracker.update((left,), (right,), 0.04 * i)
    by_id = {p.trackId: p for p in cluster}
    self.assertEqual(set(by_id), {2000, 2001})
    self.assertIn(by_id[2000].side_lane_state, ("approaching", "passing"))
    self.assertEqual(by_id[2001].side_lane_state, "falling_behind")
    self.assertEqual([p.trackId for p in radar], [2000])  # only scan side injected

  def test_malformed_ignored(self):
    tracker = SideLaneTracker()
    bad_rear = [None, "junk", rear_pt(float("nan")), rear_pt(-4.0, y=0.5)]
    bad_corner = [None, corner(y=-1.0), corner(source="frontRadar")]
    cluster, radar, consumed = tracker.update(bad_rear, bad_corner, 0.0)
    self.assertEqual((cluster, radar, consumed), ((), (), set()))
    cluster, _, _ = tracker.update((rear_pt(-4.0, vx=2.0),), (), 0.04)
    self.assertEqual(len(cluster), 1)
    tracker.clear()
    self.assertEqual(tracker.snapshot(0.08)["R"], {"state": "none"})



class TestParserRearClusterPoints(unittest.TestCase):
  """Native opendbc rear-scan parser points (radartrack staged switch)."""

  def pt(self, track_id=2001, x=-3.0, y=-3.6, source="corner430", measured=True):
    return SimpleNamespace(trackId=track_id, dRel=x, yRel=y, vRel=1.0,
                           radarSource=source, measured=measured)

  def test_parser_point_calibrated_like_payload(self):
    points = parser_rear_cluster_points([self.pt()])
    self.assertEqual([(p.trackId, p.dRel, p.yRel, p.nominal) for p in points],
                     [(2001, -3.5, -4.1, False)])

  def test_non_parser_points_ignored(self):
    self.assertEqual(parser_rear_cluster_points([
      self.pt(track_id=1500),                 # corner object id
      self.pt(source="corner180"),            # wrong source label
      self.pt(measured=False),
      self.pt(y=3.6),                         # wrong side sign for R
      self.pt(x=-30.0),                       # out of range
      None, object(),
    ]), ())

  def test_nominal_excludes_tracked_side(self):
    points = nominal_cluster_points({"L": True, "R": True}, exclude_track_ids={2001})
    self.assertEqual([(p.trackId, p.nominal) for p in points], [(2000, True)])
    self.assertLess(points[0].dRel, -8.0)  # gradual entry from far behind

  def test_bcw_flags_from_frame(self):
    dat = bytearray(24)
    dat[3] |= 2 << 6
    dat[4] |= 1
    self.assertEqual(bcw_flags_from_frame(0, 0x1BA, bytes(dat)), (True, True))
    self.assertEqual(bcw_flags_from_frame(0, 0x1BA, bytes(24)), (False, False))
    self.assertIsNone(bcw_flags_from_frame(1, 0x1BA, bytes(dat)))
    self.assertIsNone(bcw_flags_from_frame(0, 0x1BA, b"\x00"))


if __name__ == "__main__":
  unittest.main()
