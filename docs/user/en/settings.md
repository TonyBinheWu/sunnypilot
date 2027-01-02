# Understanding Settings

[한국어](../ko/settings.md)

Open **Downloaded models** in the device model selector or the web model manager to see each download's size. Park and confirm a model name to delete its local files. The list marks models used by this boot, the next boot or a fallback as reserved.

## C3X and C4 driving controls

C3X stays on the internal model. C4 defaults to internal until you confirm the rating on the **Chestnut 12V socket** tile in the eGPU menu. While parked with ignition off, read the label on the actual outlet. With the original direct 12 V cable, enter 120, 150 or 180 W and confirm. Enter 0 to turn off the profile. Do not guess the rating. Clear it before moving the device to another vehicle or using a converter.

The respective GPU limits are 74, 95 and 100 W. The USB path shows the host, any hubs, then the negotiated bridge speed. The bridge measures board input only. Stop and inspect the supply after a protection trip. Reboot only when parked after resolving the cause. Keep the internal primary for local-only operation.

**Steering wheel for parking** (`CanfdParkSteer`) is 0 for off and 1 for on. The default is off and changes take effect at the next drive start. Only for the Kia EV6 with the send mode set to Piggyback. So far it only allows the test in the cockpit at Settings → Device: with the car standing and the brake pressed in D or R, the wheel turns about 20 degrees to each side and back. The Panda limits it on its own to 5 km/h, 430 degrees and 150 degrees per second. The same switch allows a second test below it: in P, belt on and doors closed, the device asks the car for control for about one second as the car's own parking does, holds still, and shows which computers answered. Nothing moves and no gear is changed; the Panda blocks any gear, speed or pedal request.

**Roads in Taiwan** are six switches at the end of the driving style card, all off by default, for the cruise speed planners 1, 2 and 3. `SignalRules` stops before the line at red. At yellow it goes on without speeding up when the line is passed in time, else it stops. It needs the colour from the camera and the place from the map, and stays out of it when one is missing or red and green are lit together. Too late at red it does not brake hard, the driver has to. `JunctionClear` stops before a junction with traffic lights when the vehicle ahead stands and there is no room beyond it, and before every level crossing. `TunnelRules` keeps about 2.2 s in tunnels of more than a kilometre and passes nobody by itself there. `MotorcycleCare` lets a motorcycle in front of us at the light go first, starts at 15 km/h at most beside one, and keeps 0.3 s more behind one in town. `ExitQueue` (EV6, with `NavLaneChange`) joins the queue of the exit at its end and comes down to 80 km/h for it. They only slow down or keep more distance, and the gas pedal goes on. Not verified in a car yet. `BusFirst` slows gently behind a bus that stands ahead on the right and signals to the left, and waits about 8 s at most; above about 35 km/h it is mostly too late for that, then it drives on. `MotorcycleCare` also keeps to the middle of the lane below 42 km/h while a motorcycle is beside us, never towards the only side with one. With `AutoLaneChange` the inner lane is also given to somebody faster who comes up behind, when there is room on the right. While a lane change waits the screens tell why: too narrow with the metres, a vehicle that just left the blind spot, too slow, or that a nudge of the wheel is needed, and a ring shows how long a tap of the lever still waits.

**Locks and tailgate (EV6)** are on the vehicle page of the cockpit and below the indicator buttons of the Hyundai/Kia page. It shows the door locks, doors, tailgate and mirrors. `CanfdBodyControl` (default 0, off) adds keys to lock, unlock and move the tailgate. It is offered only when the body computer answered a read request at the start of the car, and works after the car was turned off and on. The keys work only parked in P with driving assistance off. Unlocking and the tailgate have to be held for a second and need the PIN for moving by phone. Not verified in a car yet.

**Body movement recording** is not a setting. It is below the indicator buttons of the Hyundai/Kia page and finds which signals follow the windows, mirrors, door locks and tailgate. It only listens. See [Dashcam and log sharing](dashcam-log-sharing.md).

**Driving style and lane changes** are on the card of that name and in the cockpit's Signals page, and can be changed at any time. `DrivingStyles` gives the four gap levels (`LongitudinalPersonality` 3 to 0) 2.0, 1.7, 1.45 and 1.25 s behind the vehicle ahead; off, they stay as before. It works with cruise speed planner 1, 2 or 3. `AutoLaneChange` (default off, Kia EV6 with rear corner radars) passes slow vehicles by itself on motorways only, from 60 km/h and from any lane: on the left first, else on the right, but not into an outer lane that may belong to an entry or an exit; and it leaves the inner lane again as soon as the lane on the right has room. `NavLaneChange` (default off, same cars) changes lanes in time for the route: 3 to 6 km before a motorway exit depending on the style, 1 to 2 km before a ramp onto one, 300 to 500 m before a turn in town, earlier by 1 km (200 m in town) for every further lane to cross; with a traffic light before it only as far as beside the outer lane at first. Where a ramp forks, as into the two directions of a motorway, it follows the lanes that the map tells. It also leaves a lane that ends, an acceleration lane or one that the road loses, without a route as well: it signals as soon as the map or the camera tells that the lane ends and changes over a dashed line. In a jam it goes a little slower than the vehicle beside it until a gap is there, at least 6 m ahead and 4.5 m behind, goes in from 8 km/h on, and back when the gap closes before it is over the line. It never pushes in. With only `Ev6NavSignal` on it signals and the driver steers. Both signal about 3 s before each change and need a white dashed line. They also work with driver monitoring switched off; while it is on they wait as long as it warns the driver. The brake, the accelerator, the wheel or the lever stops them. `Ev6NavSignal` (default off) signals about 100 m before a junction of the route and turns there, and before ramps, forks and exits (about 290 m at 80 km/h); off, the car does neither. In the driving view of the cockpit the button over the speed changes the style. Switching on one of the first two also sets `LaneLineCheck` to 3 and `LaneChangeRearGuard` to 1. `SignalUntilChanged` keeps the indicator button on until the lane change is done, 90 s at most. Not verified in a car yet.

**Look of our own car**: `vision_vehicle_wrap` (default empty, the car as it came) and `vision_vehicle_wraps` (the collection, 12 at most) belong to the wrap center of the cockpit, beside `vision_vehicle_model` and `vision_vehicle_color`. They only change pictures of the car. See [Carrot Web](carrot-web.md).

**Move by phone** (`PhoneCreep`, and `PhoneParkMove` for the way from P) is 0 for off and 1 for on. The page switches both with one confirmation; who had only `PhoneCreep` on is asked again. With the turn signal send mode "Piggyback (EV6)" a held button moves the car from P forward or back by the messages of its parking computer: the car shifts by itself, goes about 1 km/h for at most 10 m per press with the wheel held where it was, and ends in P. The driver sits in the seat with the belt on and the doors closed. Letting go, a lost connection or the brake stops it; the Panda stops the car and shifts to P by itself when the device is silent. Going back needs the parking sensors. This way has not worked in a car yet: it is locked for now, because the car's parking computer keeps sending in between and the car lets go. Without it, or when the car does not answer, going forward works within a cruise as follows. The default is off and changes take effect at the next drive start. Only for the Kia EV6 with openpilot longitudinal control, and only with the driver in the seat on closed ground. Unlock the page on the phone first, then shift to D, hold the brake and engage the cruise. While the button is held the car creeps at about 1.5 to 2 km/h, a little more downhill, for at most 10 m per press. Letting go, a lost connection, the brake, a door or the seat belt stops it. You steer. Nothing detects people or low objects ahead. Tested in simulation only.

**Panda/SPAS indicator output** (`CanfdBlinkerKick`) has two values, 0 for off and 1 for on. The default is off. Changes take effect at the next drive start. This setting requires supported camera SCC CAN-FD wiring and verified SPAS and stalk signals. The driver's stalk takes priority. The status card above these settings, also shown in the search results, tells whether the device can signal and what is missing. `CanfdBlinkerKickMode` chooses how the signal is sent. Standard asks the parking ECU to pause and restores it afterwards. Piggyback, Kia EV6 only, leaves the ECU running: the Panda sends the lamp request right behind each of its messages, only with a neutral stalk and healthy stock messages, and nothing but left or right. On another car the card offers to go back to Standard. Test both lamps in P after a change.

**Driving → Start & Auto → Daily driving → Cruise speed planner** takes effect on the next drive with openpilot longitudinal control. Use **0** for the existing planner, **1** for sunnypilot release-mici cruise with the vehicle's radar/vision lead estimates, or **2** for the same cruise planner with camera leads. The factory radar remains available for display in mode 2. Modes 1 and 2 plan the set speed and both leads together. In Experimental Mode, DEC selects cruise following on a clear road and blends in the camera model when a scene calls for slowing. With DEC off, Experimental Mode continuously considers model braking. A distant slower vehicle can still constrain speed. **Vehicle details → Driving plan** shows the active profile, mode and speed constraint.

In **Settings → Toggles → Enable openpilot**, turning assistance off asks for confirmation. On C4, slide to confirm or tap **Back** to keep it enabled. On C3X and in the cockpit, select **Turn off openpilot** or **Cancel**. Turning it on takes one tap and makes assistance available for the next drive.

Under **Driving → Start & Auto → Daily driving**, **Dynamic Experimental Control (DEC)** applies on the next drive with openpilot longitudinal control. With DEC off (default), the model sets acceleration within the cruise ceiling once fresh sensor data confirms a clear road. The following planner continues to protect against vehicles ahead. With DEC on, open-road ACC follows the cruise ceiling and traffic. The planner returns to blended control for model stops, braking, curves and upcoming navigation turns. In the cockpit, **Vehicle details → Driving plan** shows the active mode and the current speed constraint separately.

Under **Settings → Toggles → Driving view**, choose the configured 3D scene, road camera, 3D model view or Real 3D. Real 3D lays the road camera's own picture on the road, its sides and the background and shows it from behind the car. What the camera does not see beside the car comes from the last metres driven. It is a display only, needs the road camera and returns to the drawn 3D scene for the rest of the drive when the driving model loses pictures. The 3D model view draws observed model boundaries, path and leads. Labeled people and vehicles come from the separate ROAD camera detector. A “Possible junction” marker appears when both observed road edges widen and narrow again. It identifies a geometric pattern, and can also appear at other road openings.

The 3D views fill the whole screen. The speed is at the lower left with the speed limit and the set speed above it, one message (navigation, reason for slowing down or lane change) is at the top, and the gear, the following distance, a small eye for driver monitoring and a thin bar for the confidence of the model are at the right. An occupied blind spot colors the whole edge of the screen, a takeover request covers it in red. Tap the screen to choose another view; on C4 a second tap opens the home screen.

The 3D scene looks from higher up and shows solid vehicles: cars, vans, trucks, buses, motorcycles, bicycles and people, with your own EV6, Ioniq 5, Sportage or Carnival where it is supported and a neutral car otherwise. A vehicle that a sensor misses for a moment stays, moves on for up to 0.9 seconds and then fades out. Vehicles that no sensor recognizes are not drawn. Below 20 km/h the road cameras also look for painted parking spaces beside and ahead of the car. They stay where they are while you roll past, also in the cockpit app's driving scene. A parked vehicle is drawn in the middle of its space and along it. Which end is the front is usually not measured, it is then shown nose first. A space whose paint is hidden under a parked vehicle is added beside painted ones or below three or more cars that stand side by side. Blue spaces marked P are those in which the cameras recognized no vehicle, the nearest one is brighter. Grey ones have not been looked at long enough. A taken space stays taken while it is out of sight. This is no statement that it is free, wide enough or allowed; check it yourself. Worn paint, reflections and parked cars can hide spaces.

The colors switch between day and night by themselves from the light the road camera sees, after about 2.5 seconds so that a bridge does not switch them. With an installed offline map the 3D view also shows tunnels: the entrance ahead, walls and lamps that move with the speed of the car, and the exit. A tunnel begins only when the map has one there and the camera picture gets dark; at night the map alone decides. Its shape is an illustration, not a measurement. Tunnels are also shown while the map itself is switched off. In P the view swings around your own car and the road fades away; in D it swings back behind the car. This needs the view with solid vehicles. When a vehicle follows within 9 m the view rises and moves back to show it, and returns after about 4 seconds without one. Vehicles up to 60 m behind that are not in the picture are shown in a small map at the right.

**Day and night colors** (`DeviceSceneLight`) chooses how that happens: `0` Automatic (default), `1` always day or `2` always night. Change it on the device's Toggles screen, under the screen settings of Carrot Web or in the cockpit app under **Settings → Device**. It applies to the 3D views without restarting, the camera view keeps its colors. The cockpit app has its own choice under **Personal**; its automatic setting follows the light outside, not the colors chosen for the device.

**Show the surroundings** (`ShowSurroundings`, off) marks taken places, things that stand beside the road, the side you cannot change to and your lane. Display only. **Suggest lane changes** (`SuggestLaneChange`, on) marks a free place in the lane beside while the vehicle ahead is slow. Display only. **Keep away from close vehicles** (`GiveWayBeside`, off) steers up to 25 cm to the other side of the lane beside a very close vehicle and applies from the next drive on. All are on the device's Toggles page and under **Screen** in Carrot Web, and are described with the [cockpit](carrot-web.md).

A recognized traffic light stays on the screen while single pictures miss it: red for 5 seconds, or 10 seconds at a standstill, green for 3 and yellow for 2. Red appears at once, green has to last half a second before it replaces red. The cockpit app shows the same lamp on the map, the scene and the live picture. This is display only and can be some seconds old; always follow the real traffic light.

Enable **Lane centering** to blend toward the midpoint of two reliable lane lines. A blinker, driver steering or missing lane observations returns control to the model path. **Low-speed signaled turns** requests a left or right turn from the model at up to 20 mph with one indicator. Both settings take effect on the next drive. A road map can assist navigation-enabled models when a fresh route and position are available.

While parked, open **Settings → Models**, select an internal model and restart after the download. The selected graph is compiled at boot. CD210 is the fallback. The Hyundai wizard defaults to standard wiring and CAN-FD bus detection. Select camera or ADAS ECU wiring to match the installed harness. In Carrot Web navigation, select an offline country to download or switch its road tiles.

### Settings for several cars

One device can keep separate settings for up to 12 cars. Turn the car on once so it is recognized, then choose **Save this car** in P or with the ignition off: on the web home under **Vehicle & harness → Vehicle settings**, in the cockpit app with the car button at the top left, or on the device under **Settings → Vehicle settings**.

At the start of the next drives the device recognizes the car by the CAN messages it sends, saves the settings of the previous car and loads those of the present one. A short note names the car. Nothing changes while driving, and nothing changes when the car is not clearly recognized. A car that was never saved starts with the default settings and is listed as new; name it to keep it.

- Steering, following, curve, button, harness and radar settings follow the car. Language, network, screen, driver monitoring, models and keys belong to the device.
- Two cars of the same model send the same messages. They can only be told apart by their VIN, which is not read while a car is selected by hand.
- **Automatic: Off** keeps the present settings in every car. Settings can also be loaded by hand while the car is off.
- Saving, renaming, removing and the automatic switch work with the ignition off, or in P while standing still with steering and cruise disengaged. Renaming and removing are in the web home and the cockpit app.

The language of the device is on the same web page, under **Vehicle & harness → Language**. The page follows at once if it knows the language, the device screen after a restart.

## Native display layout

On C3X and C4, the pixel eyes stay on screen while driving. Swipe back to leave the rightmost page. Vehicle alerts take priority and the eyes return when the alert clears.

On the development computer, run `python tools/layout_studio/server.py` and open the local address it prints. Add `--publish` on the prepared layout branch to enable **推送至 carrot-wip** after export. Confirming that action publishes the branch update. Choose C3X or C4, then Settings or Driving. Move menu items with the arrows, adjust text size and spacing, or drag the speed readouts in the driving preview. Each device has its own browser draft. **輸出版面** writes both profiles to the checkout. The native UI reads the exported profile on its next launch after the branch update. The preview uses sample vehicle data. Reality 3D on the device uses current model lanes, path and lead estimates. Its map uses the active route and fresh mapsd imagery. Missing layers disappear. The compact HUD shows speed and its unit, plus the set speed when cruise is engaged.

For local installation, start the editor with `--publish --c4 user@host --identity path/to/key` (use `--c3x` for C3X). Authorize the SSH key on the device first. Export the layout and select **套用到 C4** or **套用到 C3X**. The device must be offroad, on a clean carrot-wip checkout at the matching base or a previous studio commit. Installation fast-forwards the checkout. The next UI launch loads the layout. Select **推送至 carrot-wip** after verifying the device.


## Road scene research

In FormosaLink, choose your paired Carrot device, open **Road scene research**, and select **Start sharing**. The portal shows recent road geometry and nearby OpenStreetMap roads. Stop sharing, erase the data, or download your observations from the same panel. Camera classifications require a connected viewer with detection enabled. [Data fields and evaluation](../../ROAD_SCENE_RESEARCH.zh-TW.md)

## Driving view

The live cockpit opens with the vehicle in the lower centre of the road scene. Rotating the screen preserves its scale relative to the shorter edge. The default vehicle colour is white. Your selected paint colour carries over when you update.

## Parking overhead view

In Driving View settings, enable **Parking overhead**. Fresh vehicle data selects an elevated rear view when stationary in P and a near-vertical view when reversing at low speed. To leave the overhead view, tap its return button. When front-camera occupancy is enabled, raised surfaces appear where the model has depth evidence. Repeated paint observations outline candidate parking bays. The nearest confirmed target or estimated raised surface has a distance marker measured from the front camera. The marker turns amber within 8 m and red within 4 m. Side and rear coverage and bumper clearance remain unknown with front cameras alone.

With the car stationary in P, a paired cockpit can also display the USB driving model's confirmed lead range. The C4 checks predicted side lines against calibrated front camera images before reporting a candidate bay. The eGPU runs the driving model, and the C4 CPU checks the paint. Missing or expired samples clear from the display.

## Carrot Vision object display

Driving View keeps your car in the lower centre. Cockpit starts in daylight with red vehicle paint when no preference has been saved. Choose a different paint in Display settings or restore your preferred theme there. Blue cars are confirmed observations close to the displayed path. A blue car alone does not indicate a collision warning.

The object detector needs a connected front-camera image and fresh calibration. The standard live stream now preserves the full source aspect: C4 uses 672×380; C3/C3X retain 964×604. Update and rebuild the vehicle, reboot while parked, then reconnect the existing APK.

Image-only classifications remain visible when ground projection is unavailable, without assigning a distance. The viewer distinguishes missing calibration or camera height, stale telemetry, incompatible stream aspect and slow inference. First inference has a separate warm-up budget; capture expiry remains 1.2 seconds and old detections never become current merely because inference completed. See the [display recovery guide](../../../tools/carrot_android/OBJECT_DISPLAY_RECOVERY.zh-TW.md) for diagnostics and limits. These display changes do not validate navigation steering.

## Opposite steering takeover during a lane change

During a lane change, opposite steering takeover now uses the active maneuver direction even after a one-touch indicator ends. The existing steeringPressed threshold remains required; cancellation clears the queued next change. This does not change torque-confirmation entry preferences or increase steering limits. [Details and verification limits](../../NAVIGATION_MAP_VALIDITY.zh-TW.md#變道中的反向接管取消).

## Revisit initial vehicle and control choices

For error messages, use **Tools → Error diagnosis and repair** first. It distinguishes observed faults from missing data; any supported repair requires confirmation and a fresh parked-state check. [Diagnosis scope and recovery](carrot-web.md#error-diagnosis-and-repair).

Use **Tools → Run setup again** in the web page or CarrotAssist to revisit language, vehicle, HDA and driving control. This stages selections until a final old/new-value review; Cancel preserves saved settings. Keep-current options retain custom tuning. Applying a control preset replaces its seven listed values; vehicle changes require restart while parked. [Steps, state checks and recovery](carrot-web.md#run-setup-again).

## Carrot Vision presentation

With updated vehicle software and CarrotAssist 0.2.15, use the top **▣** button to switch between the original instrument layout and **Live View**. In Carrot Web, choose **Tools → Web settings → Carrot Vision → Vision presentation**. The original layout remains the default; selection is saved on the device and applies immediately. Live View uses the existing camera/model overlay, a bottom speed/set-speed/limit cluster and responsive display controls. Fullscreen needs landscape orientation and browser support; Android Back exits the app's fullscreen container first. Missing values show a dash, and live HUD update gaps over two seconds clear old values. Paused recorded replay retains its timeline. Lateral-active status does not imply longitudinal control. [Detailed Traditional Chinese mobile guide](../../CARROT_MOBILE.zh-TW.md).


In 0.2.16, Live View offers collapsible tools (also by holding the app's ▣ button), a session-only speed-panel toggle, and the existing saved fit/normal/crop framing control. Hiding the speed panel does not hide driving alerts. A separate video status observes actually presented camera frames, not HUD messages or socket connectivity; late RTP mapping updates are ignored. Details show resolution, presentation FPS, RTT and bitrate when available; stale network statistics and recorded replay show placeholders. Neither the video-status display nor these controls creates another stream or changes reconnect policy.


Parked road-camera viewing is supported after enabling **Carrot Vision**. Open Vision in the app or web page to request capture; no diagnostic camera runner or forced-onroad switch is needed. Manager starts only the camera and dedicated stream encoder on demand. Ending or losing the session releases capture; an expired request cannot keep it running. The driving-model/control/driving-recording stack is not started for a parked viewer. The display may sleep while camera cores stay available, but existing battery shutdown rules remain. Parked live view discards retained driving guidance and speed; recorded replay keeps its recorded data. Update vehicle software and reboot once; CarrotAssist 0.2.16 remains compatible.


## Force offroad (Park only)

Device Settings → Device and Carrot Web → Tools → User / System provide the same session-scoped switch. Both enabling and disabling require fresh, valid Park/standstill data, near-zero vehicle speed and disengaged steering/cruise assistance. Unknown, stale or non-P state locks the control; every write and runtime activation rechecks the vehicle.

Forced offroad stops the normal driving models, control processes and driving recording through the existing offroad lifecycle. A read-only car process continues decoding CAN without CI initialization or control sends, while Panda follows its existing offroad NO_OUTPUT behavior. Leaving Park, movement, invalid vehicle data or ignition off cancels the request. Manager replaces the observer before normal vehicle initialization resumes; original startup conditions still apply. The mode resets after manager/device restart. Independent offroad camera/remote services retain their existing conditions and permissions. [Traditional Chinese detailed guide](../../FORCED_OFFROAD.zh-TW.md).



With **phone voice** in CarrotAssist 0.2.8, say “Find acceleration settings.” After granting setting access once on the device, say “Set acceleration setting zero to 240.” Direct commands work without ChatGPT or MCP registration. In the same voice session, you can follow a search with “Set the first one to 240”. [Phone voice instructions](carrot-assist.md)

Android [CarrotAssist](carrot-assist.md) uses ChatGPT to find, explain and open settings. Separate device and ChatGPT authorization enables live reads and changes. With relay0.7.3, a clear setting/value or adjustment command applies after bounds checks without another question. For example, “Set acceleration setting 0 to 240” produces a short result after verified storage. Ambiguous requests and AI-recommended values require clarification; out-of-range values are rejected. Supported driving settings follow the same procedure while driving. Only initial authorization requires stationary/disengaged state; each setting keeps its existing activation timing.

ChatGPT action approval is separate from device permission. Users who do not want repeated prompts can choose **ChatGPT Settings → Plugins → CarrotAssist → Permissions → Allow all actions** in their own account. This covers all actions authorized for this plugin; CarrotAssist cannot select it automatically. If old confirmation instructions remain, use **Refresh tools → new conversation**, not a fresh pairing code. To talk while touching the web, start background voice in the full ChatGPT app and return to CarrotAssist using the [documented steps](carrot-assist.md).

Experimental lane-change and cruise set-speed requests within the same voice conversation need separate **Allow voice lane-change and set-speed commands** permission on both sides. Setting access never expands automatically. Settings retain internal current-value/bounds checks and readback; driving commands follow separate execution conditions. See the [continuous voice guide and supported conditions](carrot-assist.md).

In CarrotAssist 0.2.4, drag the orange microphone to keep it in your preferred position. Tap to verify the current Carrot Web account link and online status, then open the default assistant overlay. If verification fails, choose **Check again** or **Open assistant only**. Invoking the assistant directly with the phone’s side key skips the app’s startup check. From 0.2.5 the greeting announces an available device Git update. With updated Carrot Web and Tools access, say “Open Naver Map” to launch the installed phone app. Version 0.2.6 supports direct turn-signal settings and left/right lane requests without ChatGPT registration on phones with on-device speech recognition.

Voice Tools operations require separate **Allow Tools panels and actions** permission. The [CarrotAssist guide](carrot-assist.md) covers backup/restore screens, confirmed GitPull/restart jobs, and separate first-installation and reconnection steps. Paste authorization codes into the device approval webpage, never a voice conversation.

Radar-source choices require the matching wiring and a device restart. On standard HDA2 wiring with openpilot longitudinal control, raw front-radar/vision matching can operate after the factory SCC transmitter is stopped; SCC fallback is then unavailable. The detailed radar setting guide explains this distinction in Traditional Chinese as well. See [radar source behavior and checks](radar.md#front-radar).

> [!NOTE]
> This is the canonical English user guide maintained with the `carrot-wip` code. When user-visible behavior changes, update this document together with the related code and tests.

Use **Carrot Web** to view and change all carrotpilot-specific settings. The device settings screen remains useful for Wi-Fi, device information, standard openpilot toggles, and software updates. Parameters defined by `carrot_settings.json` belong in the **Settings** screen in Carrot Web.

An accelerometer-detected suspected horizontal impact of at least 1.5g displays a warning and a ten-second cancellation notice. Without a touch, it saves `OpenpilotEnabledToggle` OFF and reboots into Dashcam mode, preventing control until manually enabled again. See [detection, cancellation, recovery, and recording interruption](dashcam-log-sharing.md#automatic-dashcam-mode-after-a-suspected-impact).

> [!IMPORTANT]
> **Current support status**
>
> - Supported settings interface: **Carrot Web**
> - CarrotMan: not supported as a user app or external integration
> - CarrotLink: not supported
> - Older CarrotMan or CarrotLink connection instructions no longer describe the current workflow
>
> A `carrotMan` name may still appear inside code or messages. It does not mean that the former user app is supported.

## Connecting to Carrot Web

1. Connect the comma device and your phone or computer to the same network.
2. Open `http://DEVICE-IP:7000` in a browser.
3. Select **Settings** from the top menu.

For example, if the device IP is `192.168.0.25`, open:

    http://192.168.0.25:7000

See [Carrot Web](https://github.com/ajouatom/openpilot/wiki/Guide-Carrot-Web) for connection troubleshooting and an overview of the other screens.

### Web layout defaults

On a fresh install, `Tools > Web Settings > Layout` starts with **Area 1 full screen** in both orientations: Area 1 is **Carrot Vision** and Area 2 is **Carrot Navi**. **Default** restores both orientations to Area 1 full screen with Carrot Vision in Area 1 and Carrot Navi in Area 2. See [Carrot Web layout](carrot-web.md#layout) for the per-screen details.

## Using the Settings screen

Carrot Web provides:

- **Category navigation** through category, group, and section
- **Search** by display title or parameter name
- **Favorites** by pressing and holding an item
- **Profiles** to save and restore named groups of values
- **Compare** to inspect a profile or backup before applying it
- **Reset** to restore the catalog defaults
- **File and QR backups** from the tools screen

A full reset or a backup from another vehicle can change many values at once. Save the current settings as both a profile and a file first.

### Recommended settings

Startup fills only missing display values. The suggestions show lanes and road edges, include stopped radar targets, color radar sources, select the 3D scene with dimming and set brightness to 90%. They hide the date, device status and tire pressure overlay. Existing values, including zero and off, stay unchanged.

With the ignition off, review **Tools → Settings → Recommended settings**. If the last identified vehicle used openpilot longitudinal control and openpilot remains enabled, the preview also offers a basic cruise increment of 10, camera-only lead selection (planner 2) and DEC. Applying these choices leaves experimental mode, engagement, vehicle selection, wiring and calibration untouched.

### Per-setting detailed guides

Select the body of a setting, outside its value control, to open its detail screen. The information box below the existing setting box always shows **Description**, **Popular**, and **History** tabs, with **Description** selected by default. A tab remains available and shows an empty state when it has no data.

- **Description** first uses the setting guide for the current language from the validated GitHub published content.
- Content is shown only when both the published index and guide-page hashes match.
- If the request or validation fails, Carrot Web uses the last validated browser copy.
- If neither a validated remote version nor a validated browser copy exists, it shows an empty state instead of using an on-device document.
- **Popular** shows the collected value distribution as a reference, not as a recommendation.
- **History** shows the latest three changes first and offers the full history when more records exist.
- Network or documentation processing failures do not disable viewing or changing the setting.
- Korean and English Carrot Web sessions use their matching guide language.
- Until a Chinese guide exists, Chinese titles and short descriptions remain Chinese while the detailed panel explicitly falls back to English.
- In the GitHub Wiki sidebar, `User Guide > Understanding Settings > All Settings` follows
  Carrot Web's Korean menu hierarchy and order. The central settings catalog remains the
  multilingual Korean, English, and Chinese directory.

The information box stays vertically below the existing setting box in both portrait and landscape layouts. Multiplier and default actions keep their existing position and behavior inside the setting box.

Validated published guides are generated against the current setting code's defaults, ranges, and options. If a short catalog description and the detailed guide differ, diagnose the issue together with the current branch's setting code.

## Reading values and defaults

Each entry in `carrot_settings.json` contains:

| Field | Meaning |
|---|---|
| `name` | Unique name used by the code and Params |
| `title` | Title shown in Carrot Web |
| `descr` | Direction of adjustment, mode numbers, and cautions |
| `min` / `max` | Allowed range |
| `unit` | Step used by the `+` and `-` controls |
| `default` | Initial catalog value |

### The current value comes first

For a 2026 Staria EV, use `Hyundai Staria EV 2026` in vehicle selection. Existing Staria selections are not migrated automatically; check HDA2 and camera SCC settings separately against the vehicle wiring. See [vehicle selection](carrot-web.md#tools-page).

Persistent values stored on the device may remain after an update. Record the value currently shown by your device before relying on the JSON `default`, a number in a title, or another user's value.

A catalog default is not a recommended tune for every vehicle. Vehicle tuning, existing Params, and the branch from which the device was updated can all affect the starting value.

### Check the scale and unit

| Display example | Stored value | Effective value |
|---|---:|---:|
| `TFollowGap1 x0.01s` | `110` | 1.10 seconds |
| `SteerActuatorDelay` | `30` | 0.30 seconds |
| `LateralTorqueAccelFactor x0.001` | `2500` | 2.500 |
| `StopDistanceCarrot` | `600` | 6.00 m (600 cm) base value |
| Percentage `%` | `105` | 105% |

Ignoring `x0.01`, `x0.001`, `cm`, `km/h`, or `%` can make a value appear one hundred or one thousand times larger than it really is.

## Settings map

The current `carrot_settings.json` contains **213 parameters**. The driver-monitoring exception and `NNFF` are search only; the remaining entries appear in these menus:

| Category | Count | Groups |
|---|---:|---|
| Driving control | 136 | Startup and auto, Tesla, buttons and presets, steering, speed and deceleration, cruise and following gap |
| Vehicle and hardware | 18 | Hyundai/Kia, CAN FD/HDA, radar, driver monitoring, vehicle assistance, device hardware |
| Display | 34 | Information, path, brightness/on-road view, external HUD |
| System | 12 | Recording/power, network/map, sound, software |

## Driving control

These 136 settings can affect driving behavior. Change one item at a time.

<a id="start-auto"></a>
### Startup and auto — 9 settings; Tesla — 6 settings

| Section | Parameters | Purpose |
|---|---|---|
| Startup | `AlwaysLateral`, `AutoEngage`, `DisableMinSteerSpeed` | Always-on lateral control, automatic engagement, and low-speed steering limits |
| Driving > Tesla > Tesla Features | `TeslaAutoTurnSignals`, `TeslaCanTrafficStop`, `TeslaManualLaneSignals`, `TeslaModelDesireSignals`, `TeslaModelPathSignals`, `TeslaAutoSpeedLimit` | Six independent default-OFF switches; restart required |
| Auto cruise | `AutoCruiseControl`, `AutoGasTokSpeed`, `AutoGasCancelSpeed`, `AutoGasSyncSpeed`, `CruiseOnDist` | Automatic cruise activation and accelerator-pedal behavior |

- `AlwaysLateral` permits lateral control even when cruise is not engaged. Tesla's three-finger screen contact toggles it live instead of Experimental Mode; OFF does not disengage steering under active driving control. On supported Tesla vehicles it can also steer at true standstill in a forward-driving gear; moving below the minimum steering speed remains restricted. See [Tesla engagement](tesla.md#engagement-and-standstill).
- Hyundai/Kia CAN-FD loads a separate Panda Always Lateral authorization at startup. If it was OFF at startup, reboot while parked after turning it ON. Turning it OFF still stops host always-on steering immediately. Outside active cruise, Panda also requires wheel/driver-torque RX data no older than 100 ms. Tesla live toggling is unchanged.
- Confirmed persistent CAN-controller errors or recurring Casper front-safety-system faults trigger an alert and disable always-on steering too; re-engagement is blocked until the fault clears.
- Always Lateral waits for the first confirmation of valid model, vehicle-parameter, pose, and other required inputs after system startup. Once confirmed, this startup check ends; later input interruptions or disengagement/reengagement do not rearm it. Existing runtime safety handling remains unchanged. Expiry of the startup waiting period alone does not pass this check.
- Carrot Web setting `auto_update_git_pull` (default on for new installations) downloads updates while the device is in use and installs them after the ignition is off. `auto_update_reboot` chooses the restart into them: `offroad` (default) after the ignition is off, `park` also while stopped in P with assistance disengaged, `off` never. The former choice that restarted one second after disengaging is removed and becomes `offroad`.
- `AutoEngage`: `0` off, `1` lateral on, `2` lateral on with cruise ready.
- `TeslaAutoTurnSignals`: default OFF, reboot required. On supported Model 3/Y with vehicle CAN and valid physical stalk input, turn lamps start with turn desire, not navigation preparation or distance alone. Measured heading and wheel return govern completion; only confirmed turns can wait at standstill under fresh lateral permission. Automatic lane changes retain preparation-stage lamp confirmation. It does not authorize steering or departure. See [Tesla automatic turn signals](tesla.md#automatic-turn-signals) for prerequisites and closed-course validation.
- `TeslaCanTrafficStop`: independent default-OFF Tesla CAN red-light stopping; restart required. Requires actual openpilot longitudinal control and the exact supported 8-byte vision-backed APP profile, not stock TACC. Below 126 m, confirmed red adds a stop constraint; green releases only its own constraint. Signal failure requests takeover/soft-disable. Other brands ignore it; see [Tesla CAN stopping](tesla.md#can-red-light-stopping) for protocol, pedal override and closed-course validation limits.
- `TeslaManualLaneSignals`, `TeslaModelDesireSignals`, `TeslaModelPathSignals`: independent default-OFF Tesla lamp-only observations; reboot required. All require `TeslaAutoTurnSignals`, `ShareData`, fresh repeated ONNX dashed classification and supported adjacent-lane geometry above 30 km/h. Manual torque/approach can work without cruise; model desire/path predictions require active lateral control and can light early or falsely. Solid/dashed does not prove colour or traffic direction. No steering permission, navigation turn preannouncement or U-turn implementation is added; see the [Tesla guide](tesla.md#optional-lane-change-lamp-observations) for completion, timestamp and physical-validation limits.
- `AutoCruiseControl` covers Hyundai/Kia auto-cruise and soft-hold behavior.
- `TeslaAutoSpeedLimit`: default OFF; full restart required. ON permits automatic speed-wheel adjustment toward the vehicle DAS limit with extension CAN and alpha longitudinal; OFF removes automatic wheel output, not manual scrolling. Previously implicit activation now requires opting in. Active navigation/Carrot speed control still pauses it; see [automatic cruise set speed](tesla.md#automatic-cruise-speed).
- `DisableMinSteerSpeed` is vehicle-specific and relates to low-speed steering restrictions on SMDPS-equipped cars.

### Buttons and presets — 16 settings

Select a section title for the code-based state machine, units, and application conditions.

| Section | Parameters | Purpose |
|---|---|---|
| [Button modes](buttons-presets.md#button-modes) | `CruiseButtonMode`, `CancelButtonMode`, `LfaButtonMode`, `PaddleMode` | Cruise, cancel, LFA, and paddle-button behavior |
| [Speed units](buttons-presets.md#speed-units) | `CruiseSpeedUnit`, `CruiseSpeedUnitBasic`, `CruiseButtonLongDelay`, `CruiseResLongPressStep` | Short/long-press increments and long-press timing |
| [Button-message tests](buttons-presets.md#button-spam) | `CruiseButtonTest1`, `CruiseButtonTest2`, `CruiseButtonTest3` | Values used to synchronize the stock SCC set speed |
| [Speed presets](buttons-presets.md#speed-presets) | `CruiseSpeed1` through `CruiseSpeed5` | Speed table used by custom mode 3 |

The result depends heavily on whether the car uses stock SCC and which button message the vehicle accepts. Diagnose unexpected behavior with the normal `CruiseButtonMode=0` behavior first.

Volkswagen's separate `SET` button sets current speed and `RES` restores the previous set speed, while `+`/`-` follow the button mode, speed units, and long-press setting. Manual engagement with openpilot longitudinal control remains tied to the physical `SET`/`RES` buttons.

<a id="vehicle-steering"></a>
### Vehicle steering — 37 top-level + 6 ONNX detail + 1 search-only setting

| Section | Parameters | Purpose |
|---|---|---|
| ONNX Lane and BSD | `ShareData`, `OnnxBsdEnabled`, `OnnxLaneThreshold`, `OnnxLaneIntervalMs`, `OnnxBsdThreshold`, `OnnxBsdSmoothingMs`, `OnnxBsdIntervalMs` | Lane-type detection plus separately controlled camera BSD and tuning |
| Centering | `PathOffset`, `CameraYawTrimDeg` | Path position and camera-yaw trim |
| Steering feel | `SteerActuatorDelay`, `LatSmoothSec`, `LatSuspendAngleDeg`, `CustomSR`, `SteerRatioRate` | Timing, smoothing, suspension angle, and steering ratio |
| [Lane change](lane-change.md) and automatic turn | `LaneChangeNeedTorque`, `LaneChangeDelay`, `LaneChangeBsd`, `LaneChangeRearGuard`, `LaneLineCheck`, `BlinkerLatchedTurn`, `LaneChangeLeverWait`, `AutoTurnControl`, `AutoTurnControlRightLaneChange`, `ManualLaneChangeIndicator`, `ManualTurnIndicator`, `ModelDesireIndicator`, `ModelPathIndicator`, `AutoTurnControlSpeedTurn`, `AutoTurnControlTurnEnd`, `AutoTurnMapChange` | Lane-change entry conditions and ATC behavior |
| Lane mode | `LatMpcPathCost`, `LatMpcMotionCost`, `LatMpcAccelCost`, `LatMpcJerkCost`, `LatMpcSteeringRateCost`, `LatMpcInputOffset`, `UseLaneLineSpeed`, `UseLaneLineCurveSpeed`, `AdjustLaneOffset` | Lane-mode MPC weights and lane-line conditions |
| Advanced torque | `LateralTorqueCustom`, `LateralTorqueAccelFactor`, `LateralTorqueFriction`, `LateralTorqueKpV`, `LateralTorqueKiV`, `LateralTorqueKf`, `LateralTorqueKd` | Custom torque-control gains |
| Advanced torque, search only | `NNFF` | Neural-network feedforward for torque steering |
| Steering limits | `CustomSteerMax`, `LowSpeedSteerReserve`, `CustomSteerDeltaUp`, `CustomSteerDeltaDown`, `CustomSteerDeltaUpLC`, `CustomSteerDeltaDownLC` | Maximum torque and torque-rate limits |

A current blind-spot warning on the requested side holds a lane change at every `LaneChangeBsd` setting. A supported corner radar, when enabled, also needs 0.3 seconds of fresh scans showing that side clear. After the warning ends, `-1` skips the BSD hold, `0` allows a same-direction steering-torque retry during the hold, and `1` waits until it clears. [Lane-change settings](lane-change.md#lanechangebsd--vehicle-bsd-handling)

If the saved `LatSuspendAngleDeg` value is missing, unreadable, or nonpositive, lateral control uses the last positive value it read. At startup it uses the registered default of 300° until it reads a positive setting.

**EV6 HDA2 on the ADAS ECU (torque steering)** and other CAN-FD Hyundai, Kia and Genesis cars with torque steering use **HKG speed-based steering torque** (`SteerSpeedBands`, on by default). The torque limit is 384 CAN units up to 25 km/h and 330 from 40 km/h, with a smooth change in between. The Advanced section of the management home turns it off, which uses 270, and adjusts the limit and both ramps per speed. The IONIQ 5 HDA2 on the camera harness is excluded. A smaller positive `CustomSteerMax` caps the scale. The normal and lane-change rise settings can reduce the rise per 10 ms, which is up to 4 below 35 km/h and 2 from 40 km/h by default. More than 2 is only used after 0.2 s without force on the wheel. **Recommended settings** in the same place turn on the speed bands, the Kia turn response and, on an EV6, the angle servo, and list the changes first. Torque is withdrawn by 10 units per 10 ms below 40 km/h and by 3 above, unless adjusted. At a sustained absolute wheel angle of at least 85°, the ECU gets 89 requested frames followed by 2 frames with the request bit cleared. This timing stays fixed with any saved `MaxAngleFrames`. The speed bands and rates also apply with `HkgPhase1Assist` or `LowSpeedSteerReserve` enabled. Steering response records and the existing cluster displays remain available. The band values describe torque commands. The resulting wheel angle depends on the vehicle and driving conditions.

**Kia low-speed turn response** (`KiaTurnInAssist`) is off by default. It reduces model filter lag only during confirmed same-direction turns above 5 and below 30 km/h. The original Niro PHEV and Optima G4 minimum steering speeds exclude them. Direct model output, lane planning and lat2v are unchanged. This switch does not enable the four-family torque reserve or curve speed control. If both options are enabled, the turn adjustment applies once. Not road validated. In a signaled turn at a junction it also steers as tight as the model's own way about one second ahead where that is tighter, by at most 0.025 1/m, and never while you steer.

**EV6 angle servo** (`Ev6AngleServo`) and **EV6 servo learning** (`Ev6ServoLearning`) are off by default and act on Hyundai, Kia and Genesis cars with torque steering. The torque table was measured on an EV6; other cars use converted values, up to 85 km/h only. With the car off, `tools/ev6/car_table.py` measures such a car from its own logs and shows how sure each speed is; `--install` makes the servo use that table from the next start, `--remove` goes back. Next to custom steering torque (`LateralTorqueCustom`, on by default) or `LowSpeedSteerReserve` without the speed bands, the servo works up to 60 km/h and hands over completely at 75 km/h, so the highway keeps its present steering. The Advanced section of the management home also offers these and the other steering settings, while parked. Learning changes the steering feedforward by at most 25% and is reset with `Ev6ServoLearningReset`. Neither has been road validated.

**Hyundai/Kia four-family steering and curve assist** (`HkgPhase1Assist`). Applies only to the registered EV6, Ioniq 5, Carnival and Sorento platforms; existing fingerprint, HDA and torque/angle detection stay authoritative. At low speed, increasing same-direction turn demand reduces the existing target filter time constant by up to 40%, tapering back over 30–40 km/h. Return and reversal retain the original filter. CAN-FD torque variants also reuse LowSpeedSteerReserve with the same qualification, torque ceiling and slew protections. Angle variants and classic Sorento receive no additional actuator authority. At highway speed, small curvature corrections receive additional filtering with at most 0.08 s time constant; larger requests use less filtering. Existing final curvature and actuator limits still apply. The faster low-speed model-target response applies only to the lane-less model path; custom lane-planner filtering and its delay compensation remain unchanged.

Enable in Driving > Steering > Steering Feel while parked and validate one vehicle configuration at a time. Polling takes about 0.5 s for steering and 1 second for curve assistance. Both this switch and LowSpeedSteerReserve must be off to restore stored manual limits; neither switch overwrites them. Current compatible Panda firmware remains required for the existing low-speed torque path. For a preview curve speed ceiling, direct longitudinal control and lateral control must both be active in ACC mode, with valid vehicle/control/model data and three consecutive new model frames. Stock ACC and blended mode are unchanged. The comfort envelope uses up to 4 seconds of near model geometry, a 2.0 m/s² lateral target and 1.2 m/s² approach budget; its ceiling falls at up to 1.2 m/s per second and releases at 0.5 m/s per second. It is passed to MPC after Carrot speed selection, never raises lower speed or stop targets, and prevents coasting/lead acceleration preview from relaxing curve braking.

Driver pedal/steering input, invalid CAN, steering faults, inactive control, stale/repeated/restarted models or malformed geometry reset the curve ceiling. The added curve feature never requests a stop and does not infer EPS capability from observations. EPS/Panda protection, driver override, request-bit fault prevention, model artifacts and emergency behavior remain unchanged. Desktop tests do not establish real vehicle handling, full-lock/U-turn capability or FSD equivalence.

**Low-speed demand follow and response records** (`LowSpeedSteerReserve`). Only Hyundai/Kia CAN-FD torque steering is supported. Sustained near-baseline demand for 0.30 s qualifies additional torque up to 409 at ≤30 km/h. The gap to the bounded requested command also selects host increase/decrease limits from factory 2/3 up to 4/4 CAN units per 10 ms; near the target they return to factory rates. Both headroom and extra slew taper over 30–40 km/h; integer commands use discrete steps, and ≥40 km/h uses factory scaling and rates.

Stored CustomSteerMax and CustomSteerDelta values are not overwritten; while enabled, factory normalization remains the baseline. Turning the mode off restores the manual values, but Panda now rejects commands outside its enforced bounds. Gains, live torque tuning and angle-control behavior are not increased by this feature.

Update while parked and complete a restart so the updated Panda firmware and safety parameters load. The optional switch remains below CustomSteerMax and defaults off; after that initial update it is read within about 0.5 s without restarting again. Device > Steering learning progress and Web/APK > Tools > Steering learning progress show current commands, selected slew, target/measured wheel angle and rate, restriction reasons and left/right observed peaks.

Live status expires after 2 s. Saved aggregates are historical, local-only, matched by vehicle/control type and written at most once per 60 s or on exit; no position, route or cloud upload is collected by this recorder.

Driver override, invalid CAN, faults, reverse/standstill, stale model or lateral disengagement cancel extra eligibility. Panda independently uses fresh CRC/counter-verified wheel and driver data to bound increases; missing/stale data cannot authorize extra slew. Its original 112-unit/250 ms real-time envelope and request-cut/driver-yield checks remain enforced, including RX-paced replacements. Rapid torque release for driver takeover is preserved.

CAN command slew is neither Nm nor measured wheel angle speed. Observed peaks never become hardware limits or raise control limits; no physical limit probing occurs. Desktop/native checks do not establish vehicle capability. See the [verification scope and remaining baseline failures](https://github.com/TonyBinheWu/sunnypilot/blob/carrot-wip/docs/LOW_SPEED_STEERING_SAFETY.zh-TW.md).

`ONNX Lane and BSD Detection` (`ShareData`) runs lane-type classification on the device. Camera BSD is separately controlled by `OnnxBsdEnabled` in the detail screen and defaults to off. When enabled, BSD alternates across configured sides whose model-estimated lane width is at least 2 m; speed and lane-change direction do not gate evaluation. The three-class model distinguishes a blind-spot threat from no nearby vehicle and a distant/rear vehicle. When camera BSD is off, its ONNX network is unloaded while lane classification continues; the visual service and camera subscription remain for lane detection and snapshots. Vehicle-provided BSD is unaffected. The detail screen keeps the feature toggle at the top and shows the BSD detection-area editor in a separate card directly below it, with only side selection, image refresh, point undo/reset, and area save in the primary view. The basic rectangular point picker at the image's upper left uses `1(L)` and `1(R)` labels; tapping empty space adds a point whenever none is selected. Zoom, viewport panning, and whole-area dragging are omitted so only the selected point moves. Two equal-width buttons directly below the four editing actions open the road- and wide-camera images in pop-up dialogs. Runtime state, confidence, performance, diagnostics, and six detail settings open from the lower-right **Expand/Collapse advanced settings** text and are collapsed by default. The editor retains one last camera frame and shows a dim default road example when no frame is available. An area can be saved only after receiving a real camera image in the current session. BSD defaults to off, and saved settings survive a service restart. The update includes OpenCV, prepared automatically during normal startup. When `ShareData` is enabled, the service starts after onroad initialization and model/CAN/Panda readiness have settled for 0.5 seconds. Engaging cruise is not required. It stops offroad and waits again at the next onroad start. See [conditions and detailed values](lane-change.md#sharedata--onnx-lane-and-bsd-detection).

Even when lane mode is enabled through `UseLaneLineSpeed`, control temporarily switches to laneless if the model speed trajectory starts below 70% of measured vehicle speed or ends below 70% of its starting speed. Lane mode can resume after approximately one continuous second of acceptable speeds, provided the existing lane and speed conditions also pass.

A larger `SteerActuatorDelay` compensates by commanding earlier. A larger `LatSmoothSec` is smoother but may respond more slowly. Changing both together makes diagnosis difficult.

`CenterToFrontRatio` is the **center of gravity ratio for all brands**. `0` uses the vehicle default; `31–69%` selects a ratio. Changes apply smoothly without restarting. Defaults: Hyundai/Kia/Genesis `40%`, Toyota/Lexus `44%`, Mazda `41%`, Volkswagen `45%`; Honda varies by model. Compare a small increase for late entry or a decrease for cutting inside; effects depend on lane mode and vehicle. Keep SAD and SR unchanged. Revert to the previous value or `0` if worse. Actual wheelbase stays unchanged; the input range is not a road-validated range.

The default `SteerRatioRate` of `100%` applies the learned steering ratio without scaling. It is used when `CustomSR=0`; a stored rate outside the allowed range (`30–200%`) safely falls back to `100%`.

Manual steering ratio and learned-ratio scaling also apply to VW MEB, including ID.4. `CustomSR=159` selects a ratio of `15.9` and takes precedence over learned-ratio scaling. `CustomSR=0` with `SteerRatioRate=100%` uses the learned ratio unchanged; the control loop rereads settings while running. Selecting a manual ratio does not stop learning; it selects the value used for control.

Previously ignored ID.4 values now take effect. For example, with `CustomSR=0`, a saved rate of `30%` applies `0.3 times` the learned ratio. Set the rate to `100%` to use the learned value unchanged.

`LateralTorqueCustom` and `CustomSteer*` are advanced settings that can affect the vehicle tune and safety limits. Do not alter them without a vehicle-specific validated baseline and a recovery path.

#### NNFF torque control

`NNFF` is a neural-network feedforward option that defaults to off. Enabling selects torque-controller tuning on vehicles without angle control and uses NNFF when a matching model is available. Vehicles supported by comma's own NNFF retain that path's precedence; angle-control vehicles are unaffected.

Disabling turns off this NNFF option without changing the separate `NNFFLite` value. Changes apply at the next onroad start or after a device reboot, rather than immediately during a drive. An absent startup notice alone does not establish whether NNFF is active.

#### Steering recovery after driver intervention

Hyundai/Kia/Genesis angle-control vehicles use the former combined mode 3 as standard. The mode selector has been removed, and previously saved mode values are ignored. Torque-control vehicles are unaffected.

- Steering-error and driver-force levels and trends permit limited recovery as they converge. Unclear convergence pauses the increase or gently reduces it.
- A rapid force decline after sustained intervention takes priority. Once low force is confirmed, smaller error permits faster torque-ceiling recovery and larger error slows it. The two recovery increases are never added together.
- Strong renewed intervention yields quickly. Target steering angles and existing angle limits remain unchanged.

Force-sensor trends do not establish loss of hand contact or driver consent to handover. Existing `steeringPressed` and driver monitoring remain unchanged. Making this behavior standard does not establish the same steering feel on every vehicle.

### Following, speed and stopping

With openpilot longitudinal control engaged, the planner combines the model acceleration and stop request, the lead-vehicle MPC and the cruise-speed ceiling. The driving personality selects the following time. Vision curve, map curve and speed-limit assistance are available under Daily Driving. The vehicle interface supplies actuator delay and stop calibration. The previous speed/deceleration and PID panels have been removed.

In blended mode, AutoSpeed uses the cruise setting as a ceiling. The planner can slow a little before a bend using the model’s predicted path, even with both options below off. Lead-vehicle braking and stop requests still take priority.

**Vision curve assist** (SCC-V, `SunnyVisionCurve`) and **Map curve assist** (SCC-M, `SunnyMapCurve`) slow the car earlier before a bend. Both are off by default, apply from the next drive and act only while the small model on the device drives, not with an external GPU or Jetlink model. They need openpilot longitudinal control. Find them under **Daily driving**, on the **Offline maps** page of the web home, under **Map sources and search** on the web navigation page, and under **Map data** in the destination search of the cockpit.

- SCC-V starts when the model predicts at least 1.3 m/s² of lateral acceleration ahead and aims for about 2 m/s² in the bend.
- SCC-M uses the bends of the navigation route. Without a route it uses the road the car is on, up to 600 m ahead, from the installed offline map. It needs a recent GPS position and does nothing where the road is unclear, such as beside a viaduct or at a fork.

Neither asks for more than 1.2 m/s² of braking or raises the set speed. Both pause while you press the gas or brake. The radius of a bend is an estimate, so be ready to slow down yourself.

At standstill, a model or MPC stop request holds the stopping state. Once both release, a pressed brake, active soft hold or a standstill request from factory cruise still prevents departure. A vehicle using factory longitudinal control follows its own restart rules. The driver must watch each signal, crossing and lead vehicle.

## Vehicle and hardware

These settings describe the car, harness, and device hardware configuration. Do not enable them merely as a display experiment.

| Group | Parameters | Purpose |
|---|---|---|
| Hyundai/Kia | `HyundaiCameraSCC`, `KiaClusterSceneObjects`, `IsLdwsCar`, `HapticFeedbackWhenSpeedCamera` | SCC connection, nearby objects with [automatic corner radar detection](radar.md#corner-radar) on Kia HDA II, LDWS behavior, and speed-event haptics |
| CAN FD/HDA | `CanfdHDA2`, `CanfdHdaFreeway`, `HyundaiCanfdClusterDirectTx`, `CanfdDebug`, `HDPuse` | Camera connection for HDA1 and HDA2 or ADAS ECU connection for HDA2 with a special cable, cluster direct send, CAN FD diagnostics, and HDP |
| Radar | `EnableRadarTracks`, `RadarTrackFlip`, `EnableCornerRadar`, `CarrotRadarMode`, `CarrotRadarCutInSensitivity` | SCC radar, front-track orientation, corner radar, and Carrot Radar processing and cut-in sensitivity |
| Driver monitoring | `DriverMonitoringEnabled` (search only), `DriverMonitoringMode`, `CarrotVisionEnabled`, `MuteDoor`, `MuteSeatbelt` | Driver monitoring and selected vehicle alerts |
| Vehicle assistance | `MaxAngleFrames`, `SpeedFromPCM` | Steering-angle frames and stock-SCC speed control |
| Device hardware | `CommaPedalEnabled`, `HardwareC3xLite` | Comma Pedal permission for vehicles without ACC, and C3X Lite hardware configuration |

The default stored value of `MaxAngleFrames` is 89. On the 2024 Kia Sorento with camera SCC and torque steering, the effective range is 92–94 host frames because the factory camera forwards slightly fewer frames per second. The controller applies this range automatically even with low-speed assist off. Other Hyundai and Kia torque steering configurations keep the 89-frame minimum. Missing or invalid settings retain the last valid interval. The two-frame request pause still applies.

On the 2024 Kia Sorento and torque-steering EV6 HDA2 with Camera SCC, the controller increases torque by at most 2 CAN units per 10 ms when the low-speed torque reserve is enabled, including through Phase 1 Assist. The reserve can still supply the requested torque as it builds. A steering fault reported by the vehicle suspends assistance.

> [!CAUTION]
> Incorrect `HyundaiCameraSCC`, `CanfdHDA2`, `EnableRadarTracks`, `CarrotRadarMode`, `CarrotRadarCutInSensitivity`, or `SpeedFromPCM` values can change vehicle identification, SCC, radar, or longitudinal behavior. Confirm the vehicle, model year, HDA generation, harness location, and whether stock ACC is retained.

`DriverMonitoringEnabled` defaults to ON and is available only through Carrot Web setting search. Search for the parameter name to find it. The OFF option is intended for an absent or failed DM camera; leaving the default ON unchanged is recommended. Turning it off stops normal-driving driver-monitoring alerts, monitoring-triggered force deceleration, and lockout, and may violate applicable laws or driving requirements depending on where and how the vehicle is used. Driver View keeps face preview with neutral enforcement. A Web OFF persists across drives and restarts until you manually turn the setting back ON. File and QR backups, restores and setting profiles exclude this value, so a backup from another device cannot turn monitoring off.

Regardless of gear or speed, including at standstill, three distinct physical CANCEL presses, each separated by a release, within three seconds turn monitoring off for the current ignition session without changing `DriverMonitoringEnabled`. Gear and speed changes do not reset the count. Automatic-control CANCEL echoes and BT CANCEL do not count. Any received non-CANCEL vehicle-button event, whether a press or release, resets the sequence. Invalid or stale state, an input-stream gap, or timeout also resets it; an indistinguishable stock-ACC speed-button echo may reset progress too. The next ignition-on or manager/device restart clears only the temporary off state, so monitoring resumes only if the saved setting is ON. `DriverMonitoringMode` and `CarrotVisionEnabled` remain unchanged.

`DriverMonitoringMode` applies while driver monitoring is on. It defaults to 0: stock comma camera monitoring criteria, or 15/30/45-second interaction monitoring when the camera is absent or failed. Mode 1 is for controlled experiments, with empty-road timing extensions and an interaction grace before camera warnings. A shared exception resets the usage restriction after one continuous second of valid Park, standstill and disengaged status. Mode changes apply live at roughly half-second intervals without rebooting. Switching preserves accumulated monitoring time, warning counts and lockout, and ends the previous interaction grace and forward-attention streak. See [driver monitoring and experimental-use conditions](driver-monitoring.md). `CarrotVisionEnabled` controls web road video independently. `DisableDM` remains migration-only; only its old value 2 video function is migrated once to `CarrotVisionEnabled`. Validated original `STEER_TOUCH_2AF` input on Hyundai/Kia/Genesis CAN-FD is supported without a vehicle-name whitelist, with held-contact and new-contact behavior depending on camera availability and mode.

See [Radar tracks and corner radar](radar.md) before changing radar modes.

**Let the EV6 offer stock HDA** (`CanfdHdaFreeway`) is on by default and applies only to the Kia EV6 with the harness at the ADAS ECU and openpilot speed control. While engaged in Drive, the stock ADAS ECU is told that it is on a freeway, so that it can offer HDA. The cluster may therefore show HDA or a speed limit that does not match the road. Steering and speed stay with openpilot and their limits do not change. It is not verified on a car: try it on a quiet road first, and turn it off and reboot if a fault appears.

**Cluster CAN Direct Send** (`HyundaiCanfdClusterDirectTx`) compares the original direct-send method on Hyundai/Kia/Genesis CAN-FD CameraSCC vehicles with intermittent cluster warnings. It defaults to OFF for every vehicle; enable it manually on an affected vehicle. Reboot the device after changing it. Updated Panda firmware supporting this setting is required. Resolution of vehicle warnings has not been validated.

With CAN-FD CameraSCC, openpilot longitudinal control and corner radar enabled, valid CAN, Drive, released brakes and speed above 10.8 km/h allow periodic requests to switch on stock SCC MAIN. This applies independently of AutoEngage and Carrot cruise engagement, and these requests stop once MAIN is on. SET and standstill-resume requests retain the existing Carrot cruise engagement requirement. With CAN-FD CameraSCC and openpilot longitudinal control, the OEM SCC MAIN state used for cluster display is tracked separately from Carrot engagement intent. Steering activation follows AutoEngage initialization and the existing driver-button settings.

With `HyundaiCameraSCC=0` and no camera-SCC configuration already applied to the vehicle, receiving `SCC_CONTROL` (CAN-FD) or `SCC12` (classic CAN) on the camera bus during the current onroad session adds **Enable CameraSCC** to the CAN error alert. This is bus2, or the corresponding camera bus with multiple Pandas. The hint uses reception history and does not establish the cause of every CAN error. It never changes the setting automatically; existing disengagement and engagement blocking remain active. Select the mode appropriate for the vehicle and wiring while stopped, then verify it in the next onroad session.

On EV6 HDA2 with the ADAS ECU harness and openpilot longitudinal control, the outgoing SCC message preserves fresh front-object fields received on physical E-CAN. If the factory transmitter stops, the cluster may have no central target. With factory cruise, the original SCC transmitter owns this display.

`SpeedFromPCM` defaults to `2` (curve/camera deceleration) and affects PCM speed selection and button spamming. With mode `3`, Toyota/Lexus use stock set speed without changing longitudinal-control mode. For `TOYOTA_RAV4_TSS2_2022` using PCM with direct longitudinal control, mode `0` also applies valid stock set-speed changes and cruise resume while preserving lower deceleration targets. See [button transmission details](buttons-presets.md#button-spam).

For dPath RadarD, `EnableRadarTracks=-2` is the vision-only experiment; `-1` always uses SCC without vision matching; `0` also always uses SCC; `1` matches front radar without SCC; `2` matches front radar plus low-speed SCC; and `3` uses SCC unconditionally after front-radar/vision matching fails. Matching modes use central vision at probability `0.40` or higher when matching fails. Modes `-1`, `0`, and `3` use vision only when SCC is absent. All SCC association ignores lateral position. SCC-only modes `-1` and `0` apply no additional dPath gate to vision fallback. Legacy Mando radar variants with 32 or 64 slots are handled automatically. A new stationary front lead requires vision or a matching corner detection; continuous front-radar observation alone cannot authorize it. When a separate measured moving target agrees with the visual position and speed, that vision cannot authorize or retain a different stationary reflection. Corner corroboration must match the selected stationary object itself. For a front candidate without corresponding corner corroboration, a vision-support interruption beyond the permitted brief hold resets both the pending object and its confirmation time before confirmation starts again. An already selected moving front can remain L1 within a bounded vision-uncertainty range while the same measured track stays physically continuous; a fixed 8 m difference alone no longer discards it. A new nearer match can replace it immediately, and gaps or physical jumps reset this allowance. A distant stopped front can qualify on a gentle curve through continuous measured radar history and repeated visual position agreement. Continuous corner position/speed evidence participates in that decision. Confirmed stationary fronts can bridge visual-range noise within distance and time limits while publishing radar distance and speed.

`RadarTrackFlip` offers `0: Normal` (default) and `1: Invert left/right`. It inverts both lateral position and lateral velocity of front radar tracks for lead selection and display, preserving SCC, corner radar and vision. There is no automatic inversion by vehicle model; use it only after confirming a left/right mismatch. Restart the vehicle or reboot the device to apply it at the next OnRoad start. See [radar left/right inversion](radar.md#radar-track-flip).

In versions supporting Bosch MRRevo14F reception, detecting the Bosch message group on a Bosch MRRevo14F candidate platform (vehicle-validated only on the Elantra AD) with `EnableRadarTracks=1`–`3` enables passive reception of tracks already being transmitted, skipping startup radar-activation UDS writes and SCC ECU communication disabling. `EnableRadarTracksResult` is not updated; check actual reception, CAN validity and radar errors. Passive reception does not mean all vehicle control is disabled. See the [Bosch passive reception exception](radar.md#bosch-passive-reception).

In modes `EnableRadarTracks=1`–`3`, a confirmed departing front lead can receive bounded future headway relief in ACC when outward radar motion and a visual switch to a farther vehicle agree. See [predicted CUT-OUT behavior](radar.md).

`CarrotRadarMode` continuously tracks vehicles with the front and corner radars to detect cut-ins, then matches camera and radar information in a new way to select the vehicle ahead. On vehicles with neither corner-radar nor radar-track support, it behaves the same as the existing mode. It can change acceleration and braking, so enable it only on the same vehicle after completing validation. The value is latched when the next OnRoad session starts, so end the current drive and restart the vehicle or reboot the device after changing it. The previous `RadarMotionMode` value is migrated to the new name once on the first startup after updating.

`CarrotRadarCutInSensitivity` controls only Carrot Radar Mode CUT-IN detection: `0` disables it, `1` is insensitive, `3` is normal (default), and `5` is very sensitive; `2` and `4` are the intermediate levels. Levels `1` through `5` require `0.50`, `0.40`, `0.35`, `0.25`, and `0.20 s` of continuing measured motion evidence, while the physical future prediction remains fixed at 5.0 seconds. A front-radar track with at least 0.50 m of strongly one-way progress in its recent measured history may receive at most one 20 Hz radar-frame credit so timestamp quantization does not discard a completed dwell; small adjacent drift does not. It does not affect conventional radar mode or `EnableCornerRadar`. The value is read at the next OnRoad start, so restart the vehicle or reboot the device after changing it.

`CommaPedalEnabled` defaults to OFF. It permits the Comma Pedal longitudinal path on vehicles without ACC carrying the `CC_ONLY_CAR` flag when explicit vehicle configuration, device CAN reception, and the existing control and safety conditions are satisfied. It works only while the vehicle's **Cruise ready is off**; when Cruise ready is on, OEM cruise control takes priority and Comma Pedal control is unavailable. The shared protocol is reusable; the supplied DBC, tuning, and safety profile are for Kia Ray EV. Other vehicles require their own configuration and never inherit the Ray values automatically.

A saved change takes effect at the **next vehicle-parameter initialization**; it does not switch the running control path immediately. Comma Pedal operation on CarrotPilot has not yet been validated in a vehicle. Pedal firmware and voltage calibration are unchanged. See the [Comma Pedal diagnostic guide](../../comma_pedal.md) for the observations required at each stage.

`HardwareC3xLite` must remain off on standard C3 and C3X hardware. Enable it only on a C3X Lite, then reboot the device. The setting skips the unavailable amplifier so startup is not delayed by I2C retries, uses the GPIO buzzer for alerts, disables `micd`, `soundd`, and `loggerd`, and turns off `RecordAudio`. Normal route logging is unavailable while this hardware mode is enabled.

<a id="display"></a>
## Display

**Formosa cockpit → Display and text (顯示與字體)** lets you choose the 3D model for your own car (`vision_vehicle_model`). Leave it on **Auto** (default) to use the detected vehicle, or select a Kia or Hyundai model and paint color. The selection changes the illustration only. Vehicle identification, driver assistance and the appearance of detected traffic stay independent. In Park, the door and hatch buttons animate the model only. [Cockpit guide in Traditional Chinese](../../../tools/carrot_android/COCKPIT.md)

In **Formosa cockpit → Live View → 顯示工具列 → 顯示設定**, toggle lead boxes (on by default) and surrounding objects (off by default), or select the default, rainbow or gravel path. Choices are local to this cockpit browser. The surrounding boxes use existing device YOLO output from the road camera. This requires updated vehicle software, both models running on the USB GPU and spare CPU capacity. Missing or unsynchronized samples leave the image unmarked even when traffic is present.

Display contains 34 settings. External-HUD settings control the layout and output of separate display hardware.

`ClusterHud` (External HUD Display) switches a **direct USB HUD** on or off. A HUD connected to Jetson starts automatically even when this value is `0`, and normally turns its display off with ignition. Use the existing always-on `ClusterHudDebug` modes to keep it visible offroad. Brightness and layout settings also apply to the Jetson HUD.

ESP32-S3 Wi-Fi display support has been removed. Connect the USB display to Jetson. Supported receivers accept HUD, navigation and signal information over bounded USB transfers during inference; older receivers keep Wi-Fi until updated. Update through Git Pull and reboot both devices when the Jetson runtime changes.



The Jetson HUD shows the highest internal sensor temperature below `jetSON`, or in the upper-right corner in full-screen navigation/graph modes. If temperature data has not refreshed for three seconds, it shows `--°C`. A top-strip temperature warning starts 5°C below each sensor's configured thermal limit; reaching that limit shows an overheating warning. For example, a device configured to throttle at 99°C warns from 94°C. Check the fan and ventilation when warned. Vehicle driving alerts take precedence, and Jetson temperature remains separate from device temperature/memory statistics. This feature requires updated Jetson HUD software.

With `CarrotVisionEnabled` on, the external HUD and web camera view can be used together. Simultaneous video use may increase device load. See the [Carrot Web guide](carrot-web.md).

| Group | Parameters | Purpose |
|---|---|---|
| Information | `ShowDebugUI`, `ShowTpms`, `ShowDateTime`, `ShowPathEnd`, `ShowDeviceState`, `ShowLaneInfo`, `ShowRadarInfo`, `ShowRouteInfo`, `ShowPlotMode` | Debug, tire, time, lane, radar, and route information |
| Path | `ShowPathMode`, `ShowPathColor`, `ShowPathColorCruiseOff`, `ShowPathModeLane`, `ShowPathColorLane` | Path shape and color by driving state |
| Rainbow road | `RainbowMode` | SP-style animated path fill while lateral control is active; display only |
| Brightness/on-road view | `ShowCustomBrightness`, `ShowModelView`, `ShowCameraWithCluster` | Brightness, camera/model composition, and the on-device camera while the external HUD is connected |
| External HUD | `ClusterHud`, `ClusterHudBrightness`, `ClusterHudOrientation`, and related `ClusterHud*` settings | Supported TURZX HUD layout, live brightness, screen rotation, camera, radar, and encoder options |

**Icon sizes on the driving screen** (`device_gpu_icon_size` and `device_wheel_icon_size`, 100 % by default) set the size of the eGPU sign at the top right and of the steering wheel with the carrot on the C3X and C4 screen. **Together** (`device_icons_linked`, on by default) changes both at once, from 60 to 180 %. **Separately** gives each its own size, up to 220 % for the eGPU sign and 180 % for the wheel. Open **Device screen** on the web home page, or **Display and text** in the Formosa cockpit app. The icons on the device follow while you drag. The eGPU sign is only shown on the driving screen with an eGPU connected. Neither icon covers the turn banner, the speed or a warning.

**Traffic lights from the map** (`vision_map_signals`, on by default, Taiwan only) shows where the next traffic light on your road stands: its distance from 200 m and a grey light on the road from 95 m, on the device and in the cockpit, plus grey icons on the cockpit map. Grey means that only the place is known. The color always comes from the camera, which then lights up the same one. Lights missing in the map still appear as the camera sees them. On a motorway without lights, tail lamps and signs taken for one are left out. It needs map data around the car, changes the picture only and never braking or stopping.

**Other road data of the map** (Taiwan only, on by default, display only, one hint at a time) needs map data around the car:

- `vision_map_exits`: name and distance of the next exit from 2 km on motorways and expressways, with the lanes that lead out where the map knows them.
- `vision_map_bridges`: walls rise beside the road on bridges of 100 m and more, with the remaining length.
- `vision_map_notices`: distance to fixed speed cameras, level crossings and unpaved stretches. The map is incomplete: no hint does not mean that there is none.
- `vision_map_crossings`: zebra crossings without lights on the road of the dynamic 3D view, at an approximate place.
- `vision_map_limits`: a grey ring with the limit of the map on motorways and expressways while neither the car nor the navigation tells one. It never changes the set speed.
- `vision_map_places`: stations, airports, schools and hospitals on the cockpit map.

**OSM surroundings in dynamic 3D** (`vision_osm_world`, on by default) draws the real roads, buildings, water and green areas around the car in the dynamic 3D view of the device, the web driving page and the classic cockpit, and moves them with the car. **Drive** in the Formosa cockpit, also on Android Auto, shows the plain scene of the device without any map: road, vehicles, the planned path and, below 20 km/h, painted parking spaces. It needs a GPS fix of 15 m or better. The installed offline map is used first. Without it, the device requests the tiles around the car from OpenStreetMap, which reveals the approximate area to that service, and keeps up to 256 MB of them so that roads driven before also work offline. Building heights are illustrative. The 3D scene on the C3X and C4 screen follows the same switch, but only shows map data that is already on the device. The view is a display only; the model and driving assistance do not use it. Turn it off in the web view settings. Tunnels still come from the installed map then.

`RainbowMode` defaults off. Enable **Rainbow Road (SP style)** on the device Toggles screen, or search for it in Carrot Web / CarrotAssist. C3/C3X and C4 apply it without restarting, when lateral control is active. Turning it off restores the existing path mode and color. It changes only path fill and preserves geometry, steering, cruise control and alerts. The web / APK rainbow uses the separate `vision_rainbow_lane` display preference.

After changing the setting remotely, allow the device UI's regular parameter refresh. Enabling the display preference does not activate lateral control; the normal path remains visible until lateral control is active. Install the software update and restart the device once before first use; subsequent rainbow-toggle changes do not need another restart.

For RAV4 2022 with the ARS display stream, `ShowRadarInfo=3` on the standard device
driving screen also shows adjacent-lane objects separately from control leads. Modes 1/2
and other receivers retain their behavior. A marker does not mean braking-target selection
or Toyota corner-radar support. See the [display conditions](radar.md).

USB external HUD output is fixed at **10 FPS**; while the eGPU is active, rendering, encoding, and USB output switch to **5 FPS**. Changes to eGPU activity apply automatically; changing the H.264 encoder rate restarts the HUD. `ClusterNaviMapFps` remains a separate setting for Android map input.

Onroad, the main UI uses CPU 6 and the external HUD uses CPU 7 with low-priority normal scheduling (nice 19). Offroad, both return to CPUs 0–3 so CPUs 4–7 can enter power save; always-on debug output follows the same rule. FPS selection, CPU selection, and realtime priority settings have been removed, and previously stored values are ignored. Actual refresh rates may fall below the output cap under load.

`ShowPlotMode` selects an on-road diagnostic graph; `0` turns it off. Modes `4` and `5` both use the primary lead vehicle (`radarState.leadOne`), and the mici device display also updates these graphs when the lead message values change.

| Color | `4`: Lead acceleration/relative speed | `5`: Lead acceleration/jerk |
|---|---|---|
| Yellow | First planned ego acceleration `longitudinalPlan.accels[0]` (m/s²) | Actual ego acceleration `carState.aEgo` (m/s²) |
| Green | Estimated lead acceleration `leadOne.aLeadK` (m/s²) | Lead acceleration `leadOne.aLead` (m/s²) |
| Orange | Relative lead speed `leadOne.vRel` (m/s) | Rate of change of lead acceleration `leadOne.jLead` (m/s³) |

Negative relative speed means the gap is closing; positive relative speed means it is opening. Lead values display as zero when no lead is detected, and this setting changes only the diagnostic display, with no effect on vehicle control.

An APN label remaining in the `ShowRouteInfo` description refers to route-input state. It is not an indication that CarrotMan or CarrotLink is supported.

`ShowCameraWithCluster=0` keeps the existing default: while the external HUD is connected, the on-device camera is hidden. Set it to `1` to show the on-device camera video.

`ShowModelView` (Driving Screen Layout) selects the C4 view: `0` camera + lanes/path, `1` camera only, `2` lanes/path on a black background, or `3` hide both. Lane/path graphics include lead-vehicle markers. It applies at every brightness setting, including automatic and 100%, with no additional wait after entering driving mode. Changes while driving appear within about five seconds without rebooting. Speed, alerts, and driver status stay visible; camera capture, driving decisions, and vehicle control are unchanged. This setting does not apply to C3/C3X. While an external HUD is connected, `ShowCameraWithCluster=0` hides both the on-device camera and lane/path graphics regardless of this choice.

`ClusterHudBrightness=0` follows camera exposure automatically; values `1` through `100` select fixed brightness. `ClusterHudOrientation` supports only `0` (0 degrees) and `2` (180 degrees); values `1` and `3` are ignored. The running TURZX process checks both stored settings every 100 ms. Brightness applies live; a managed H.264 orientation change automatically restarts the HUD and applies it through the capture-compatible stream setup.

`ClusterHudPanelLayout=0` places the driving view selected by `ClusterHudCameraViewMode` on the left and the information panel selected by the screen, debug, and navigation state on the right. `1` swaps them, placing information on the left and the driving view on the right. The running HUD applies the setting within about one second without a restart. Modes without two side regions, such as the full-screen graph and full-screen navigation, are unchanged. `ClusterHudDebug` forces always-on output and optional debug UI or navigation input; any resulting debug or navigation information panel follows the selected layout.

While the external HUD is connected over USB, `ShowCameraWithCluster=0` switches the on-device driving view on both regular C3/C3X hardware and mici to a black background and skips camera-video and model-path rendering. Setting it to `1` removes that connection-specific suppression and uses the normal on-device camera and on-road rendering path. A live change takes effect within about five seconds. Speed, speed limit, driver state, alerts, and the driving-state border remain visible with either value, and the option has no display effect after the external HUD disconnects. With value `0`, `camerad` and model input continue running; only duplicate rendering on the device display is reduced.

The final `ClusterHudScreenMode` layout is:

On `thftgr/carrot-wip-cluster`, onroad P selects the parking screen and R selects the reverse reference screen ahead of the selected mode. P shows the clock, tyre pressures, trip statistics and available battery level; R shows a steering-based guide and blind-spot state. Other gears and offroad restore the existing `carrot-wip` display. The driving layout and device-screen sleep behavior are unchanged.

P/R car images follow the detected supported vehicle, falling back to EV6. Reverse lines use illustrative EV6 geometry; they are not rear-camera video or obstacle detection. Create `/data/ev6_park_screen_off` or `/data/ev6_reverse_screen_off` to disable only that screen. `/data/ev6_weather_off` disables parking weather queries. Weather uses the last position rounded to approximately 1 km for Open-Meteo and caches results for up to one hour.

- `-1` uses the full width only in 3D camera views `0` and `1`, with no information panel or world shift. Left-side HUD items retain their margins, right-side gauges and TPMS align to the physical right edge, and the clock, world, and turn signals use the full-display center axis. In road-camera view `2`, it behaves exactly like mode `0`, including automatic navigation/report selection and `ClusterHudPanelLayout`.
- `0` is the default screen. It shows navigation while live navigation is received and automatically shows the driving report otherwise.
- `1` is the general live-debug screen, grouping delay, torque, steering, and lateral-plan state into four 2×2 cards. In 3D camera views, the world and driving HUD use the same 1124 px driving region as mode `0`, while the four cards fill the opposite 792 px information region. The acceleration, steering, fuel, and DEF gauges plus TPMS remain inside the driving region's right edge.
- `2` is the fixed system-debug screen. Its detail card shows the network address, output resolution/frame rate, camera state, memory capacity, and per-core CPU use. Its system-health card adds 2×2 circular gauges for CPU load, temperature, memory, and disk use, plus the device pitch/yaw target and numeric angles. In 3D camera views, the world and driving HUD use the same 1124 px driving region as mode `0`, while both cards use the opposite 792 px information region. It remains fixed regardless of connected, live, disconnected, or debug navigation state and never switches automatically to navigation, `NAVI DISCONNECTED`, the route overlay, or the driving report.
- `3` disables the driving scene and shows the `ShowPlotMode` graph at large size.
- `4` fits the 3D world and driving HUD into the same 1124 px driving region as mode `0` and uses the complete opposite 792 px information region for the graph. The acceleration, steering, fuel, and DEF gauges plus TPMS remain inside the driving region's right edge. Swapping the panel layout exchanges the graph and driving regions together.
- `5` always shows the driving report.
- `6` shows external navigation fullscreen.
- `7` keeps the driving view on the left and the grayscale Nav model map on the right. It preserves the camera/3D view, speed, steering information and alerts while reusing the shared map image. Missing route, GPS, or map data produces a black image or waiting message. The display refreshes at most twice per second; this setting does not select the driving model.

`ClusterHudScreenMode=5` shows a live driving report in the information panel. In default screen mode (`0`), the same report is shown automatically while no live navigation is being received, and the navigation panel returns when reception starts. The report background, cards, outlines, primary text, secondary text, and unavailable-value colors follow the active `ClusterHudTheme`, including Auto, Dark, and Light modes. Its large card summarizes driving time, distance, average and maximum speed, the automated-driving ratio, maximum acceleration/deceleration, and hard acceleration/braking/corner counts. The small card presents CPU load, temperature, memory, and disk use as a 2×2 set of circular gauges. Its lower target plots the stored device pitch (P) vertically and yaw (Y) horizontally relative to the calibrated center while retaining the numeric angles. The driving area retains the branch, network address, and frame-rate status; the core-usage text is omitted when it would overlap the report. In road-camera view, detected vehicles are enclosed by transparent rounded frames whose border retains the existing detection color; ungrouped radar detections use smaller transparent rounded markers in their source color. Vehicle frames use one lightweight outline, and frames that would be partially projected at the screen edge or stretched by a noisy radar heading are omitted.

The external HUD follows the device `LanguageSetting` and updates driving-report, driving-mode, and navigation status labels live in Korean (`ko`) or English (`en`). Other language values, including Chinese, fall back to English. With `IsMetric` enabled, vehicle/cruise/limit speeds, navigation, radar labels, and the driving report use `km/h`, `m`, and `km`; with it disabled they are converted to `mph`, `ft`, and `mi`. Acceleration and temperature remain `m/s²` and `°C`. Both settings are polled about once per second and do not require a HUD restart.

The enlarged driving-mode text beside the speed display has no background or border and remains above the final speed digit. Its text is green for Efficiency, orange for Safety, white for Normal, and red for High Speed. The gear badge also has a transparent center, retaining only its letter and outline. The upper-left steering/LFA, Wi-Fi, and clock row keeps extra outer and inter-icon spacing, and the speed-limit sign is offset slightly left.

`ClusterHudTheme=1` (Dark) renders the normal HUD's empty background in the same pure black used behind maps and while navigation is disconnected. Auto (`0`) uses the same dark palette from 18:00 to 06:00. The road, gauges, and regular information panels retain distinct dark shades for separation and readability.

On Hyundai/Kia CAN-FD hybrids, the external HUD's green `EV` indicator is enabled only when ECAN `0xFA` and `0x230` are both present with DLC32. It decodes the four-bit hybrid power-flow mode in `0x230` and shows `EV` for the observed motor/regen modes 1, 2, and 6. The normal HUD shows it between vehicle speed and cruise-set speed; full navigation intentionally omits it. The indicator remains hidden for other mode values and when the capability or sample is missing, invalid, or stale.

The normal external HUD also shows the current driving mode beside the traffic-state dot above vehicle speed. `MyDrivingMode` value `1` is a green Eco badge, `2` an orange Safe badge, `3` a white Normal badge, and `4` a red High badge. The badge is hidden for an unavailable, invalid, or stale `longitudinalPlan` and for values outside that range; full navigation omits it. The adjacent red or green dot is an independent model traffic-state indicator, not a driving-mode state.

The normal and road camera HUDs use the same fixed TPMS position below the acceleration, steering, fuel, and DEF gauges. The pressure font size is unchanged, with each value placed inside one of the enlarged tires of a simple toy-car diagram. The whole display is hidden only when all four pressure values are unavailable; an individually missing value shows `--`. Pressures below 31 psi are red, and no surrounding card or outline is drawn. When external navigation is active or its dashboard is connected, a green `NAV` appears below the Wi-Fi icon instead of the former lower-right `NAVI` label. The center clock, EV indicator, and fuel/DEF gauges remain unchanged.

### Carrot Vision AR and replay navigation events

Carrot Vision provides separate **Show AR** and **AR debug** controls outside the `carrot_settings.json` catalog. **Show AR** overlays driving guidance on the Vision video and requests the additional real-time data only while it is enabled. **AR debug** adds a troubleshooting panel with sign, anchor, and draw counts, the current blocking reason, and copyable history.

The Replay event timeline also identifies Carrot Navi connection and route-session changes, current and next maneuvers, lane guidance, road-safety alerts, average-speed zones, traffic signals, and intersection guidance. These entries are labels for reviewing transitions recorded in the replay.

<a id="system"></a>
## System

`HotspotOnBoot` is also on the device screen: **Network → Advanced → Turn On Hotspot Automatically** on the C3X and **Network → automatic hotspot** on the C4. It starts the saved WPA2 hotspot once the SIM is ready and cellular data is connected. It checks in the background, retries failed activation with backoff, and uses NetworkManager shared IPv4 (DHCP, DNS and NAT) so connected devices can use the cellular connection. A hotspot turned on by hand shares a SIM of your own too, without a comma account; only the data of a comma SIM is not shared that way. The existing hotspot name/password, APN, roaming and metered-upload settings are retained. One Wi-Fi radio switches from joining Wi-Fi to hosting the hotspot; reconnect viewers to the device hotspot. Turning tethering off manually pauses automatic startup until this option is disabled/re-enabled or the device restarts. Turning the option off closes a hotspot managed by this option. A temporary cellular outage keeps the local hotspot available. Cellular plans/APNs must permit tethering; SIM presence alone is insufficient. Runtime checks apply in about five seconds; an older installed program needs an update and restart first.

The 12 system settings cover recording, power, network, maps, sound, and software menus.

| Group | Parameters | Purpose |
|---|---|---|
| Recording and power | `RecordRoadCam`, `MaxTimeOffroadMin` | Road-camera storage and delayed shutdown |
| Network and map | `HotspotOnBoot` | Boot hotspot |
| Sound | `SoundLanguageSetting`, `SoundLanguageVolume`, `SoundVolumeAdjust`, `SoundVolumeAdjustEngage` | Prompt language and navigation, general and engagement volume |
| Software | `SoftwareMenu` | Carrot Web software-menu availability |

`MaxTimeOffroadMin` is also on the device under **Software & power > Auto power off**, next to **Power Off**. 0 turns the device off about 30 seconds after the car is off; values of 1 to 5 minutes all wait 5 minutes. A device started without a drive stays on for its first hour. A low car battery turns it off earlier.

Check storage use for recording and network use, heat, and privacy before enabling live streaming.

`SoundVolumeAdjust` changes general sound volume. DM's first audible warning has a 70% minimum output gain; its final warning always uses 100%, regardless of volume settings or ambient-noise attenuation. The preceding visual-only notice remains silent. See [driver monitoring](driver-monitoring.md) for details.

**Navigation Voice Volume** (`SoundLanguageVolume`) is beside **Sound Language** in System → Sound. It adjusts turn, slowdown and 1–10 countdown speech from 5–300%, in 5% steps; 100% preserves the existing level. On the device it multiplies general volume and ambient-noise adjustment; browser playback multiplies the separate Web volume slider. Warning tones and engagement sounds keep their existing controls, including DM's protected gains. Changes apply within about one second without restarting. Increase gradually while parked; boosted device samples are limited to the output range, so excessive gain may distort speech.

Experimental DM switches to standard monitoring for 20 seconds only when moving traffic first appears after an absence. Additional vehicles do not extend it; experimental monitoring then resumes, with no empty-road bonus while traffic remains.

## Signal Assistance Mode (Trial)

`SignalAssistMode` defaults to `0`. Mode `0` disables auxiliary signals; `1` enables recognition, display, alerts and the stopped-red departure veto; `2` also enables moving-red preparation.

The stopped-red departure veto is limited to stopping and creeping at up to 5km/h. Above 5km/h, its previous stop memory is cleared so losing a lead after departure cannot reactivate that stop. This does not confirm green or authorize acceleration; normal model and lead control and explicit driver holds remain active.

Mode `2` gradually requests acceleration toward approximately −0.5m/s² after qualifying red evidence, with no lead, pedal input or turn and a speed above 5km/h and below 82km/h. At night, at least two persistent red lamps must have compatible placement and road-direction support; inferred housing size is not used as a stopping distance.

Preparation releases when red evidence disappears or conflicts with green. The existing driving model still controls stopping toward the stop line; this trial does not guarantee deceleration or stopping at every red signal.

## Safe adjustment order

1. Record the current value in Carrot Web.
2. Save both a baseline profile and a file backup.
3. Write down the parameter, previous value, and reason for the change.
4. Change only one item by one `unit` step.
5. If a restart is required, restart only while parked and off-road.
6. Repeat the same test in a permitted, controlled environment.
7. Restore the previous value or baseline profile immediately if the result is worse or unclear.

See the Wiki [Tuning introduction](https://github.com/ajouatom/openpilot/wiki/Guide-Tuning) for the recommended steering and longitudinal adjustment order.

### Nav map and destinations on carrot-wip

Open **Tools ? Nav Map / ?? ??** in Carrot Web to view the map, search/select a destination, or clear it. No account or key is needed. A destination survives a restart for up to 12 hours and ends on arrival. A connected external navigator owns both TBT and route; a missing external route is never replaced with our own route.

Search and routing run on the device with OpenStreetMap data and Valhalla. Tap **Download navigation data** once (about 200 MB, Taiwan only); it also downloads by itself when parked on an unmetered network. After that no network is needed and no query leaves the device. There is no live traffic. House numbers, shops, stations, streets and crossings of Taiwan are covered. A house number the map does not have shows the nearest one and is marked as approximate.

The map is generated onroad with usable position and guidance. USB screen mode `ClusterHudScreenMode=7` displays the same image beside the driving view, on the right. N16 Nav uses navigation inputs on both eGPU and Jetson. Flip Flop, Light speed and Light speed 2 do not support NOO; the internal CD210 and driver-monitoring model are independent. Three routes (fastest, no freeways, shortest) can be compared before the start, with up to five stops; while driving the cockpit lists places beside the route with the time they cost and accepts no typing. The live view of the cockpit draws arrows on the road close to a turn; they follow the map and GPS and are only a hint. See [design and validation limits](../../nav_model_integration_20261012.md).
# Lead brake lamp observation (trial)

> The restored 86e498fa3 eGPU settings do not include the Chestnut 12 V rating dialog. The firmware check accepts only custom ed4e39b7-CLEAN.


**Lead Brake Lamp Observation** (`LeadBrakeLights`) in Traffic Light settings
defaults OFF. ON displays/logs a central brake-lamp candidate on the immediate
radar/vision-matched lead in signal assistance modes 1/2. The USB/HUD road-camera
view shows `BRAKE?` for a candidate and `BRK ?` for unknown; unknown never means
verified brake-off. Mode 0 disables this processing too. Turns, uncertain or
missing leads, and busy signal iterations are skipped.

This is display/logging only, with no braking, stop or departure command.
The new Params key requires the normal build after updating. The current road
camera supplies 20fps. Reduced processing overhead does not establish sustained
20Hz detection; this change does not promise 20Hz or 50Hz detection.

## Automatic turn signals (supported vehicles)

`AutoBlinkerControl` — Settings > Driving > Steering > Lane Change (Auto Turn). Default: 0. Currently limited to the Ioniq 5 PE, Jetson and PEAK USB-CAN/B1 profile on carrot-wip. Cruise CANCEL stops automatic indicator requests and releases an automatic hold. Parking maneuvers no longer trigger an indication until SET/RES or +/− clears the cruise cancel state. The stock lever and explicit Bluetooth indicator buttons remain available.

ATC indication starts at audioTurn and persists through stops. A fresh cue can start at a full stop in Drive when lateral permission remains valid and steering is fault-free. After the receiver confirms send completion, both lamps staying off for 1.5 seconds permits one recovery attempt per turn, including an initially unlit request. Driver cancellation, communication failure or an unconfirmed send forbids retry. A fresh opposite-turn cue waits at most three seconds for physical completion of the preceding turn.

When a usable TBT point and raw vehicle GPS are available, passage evidence supplements physical turn completion. Continuing straight sufficiently beyond a closely passed point cancels the indication without replaying the same audioTurn. Accuracy, continuity and direction checks disable this location-based cancellation for poor GPS, missing points or curved approaches. Fresh navigation status reporting guidance ended or off-route also releases automatic indication. Physical lamps and road behavior still need validation.

### Behavior

Controls physical lamps on supported Jetson USB-CAN/B1 vehicles. Operating the stock lever ends the owned request.

- **0:** Disables automatic control; Bluetooth one-touch remains available.
- **1:** Holds signals started by Bluetooth at or below 5 km/h until turn completion, and indicates from the ATC audioTurn cue through intersection stops until the vehicle turns and the steering returns near center.
- **2:** Also indicates from actual ATC lane-change start through completion. Waiting does not activate the lamps.

### Usage

Map remote buttons to Turn on left/right indicator. During a hold, the same button cancels and the opposite button switches direction.

Check illumination and cancellation while parked first. Basic one-touch remains available while driving; this setting does not change steering or lane-change admission.

### Reference

Bluetooth turn completion requires steering at least 30 degrees toward the selected turn, then returning within 10 degrees for 0.4 seconds while moving. Departure alone does not cancel; the maximum hold is five minutes. ATC turns also require at least 20 degrees of measured heading change toward the turn while moving. Stopping or losing turn desire alone does not cancel. Waiting requires continued lateral permission; driver cancellation, navigation cancellation before physical entry, and stale inputs still release the request.

USB-CAN requests the initial blink; the existing vehicle indicator-hold function maintains it. Input, vehicle-state or communication loss expires the hold request. A rapid opposite input waits for the current OEM sequence to end, keeping only the latest request for at most 3.2 seconds. Cancelling a hold may still allow the remaining OEM flashes to finish. Existing lane-change settings may react to the actual lamp input.

A hold-start request without confirmed lamp activation expires after four seconds, allowing the next button press to start a new request.

`AutoTurnControlRightLaneChange` under ATC details adds to modes 1 and 2 and triggers the physical right indicator before a TBT right turn or right fork, at 10km/h or above and within the configured distance, until turning starts. It requires the supported USB2CAN indicator setup, a right lane, fresh OEM BSD and right-front gaps of at least 5 m both now and after three seconds; existing manual/Bluetooth lane-change behavior is unchanged. See [lane changes](lane-change.md).

`ManualTurnIndicator` requests an indicator when driver steering and vehicle rotation agree. The wheel must reach 42 degrees and move at least 22 degrees from the start of steering. Detection resumes two seconds after the previous indication last renewed its hold, once both lamps have also been off for one continuous second. The setting defaults to off and can detect parking turns. [Manual turn conditions](lane-change.md)

Manual boundary tracking checks brief boundary retreat for 0.15s. If manual-turn conditions are also met, the same indication continues through turn completion. Model-turn indication additionally requires at least 15 degrees of same-direction steering and 3 degrees/s of measured rotation.

`AutoTurnControlRightLaneChange` remains the separate ATC distance add-on. `ManualLaneChangeIndicator` detects manual lane changes from 5 km/h and retains recent driver intent for up to 1.5s. The left side excludes centre lines using fresh white-line classification; the right requires at least 2.5m from the target boundary to the road edge. Outer-line probability is not required. It never requests automatic steering. See [lane changes](lane-change.md).

The manual lane-change indicator can request again after at least three seconds, one continuous second of lamp extinction and fresh steering/approach conditions. Automatic-steering feedback isolation remains at least 12 seconds.

An ATC recovery attempt has a new four-second activation deadline. It does not extend the five-minute maximum measured from the original request.

`ModelDesireIndicator` and `ModelPathIndicator` are separate default-off indication-only options. See [lane changes](lane-change.md) for TBT distance holding and each feature’s start/end conditions. At 30 km/h or above, the two nearest model forecasts can also trigger an indication when both predict the same lane change with at least 65% probability and both measured lane boundaries show the vehicle approaching that side. A forecast alone does not light the indicator or request steering. After forecast-based initiation, widening lane lines at a fork do not end the hold while the model and measured motion still indicate the same direction. Fading or opposite intent ends the fork hold; cruise CANCEL releases it immediately.

Manual indication projects 0.3s of measured boundary approach, advancing the centre-to-boundary threshold by at most 0.3m. Existing speed, centre-line and road-edge gates remain.

After confirmed turn entry, the TBT indicator ends its hold as the wheel returns within ±15 degrees while moving, without waiting for the remaining 30m. Pre-turn traffic-light waits remain held; see [lane changes](lane-change.md) for the entry conditions.


The ATC right lane-change distance uses 0m for off and 50m steps up to 500m. The former ON setting migrates to 250m at restart.

## Lane-change notices and observed completion

Vehicle and connected Web/APK Vision now show lane-change forecasts, preparation, execution and end results independently of automatic indicator settings. An observed boundary crossing followed by stable target-lane centering ends the current lane-change desire; weak observations produce an unconfirmed result. These notices neither operate indicators nor initiate steering. Existing queued driver requests, takeover and blind-spot warnings remain. Fresh CAN/state, Drive, active lateral control and at least 30 km/h are required; existing alerts have priority. Update and restart vehicle source. See the [conditions, limits and verification guide](../../LANE_CHANGE_NOTICES.zh-TW.md#english).

## Interface language

Carrot Web supports Korean, English, Simplified Chinese and Traditional Chinese. Choose **Tools > Language > 繁體中文** for Traditional Chinese. Device UI language is a separate setting and may require a reboot. Translated setting names, summaries and choices retain the same numeric values, bounds and activation timing. Traditional Chinese detailed guides are bundled with this branch and selected independently of the upstream Wiki index.

Traditional Chinese direct speech in CarrotAssist TW 0.2.13 can search exact catalog titles and assign bounded integer values, including the numbered results currently visible on screen. It retains the same local permission, prepare/commit validation and readback. Update the device code together with the APK; see [Traditional Chinese voice commands](carrot-assist.md#traditional-chinese-direct-commands-tw-0213).


## Traditional Chinese reference

Selecting Traditional Chinese (`zh-tw`) loads the 212 per-setting reference pages bundled with this branch. These pages use the same verified index, page hashes and Markdown validation as the published Wiki. They remain available without an external Wiki connection; imported manual sections retain their review status. Other languages continue to use the published Wiki. Open Tools → 繁體中文完整操作說明 for the complete Traditional Chinese feature guide.


## FormosaLink on carrot-wip

Open Device → FormosaLink (C3X) or Settings → FormosaLink (C4) for independent QR pairing. `FormosaLinkEnabled` defaults on for the background agent; pairing remains required. `FormosaLinkRemoteWeb` is a separate, default-off local grant for the full native Carrot web, including its existing tools and terminal. It requires fresh parked/ignition-off state and closes when permission, ownership or state expires. `FormosaLinkRemoteSettings` does not grant full web access. The portal's Carrot adapter reports health; setting edits use Carrot's own web validation. The Live section provides owner-leased wide-road/driver MJPEG video. Update the device and IIS backend together; see [deployment and limits](../../../formosalink/docs/CARROT_REMOTE.md).

**Parked guard** (`FormosaLinkSentry`, System → Camera, also in the cockpit under Settings → Device and on the FormosaLink site; off by default) starts about a minute after the ignition is off. The device compares the pictures of the wide and cabin cameras itself. When something moves close by it sends about ten seconds of small pictures to the paired account, which can show a notice. Choose very close only, normal or sensitive. It needs pairing and lasting power such as comma power, uses the car battery, pauses below 11.8 V and stops when the device turns off at its parked time limit. It never runs while the car is on.

**Show speed signs read by the camera** (`ShowCameraSpeedSign`, Display → On-screen Info; off by default, metric only, from the next drive) shows a speed limit sign on the driving screen and in the cockpit after the road camera read the same value three times. It is display only. **Camera speed sign ceiling** stays a separate experimental setting and is the only one that lets the planner use a sign. Signs can be misread; follow the real ones.

## Low-speed radar and lat2v

> With the external preference selected on C4, the 100 W lat2v package requires the confirmed 180 W profile. Park to prepare ETCW first. A verified ETCW cache can substitute at drive startup when lat2v is unavailable. Verify the actual source before relying on any displayed installation state.

While lat2v loads on C4, extra camera classifications in the 3D view pause to free system RAM. If RAM or recording disk space reaches its reserve, lat2v waits before retrying. The cockpit shows which resource triggered the stop when the device recorded that information.

The Chestnut USB bridge can stay connected after the GPU loses 12 V power. Before scanning recordings, parked lat2v replay checks the supply when telemetry is available. If the voltage is low or a power fault is present, the downloaded diagnostics include the measurement and its timestamp under `parked_replay_power`.

**lat2v ready · waiting to switch** means the external model has produced usable plans continuously for three seconds. While steering or cruise assistance is engaged, the internal model continues to supply the driving action. Both must be inactive and the plans must still be valid for the handoff. If the device asks you to take over, take control. Once parked, download diagnostics from the lat2v card to see the last worker attempt, the name and exit code of any expected process found stopped, and recent saved process exits. A missing current model sample is reported as `null`.

Select **lat2v (Nvidia)** under **Large model · eGPU** on the parked C4 or in Carrot Web. The C4 can download and check the pinned runtime, weights and published RX 9060 graphs while the Chestnut is disconnected. Downloads resume offroad. **Next boot** means the files are prepared and the selection is saved. Keep **Prefer external large model** selected and restart the C4 once. No recorded drive or parked replay is required.

If the selected eGPU model is not in use while the car is on, the eGPU status card in Carrot Web names the cause: **eGPU stopped: vehicle voltage too low**, **eGPU not detected**, **eGPU USB connection too slow**, or **Waiting for eGPU power**. Low voltage means the 12 V supply fell below 11.9 V (11.4 V on Toyota and Lexus, 11 V on the RAV4 Hybrid); the eGPU then stays off until both the device and the eGPU have read at least 13 V (12.7 V on the RAV4 hybrid, where a short dip is allowed) for 30 seconds, the car is in P and driving assistance is off. It comes back by itself up to three times; after that, restart the device. An eGPU stopped for any other reason, such as too much current or heat, always needs a restart.

If lat2v was selected before the C4 booted, the C4 remembers that choice while it prepares the package. A drive started before the package is ready uses the internal model. Once preparation finishes while parked, the next drive can start lat2v on the same boot.

Onroad, a powered 5 Gbps Chestnut with an 8 or 16 GiB gfx1200 GPU starts the selected model automatically, including after a late USB connection. The live worker checks the board, loads the weights and warms up. Stable, recent predictions and inactive controls are required to switch from the local model. **Export lat2v diagnostics** reports installed files, bridge speed and current output independently of any recorded replay.

The [lat2v guide](../../../openpilot/selfdrive/alpamayo/README.md) describes selection and fallback. LowSpeedRadarGuard adds the low-speed longitudinal and turn-request limits described in the [radar guide](radar.md).

### Sorento ccNC signs and speed limits

Enable **Show OEM traffic signs and speed limits** to retain factory signs, including their supplementary plates. On the Sorento 2024–25 without HDA II using camera SCC and openpilot longitudinal control, an empty metric speed-limit display can use a current posted limit from the selected navigation provider. An expired or unknown navigation limit clears the fallback number. The cruise set speed is separate.

In Daily driving, choose FormosaPilot 1.0 · Autospeed under Cruise speed planner. The separate camera sign ceiling is off by default. [See its limits and reset behavior](speed-deceleration.md).
