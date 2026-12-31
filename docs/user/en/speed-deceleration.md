# Speed and deceleration

[한국어](../ko/speed-deceleration.md)

With openpilot longitudinal control engaged, the planner combines the model acceleration and stop request, the lead-vehicle MPC and the cruise-speed ceiling. The driving personality selects the following time. Vision curve, map curve and speed-limit assistance are available under Daily Driving. The vehicle interface supplies actuator delay and stop calibration. The previous speed/deceleration and PID panels have been removed.

**Vision curve assist** (SCC-V, `SunnyVisionCurve`) and **Map curve assist** (SCC-M, `SunnyMapCurve`) slow the car earlier before a bend. Both are off by default, apply from the next drive and act only while the small model on the device drives, not with an external GPU or Jetlink model. They need openpilot longitudinal control. Find them under **Daily driving**, on the **Offline maps** page of the web home, under **Map sources and search** on the web navigation page, and under **Map data** in the destination search of the cockpit.

- SCC-V starts when the model predicts at least 1.3 m/s² of lateral acceleration ahead and aims for about 2 m/s² in the bend.
- SCC-M uses the bends of the navigation route. Without a route it uses the road the car is on, up to 600 m ahead, from the installed offline map. It needs a recent GPS position and does nothing where the road is unclear, such as beside a viaduct or at a fork.

Neither asks for more than 1.2 m/s² of braking or raises the set speed. Both pause while you press the gas or brake. The radius of a bend is an estimate, so be ready to slow down yourself.

At standstill, a model or MPC stop request holds the stopping state. Once both release, a pressed brake, active soft hold or a standstill request from factory cruise still prevents departure. A vehicle using factory longitudinal control follows its own restart rules. The driver must watch each signal, crossing and lead vehicle. On Hyundai / Kia / Genesis with CAN-FD the brakes ease off with the plan over the last metres, as long as plan and car surely stop with room ahead. Otherwise braking builds up as before.

[Related driving settings](cruise-gap.md)

## When the accelerator switches the speed control off

With **Disengage on Accelerator Pedal** on, a press of the accelerator ends the speed control until it is set again. With `AlwaysLateral` the steering goes on assisting, so the car can look as if it still controlled the speed: it only rolls and does not brake for the vehicle ahead. Switch the option off to let the speed control continue once the accelerator is released.

While only the steering assists and the car closes in on a vehicle that radar and camera both see, the device reminds once with **Speed Control Is Off: Brake yourself for the vehicle ahead** (at most every 10 seconds), and the collision warning also works. Neither of them brakes. The driver always has to be ready to brake.

## FormosaPilot 1.0

Park and select **Daily driving → Cruise speed planner → FormosaPilot 1.0 · Autospeed** for the next drive. Existing choices remain available. With openpilot longitudinal control, Autospeed compares model acceleration, lead following and the cruise ceiling every frame. It uses its own curve preview and does not switch via DEC. SCC-V and SCC-M also apply here when they are on and the small model drives. Invalid radar data prevents a valid fused plan. Factory cruise stays with the vehicle.

On a highway with a posted limit of 90 km/h or more from the map, Autospeed returns gently to the set speed when the model only keeps its present speed. It never aims above the posted limit. As soon as the model wants to slow down, or a stop, a curve, a cut-in or a closing lead appears, the model and lead planner decide again.

**Camera speed sign ceiling** is off by default. In metric mode, the C3X or C4 road camera must observe an approaching numeric sign repeatedly. A confirmed lower sign can reduce the planned ceiling. The original set speed is unchanged. Setting cruise at or below the cap or disengaging clears the cap. A higher sign alone cannot accelerate the vehicle. Misreads, missed signs and signs for adjacent roads are possible. Use only for closed-course evaluation and verify the applicable limit yourself.
