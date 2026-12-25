"""Where to draw a vehicle so that the gap to our own car on the screen is the measured one. Display only.

Ahead the sensors report the near end of a vehicle, from our front bumper. Behind they report its middle, also from our front bumper. The
drawn cars have their own lengths and our own is not drawn from its real place, so a position alone says little: a car waiting a few metres
ahead would stand inside ours, and one as close behind far away.
"""
EGO_LENGTH = 4.7
LENGTH = {'car': 4.6, 'van': 5.1, 'truck': 8.2, 'bus': 10.5, 'motorcycle': 2.1, 'bicycle': 1.8, 'person': .5}


def place(d, kind, half, front, rear):
  """Middle of the drawn vehicle. d: measured from our front bumper, half: of its drawn length, front and rear: ends of our drawn car."""
  touching = -(EGO_LENGTH + LENGTH[kind] / 2)
  if d >= 0:
    return front + d + half
  if d <= touching:
    return rear + (d - touching) - half
  # Beside us the two readings meet: pass smoothly from one end to the other.
  k = d / touching
  return (front + half) * (1 - k) + (rear - half) * k
