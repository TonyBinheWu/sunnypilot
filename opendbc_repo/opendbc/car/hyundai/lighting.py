"""Read-only display lamps. Switch positions are not actual lamp states."""
from opendbc.car.common.display_lamps import fresh_lamp_signals


def classic_lighting_state(cp, *, now_ns=None):
  names = ('CF_Gway_HeadLampLow', 'CF_Gway_HeadLampHigh')
  if not fresh_lamp_signals(cp, 0x541, 8, *names, now_ns=now_ns):
    return False, False, False
  frame = cp.vl[0x541]
  return True, bool(frame[names[0]]), bool(frame[names[1]])
