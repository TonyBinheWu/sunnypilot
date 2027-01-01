"""The PIN for rehearsing to move the car by phone. It can only be set here, in the car, while it is parked."""
import pyray as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.formosalink.remote_move import PinStore
from openpilot.system.ui.lib.application import FontWeight, font_fallback, gui_app
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.lib.wrap_text import wrap_text
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.button import Button, ButtonStyle

# title, delete, remove the PIN, close
LABELS = {
  "zh-TW": ("移車演練", "刪除", "移除 PIN", "關閉"),
  "en": ("Move", "Delete", "Remove PIN", "Close"),
  "ja": ("移動練習", "削除", "PIN を解除", "閉じる"),
}
WORDS = {
  "zh-TW": {"none": "設定 6 位數 PIN，手機才能開始演練。車子不會動。", "set": "PIN 已設定。輸入新的 6 位數可以更換。", "blocked": "PIN 錯太多次，已鎖定。設定新的 PIN 就會解鎖。",
            "again": "再輸入一次同樣的 PIN。", "differs": "兩次不一樣，請重新輸入。", "easy": "這個 PIN 太好猜，請換一個。", "saved": "已儲存。到網站的「召喚」或車機網頁的「現代·起亞」設定開始演練。", "failed": "儲存失敗，請再試一次。"},
  "en": {"none": "Set a 6-digit PIN to rehearse with your phone. The car does not move.", "set": "A PIN is set. Enter 6 new digits to change it.", "blocked": "Locked after too many wrong tries. Set a new PIN to unlock.",
         "again": "Enter the same PIN again.", "differs": "They differ. Please start over.", "easy": "This PIN is too easy to guess.", "saved": "Saved. Rehearse in Summon on the website or in the Hyundai settings of the device page.", "failed": "Could not save. Please try again."},
  "ja": {"none": "6 桁の PIN を設定すると、スマホで練習できます。車は動きません。", "set": "PIN は設定済みです。新しい 6 桁を入力すると変更できます。", "blocked": "PIN の間違いが多いためロックしました。新しい PIN を設定すると解除されます。",
         "again": "同じ PIN をもう一度入力してください。", "differs": "一致しません。最初から入力してください。", "easy": "推測されやすい PIN です。変更してください。", "saved": "保存しました。サイトの「サモン」か、車載機のページの設定で練習できます。", "failed": "保存できませんでした。もう一度お試しください。"},
}


def open_move(directory):
  if ui_state.is_offroad():
    gui_app.push_widget(MoveDialog(directory))


class MoveDialog(Widget):
  def __init__(self, directory):
    super().__init__()
    from openpilot.sunnypilot.formosalink.ui import language
    self.labels, self.words, self.pins = LABELS[language()], WORDS[language()], PinStore(directory)
    self.entered, self.first = "", None
    self.compact = not gui_app.big_ui()
    if self.compact:
      from openpilot.selfdrive.ui.mici.widgets.settings_action import SettingsAction
    action = SettingsAction if self.compact else Button
    self.digits = [action(d, click_callback=lambda d=d: self.enter(d), button_style=ButtonStyle.NORMAL) for d in "1234567890"]
    self.delete = action(self.labels[1], click_callback=self.back, button_style=ButtonStyle.NORMAL)
    self.remove = action(self.labels[2], click_callback=self.forget, button_style=ButtonStyle.NORMAL)
    self.close = action(self.labels[3], click_callback=gui_app.pop_widget, button_style=ButtonStyle.NORMAL)
    self.buttons = (*self.digits, self.delete, self.remove, self.close)
    self.look()
    if self.compact:
      for button in self.buttons:
        button.set_touch_valid_callback(lambda: self.enabled)

  def look(self):
    left = self.pins.left()
    self.known, self.message = left is not None, "none" if left is None else "set" if left else "blocked"

  def enter(self, digit):
    if not ui_state.is_offroad() or len(self.entered) >= 6:
      return
    self.entered += digit
    if len(self.entered) < 6:
      return
    pin, self.entered = self.entered, ""
    if self.first is None:
      self.first, self.message = pin, "again"
      return
    first, self.first = self.first, None
    if pin != first:
      self.message = "differs"
      return
    try:
      self.pins.set(pin)
      self.known, self.message = True, "saved"
    except ValueError:
      self.message = "easy"
    except OSError:
      self.message = "failed"

  def back(self):
    self.entered = self.entered[:-1]

  def forget(self):
    if ui_state.is_offroad():
      self.pins.remove()
      self.entered, self.first = "", None
      self.look()

  def _render(self, rect):
    if not ui_state.is_offroad():
      gui_app.pop_widget()
      return -1
    scale = min(rect.width / 536, rect.height / 240)
    margin, gap = 10 * scale, 6 * scale
    background, bar, ink = rl.Color(15, 20, 36, 255), None, rl.WHITE
    if self.compact:
      from openpilot.selfdrive.ui.device_design import BAR, BASE, INK
      background, bar, ink = BASE, BAR, INK
    rl.draw_rectangle_rec(rect, background)
    head = 54 * scale
    if bar is not None:
      rl.draw_rectangle_rec(rl.Rectangle(rect.x, rect.y, rect.width, head), bar)
    else:
      for button in self.buttons:
        button._label.set_font_size(16 * scale)
      for button in self.digits:
        button._label.set_font_size(24 * scale)
    font = font_fallback(gui_app.font(FontWeight.NORMAL), "".join(self.words.values()) + self.labels[0])
    top, height = rect.y + 4 * scale, 46 * scale
    self.close.render(rl.Rectangle(rect.x + margin, top, 84 * scale, height))
    rl.draw_text_ex(font, self.labels[0], rl.Vector2(rect.x + 104 * scale, rect.y + 17 * scale), 21 * scale, 0, ink)
    self.delete.set_enabled(bool(self.entered))
    self.delete.render(rl.Rectangle(rect.x + rect.width - margin - 84 * scale, top, 84 * scale, height))
    if self.known:
      self.remove.render(rl.Rectangle(rect.x + rect.width - margin - 206 * scale, top, 116 * scale, height))
    size = 17 * scale
    while True:
      text = "\n".join(wrap_text(font, self.words[self.message], size, int(rect.width - 2 * margin - 150 * scale)))
      if measure_text_cached(font, text, size).y <= 44 * scale or size <= 12 * scale:
        break
      size -= scale
    rl.draw_text_ex(font, text, rl.Vector2(rect.x + margin, rect.y + head + 8 * scale), size, 0, ink)
    for i in range(6):
      center = rl.Vector2(rect.x + rect.width - margin - (5 - i) * 22 * scale - 8 * scale, rect.y + head + 28 * scale)
      (rl.draw_circle_v if i < len(self.entered) else rl.draw_circle_lines_v)(center, 7 * scale, ink)
    first, width = rect.y + head + 58 * scale, (rect.width - 2 * margin - 4 * gap) / 5
    tall = (rect.y + rect.height - margin - first - gap) / 2
    for i, button in enumerate(self.digits):
      button.render(rl.Rectangle(rect.x + margin + i % 5 * (width + gap), first + i // 5 * (tall + gap), width, tall))
    return -1
