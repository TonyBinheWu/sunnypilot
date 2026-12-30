"""Which car of the cockpit's showroom is ours. The same rules as carrot/web/src/features/cockpit/vehicle.js."""
import re

# In this order: a longer name comes before the shorter one it holds
KNOWN = (('KIAEV6', 'ev6'), ('IONIQ5N$', 'ioniq5n'), ('IONIQ5', 'ioniq5'), ('SORENTO2022|SORENTO(HEV|PHEV)?4THGEN', 'sorento2022'), ('SORENTO', 'sorento'),
         ('SPORTAGE', 'sportage'), ('CARNIVAL', 'carnival'), ('KIAEV9', 'ev9'), ('STONIC', 'stonic'), ('PICANTO', 'picanto'), ('KIAK2500', 'k2500'),
         ('PORTER', 'porter2'), ('QT500', 'qt500'), ('STARIAVAN', 'stariavan'), ('STARIACAMPER', 'stariacamper'), ('TUCSONL?PREMIUM', 'tucsonpremium'),
         ('TUCSON', 'tucson'), ('SANTAFE', 'santafe'), ('PALISADE', 'palisade'), ('STARIA', 'staria'), ('CUSTIN', 'custin'), ('KONA', 'kona'),
         ('VENUE', 'venue'), ('INSTER', 'inster'), ('MUFASA', 'mufasa'))
PAINTS = {'white': 0xE7EDF4, 'silver': 0xAAB5C3, 'gray': 0x616B78, 'black': 0x242932, 'red': 0xA72D39, 'blue': 0x355D8B, 'green': 0x526B61,
          'beige': 0xC9BDA7, 'orange': 0xC47A3D}  # as in vehicle_paint.js
MODELS = frozenset(name for _, name in KNOWN)


def own_paint(choice):
  """The color chosen in the cockpit, a name or #rrggbb. None: nothing valid."""
  if re.fullmatch('#[0-9a-fA-F]{6}', str(choice)):
    return int(choice[1:], 16)
  return PAINTS.get(choice)


def own_car(fingerprint, choice='auto'):
  """The chosen car, else the detected one. None: there is no model of it."""
  if choice and choice != 'auto':
    return choice if choice in MODELS else None
  name = re.sub('[^A-Z0-9]', '', str(fingerprint or '').upper())
  return next((model for pattern, model in KNOWN if re.search(pattern, name)), None)
