"""What the maintainer's fleet overview shows of this car, and the switch to leave it. Only while parked."""
import pyray as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.formosalink.fleet import ALERT, KEY
from openpilot.system.ui.lib.application import FontWeight, font_fallback, gui_app
from openpilot.system.ui.lib.wrap_text import wrap_text
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.button import Button, ButtonStyle

# title, joined, left, join, leave, close
LABELS = {
  "zh-TW": ("車隊", "已加入", "已退出", "加入", "退出", "關閉"),
  "en": ("Fleet", "Joined", "Left", "Join", "Leave", "Close"),
  "ja": ("車両管理", "参加中", "不参加", "参加する", "退出する", "閉じる"),
}
BODY = {
  "zh-TW": "已配對的車預設加入車隊管理中心，可隨時退出。\n維護者看得到：車型、裝置、版本、在線與行車狀態、溫度、空間、電壓、錯誤種類、設定值。\n看不到：位置、行程、VIN、dongle ID、Wi-Fi 名稱、影片、帳號。維護者不能修改這台車。\n接手原因和片段預設不提供，可在網站另外同意。\n退出後，車隊資料會從伺服器刪除。",
  "en": "Paired cars take part in the fleet overview unless you leave.\nShown to the maintainer: car model, device, version, online and driving state, temperature, storage, voltage, kinds of faults, settings.\n" +
        "Not shown: location, trips, VIN, dongle ID, Wi-Fi name, video, account. The maintainer cannot change this car.\nReasons for takeovers and clips are only given if you agree on the website.\nAfter you leave, the fleet data is deleted from the server.",
  "ja": "登録済みの車両は自動的に車両管理センターに参加します。いつでも退出できます。\n管理者に見えるもの：車種、デバイス、バージョン、接続と走行の状態、温度、空き容量、電圧、エラーの種類、設定値。\n" +
        "見えないもの：位置、走行記録、VIN、dongle ID、Wi-Fi 名、映像、アカウント。管理者はこの車両を変更できません。\n介入の理由とクリップは、サイトで同意した場合のみ提供されます。\n退出すると、サーバーの車両管理データは削除されます。",
}


def open_fleet():
  if ui_state.is_offroad():
    ui_state.params.remove(ALERT)
    gui_app.push_widget(FleetDialog())


class FleetDialog(Widget):
  def __init__(self):
    super().__init__()
    from openpilot.sunnypilot.formosalink.ui import language
    locale = language()
    self.labels, self.body = LABELS[locale], BODY[locale]
    self.compact = not gui_app.big_ui()
    if self.compact:
      from openpilot.selfdrive.ui.mici.widgets.settings_action import SettingsAction
      from openpilot.system.ui.lib.scroll_panel2 import GuiScrollPanel2
      from openpilot.system.ui.widgets.label import UnifiedLabel
      self._scroll = GuiScrollPanel2(horizontal=False)
      self._scroll.set_enabled(lambda: self.enabled)
      self._notice = UnifiedLabel(self.body, 20, line_height=1.25)
    action = SettingsAction if self.compact else Button
    self.join = action(self.labels[3], click_callback=lambda: self.select(True), button_style=ButtonStyle.PRIMARY)
    self.leave = action(self.labels[4], click_callback=lambda: self.select(False), button_style=ButtonStyle.NORMAL)
    self.close = action(self.labels[5], click_callback=gui_app.pop_widget, button_style=ButtonStyle.NORMAL)
    if self.compact:
      for button in (self.close, self.join, self.leave):
        button.set_touch_valid_callback(lambda: self.enabled)

  def select(self, joined):
    if ui_state.is_offroad():
      ui_state.params.put_bool(KEY, joined)

  def title(self):
    return self.labels[0] + " - " + self.labels[1 if ui_state.params.get_bool(KEY) else 2]

  def _render(self, rect):
    if not ui_state.is_offroad():
      gui_app.pop_widget()
      return -1
    if self.compact:
      return self._render_compact(rect)
    scale = min(rect.width / 536, rect.height / 240)
    margin = 12 * scale
    rl.draw_rectangle_rec(rect, rl.Color(15, 20, 36, 255))
    font = font_fallback(gui_app.font(FontWeight.NORMAL), self.body)
    rl.draw_text_ex(font, self.title(), rl.Vector2(rect.x + margin, rect.y + margin), 21 * scale, 0, rl.WHITE)
    lines = [line for part in self.body.split("\n") for line in wrap_text(font, part, 14 * scale, int(rect.width - 2 * margin))]
    rl.draw_text_ex(font, "\n".join(lines), rl.Vector2(rect.x + margin, rect.y + 44 * scale), 14 * scale, 0, rl.LIGHTGRAY)
    width = (rect.width - 4 * margin) / 3
    for index, button in enumerate((self.join, self.leave, self.close)):
      button._label.set_font_size(16 * scale)
      button.render(rl.Rectangle(rect.x + margin + index * (width + margin), rect.y + rect.height - 54 * scale, width, 42 * scale))
    return -1

  def _render_compact(self, rect):
    from openpilot.selfdrive.ui.device_design import BASE, BAR, INK, caption
    from openpilot.system.ui.lib.multilang import tr
    rl.draw_rectangle_rec(rect, BASE)
    rl.draw_rectangle_rec(rl.Rectangle(rect.x, rect.y, rect.width, 58), BAR)
    self.close.set_text(tr("Back"))
    self.close.render(rl.Rectangle(rect.x + 6, rect.y + 4, 94, 50))
    caption(rl.Rectangle(rect.x + 110, rect.y, rect.width - 120, 58), self.title(), 21, INK)
    view = rl.Rectangle(rect.x + 12, rect.y + 62, rect.width - 24, rect.height - 128)
    height = self._notice.get_content_height(int(view.width))
    offset = self._scroll.update(view, height)
    rl.begin_scissor_mode(int(view.x), int(view.y), int(view.width), int(view.height))
    self._notice.render(rl.Rectangle(view.x, view.y + offset, view.width, max(view.height, height)))
    rl.end_scissor_mode()
    width = (rect.width - 28) / 2
    for i, button in enumerate((self.join, self.leave)):
      button.render(rl.Rectangle(rect.x + 8 + i * (width + 12), rect.y + rect.height - 58, width, 50))
    return -1
