def get_selected_car_platform(name: str):
  """Manual selection is only for Hyundai/Kia/Genesis. Every other brand must be recognized by itself."""
  from opendbc.car.hyundai.values import CAR as HYUNDAI

  return next((platform for platform in HYUNDAI for doc in platform.config.car_docs if name == doc.name), None)
