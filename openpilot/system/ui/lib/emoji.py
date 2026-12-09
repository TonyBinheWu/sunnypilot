import re
import functools
from collections import OrderedDict

import pyray as rl

from openpilot.system.ui.lib.application import FONT_DIR

# Each texture is 128 × 128 RGBA. Labels look up the texture at draw time.
_CACHE_LIMIT = 64
_cache: OrderedDict[str, rl.Texture] = OrderedDict()

EMOJI_REGEX = re.compile(
"""[\U0001F600-\U0001F64F
\U0001F300-\U0001F5FF
\U0001F680-\U0001F6FF
\U0001F1E0-\U0001F1FF
\U00002700-\U000027BF
\U0001F900-\U0001F9FF
\U00002600-\U000026FF
\U00002300-\U000023FF
\U00002B00-\U00002BFF
\U0001FA70-\U0001FAFF
\U0001F700-\U0001F77F
\u2640-\u2642
\u2600-\u2B55
\u200d
\u23cf
\u23e9
\u231a
\ufe0f
\u3030
]+""".replace("\n", ""),
  flags=re.UNICODE
)

@functools.cache
def _load_emoji_font():
  from PIL import ImageFont
  return ImageFont.truetype(str(FONT_DIR / "NotoColorEmoji.ttf"), 109)

def find_emoji(text):
  return [(m.start(), m.end(), m.group()) for m in EMOJI_REGEX.finditer(text)]

def emoji_tex(emoji):
  if emoji in _cache:
    _cache.move_to_end(emoji)
    return _cache[emoji]

  from PIL import Image, ImageDraw
  with Image.new("RGBA", (128, 128)) as img:
    ImageDraw.Draw(img).text((0, 0), emoji, font=_load_emoji_font(), embedded_color=True)
    pixels = img.tobytes()
  # LoadTextureFromImage uploads synchronously. Python owns the buffer and the
  # temporary Image view; there is no second raylib image allocation to free.
  image = rl.Image()
  image.data = rl.ffi.cast("void *", rl.ffi.from_buffer(pixels))
  image.width, image.height, image.mipmaps = 128, 128, 1
  image.format = rl.PixelFormat.PIXELFORMAT_UNCOMPRESSED_R8G8B8A8
  texture = rl.load_texture_from_image(image)
  if texture.id:
    if len(_cache) == _CACHE_LIMIT:
      # Earlier labels in this frame may still have a queued draw using it.
      rl.rl_draw_render_batch_active()
      _, oldest = _cache.popitem(last=False)
      rl.unload_texture(oldest)
    _cache[emoji] = texture
  return texture


def clear_emoji_cache():
  if _cache:
    rl.rl_draw_render_batch_active()
    for texture in _cache.values():
      rl.unload_texture(texture)
    _cache.clear()
  _load_emoji_font.cache_clear()
