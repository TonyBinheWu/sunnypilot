"""Keep the Carrot integration independent of sunnypilot-only settings/model APIs."""
from pathlib import Path
import time
import uuid

CARROT = (Path(__file__).resolve().parents[2] / "selfdrive/carrot/carrot_server.py").is_file()


class CarrotStatusProvider:
  """Read-only portal health; Carrot writes go through its own web interface."""
  def __init__(self):
    from openpilot.common.params import Params
    from openpilot.cereal import messaging
    self.params = Params()
    self.sm = messaging.SubMaster(["deviceState", "carState", "pandaStates", "modelV2",
                                   "selfdriveState", "carControl", "peripheralState"])
    self.session = str(uuid.uuid4())

  def capture(self):
    from openpilot.sunnypilot.formosalink.settings import revision
    from openpilot.sunnypilot.formosalink.telemetry import source_valid
    from openpilot.sunnypilot.formosalink.device_health import collect_health, add_carrot_usb_status
    from openpilot.system.hardware.usbgpu import get_usbgpu_device
    self.sm.update(0)
    parked = bool(source_valid(self.sm, "deviceState", 2) and self.params.get_bool("IsOffroad") and not self.sm["deviceState"].started)
    catalog_hash = revision([])
    health = collect_health(self.sm, "unknown")
    if health["health_valid"]:
      add_carrot_usb_status(health, get_usbgpu_device())
      if self.sm['deviceState'].started:
        from openpilot.common.driving_source import source
        from openpilot.sunnypilot.formosalink.device_health import add_driving_status
        now = time.monotonic()
        add_driving_status(health, source(self.sm, now), now)
    from openpilot.sunnypilot.formosalink.device_health import drive_status
    health.update(drive_status(self.sm, self.params.get_bool("IsOffroad")))
    from openpilot.selfdrive.carrot.server.config import CARROT_WEB_SETTINGS_PATH
    from openpilot.sunnypilot.formosalink.vehicle_look import vehicle_look
    health.update(vehicle_look(self.params, CARROT_WEB_SETTINGS_PATH))
    from openpilot.sunnypilot.formosalink.body_report import body_report
    health.update(body_report())
    from openpilot.sunnypilot.formosalink.camera_status import snapshot as camera_snapshot
    return {"version": 1, "session": self.session, "sampled_at": time.time(), "offroad": parked, "remote_enabled": False,
            "catalog_revision": catalog_hash, "revision": revision({"catalog": catalog_hash, "values": {}}),
            "catalog": [], "values": {}, "info": {**health, **camera_snapshot()}, "receipts": []}

  def apply(self, command, device_id, deadline):
    return {"id": command["id"], "status": "rejected", "reason": "permission_disabled"}
