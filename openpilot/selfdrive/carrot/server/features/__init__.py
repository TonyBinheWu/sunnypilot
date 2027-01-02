from aiohttp import web

from . import (
  assistant_connection,
  assistant_drive,
  assistant_settings,
  assistant_tools,
  bluetooth,
  carrot_navi,
  cars,
  dashcam,
  egpu_model,
  environment_model,
  intro,
  navigation,
  params,
  screenrecord,
  settings,
  setting_favorites,
  setting_popular_values,
  setting_profiles,
  ssh_keys,
  static,
  stream,
  support_terminal,
  system,
  terminal,
  tools,
  vision_diag,
  vision_test,
  web_sound,
  web_settings,
  ws,
  xiaoge,
)


def register_all(app: web.Application) -> None:
  from . import parking_scene
  parking_scene.register(app)
  environment_model.register(app)
  from . import training_data
  training_data.register(app)
  from . import road_scenes
  road_scenes.register(app)
  from . import lane_mapping
  lane_mapping.register(app)
  from . import self_diagnostics
  self_diagnostics.register(app)
  from . import steering_learning
  steering_learning.register(app)
  from . import forced_offroad
  forced_offroad.register(app)
  from . import parking_record
  parking_record.register(app)
  from . import body_record
  body_record.register(app)
  from . import body
  body.register(app)
  from . import vehicle
  vehicle.register(app)
  from . import vehicle_info
  vehicle_info.register(app)
  from . import cab
  cab.register(app)  # after vehicle_info, which tells when the car is turned off
  from . import vehicle_settings
  vehicle_settings.register(app)
  from . import steering_settings
  steering_settings.register(app)
  from . import scene_map
  scene_map.register(app)
  assistant_connection.register(app)
  assistant_drive.register(app)
  assistant_settings.register(app)
  assistant_tools.register(app)
  bluetooth.register(app)
  static.register(app)
  intro.register(app)
  carrot_navi.register(app)
  stream.register(app)
  from . import road_video
  road_video.register(app)
  support_terminal.register(app)
  ws.register(app)
  settings.register(app)
  params.register(app)
  setting_favorites.register(app)
  setting_popular_values.register(app)
  setting_profiles.register(app)
  web_settings.register(app)
  ssh_keys.register(app)
  cars.register(app)
  system.register(app)
  terminal.register(app)
  dashcam.register(app)
  from . import clips
  clips.register(app)
  from . import takeovers
  takeovers.register(app)

  from . import parking_guide
  parking_guide.register(app)

  from . import park_steer
  park_steer.register(app)

  from . import driving_style
  driving_style.register(app)
  from . import link_guide
  link_guide.register(app)

  from . import cluster_icons
  cluster_icons.register(app)
  from . import remote_move
  remote_move.register(app)
  egpu_model.register(app)
  screenrecord.register(app)
  tools.register(app)
  xiaoge.register(app)
  navigation.register(app)
  vision_test.register(app)
  vision_diag.register(app)
  web_sound.register(app)
