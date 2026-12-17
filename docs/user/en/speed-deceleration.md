# Speed and deceleration

[한국어](../ko/speed-deceleration.md)

With openpilot longitudinal control engaged, the planner combines the model acceleration and stop request, the lead-vehicle MPC and the cruise-speed ceiling. The driving personality selects the following time. Vision curve, map curve and speed-limit assistance are available under Daily Driving. The vehicle interface supplies actuator delay and stop calibration. The previous speed/deceleration and PID panels have been removed.

At standstill, a model or MPC stop request holds the stopping state. Once both release, a pressed brake, active soft hold or a standstill request from factory cruise still prevents departure. A vehicle using factory longitudinal control follows its own restart rules. The driver must watch each signal, crossing and lead vehicle.

[Related driving settings](cruise-gap.md)

## FormosaPilot 1.0

Park and select **Daily driving → Cruise speed planner → FormosaPilot 1.0 · Autospeed** for the next drive. Existing choices remain available. With openpilot longitudinal control, Autospeed compares model acceleration, lead following and the cruise ceiling every frame. It uses its own curve preview and does not switch via DEC or add map or sunny curve limits. Invalid radar data prevents a valid fused plan. Factory cruise stays with the vehicle.

**Camera speed sign ceiling** is off by default. In metric mode, the C3X or C4 road camera must observe an approaching numeric sign repeatedly. A confirmed lower sign can reduce the planned ceiling. The original set speed is unchanged. Setting cruise at or below the cap or disengaging clears the cap. A higher sign alone cannot accelerate the vehicle. Misreads, missed signs and signs for adjacent roads are possible. Use only for closed-course evaluation and verify the applicable limit yourself.
