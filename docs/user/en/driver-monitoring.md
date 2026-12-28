# Driver monitoring

On a clear highway, DEC can return to the set speed while assistance is engaged. A level-three driver-monitoring alert or a transition to soft disable requests deceleration even when no lead vehicle is present. Open **Vehicle details → Driving plan** to see the speed constraint and check the active alert on the driving screen.

Parked Carrot Vision viewers request only the road camera and dedicated video encoder. This does not enable driver-monitoring models, driving controls or driving recording, or change the normal onroad startup conditions. Camera-core power saving is deferred while a valid viewer request exists, without changing battery shutdown rules.

The Park-only forced-offroad switch follows the existing offroad process lifecycle: normal driving monitoring/control processes stop only after a fresh Park/standstill and disengaged-assistance check. The read-only vehicle observer retains current gear/speed information, and leaving Park or losing that information cancels the mode. Manager restarts vehicle initialization before normal onroad processing resumes. The switch does not change monitoring enablement, alert thresholds or lockout policy, and independent driver-camera preview retains its existing offroad conditions. See [Force offroad](settings.md#force-offroad-park-only).

`DriverMonitoringEnabled` defaults to ON and saves your choice across drives and restarts. While monitoring is enabled, `DriverMonitoringMode` defaults to `0: Standard`; select `1: Experimental` separately. Mode changes apply live at roughly half-second intervals without rebooting. Switching preserves accumulated monitoring time, warning counts and lockout, and ends the previous interaction grace and forward-attention streak. Old `DisableDM` values do not opt into experimental monitoring.

> [!CAUTION]
> Leave driver monitoring ON. Turning it off removes driver-monitoring alerts, force deceleration, and lockout, and may violate applicable laws or driving requirements depending on where and how the vehicle is used. Experimental mode may also violate applicable law; use it only for experiments in a controlled test environment. The times below are implementation choices, not statutory allowances or certification. Even mode 0 uses different timing from stock comma when camera monitoring is unavailable.

## Enabling and disabling monitoring

`DriverMonitoringEnabled` is on by default and appears only through Carrot Web setting search. Search for `DriverMonitoringEnabled` to find it. The OFF option is intended for an absent or failed DM camera; leaving the default ON unchanged is recommended. With monitoring on, an unavailable camera automatically uses interaction monitoring. Turning the setting off stops use of the driver-monitoring model and policy during normal driving, including interaction monitoring, driver-monitoring alerts, monitoring-triggered force deceleration, and lockout. Driver View may still run the model solely for face preview, while alert, deceleration, and lockout enforcement remains neutral. It does not change the selected `DriverMonitoringMode` or the independent `CarrotVisionEnabled` road-video setting.

File backups, QR backups, restores and setting profiles do not transfer `DriverMonitoringEnabled`. Restoring settings from another device therefore cannot turn monitoring off; a persistent OFF must be selected directly on the current device.

Regardless of gear or speed, including at standstill, three presses of the physical vehicle CANCEL button within three seconds turn driver monitoring off. Gear and speed changes do not reset the count. Each count requires a new press after release. A held button, repeated CAN packets, Bluetooth remote CANCEL, and a vehicle echo of an automatic control CANCEL request do not count. Any received non-CANCEL vehicle-button event, whether a press or release, resets the sequence. Invalid or stale vehicle state, an input-stream gap, or allowing three seconds to pass from the first CANCEL also resets it. On stock-ACC configurations, an automatic speed-button echo may conservatively reset progress because it cannot be distinguished from intervening physical input.

Echo filtering uses a short correlation window immediately after an automatic cancellation request and briefly suppresses its paired release. Hyundai/Kia/Genesis openpilot longitudinal control bypasses this filter because its internal cancellation level can stay high even though that path does not transmit a CANCEL button; the internal level therefore cannot hide the first physical press. On stock longitudinal control and other filtered paths, a physical CANCEL press interleaved with an actual echo may still be ignored, or the following press may need one extra release and press; this favors avoiding an unintended DM shutdown.

The three-CANCEL gesture turns monitoring off only for the current ignition session and does not change the saved `DriverMonitoringEnabled` setting. The next ignition-on or manager/device restart clears only this temporary off state. Monitoring resumes under the saved `DriverMonitoringMode` if `DriverMonitoringEnabled` is ON. If you turned it OFF in Carrot Web, it remains OFF across drives and restarts until you manually turn that setting back ON.

## Four operating cases

| Camera and mode | Alert timing | Interaction and forward attention |
|---|---|---|
| Available · 0 | Stock comma: vision 5 / 8 / 13 seconds | Stock recovery and reset conditions |
| Available · 1 | 10 / 16 / 26 seconds; 20 / 32 / 52 with empty-road conditions | Fresh input resets and starts 45/90-second grace; two seconds of confident forward attention resets |
| Unavailable · 0 | 15 / 30 / 45 seconds | Fresh eligible input resets |
| Unavailable · 1 | 15 / 30 / 45 seconds; 30 / 60 / 90 with empty-road conditions | Fresh eligible input resets |

Times start from full attention and assume uninterrupted distraction or no response. Do not add the three numbers together. Stock low-speed exemptions below approximately 10 km/h, detection filtering and previous attention debt affect actual warning times. Terminal alerts and lockout are excluded from the resets described below.

Experimental timing and interaction grace below apply outside the 20-second standard hold triggered by traffic appearance.

## When camera monitoring is available

Mode 0 retains comma face, head-pose, eye-closure, sleep and phone detection, input handling and warnings. Normal forward attention recovers monitoring, so lack of interaction alone does not cause periodic vision warnings. Added vehicle/BT buttons do not reset this mode.

Mode 1 uses twice the stock camera warning times, or four times with empty-road conditions, and widens head-pose tolerance by 20%. Eye-closure and sleep detection probability thresholds remain unchanged; the phone threshold is relaxed to 0.98. Warning times for these detections are also extended. Additional head-pose tolerance is not applied during orange or terminal alerts.

Fresh eligible driver or BT input resets monitoring before the terminal stage, including orange alerts. It then **defers camera warnings for 45 seconds, or 90 seconds with empty-road conditions**. The camera warning clock starts after this grace expires. If distraction persists immediately after input and conditions stay constant, the first warning can occur around 45+10=55 seconds later, or 90+20=110 seconds on an empty road. Terminal timing can likewise extend to approximately 71 or 142 seconds.

> [!WARNING]
> This grace also delays sleep, eye-closure and phone warnings. An interaction does not prove wakefulness or forward attention. Camera detections continue during grace, but its warning clock does not accumulate.

A forward-attention evidence score of at least 0.9 for two seconds resets monitoring. It combines face/eye confidence, head pose, eye closure, sleep, phone and sunglasses signals; it is not a calibrated wakefulness probability. This reset does not start another interaction grace. The former two-second credit and 1.5x recovery bonus are no longer used.

Healthy camera data with a missing face or uncertain model can still select the stock internal interaction fallback. Mode 0 retains stock timing; mode 1 uses the same interaction timing as unavailable-camera mode 1: 15/30/45 or 30/60/90 seconds.

## When camera monitoring is unavailable

Missing hardware, faults, malformed output or interrupted data automatically select interaction monitoring. This does not identify the physical fault, and no installation setting is required. Two seconds of healthy camera data restore camera monitoring without resetting monitoring progress merely because its source changed.

Both modes start with 15/30/45-second interaction timing. Only mode 1 doubles this to 30/60/90 with empty-road conditions. Fresh eligible input before the terminal alert resets the entire allowance. For example, a BT press after 20 seconds without input restarts the first warning approximately 15 seconds later under base conditions.

Without a camera, forward attention, eye closure and sleep cannot be observed directly; forward-attention reset cannot apply. Startup preparation, camera absence or failure, and recovery automatically switch monitoring without a separate notice. Driver-unresponsive warnings and separate road-camera, vehicle-communication and monitoring-process fault handling remain active.

## Empty road and new traffic

The additional doubling requires enabled, supported Hyundai/Kia corner radar, healthy radar and road-model data, and ten seconds of stable straight-road conditions without moving traffic in the observed area. Lane confidence, steering angle, yaw rate, acceleration and turn indicators are checked. Missing or stale context cannot earn the bonus.

Moving observations must be within -10 to 150 m longitudinally and 6 m on either side of the path, with **absolute ground speed at least 2 m/s (about 7.2 km/h)**. Equal-speed lead traffic counts; stationary and slow observations are excluded. This does not prove that stopped vehicles or blind spots are absent. Even a single candidate immediately revokes the empty-road bonus; approximately 0.2 seconds of continuous confirmation starts the 20-second hold. This is not complete radar-noise rejection.

Only the transition from **no moving traffic to approximately 0.2 seconds of confirmed moving traffic starts 20 seconds of standard monitoring**. A healthy camera uses stock 5/8/13-second timing, detection and input handling; an unavailable camera uses 15/30/45-second interaction monitoring. Traffic presence alone does not force a warning while forward attention is normal.

Neither continued observation nor additional vehicles extend the hold. Experimental monitoring resumes after 20 seconds, but remaining traffic still prevents the empty-road bonus. All observations must disappear beyond the two-second retention of the last observation before a later moving appearance starts another hold.

Entry ends previous camera interaction grace and the forward-attention streak; BT, button and touch events cannot start experimental grace during the hold. Accumulated monitoring time, warnings and lockout remain; expiry cannot restore old grace or erase orange/terminal alerts. Invalid radar/road context uses standard criteria until healthy information returns.

## Eligible interactions

Hyundai/Kia/Genesis CAN-FD platforms process original `STEER_TOUCH_2AF` reception without a vehicle-name whitelist. Message layout, checksum, counter progression and freshness must pass validation; contact starts at the lowest reported level, `TOUCH_DETECT=1`. Small fluctuations in raw `TOUCH1/2`, or CAN address `0x2AF` alone, are not contact evidence.

Signals arriving after initial startup detection are also checked. Missing or invalid signals provide no touch credit. Physical touch behavior on other vehicles has not been validated; existing ADAS transmissions and torque-based steering detection are unchanged.

With camera monitoring unavailable, both modes reset the interaction timer while valid contact continues. Releasing the wheel or losing the signal for more than 0.25 seconds resumes the normal timer. With a healthy camera in mode 1, only a new contact after a valid release starts interaction grace; holding the wheel or reconnecting does not repeatedly renew it. Healthy-camera mode 0 remains stock. Touch does not prove forward attention or wakefulness and cannot clear terminal alerts or lockout.

New DM2 input handling recognizes the start of vehicle-reported pedal/steering input and new presses of supported cruise, gap and steering-assistance buttons. Held inputs, automatic speed changes and BT repeat events do not count again. Stock steering/gas handling remains unchanged in camera mode 0.

Vehicle speed buttons are excluded where stock ACC uses automatic speed-button injection because physical input cannot reliably be distinguished from an echo. Pedals, steering and BT remain available. Registered and enabled BT remotes count actual clicks or the first long-press event, even for an unmapped button. Connection keepalives, learning/test events and stale events do not count.

## Terminal warnings and web video

While driver monitoring is on, ordinary input, forward attention, and context changes alone cannot clear a terminal alert. Existing deceleration requests and lockout remain while driving. Turning monitoring off with the three-CANCEL sequence blocks the normal-driving model, alerts, monitoring-triggered force deceleration, and lockout together. The Driver View face-preview exception does not change this neutral enforcement state. This feature does not introduce guaranteed emergency stopping, and stock ACC cannot be assumed to execute equivalent deceleration.

**One continuous second of valid Park, standstill and disengaged status** resets accumulated warnings and the usage restriction. This exception to stock comma behavior applies in both modes with or without a camera. Engagement remains manual after parking, and monitoring continues.

The vehicle must report zero raw speed, standstill and Park together; only a tiny settling residue in filtered speed is allowed. Zero speed in Drive, Neutral or Reverse, engagement OFF/ON alone, stale or invalid signals, and driver-camera preview cannot release the restriction. Vehicles that do not report Park cannot use this release condition.

`CarrotVisionEnabled` independently controls web road video. Only the video function of old `DisableDM=2` is migrated once; monitoring starts in standard mode. Carrot Vision is unavailable while the USB cluster is enabled.

## Onroad DM display and warning sounds

C4 displays an 84×84 DM inset immediately to the right of the D gear indicator, clear of the right status strip. VISION information sits above it; C3/C3X retain their existing position below the clock.

The inset appears while engaged or with Always On DM enabled, and hides during displayed alerts. An unavailable camera shows a steering-wheel symbol; stale data shows a check state instead of retaining an old face image.

Warnings progress from a silent visual notice to the first audible warning and then the final audible warning. **The first sound has a 70% minimum gain; the final sound always uses 100%.** General/engagement volume settings and ambient-noise attenuation cannot reduce these levels.

This sound policy applies to modes 0 and 1 with camera or interaction monitoring. Navigation and other events sharing the same sound assets retain their existing volume; percentages describe software output gain, not measured speaker sound pressure.

## Confirmed stationary holds

SoftHold pauses driver assessment. The same pause applies during a fresh, confirmed signal stop or stop behind a stationary lead with active longitudinal control, standstill, raw and filtered speed below 0.1 m/s, and no accelerator input. A lead stop additionally requires a valid stationary lead within 40 m.

The camera continues running; accumulated warnings and lockout are not cleared. Departure, a green signal, lead movement, or stale/invalid inputs resumes assessment on the next update. Stopping alone does not qualify.


## FormosaLink live cameras

An authenticated owner viewing lease can start camerad offroad for wide-road or driver video. Driver-monitoring process conditions and driver-view Params retain existing behavior. This is continuous MJPEG (target 8 fps, up to 640x360, no audio), separate from the locally authorized parked-only Carrot web gateway. Physical C3X/C4 cameras and resource usage remain to be verified.

## Four-family steering and curve assist

`HkgPhase1Assist` changes steering target response and optional curve speed planning on supported Hyundai/Kia platforms. It does not change driver-monitoring modes, attention requirements, warning escalation or lockout. See [steering settings](settings.md) for its separate enable and vehicle-validation requirements.

## Lane-change notices and warning priority

The new lane-change progress card yields to existing onroad alerts, including driver-monitoring warnings. It does not acknowledge or clear attention warnings, change escalation or lockout, or imply the driver may stop watching the road. Confirmed completion only ends the current lane-change desire. Existing blind-spot blocked warnings remain even when a held lamp is waiting for another driver request. See [lane-change notices](lane-change.md#observed-completion-and-advance-notices).

## Driving views on C3X and C4

The pixel eyes page displays takeover alerts. If a red CAN error appears, take over steering and speed immediately. The system withdraws both requests when vehicle data becomes invalid, including with Always Lateral enabled. Once the warning clears, assistance requires a new accepted engagement.

All three driving views keep the driver monitor and takeover alerts on screen. The 3D model view labels road users from the road-facing camera. On C3X and C4, the device processes these images locally even when an external GPU runs the driving model.

With **lat2v (Nvidia)** selected, the driver-facing monitoring process continues to evaluate attention while the external GPU plans from the forward cameras. A hardware replay result or a radar observation does not establish driver readiness. Respond to driver-monitoring alerts and take over when the road or a narrow turn requires it.

On a C4 using Chinese, the caption translator starts once lat2v supplies stable trajectories. The display shows the explanation for the trajectory currently in use.

The optional FormosaPilot 1.0 speed sign reader uses the forward road camera. It does not use the driver camera or change attention alerts. Keep checking the applicable signs yourself.

## Collision warning behind a vehicle that stops hard

While openpilot controls the speed, it also compares what the car really does with what is needed. If a vehicle ahead stops hard and, after 0.8 seconds of reaction, more than 4 m/s² would be needed to avoid it, the full-screen **BRAKE!** alert with its sound appears. The camera has to see a vehicle where the radar reports one, so a radar echo alone does not raise it. When the brakes already follow the request, the warning can stay silent. It is no emergency brake and does not see every hazard: watch the road and brake yourself.
