"""Offroad-only FormosaLink QR pairing, shared by C3X and C4 layouts."""
import queue
import threading
import time

import pyray as rl

from openpilot.common.qrcode import make_texture
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.sunnypilot.formosalink.identity import default_directory
from openpilot.sunnypilot.formosalink.pairing import request_pairing, pairing_status
from openpilot.system.ui.lib.application import FontWeight, gui_app, font_fallback
from openpilot.sunnypilot.formosalink.profile import CARROT
from openpilot.system.ui.lib.multilang import multilang
from openpilot.system.ui.lib.wrap_text import wrap_text
from openpilot.system.ui.lib.text_measure import measure_text_cached
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.button import Button, ButtonStyle

TEXT = {
  "zh-TW": {"scan":"掃描 QR 配對", "intro":"用手機相機掃描 QR Code，透過 GitHub 登入並確認。僅啟用唯讀狀態回報，不提供遠端行車控制。", "start":"產生配對 QR", "disable":"停用監看", "close":"關閉", "loading":"正在安全連線…", "pending":"請用手機掃描，再確認配對。", "paired":"已配對・唯讀監看已啟用", "error":"無法連線。請檢查網路與時間後重試。", "expired":"QR 已過期，請重新產生。", "revoked":"配對已撤銷，請在本機明確建立新身分。", "offroad":"請停車後再操作。", "disabled":"唯讀監看已停用。"},
  "en": {"scan":"Scan QR to pair", "intro":"Scan with your phone camera, sign in with GitHub and confirm. Only read-only status reporting is enabled. No remote driving controls.", "start":"Show pairing QR", "disable":"Disable monitoring", "close":"Close", "loading":"Connecting securely…", "pending":"Scan with your phone, then confirm pairing.", "paired":"Paired · read-only monitoring enabled", "error":"Cannot connect. Check network and device clock, then retry.", "expired":"QR expired. Generate a new one.", "revoked":"Pairing revoked. Explicitly create a new local identity to reconnect.", "offroad":"Park before pairing.", "disabled":"Read-only monitoring disabled."},
  "ja": {"scan":"QR で登録", "intro":"スマートフォンで QR を読み取り、GitHub でログインして確認します。状態の読み取り専用送信のみ有効にします。遠隔運転操作はありません。", "start":"登録用 QR を表示", "disable":"監視を停止", "close":"閉じる", "loading":"安全に接続中…", "pending":"スマートフォンで読み取り、登録を確認してください。", "paired":"登録済み・読み取り専用監視が有効", "error":"接続できません。ネットワークと時刻を確認してください。", "expired":"QR の期限切れです。再発行してください。", "revoked":"登録解除済みです。本体で新しい ID を明示的に作成してください。", "offroad":"停車してから操作してください。", "disabled":"読み取り専用監視を停止しました。"},
}
TEXT["zh-TW"]["compact_intro"] = "手機掃描 QR，登入 GitHub 後確認。\n僅開啟唯讀監看。"
TEXT["en"]["compact_intro"] = "Scan with your phone.\nSign in with GitHub and confirm.\nRead-only monitoring."
TEXT["ja"]["compact_intro"] = "スマートフォンで QR を読み取り、\nGitHub でログインして確認。\n読み取り専用の監視です。"

for locale, on, off in (("zh-TW", "停車遠端設定：開", "停車遠端設定：關"), ("en", "Parked settings: on", "Parked settings: off"), ("ja", "停車中の遠隔設定：オン", "停車中の遠隔設定：オフ")):
  TEXT[locale].update(remote_on=on, remote_off=off)
TEXT["zh-TW"].update(intro="掃描 QR 配對。可在此允許停車時從網頁修改設定。", compact_intro="掃描 QR 配對。\n遠端設定限停車時使用。", paired="已配對", disabled="監看已停用。")
TEXT["en"].update(intro="Scan to pair. Enable parked settings below to edit from the web.", compact_intro="Scan to pair.\nRemote settings while parked.", paired="Paired", disabled="Monitoring disabled.")
TEXT["ja"].update(intro="QR を読み取って登録します。停車中の遠隔設定を下で許可できます。", compact_intro="QR で登録。\n遠隔設定は停車中のみ。", paired="登録済み", disabled="監視を停止しました。")


TEXT["zh-TW"].update(remote_on="遠端設定：開", remote_off="遠端設定：關", compact_intro="掃描 QR，登入 GitHub 配對。", pending="手機掃描 QR 配對。")
TEXT["en"].update(remote_on="Settings: on", remote_off="Settings: off", compact_intro="Scan QR. Sign in with GitHub.", pending="Scan QR to pair.")
TEXT["ja"].update(remote_on="遠隔設定：オン", remote_off="遠隔設定：オフ", compact_intro="QR と GitHub で登録。", pending="QR を読み取って登録。")


if CARROT:
  TEXT["zh-TW"].update(remote_on="遠端 Carrot 網頁：開", remote_off="遠端 Carrot 網頁：關",
                       compact_intro="掃描 QR 登入 GitHub 配對。\n可監看雙鏡頭；遠端網頁需另授權，限停車熄火。")
  TEXT["en"].update(remote_on="Carrot web: on", remote_off="Carrot web: off",
                    compact_intro="Scan QR and sign in with GitHub.\nLive cameras; separate parked web consent.")
  TEXT["ja"].update(remote_on="Carrot Web：オン", remote_off="Carrot Web：オフ",
                    compact_intro="QR と GitHub で登録。\n映像監視と停車中の Web 操作を別々に許可します。")
REMOTE_KEY = "FormosaLinkRemoteWeb" if CARROT else "FormosaLinkRemoteSettings"


def language():
  code = multilang.language
  return "zh-TW" if code in ("zh-CHT", "zh-TW", "zh-Hant") else "ja" if code == "ja" else "en"


def text(key):
  return TEXT[language()][key]


def open_pairing():
  if ui_state.is_offroad():
    gui_app.push_widget(FormosaPairingDialog())


def formosalink_button():
  from openpilot.system.ui.widgets.list_view import button_item
  return button_item(lambda: "FormosaLink", lambda: text("scan"), callback=open_pairing, enabled=ui_state.is_offroad)


def mici_pair_button():
  from openpilot.selfdrive.ui.layout_profile import device_layout
  from openpilot.selfdrive.ui.mici.widgets.button import BigButton
  class PairButton(BigButton):
    def _get_label_font_size(self):
      return round(device_layout("c4")["menu_font"] * 0.875)

    def _update_state(self):
      self.set_value(text("scan"))
  button = PairButton("FormosaLink", text("scan"), gui_app.texture("icons_mici/settings/comma_icon.png", 33, 60))
  button.set_click_callback(open_pairing)
  button.set_enabled(ui_state.is_offroad)
  return button


def add_mici_pair_button(scroller):
  scroller.add_widget(mici_pair_button())


class FormosaConnectionCard(Widget):
  """The offroad home card opens only independent FormosaLink pairing."""
  def __init__(self):
    super().__init__()
    self._logo = gui_app.texture("../../sunnypilot/formosalink/assets/formosapilot-logo.png", 100, 100)
    self._pair = Button(lambda: text("scan"), open_pairing, font_size=48, button_style=ButtonStyle.PRIMARY)
    self._pair.set_enabled(ui_state.is_offroad)

  def _render(self, rect):
    scale = min(rect.width/600, rect.height/400)
    margin = 30*scale
    rl.draw_rectangle_rounded(rect, .08, 8, rl.Color(15, 20, 36, 255))
    rl.draw_texture_ex(self._logo, rl.Vector2(rect.x+margin, rect.y+margin), 0, scale, rl.WHITE)
    rl.draw_text_ex(gui_app.font(FontWeight.BOLD), "FormosaLink", rl.Vector2(rect.x+margin, rect.y+150*scale), 52*scale, 0, rl.WHITE)
    rl.draw_text_ex(gui_app.font(FontWeight.NORMAL), "formosapilot.dinglu-t.com", rl.Vector2(rect.x+margin, rect.y+230*scale), 28*scale, 0, rl.Color(165, 177, 202, 255))
    self._pair._label.set_font_size(38*scale)
    self._pair.render(rl.Rectangle(rect.x+margin, rect.y+rect.height-margin-70*scale, rect.width-2*margin, 70*scale))


class FormosaPairingDialog(Widget):
  def __init__(self, directory=None, embedded=False):
    super().__init__()
    self.directory = directory or default_directory()
    self.embedded = embedded
    self._events = queue.SimpleQueue()
    self._generation = 0
    self._active = True
    self._busy = False
    self._next_poll = 0.0
    self._expires = 0.0
    self._state = "intro"
    self._qr_texture = None
    big = gui_app.big_ui()
    self.compact = not big and not embedded
    if self.compact:
      from openpilot.selfdrive.ui.mici.widgets.settings_action import SettingsAction
    action = SettingsAction if self.compact else Button
    padding = 20 if big else 8
    self._close = action(lambda: text("close"), self._close_dialog, font_size=40 if big else 14, text_padding=padding, button_style=ButtonStyle.NORMAL)
    self._start = action(lambda: text("start"), self._request, font_size=40 if big else 14, text_padding=padding, button_style=ButtonStyle.PRIMARY)
    self._start.set_enabled(lambda: not self._busy and ui_state.is_offroad())
    self._remote = action(lambda: text("remote_on" if ui_state.params.get_bool(REMOTE_KEY) else "remote_off"), self._toggle_remote,
                          font_size=34 if big else 11, text_padding=padding)
    self._remote.set_enabled(ui_state.is_offroad)
    from openpilot.sunnypilot.formosalink.training_ui import open_training
    training_names = {"zh-TW": "訓練授權", "en": "Training data", "ja": "学習データ"}
    self._training = action(lambda: training_names[language()], open_training, button_style=ButtonStyle.NORMAL)
    from openpilot.sunnypilot.formosalink.fleet_ui import LABELS as FLEET, open_fleet
    self._fleet = action(lambda: FLEET[language()][0], open_fleet, button_style=ButtonStyle.NORMAL)
    from openpilot.sunnypilot.formosalink.remote_move_ui import LABELS as MOVE, open_move
    self._move = action(lambda: MOVE[language()][0], lambda: open_move(self.directory), button_style=ButtonStyle.NORMAL)
    if self.compact:
      for button in (self._close, self._training, self._fleet, self._move, self._start, self._remote):
        button.set_touch_valid_callback(lambda: self.enabled)

  def show_event(self):
    super().show_event()
    self._active = True
    self._busy = False
    self._generation += 1
    self._state = "intro"
    self._expires = 0

  def _toggle_remote(self):
    if ui_state.is_offroad():
      ui_state.params.put_bool(REMOTE_KEY, not ui_state.params.get_bool(REMOTE_KEY))

  def _clear_qr(self):
    if self._qr_texture is not None:
      rl.unload_texture(self._qr_texture)
      self._qr_texture = None

  def _close_dialog(self):
    gui_app.pop_widget()

  def hide_event(self):
    super().hide_event()
    self._active = False
    self._generation += 1
    self._clear_qr()

  def _worker(self, kind):
    if self._busy or not self._active or not ui_state.is_offroad():
      return
    self._busy = True
    generation = self._generation
    def work():
      try:
        result = request_pairing(self.directory) if kind == "enroll" else pairing_status(self.directory)
      except Exception:
        # Do not log identity material, signed frames or QR credentials.
        result = {"error": True}
      self._events.put((generation, kind, result))
    threading.Thread(target=work, name="formosalink-pair", daemon=True).start()

  def _request(self):
    if ui_state.is_offroad() and not self._busy:
      self._clear_qr()
      self._state = "loading"
      self._worker("enroll")

  def _disable_monitoring(self):
    if not ui_state.is_offroad():
      return
    self._generation += 1
    self._busy = False
    self._clear_qr()
    self._state = "disabled"
    self._expires = 0
    ui_state.params.put_bool("FormosaLinkEnabled", False)
    ui_state.params.put_bool(REMOTE_KEY, False)

  def _update_state(self):
    if not ui_state.is_offroad():
      if self._state != "offroad":
        self._generation += 1
      self._busy = False
      self._clear_qr()
      self._state = "offroad"
      self._expires = 0
      return
    while not self._events.empty():
      generation, kind, result = self._events.get()
      if generation != self._generation or not self._active:
        continue
      self._busy = False
      self._next_poll = time.monotonic()+5
      if result.get("error"):
        self._state = "error"
        self._next_poll += 5
      elif result["state"] == "paired":
        self._clear_qr()
        self._expires = 0
        self._state = "paired"
        ui_state.params.put_bool("FormosaLinkEnabled", True)
      elif result["state"] == "revoked":
        self._clear_qr()
        self._expires = 0
        self._state = "revoked"
        ui_state.params.put_bool("FormosaLinkEnabled", False)
      elif kind == "enroll":
        self._clear_qr()
        self._qr_texture = make_texture(result["url"])
        rl.set_texture_filter(self._qr_texture, rl.TextureFilter.TEXTURE_FILTER_POINT)
        self._expires = result["expires_at"]
        self._state = "pending"
        # Explicit local opt-in; the agent cannot send telemetry until the server
        # confirms ownership. It can continue after this QR screen is closed.
        ui_state.params.put_bool("FormosaLinkEnabled", True)
      else:
        self._state = "pending"
    if self._expires and time.time() >= self._expires:
      self._clear_qr()
      self._expires = 0
      self._state = "expired"
    if self._expires and time.monotonic() >= self._next_poll:
      self._worker("status")

  def _render(self, rect):
    # Use the native compact screen as the reference, rather than shrinking the
    # desktop-sized layout (including its fonts) onto C4. Both entry points push
    # this same full-screen widget; all geometry also respects nonzero origins.
    scale = min(rect.width / 536, rect.height / 240)
    margin, gap = 12*scale, 5*scale
    left_width = rect.width*.54 - 2*margin
    button_height = 50*scale
    bottom = rect.y + rect.height - margin - button_height
    message = text("compact_intro" if self._state == "intro" else self._state)
    font = font_fallback(gui_app.font(FontWeight.BOLD), message)
    body_font = font_fallback(gui_app.font(FontWeight.NORMAL), message)
    if getattr(multilang, "requires_font_fallback", lambda: False)():
      gui_app.fallback_font(message + text("close") + text("start") + text("remote_on") + text("remote_off"))
    if self.compact:
      return self._render_compact(rect, message)
    rl.draw_rectangle_rec(rect, rl.Color(15, 20, 36, 255))
    rl.draw_text_ex(font, "FormosaLink", rl.Vector2(rect.x+margin, rect.y+16*scale), 18*scale, 0, rl.WHITE)
    self._close._label.set_font_size(17*scale)
    if not self.embedded:
      self._close.render(rl.Rectangle(rect.x+rect.width-margin-80*scale, rect.y+8*scale, 80*scale, button_height))
    self._training._label.set_font_size(15*scale)
    self._training.render(rl.Rectangle(rect.x+rect.width-margin-191*scale, rect.y+8*scale, 104*scale, 35*scale))
    self._fleet._label.set_font_size(15*scale)
    self._fleet.render(rl.Rectangle(rect.x+rect.width-margin-261*scale, rect.y+8*scale, 64*scale, 35*scale))
    self._move._label.set_font_size(15*scale)
    self._move.render(rl.Rectangle(rect.x+rect.width-margin-366*scale, rect.y+8*scale, 99*scale, 35*scale))

    body_top = rect.y + 54*scale
    body_bottom = bottom - (button_height+gap) - 6*scale
    text_width = left_width if self._qr_texture is not None else rect.width-2*margin
    body_size = 18*scale
    while True:
      lines = wrap_text(body_font, message, body_size, int(text_width))
      content = "\n".join(lines)
      measured = measure_text_cached(body_font, content, body_size)
      if measured.y <= body_bottom-body_top or body_size <= 14*scale:
        break
      body_size -= scale
    self._last_status_rect = rl.Rectangle(rect.x+margin, body_top, measured.x, measured.y)
    rl.draw_text_ex(body_font, content, rl.Vector2(rect.x+margin, body_top), body_size, 0,
                    rl.Color(165, 177, 202, 255) if self._state == "intro" else rl.Color(185, 170, 255, 255))
    for index, button in enumerate((self._start, self._remote)):
      button._label.set_font_size(24*scale)
      button.render(rl.Rectangle(rect.x+margin, bottom-index*(button_height+gap), left_width, button_height))
    self._last_qr_rect = None
    if self._qr_texture is not None:
      available = min(rect.width*.44-margin, rect.height-60*scale)
      # Use whole QR modules, including the quiet zone, on either screen profile.
      modules = self._qr_texture.width//10
      qr_size = max(modules, int(available/modules)*modules)
      target = rl.Rectangle(rect.x+rect.width-margin-qr_size,
                            rect.y+48*scale+(rect.height-60*scale-qr_size)/2, qr_size, qr_size)
      self._last_qr_rect = target
      rl.draw_texture_pro(self._qr_texture, rl.Rectangle(0,0,self._qr_texture.width,self._qr_texture.height), target, rl.Vector2(0,0), 0, rl.WHITE)
    return -1

  def _render_compact(self, rect, message):
    from openpilot.selfdrive.ui.device_design import BASE, BAR, INK, MINT, caption
    from openpilot.system.ui.lib.multilang import tr
    rl.draw_rectangle_rec(rect, BASE)
    rl.draw_rectangle_rec(rl.Rectangle(rect.x, rect.y, rect.width, 58), BAR)
    self._close.set_text(tr("Back"))
    self._close.render(rl.Rectangle(rect.x+6, rect.y+4, 94, 50))
    caption(rl.Rectangle(rect.x+106, rect.y, rect.width-416, 58), "FormosaLink", 21, INK)
    self._training.render(rl.Rectangle(rect.x+rect.width-118, rect.y+4, 112, 50))
    self._fleet.render(rl.Rectangle(rect.x+rect.width-206, rect.y+4, 82, 50))
    self._move.render(rl.Rectangle(rect.x+rect.width-306, rect.y+4, 94, 50))
    qr_space = rect.height-62 if self._qr_texture else 0
    width = rect.width-16-qr_space
    font = font_fallback(gui_app.font(FontWeight.NORMAL), message)
    for size in range(21, 12, -1):
      content = "\n".join(wrap_text(font, message, size, int(width-12)))
      measured = measure_text_cached(font, content, size)
      if measured.y <= rect.height-58-70:
        break
    self._last_status_rect = rl.Rectangle(rect.x+12, rect.y+65, measured.x, measured.y)
    rl.draw_text_ex(font, content, rl.Vector2(rect.x+12, rect.y+65), size, 0, MINT)
    width = (width-8)/2
    for i, button in enumerate((self._start, self._remote)):
      button.render(rl.Rectangle(rect.x+8+i*(width+8), rect.y+rect.height-62, width, 54))
    self._last_qr_rect = None
    if self._qr_texture:
      modules = self._qr_texture.width//10
      size = max(modules, int(qr_space/modules)*modules)
      target = rl.Rectangle(rect.x+rect.width-size-4, rect.y+58+(rect.height-58-size)/2, size, size)
      self._last_qr_rect = target
      rl.draw_texture_pro(self._qr_texture, rl.Rectangle(0, 0, self._qr_texture.width, self._qr_texture.height),
                          target, rl.Vector2(0, 0), 0, rl.WHITE)
    return -1
