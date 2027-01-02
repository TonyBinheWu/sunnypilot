# Carrot Web User Guide

For Android device discovery and the ChatGPT voice setting assistant, see the [CarrotAssist guide](carrot-assist.md). Live setting reads and changes require both local device permission and ChatGPT connection authorization.

[한국어](../ko/carrot-web.md)

### Learn from manual drives

Open **Logs → Dashcam → 個人駕駛偏好回放** and enable learning for your own drives. The small model learns following time and the onset of deceleration on the device while both steering and speed are under manual control. It scores predictions before updating and saves progress across trips. Choose a separate route to compare braking predictions with recorded driver actions. The results are for feedback and replay. Turn learning off when another driver uses the car.

Carrot Web is a local web interface for viewing and managing carrotpilot from a phone, tablet, or PC connected to the same network as the device. It provides driving status, settings, logs, updates, and diagnostic tools.

> [!WARNING]
> Do not operate Carrot Web while driving. Change settings, select logs, enter terminal commands, and run tools only after parking safely.

## Connecting

1. Connect the carrotpilot device and your browser device to the same Wi-Fi network or hotspot.
2. Find the carrotpilot device IP address.
3. Open `http://device-IP:7000` in the browser.

Example: `http://192.168.0.25:7000`

Select the white carrot icon on the device to show a large QR code for its current address. On C3, use the bottom-left button; on C4, use the bottom status-icon row. Scan it with a phone on the same network to connect. If the device IP changes while the QR screen is open, both the QR code and displayed address update automatically. Long addresses scale to fit instead of being shortened. The last QR refresh time appears below the address as numeric `HH:MM:SS`, with the 30-second auto-close countdown on the right. Tap the QR screen to close it, or leave it open and it closes when the countdown reaches zero.

Carrot Web is a local device-management interface. Do not expose it directly to the internet or give its address, a remote-support link, or terminal access to an untrusted person.

## Pages at a glance

Navigation may appear as a left rail on a wide display or a bottom bar on a portrait phone.

| Page | Main purpose |
|---|---|
| Drive | Live road video, HUD and driving data, screen-recording control, and recorded-log replay |
| Settings | carrotpilot and device settings, search, favorites, profiles, and change history |
| Tools | Vehicle and language selection, web layout, Git management, backup/restore, and system actions |
| Logs | Dashcam routes, playback, analysis and upload, plus screen-recording playback and download |
| Terminal | Device terminal and time-limited remote-support sessions |

Some controls or content may be absent depending on device type, driving state, branch, and browser capabilities.

## Drive page

The Drive page displays live video and driving state. Its usual layout contains road video and an auxiliary information area. Use `Tools > Web Settings` to adjust split direction, visible areas, and content.

### Live video and HUD

With `CarrotVisionEnabled` on, you can start the web camera view while the external HUD is enabled. Simultaneous video use may increase device load; if video stutters, stop the web camera view and compare.

- Select `Start Drive Vision` to begin connecting to the camera stream.
- The HUD may show vehicle speed, set speed, speed limit, following gap, lead vehicle, and driving alerts.
- Enable or disable AR in `Tools > Web Settings`.
- If another browser owns the video stream, the page may say that it is in use elsewhere. Select `Use here` only when you intend to move the stream to the current browser.
- A parked device or unavailable camera/driving data produces a waiting state instead of live video.

The web video and HUD are reference displays. Always prioritize the vehicle's actual warnings and the road ahead.

The following-distance bar and its 25 m label show the current dynamically adjusted following target. This differs from measured lead distance and is hidden without a valid lead. See [following-gap settings](cruise-gap.md#following-gap).

### AR display and diagnostics

- Enabling **Show AR** in `Tools > Web Settings` overlays Carrot Navi driving guidance on the Carrot Vision video and requests additional real-time pose and position data only while it is enabled.
- **AR debug** shows sign, anchor, and draw counts plus the current blocking reason, and can copy or save its diagnostic history.
- The replay event timeline distinguishes recorded Carrot Navi connection changes, current and next maneuvers, lane guidance, road-safety alerts, average-speed zones, traffic signals, and intersection guidance.

### Layout

`Tools > Web Settings > Layout` controls:

- horizontal or vertical split;
- split view, Area 1 full screen, or Area 2 full screen;
- road video or another supported content type in each area; and
- swapping the two areas.

A fresh install starts with **Area 1 full screen** in both orientations: Area 1 is **Carrot Vision** and Area 2 is **Carrot Navi**, so the Drive page shows Carrot Vision full screen. Switching to Split divides landscape 70% / 30% and portrait 50% / 50%.

**Default** restores both orientations to **Area 1 full screen** with Area 1 Carrot Vision and Area 2 Carrot Navi.

Unavailable content reports waiting, recovering, unavailable, or unsupported. Changing the web layout does not change vehicle-control behavior.

### Starting and stopping a screen recording

The `Record` button on the Drive page toggles the device `ScreenRecord` state.

1. Select `Record` to start.
2. Confirm that a `REC` badge appears on the Drive navigation button.
3. Select `Record` again after capturing the required behavior.
4. Open `Logs > Screen Record` to play or download the saved file.

A screen recording helps explain what was visible, but it does not replace the raw driving log required for vehicle-control analysis. Use [Sending Dashcam Logs for Analysis](dashcam-log-sharing.md) for abnormal driving behavior.

### Replaying a recorded drive

From `Logs > Dashcam`, open a segment menu and select `Replay` to display the saved road video with recorded driving data on the Drive page. Previous/next segment navigation, playback speed, HUD, events, graphs, sensor views, and raw-log analysis depend on the data stored in that segment and browser support.

Recorded replay may stop automatically when real driving begins.

## Settings page

The Settings page is divided into `Device` and `carrotpilot` tabs.

- Select a group, then an item, to change its value.
- Search by setting name or description.
- Long-press a setting to add or remove it from Favorites.
- Profiles save a group of values and allow selected values to be applied later.
- A setting detail page can show popular values, recent change history, and a verified Wiki guide.
- Risky settings display a warning, and some settings take effect only after reboot.
- Resetting defaults changes many values; make a backup first.

See [Understanding Settings](settings.md) for ranges, units, and a safe tuning order.

## Tools page

**Recommended settings** shows the changes before applying them while parked with ignition off. For help, open the paired device in FormosaLink, enable Carrot web on the device and choose **Diagnostics and driving logs → Parked settings assistance**. Select view only or allow individual changes to compatible settings. The owner can revoke access at any time. Permissions expire after 15 minutes or on disconnection. Log sharing remains separate.

### Vehicle values and distance

**Service** on the home page shows the 12 V battery voltage measured by the device, the traction battery of an electric car or the fuel level of others, and distances. The 12 V value needs a connected harness and turns red below 11.8 V. The energy level appears only where its CAN signal has been verified, currently the fuel level of the Hyundai Custin. The Kia EV6 is asked for its battery charge once each time the car starts, before driving assistance is available; that value is marked as read at the start and does not follow the drive. It needs the OBD connection of the harness, and without an answer the page says so. Other cars show that it is not readable yet. The last trip runs from starting the car to turning it off, moves below 100 m are ignored. The total counts only driving with assistance, split into speed and steering, speed only and steering only. While the accelerator overrides the speed control, the distance counts as steering only. Distances are measured from the vehicle speed, start with this version and stay on the device in `/data/carrot/vehicle_distance.json`.

### Error diagnosis and repair

Open **Tools → Error diagnosis and repair** after updating/restarting the device. Request/tool/script failures and an active Vision connection failure trigger a debounced read-only check, at most once per 30 seconds in a visible tab. A tab-local 12-item error buffer expires after 15 minutes; diagnostic failures cannot trigger a loop. The previous setting write is never replayed.

The report distinguishes observed CAN/timeout/process/thermal/storage/memory/model/FormosaLink problems from unavailable data. Missing driving data offroad may be normal. Local pasted-text rules offer suggestions, not a proven root cause. Existing stream recovery remains active. **Enable Carrot Vision** and **Restart the parked device** appear only for matching results, require explicit confirmation and rechecked fresh Park/standstill/disengaged or genuine offroad state, and use short-lived single-use requests. Enablement is read back; a reboot acknowledgement is only a request, not verified recovery. Reconnect/recheck before retrying an uncertain result.

CAN/harness/HDA, calibration, model verification, cooling, storage and remote permission problems receive specific guidance. No automatic CAN/steering/braking tuning, warning suppression, cache/log deletion, calibration reset, pairing or remote grants. Reports are generated locally without pasted text, request bodies/query strings, credentials or raw logs; download support depends on the host and selectable text is also available. No automatic upload. See [APK offline connection checks](carrot-assist.md#connection-diagnosis-0219) and the [Traditional Chinese detailed guide](../../CARROT_MOBILE.zh-TW.md#錯誤自我診斷與修復0219).

### Run setup again

Open **Tools → Run setup again** to revisit the original language, vehicle, HDA and driving-control guide. Web and CarrotAssist 0.2.18 use the updated vehicle page; no new APK is required. Park in P with steering/cruise disengaged, or switch the parked vehicle off. Fresh device state is required both when opening and applying.

Selections remain a draft until **Review changes → Apply these changes**. **Cancel setup** returns to Tools without changing the saved values or completion record. Use the keep-current options for vehicle, HDA or driving control to retain your custom configuration. HDA is offered only for Hyundai/Kia/Genesis. Language here changes the web language.

Selecting a driving-control preset can overwrite `HyundaiCameraSCC`, `SpeedFromPCM`, `DriverMonitoringMode`, `EnableRadarTracks`, `EnableCornerRadar`, `AutoCruiseControl` and `AutoEngage`; review the exact old/new values before applying. Choose the actual vehicle and harness. Other settings, calibration and pairing remain intact. If another client changes these settings, cancel and reopen the guide. For backup import, cancel and use Tools Restore separately. A failed write attempts to restore this operation's earlier values; an incomplete rollback is reported explicitly.

Vehicle-configuration changes require a full device restart while parked before using driving assistance. The guide never restarts automatically; a web-language-only change needs no restart. If the connection ends before confirmation, cancel and reopen the guide to check the actual saved values before trying again.

Tools contains management actions that can immediately change device or repository state.
Manage `ONNX Lane and BSD Detection` in **Settings → Driving → Steering → ONNX Lane & BSD**, not through a Tools shortcut.

### Jetson connection, IP and temperature

After Jetson integration, the **Tools → eGPU status card** in `carrot-wip` also
shows a connected Jetson's IP, temperature and current connection/error state,
even without a previous eGPU connection. Open Carrot Web using the comma IP;
the Jetson IP displayed inside the card is its management address. Expired
temperature/address readings are not presented as current values.

A healthy idle installation using the internal model without Jetson is distinct
from active inference losing its connection, a real error or excessive heat.
Do not suppress real faults to clear a warning. The eGPU model compilation button
is unavailable for a Jetson-only installation.

If N16's USB bridge rejects PCIe bus setup during startup, the eGPU model stays
disabled for that boot. Park, confirm the eGPU has power, and fully reboot the
comma device. Existing reports of this specific failure qualify for the same
file checks and startup inference test. Check the eGPU status card for the active model.

A remotely started car (such as Hyundai/Kia/Genesis remote parking) can report ignition without powering the eGPU. This is
shown as **eGPU WAIT**, not as an error. The internal model drives meanwhile. Once the eGPU has had power for 5 seconds, the
selected model is prepared in the background and takes over when the car is stopped or you steer. Models that cannot be
prepared in the background load in P with driving assistance off. No extra ignition cycle is needed.

While the car is on, the eGPU status card also names the cause when the eGPU is not in use: **eGPU not detected**, **eGPU USB
connection too slow**, or **Waiting for eGPU power** when it is found without a stable 12V supply.

Jetson runtimes with automatic power setup select the board's installed NVIDIA
`MAXN_SUPER` profile at startup and configure its clocks. Power-mode selection
is automatic. A missing-profile or firmware-clock-limit message on the status
card calls for checking image and board boot-firmware compatibility. If the
message requests a reboot, fully reboot Jetson while parked. Setup results and
available profiles are also recorded in the route log.
`Non-Super boot firmware` indicates that the board is running a regular-mode
boot configuration. Check the Super boot configuration. GitPull on existing
images updates power-mode selection. Initial model preparation also takes time
to build the recipient's TensorRT engine.

The `v0.6.0-super-auto-preview` checks the Orin Nano 8GB developer kit
on SD startup. When needed, it stages the included NVIDIA 36.4.7 Super capsule
and automatically reboots. The next boot verifies firmware status, Super identity
and GPU clocks before model preparation. Keep power connected throughout the
firmware update. The USB boot screen reports failures, and DATA retains installation progress.
Boards unable to boot a JetPack 6.x SD require NVIDIA's prerequisite firmware
upgrade. Physical firmware installation and boot remain unverified for this preview.
See the [automatic firmware SD download and validation scope](https://github.com/ajouatom/openpilot/releases/tag/jetson-super-auto-sd-20261112).

Download the installer ZIP from the release above, extract it fully, and run 01,
then 02. Image preparation and the USB-C fix are automatic. Wi-Fi settings come from the connected
comma, so changing its SSID/password does not require removing the SD card.
The existing P-gear summary display remains intentional. See the guide's preview
notice for physical validation limits of each installation path.

### Quick actions

- `Car Select`: choose the vehicle maker and model.
- For the 2026 electric Staria, select `Hyundai Staria EV 2026`. Its accelerator and gear decoding differs from `Hyundai Staria 2023`; an existing selection is not migrated automatically. Reboot after selecting it, then check gear/pedal indications and CAN errors while parked.
- `Language`: choose English, Korean, Simplified Chinese or Traditional Chinese (`繁體中文`) for Carrot Web. Device UI language is separate.
- `Web Settings`: configure the Drive layout, video, HUD, AR, and other web-only display options.
- `Info`: view and copy the device type, branch, commit, identifiers, and network information.

### Git Commands

- `git pull`: fetch and integrate new commits for the current branch. `Install` on the Software page does the same. It waits while the regular update check is running.
- Automatic updates (Software page, or `Web Settings`) are on for new installations. Commits download while you drive. After the ignition has been off for a few seconds they are installed and the device restarts, so the next drive uses the new version. This also works when the network leaves with your phone.
- A restart is accepted only with the ignition off, or stopped in P with assistance disengaged.
- `git sync`: synchronize with the remote branch; local work may be cleaned up.
- `git reset`: move or reset code changes to a selected reference.
- `git log`: inspect commits and choose a commit or branch.
- `change branch`: choose a local or remote branch.
- `reset repo`: forcibly reset repository remotes and branch state.

> [!CAUTION]
> `git sync`, `git reset`, and `reset repo` can discard local code changes. If you do not understand the action, do not run it. For a support request, read the current branch and commit from `Info` instead.

### User / System

- `Reset Calib`: clear camera calibration and start calibration again.
- `capture tmux`: capture the current tmux log and download it through the browser.
- `send tmux`: request a server-log upload.

CAN diagnostics are uploaded automatically only when a currently received `carState` or `radarState` from the present onroad session reports a real CAN error. A timeout left over from the previous drive is not used, and capture is delayed for five seconds after detection so the log includes the immediate aftermath. In an automatic diagnostic log, `CarrotException can_error queued` means the upload was queued; the preceding `current onroad CAN error detected from ...` line identifies the source used for the decision.
- `install required`: check and install packages used by optional Carrot Web features.
- `delete all videos`: delete screen recordings.
- `delete all logs`: delete stored driving logs.
- `Rebuild All`: rebuild and restart the software.
- `reboot`: reboot the device.

After deleting logs or videos, Carrot Web cannot replay or upload them for analysis. Complete any support upload first.

### Settings backup and restore

The page provides file backup/restore, QR backup/restore, setting-value copy, and a full value view. Compare current and backup values before restoring. A backup from another vehicle or an older branch can have different meaning or recommended ranges even when parameter names match.

### System command field

The command field at the bottom of Tools accepts only server-allowlisted Git management or inspection commands and diagnostics such as `df`, `free`, and `uptime`. Output appears in the panel below it. Prefer the prepared buttons for routine device operations.

## Logs page

Logs has `Dashcam` and `Screen Record` tabs.

### Dashcam

- View a card and time range for each drive.
- Expand a card to see segments of about one minute each.
- Select a segment to play its road video.
- The segment menu offers recorded-drive replay, log upload, and `qcamera`, `rlog`, or `qlog` download.
- `Drive Report` summarizes assisted/manual driving time, distance, speed, hard acceleration/deceleration, interventions, and warnings.
- Check segments and use `Upload selected`, Select all, or range selection for a multi-segment upload.
- The top-right Logs menu provides sorting and quick upload of the newest 2, 5, or 10 completed logs.

See [Sending Dashcam Logs for Analysis](dashcam-log-sharing.md) for the complete problem-selection and upload procedure.

### Screen Record

The newest files appear first with name, saved time, and size. Select a row to play it or use the download button on the right to save the original. This tab displays existing recordings; start and stop recording with `Record` on the Drive page.

## Terminal page

Terminal connects to the device's `carrot-terminal` tmux session. It provides reconnect, clear display, `Ctrl+C`, arrows, Tab, and other mobile-friendly helper keys.

Terminal commands run immediately on the device and can have a much wider impact than prepared Tools actions. Do not enter a command you do not understand. If disconnected, try `Reconnect` first. `Clear` only clears the visible terminal display; it does not delete device files.

### Remote support

`Support` creates a time-limited terminal session for an external helper.

1. Enter a short symptom note.
2. Choose only the required duration—normally 15 minutes, 30 minutes, or one hour.
3. Prefer `Approve each` for command permission.
4. Send the support link and PIN only to the designated helper.
5. Read every command shown on the device and approve only what is required.
6. Select `Stop` as soon as support is complete.

Use `Allow all` or an unlimited session only if you understand the risk and will monitor the entire session. Never post the link or PIN in a public channel.

## Connection and display troubleshooting

1. Confirm that the browser and device are on the same network.
2. Check whether the device IP address changed.
3. Confirm the `http://device-IP:7000` address format.
4. Check whether a public Wi-Fi network blocks traffic between clients.
5. Refresh the page. If needed, reboot the device and wait for its services to start.
6. Include device type, vehicle, branch, commit, occurrence time, and exact error text in a support request.

If only video is missing, check whether another browser owns the stream, whether the device is ready to provide camera/driving data, and whether the browser supports the required video codec and WebRTC.

## Related guides

- [Sending Dashcam Logs for Analysis](dashcam-log-sharing.md)
- [Understanding Settings](settings.md)
- [Buttons and Presets](buttons-presets.md)
- [Speed and Deceleration](speed-deceleration.md)
- [Cruise and Following Gap](cruise-gap.md)
- [Radar Tracks and Corner Radar](radar.md)

### External driving model selection (`carrot-wip`)

In Tools, choose N16 Nav, Flip Flop, Light speed or Light speed 2 under **External driving model**. The choice saves automatically.
The choice applies to both eGPU and Jetson; the internal model stays fixed at CD210.
Saving does not switch a running model. With ignition off and internet available, reboot
both comma and Jetson to download, verify, and apply the choice. A new Jetson model also
needs engine preparation. The eGPU downloads the official precompiled PKL without
recompiling the driving model itself.

`NOO supported` identifies models accepting route images and navigation inputs. Currently
N16 supports these inputs; Flip Flop, Light speed and Light speed 2 do not. This label does not establish current
route validity or driving performance. MD v3 has been retired from the list. Flip Flop uses
the official ONNX replaced on 2026-10-24; its hash differs from the historical MD v3 ONNX.

Choose a model in the dropdown to save it for the next reboot. Open **Downloaded models**
in model management or on the device model selector to see the space used by each local download.
The `lat2v-2(Nvidia)` choice uses ETCW Driving weights. The separate `lat2v (Nvidia)` choice uses the lat2v package.
The USB eGPU card shows “running” when fresh predictions match its model. A Jetson preset applies to the separate host.
If the selected sunnypilot weights are missing, park, turn the ignition off and select **Download and verify selected model**.
While parked and offroad, choose **Delete download** and confirm the model name. Names sharing
one set of weights appear together. This boot's model, the next selection and fallbacks are
protected. Selecting a removed model again downloads it from the catalog. Catalog updates
arrive through Git Pull. Retired choices disappear from the list and their unused files
are cleaned up automatically while offroad. A running retired model remains protected
until the next boot selects the default and delivery switches the installed active model.
Jetson cleanup waits for an offroad connection and preserves an ONNX used by any available
model. Only the selected model is loaded into GPU memory.


## Traditional Chinese reference

Selecting Traditional Chinese (`zh-tw`) loads the 212 per-setting reference pages bundled with this branch. These pages use the same verified index, page hashes and Markdown validation as the published Wiki. They remain available without an external Wiki connection; imported manual sections retain their review status. Other languages continue to use the published Wiki. Open Tools → 繁體中文完整操作說明 for the complete Traditional Chinese feature guide.


## FormosaLink on carrot-wip

Open Device → FormosaLink (C3X) or Settings → FormosaLink (C4) for independent QR pairing. `FormosaLinkEnabled` defaults on for the background agent; pairing remains required. `FormosaLinkRemoteWeb` is a separate, default-off local grant for the full native Carrot web, including its existing tools and terminal. It requires fresh parked/ignition-off state and closes when permission, ownership or state expires. `FormosaLinkRemoteSettings` does not grant full web access. The portal's Carrot adapter reports health; setting edits use Carrot's own web validation. The Live section provides owner-leased wide-road/driver MJPEG video. Update the device and IIS backend together; see [deployment and limits](../../../formosalink/docs/CARROT_REMOTE.md).

Active navigation shares the cockpit equally with the driving view. In portrait the map appears below the driving view. The standard 3D quality setting can render up to 1920 × 1080, subject to viewport size and device pixel density. The optional OSM layer shows road centerlines. Camera and vehicle observations supply the lane markings.

**Icon sizes on the driving screen** (`device_gpu_icon_size` and `device_wheel_icon_size`, 100 % by default) set the size of the eGPU sign at the top right and of the steering wheel with the carrot on the C3X and C4 screen. **Together** (`device_icons_linked`, on by default) changes both at once, from 60 to 180 %. **Separately** gives each its own size, up to 220 % for the eGPU sign and 180 % for the wheel. Open **Device screen** on the web home page, or **Display and text** in the Formosa cockpit app. The icons on the device follow while you drag. The eGPU sign is only shown on the driving screen with an eGPU connected. Neither icon covers the turn banner, the speed or a warning.

**Traffic lights from the map** (`vision_map_signals`, on by default, Taiwan only) shows where the next traffic light on your road stands: its distance from 200 m and a grey light on the road from 95 m, on the device and in the cockpit, plus grey icons on the cockpit map. Grey means that only the place is known. The color always comes from the camera, which then lights up the same one. Lights missing in the map still appear as the camera sees them. On a motorway without lights, tail lamps and signs taken for one are left out. It needs map data around the car, changes the picture only and never braking or stopping.

**Other road data of the map** (Taiwan only, on by default, display only, one hint at a time) needs map data around the car:

- `vision_map_exits`: name and distance of the next exit from 2 km on motorways and expressways, with the lanes that lead out where the map knows them.
- `vision_map_bridges`: walls rise beside the road on bridges of 100 m and more, with the remaining length.
- `vision_map_notices`: distance to fixed speed cameras, level crossings and unpaved stretches. The map is incomplete: no hint does not mean that there is none.
- `vision_map_crossings`: zebra crossings without lights on the road of the dynamic 3D view, at an approximate place.
- `vision_map_limits`: a grey ring with the limit of the map on motorways and expressways while neither the car nor the navigation tells one. It never changes the set speed.
- `vision_map_places`: stations, airports, schools and hospitals on the cockpit map.

**OSM surroundings in dynamic 3D** (`vision_osm_world`, on by default) draws the real roads, buildings, water and green areas around the car in the dynamic 3D view of the device, the web driving page and the classic cockpit, and moves them with the car. **Drive** in the Formosa cockpit, also on Android Auto, shows the plain scene of the device without any map: road, vehicles, the planned path and, below 20 km/h, painted parking spaces. It needs a GPS fix of 15 m or better. The installed offline map is used first. Without it, the device requests the tiles around the car from OpenStreetMap, which reveals the approximate area to that service, and keeps up to 256 MB of them so that roads driven before also work offline. Building heights are illustrative. The view is a display only; the model and driving assistance do not use it. Turn it off in the web view settings. Tunnels still come from the installed map then.

Download the offline map from **Offline maps** on the web home page. It uses the device's current network (about 180 MB for Taiwan) and can be cancelled. **Import a map file** accepts a Shortbread `.mbtiles` you downloaded yourself. All web pages now share the home page's title bar and bottom bar.

## Cockpit home

`/cockpit`, which the Formosa cockpit app opens, is a full-screen map with a bar of buttons: **Map, Drive, Live, Music, Trips, Settings**. The map shows the streets around the car, the active route, the vehicles the car sees and, in green, the one it follows. It needs the installed offline map or a connection, and a GPS position. Until the first one of a drive it shows where the car was parked and says **Last parked place**; routes and speed limits still wait for GPS. Cars that send their own GPS position are used as well. The parked place stays on the device. Without GPS, as in a tunnel, it continues with the speed and the steering angle for up to 15 minutes and says so.

From app version 0.9.0, **Settings** opens Android screens inside the app, on phones, tablets, Android boxes and Android Auto alike. They cover the cockpit view, the offline map with **SCC-V** and **SCC-M**, the driving models and every device setting with its description, range and default. Each change is read back from the device. Updating, restarting and resetting the device work only while parked in P. Earlier app versions and browsers keep the panel described below. Setting profiles, backups and logs stay in Carrot Web.

- **Animations of the car**: shifting into P opens the driving view, which swings around your car; in D it swings back and the page from before returns. When a tunnel of the installed map comes up, the driving view opens over the map with the entrance, moving walls and lamps and the exit, and the map returns behind it. The live picture stays during a tunnel. Choosing another page meanwhile keeps that page. The earlier cockpit shows the same tunnels.
- **Driving view of the device and the cockpit**: after two seconds of waiting in D the view rises above your car and shows the vehicles around it; when you drive off it comes back. While the car brakes, the path becomes arrow stripes, closer together the harder it brakes. Vehicles that stand at the side are darker, moving ones show where they go with a dashed line, and an amber frame marks the vehicle you brake for or one that crosses your way. In the cockpit a finger turns and tilts the view and two fingers change the distance; it returns five seconds after you let go. All of this is display only and shows what the camera and radars detect, which is not everything around the car.
- **Suggested lane change** (`SuggestLaneChange`, on by default): while the car follows a vehicle that is clearly slower than the set speed for about three seconds and the lane beside has room, the 3D scene marks that lane with the outline of a car and says so. It only tells: you look around and signal, and the lane change checks everything itself as before. While you signal the outline is green when the place is free and amber when it is not. It needs assisted steering and speed, at least 45 km/h, and a car with blind-spot detection; it stays away at red lights, before turns of the route, in bends and beside yellow or solid lines. Switch it off on the device's Toggles page or in Carrot Web under **Screen**.
- **Surroundings** (`ShowSurroundings`, off by default): the 3D scene of the device and the cockpit marks the places that are taken. An amber area lies below every vehicle, with half a metre of room for what the sensors are off. Grey blocks are things that have not been seen driving, such as posts or parked cars. While a lane change waits, the line on that side turns amber and the message says why. The small sign at the top right shows how many lanes go your way and yours in blue. The number comes from OpenStreetMap, your lane only when the camera confirms it, otherwise all stay grey. **A place without a mark is not known to be free.** Display only. Switch it on under **Screen** in Carrot Web or on the device's Toggles page.
- **Close vehicles**: a vehicle right beside, ahead or behind presses your car on the screen a little to the other side, and the drawn cars always keep some room. Radar reflections of one vehicle are drawn as one car.
- **Keep away from close vehicles** (`GiveWayBeside`, off by default): while the car steers itself and a radar measures a vehicle closer than about 1.15 m beside it, the car drives up to 25 cm to the other side of its own lane and returns afterwards. This steers the car. It adds at most 0.2 m/s² to the side, below all existing limits, and needs both lane lines, 40 to 140 km/h, a nearly straight road and nobody on the other side. Signalling, steering yourself or a lane change ends it at once. It does not avoid a collision. It applies from the next drive on.
- **Why you took over**: after you brake while the car regulates the speed, or turn the wheel against it, the cockpit asks once why, as soon as the car drives calmly again. It waits eight seconds, goes at once when there is a warning, and needs no answer. Signalling, standing, parking and a hand that only rests on the wheel do not count. The question covers the turn signals and the entries for that time, never the speed. **Trips → Takeovers** lists the last ones while parked, to fill in, to watch and to send. An assistance that ended by itself is listed as well. Everything stays on the device and in the log of the drive until you press **Send** twice; that sends a minute of video and log for each, including the place, to the upload server of the web settings.
- **Backing up**: in reverse the driving view rises and leaves room behind the car. It shows the painted spaces and parked vehicles the cameras saw before, and the way the car takes with the steering wheel as it is. Ground that no camera has seen for 90 seconds is dark with stripes: it is unknown, not free. No space is called free in this view. It stays for 20 seconds in park. While the car's own parking sensors are on, six zones around the bumpers turn yellow (about 120 cm), orange (about 60 cm) or red (30 cm). They tell levels, not exact distances, and nothing about the sides. Without zones the sensors are off or not readable, which does not mean that nothing is there. Checked with EV6 recordings so far. While the sensors see something the device does not switch on turn signals by itself. The device has no rear camera, so look behind and at the rear camera of the car.
- **What is close around your own car** appears in the driving view and in the 3D view of the device, for cars whose parking sensors can be read. Going forward slowly, three zones ahead light up in yellow within about 120 cm, orange within 60 cm and red within 30 cm. An EV6 switches its sensors off above about 10 km/h. From there to 60 km/h an orange line shows the side where the radar or the camera measures a vehicle closer than one in the next lane. That is rare, mostly only the blind spot warning knows of a vehicle beside you. Nothing drawn does not mean that nothing is there. Display only.
- **Steering wheel for parking (test, EV6 only)**: at the end of Settings → Device, off by default. It needs the turn signal send mode "Piggyback (EV6)" and works from the next start. So far it is only a test at standstill: with the brake pressed in D or R the wheel turns about 20 degrees to each side and back, to show whether the steering of your car follows and lets go. Releasing the brake, shifting, opening a door, unfastening the belt or holding the wheel ends it. It never starts by itself. The Panda checks on its own: below 5 km/h, D or R, 430 degrees and 150 degrees per second at most, and no driving assistance active. Not verified in a car with this branch yet. A second button asks for control of the parking system in P for one second without moving, and shows who answered. The same test and switch are also in All settings → Hyundai/Kia, below moving the car by phone.
- **Parking guide**: when you pass painted spaces slowly in D, the driving view offers **Guide me into this space** for a space the cameras saw empty. It then tells you step by step to drive forward, turn the wheel, shift to R, back up and straighten, and turns red when something is within 30 cm. You steer, brake and shift, the device never moves the car. It knows spaces roughly at a right angle to the lane and one way in without shunting; parallel, slanted and unpainted spaces are not supported. When you are too close to the spaces for one arc, it first asks you to turn the wheel away and swing the nose out. While backing up it works out the position from speed and the car's yaw rate sensor, or the steering angle where the sensor is not heard, so treat it as a hint. So far it was checked in simulation and with recordings, not by parking a real car.
- **Remember this space**: in P the driving view offers **Remember this space**, painted or not. Drive out yourself, stop in the lane and press **Back into it** when it says it works. The same steps lead you back, and at the end it shows how far off the car stands. It only knows the place, not whether something stands there by now. Park with the nose out. The space is forgotten after 60 m, when the car's data stops or after a restart. The position, and the centimetres shown, are worked out from speed and the yaw rate sensor, so this appears only on cars such as the EV6 where that sensor can be read. Tested in simulation, not yet in a car.
- **Spoken parking steps** (on by default, in the settings): the screen where you pressed the button says each step, counts down the last 3 metres and repeats "brake" when something is within 30 cm or the car's data stops while backing up. It stays silent during important warnings of the device.
- **What the car tells at the start**: a car is asked once at each start for its driving battery (charge, health, energy left), 12 V battery, tire temperatures, fuel and odometer. This covers Hyundai, Kia, Genesis, Toyota, Lexus, Honda, Acura, the Volkswagen group, Ford, GM, Mazda, Nissan, Subaru, Chrysler, Jeep, RAM and PSA; what can be read differs. Hyundai, Honda and Volkswagen need the OBD connection. The vehicle page of the cockpit shows what the car answered and leaves out the rest. The requests only read, and none is sent while driving. Tire sensors often sleep until the car has moved, so their temperatures may be missing.
- **Courtesy record**: the device writes down when the car would come to stand on a junction behind waiting traffic, and when somebody crosses while it stands. It changes nothing about how the car drives. The last 300 cases, without positions, are on the device at `/api/courtesy` and in the driving log.
- The colors follow the ambient light and tunnels of the C3X or C4. **Settings → Personalise** can fix day or night, set the text size and leave a margin when a car's screen cuts off the edges.
- Warnings of the device also appear here, a takeover request covers the screen. Music from this page gets quiet meanwhile. The device remains the one that warns; without a connection nothing is repeated here. **Alert sync** turns it off.
- The gap drawn to the vehicles ahead and behind is the measured one, from bumper to bumper. The lengths of other vehicles are typical ones for their kind.
- **Device screen → Rainbow path** on the web home lets the planned path flow in rainbow colors while steering is active, in the 3D and camera views of the device, in the cockpit and on the web. It is the `RainbowMode` switch of the device, display only.
- Poles, guard rails and parked cars that only the front radar reports are not drawn. A car without front corner radars keeps a passing vehicle on the map for a few seconds until the other side's radar sees it; that position is estimated.
- **Settings → Device** shows the picture of the C3X or C4 while driving and switches its view.
- **Settings → Personalise** changes the whole screen: a Simple, Standard or Full layout, the cards (arrival, battery or fuel, tyres, 12 V battery, trip, week, time), up to six buttons in any order, the colour, side and size of the speed, what is shown first, the language (Traditional or Simplified Chinese, English, Korean) and the units. **Arrange the cards** lets you drag the cards on the map and tap them to change their size while the car stands. A card for something the car does not report is not shown.
- **On the live picture** has its own choice of cards, for example the temperature of the device and of the external graphics card, the quality of the connection and the name of the road (from the installed offline map). **Arrange on the live picture** moves them there while the car stands.
- **Vehicles are remembered** in the 3D view of the device and of the cockpit: one hidden behind another drives on for up to 3.5 seconds, one beside us between the sensors for 2.5 and one behind us for 2. One that comes back where it was expected stays the same vehicle. This is an estimate for the picture only. A vehicle that is not shown can still be there.
- **Your own car** on the map and in the driving view is the model, color and graphics of the vehicle page. It is detected, or chosen there. The 3D view of the device shows the same model and color. There are 25 Kia and Hyundai models; other vehicles keep a simple shape.
- **Driver** keeps a layout on the device under a name. Choosing that name on another phone brings the same layout. The margin at the edges stays on each screen.
- **Blind spots and signals**: when the car reports a vehicle beside you, that edge of the screen turns amber, and the lamp of a turn signal is shown there. With the signal on towards that side the screen names it. The car and the device remain the ones that warn. If the car only says that somebody is in the blind spot but not where, the 3D view on the device and in the cockpit marks that place in amber instead of drawing a vehicle.
- **Spoken turns** (on by default) also tell you when a stop on the way is near and reached. They use the voices of the phone or box; an app or browser without voices says so. The Android cockpit app speaks from version 0.9.2 on. In that version the search also has **Say where to go**: the speech screen of Android listens, so the app itself has no microphone permission. It is not offered on Android Auto. Nothing is spoken while the device asks for attention. **Turn arrows on the road** appear beside our lane on the live picture shortly before a turn; on an upright phone they can lie outside the picture. Both are display and sound only.
- **Music** (Android cockpit app from version 0.9.2) shows the title, artist, picture and position of what another app such as Spotify plays, with keys for previous, pause and next. It is off until you allow notification access for the cockpit on the music page, because Android requires that to read what is playing. The app does not read notifications and stores nothing. An app installed from a file may first need **Allow restricted settings** in its app info. Audio files of the phone play without it.
- **Live picture on** allows two or three screens at the same time (`CarrotVisionViewers`, one by default). The picture is encoded once, but each further screen is more work for the device. With one screen the others show single pictures.
- **Live quality → Original** passes on the video the device records anyway, without encoding it again: 1344 × 760 at about 5 Mbps on the C4, 1928 × 1208 at about 10 Mbps on the C3X. Frames go straight to the hardware decoder of the phone or box, which has to support HEVC. Without HEVC, while parked or when the connection fails, the 720p stream is used instead. The first picture takes up to 1.5 seconds. The video is not encrypted, so use your own Wi-Fi or hotspot.
- **Trips** has the week (distance, time, share of assisted driving, counted on the device since this version), saved clips, replays of recorded drives while the car stands, and the parked place. **Remember where I parked** is off by default. When on, the last GPS position is saved on the device when the car is turned off; turning it off deletes it. **Walk there** opens Google Maps with that position.
- **Turn signals under the map and the driving view** appear on a Hyundai / Kia with the indicator output `CanfdBlinkerKick` switched on, while the driving software runs. The arrows really light the lamps, but only that: no lane change and no turn starts. Press again to stop; a press ends after 60 seconds at most, or about 3 seconds after the cockpit is gone. The middle tells who signals, how far away the automatic signal is, or why there is none, and a tap switches the automatic signals for the route (`Ev6NavSignal`, off by default; off, the car does not turn with the route at junctions either). The lever always has priority.
- **Wrap center**: Settings, Wrap center dresses the car of the cockpit and of the 3D view on the device: 12 patterns, 8 films, three colors, roof, rims and window tint, whole sets, and a collection of up to 12. Drag to turn the car. It can be changed while the car stands, and also at `http://<device>:7000/wrap` on a phone. A design code shares a look with others. It is a picture only; brake lights and turn signals stay visible.
- **FormosaLink in the cockpit**: Settings, FormosaLink tells what the phone can do and shows the QR code that binds the device to an account, with the ignition off. Binding only lets you see the car; the remote page keeps its own permission on the device. A device without an account is invited once, while parked.
- **Software update**: Settings, Software update does the `git pull` of the device, which also brings the cockpit. It works in P. The new version is used after a restart, now or by itself once the ignition is off. The Android app around the cockpit has its own update.
- **Keys answer at once**: a key changes while the finger is on it and the map waits for a quarter of a second. Switches show the new choice first and go back when the device does not confirm it.
- **Driving style in the driving view**: the button over the speed shows the present style, a tap offers all four. It takes effect at once and closes after 9 seconds. *More switches* opens the Signals page. It is hidden while the cruise has no styles.
- The **Signals** button has to be added under Personalise. It works like the indicator buttons in the Hyundai / Kia settings: a press counts like the lever and can start a lane change.
- The earlier cockpit with Live View, lamps and the parked car is under **Settings → Personalise → Earlier cockpit** or `/cockpit?classic=1`.
