"""Portable preferences. Never import a vehicle backup at boot."""

# Only these display preferences participate in manager's missing-key pass.
DISPLAY_DEFAULTS = {
  'ShowLaneInfo': 2,
  'ShowRadarInfo': 3,
  'ShowDateTime': 0,
  'ShowDeviceState': 0,
  'ShowTpms': 0,
  'ShowCustomBrightness': 90,
  'ClusterHudRadarSourceColor': 1,
  'DrivingSceneView': 0,
  'DeviceSceneDim': True,
}


def fill_missing(params):
  for key in params.all_keys():
    default = params.get_default_value(key)
    if default is not None and params.get(key) is None:
      name = key.decode() if isinstance(key, bytes) else key
      params.put(key, DISPLAY_DEFAULTS.get(name, default))
