"""Parked display model. Only read data already delivered to UIState."""
from dataclasses import dataclass
from functools import lru_cache
from time import gmtime

from openpilot.common.driving_source import source

VEHICLES = {
  "KIA_EV6": "EV6", "KIA_EV6_PE": "EV6", "KIA_EV9": "EV9",
  "KIA_SORENTO": "Sorento", "KIA_SORENTO_4TH_GEN": "Sorento",
  "KIA_SORENTO_2024": "Sorento", "KIA_SORENTO_HEV_4TH_GEN": "Sorento",
}
NETWORK = {"wifi": "Wi-Fi", "ethernet": "ETH", "cell2G": "2G", "cell3G": "3G", "cell4G": "LTE", "cell5G": "5G"}
UNKNOWN = "—"


@dataclass(frozen=True)
class HomeStatus:
  clock: str
  day: bool
  vehicle: str
  model: str
  cpu: str = UNKNOWN
  gpu: str = UNKNOWN
  space: str = UNKNOWN
  network: str = UNKNOWN


def home_status(state, now, utc):
  # Taiwan time, even on AGNOS images configured for UTC. Hide an unset RTC.
  clock = gmtime(utc + 8 * 3600)
  synced = clock.tm_year >= 2024
  model = source(state.sm, now) if state.started else "standby"
  info = (f"{clock.tm_hour:02d}:{clock.tm_min:02d}" if synced else "--:--",
          synced and 6 <= clock.tm_hour < 18, VEHICLES.get(getattr(state.CP, "carFingerprint", ""), ""), model or "")
  stamp = state.sm.logMonoTime.get("deviceState", 0)
  if not (state.sm.valid.get("deviceState") and stamp > 0 and 0 <= now - stamp * 1e-9 < 2.5):
    return HomeStatus(*info)
  device = state.sm["deviceState"]

  def temperature(values):
    peak = max((v for v in values if 0 < v <= 150), default=None)
    return UNKNOWN if peak is None else f"{peak:.0f}°C"

  free = device.freeSpacePercent
  return HomeStatus(*info, temperature(device.cpuTempC), temperature(device.gpuTempC),
                    f"{free:.0f}%" if 0 <= free <= 100 else UNKNOWN, NETWORK.get(str(device.networkType), UNKNOWN))


@lru_cache(maxsize=2)
def home_scene(compact):
  # C3X leaves 300 px for its original sidebar. Compress the vertical spacing
  # proportionally when the update/alert header owns part of this area.
  w, h, split, top, dock = (536, 240, 314, 41, 178) if compact else (465, 270, 277, 48, 198)
  gap = 5 if compact else 4
  width = (w - 20 - gap * 4) / 5
  actions = {key: (10 + i * (width + gap), dock, width, h - dock - 8)
             for i, key in enumerate(("settings", "pair", "web", "remote", "mode" if compact else "more"))}
  actions["driving"] = (10, top, split - 10, dock - top - 7)
  return w, h, split, top, dock, actions
