from openpilot.selfdrive.carrot.server.services import web_settings


def test_auto_update_reboot_defaults_to_after_the_drive_and_accepts_supported_modes():
  defaults = web_settings.sanitize_web_settings({})
  assert defaults["auto_update_git_pull"] is True and defaults["auto_update_reboot"] == "offroad"

  assert web_settings.sanitize_web_settings({"auto_update_reboot": "park"})["auto_update_reboot"] == "park"
  assert web_settings.sanitize_web_settings({"auto_update_reboot": "off", "auto_update_git_pull": False})["auto_update_reboot"] == "off"
  # The former choice that could restart a moving car
  assert web_settings.sanitize_web_settings({"auto_update_reboot": "disengaged"})["auto_update_reboot"] == "offroad"
  assert web_settings.sanitize_web_settings({"auto_update_reboot": "unsafe"})["auto_update_reboot"] == "offroad"

  spec = {field["key"]: field for field in web_settings.web_settings_client_spec()}
  assert spec["auto_update_reboot"] == {
    "key": "auto_update_reboot",
    "type": "enum",
    "default": "offroad",
    "choices": ["off", "offroad", "park"],
  }
