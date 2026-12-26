"""The road camera's own picture on the road, its sides and the background, seen from behind the car. Display only.

What the camera sees is taken from the present picture. What it does not see beside and below the car comes from two small
textures that keep the last metres: the road seen from above and the two sides. They stay fixed to the world and wrap around,
so nothing is ever copied or resampled. Only the texels in view are painted again, once per camera picture.
"""
from math import cos, inf, isfinite, sin

import numpy as np
import pyray as rl

from openpilot.system.hardware import TICI

SPAN = 51.2        # m in a texture before it wraps around
AHEAD = 16.        # m, the middle of what is kept lies there
WALL = 9.          # m, height of the sides in the texture
BACK = 75.         # m to the background
BOXES = 6          # vehicles taken out of the picture
BESIDE = (5.2, 12.)  # m, nearest and widest place of a side
MARGIN = 1.6       # m from the edge of the road to the side
STALE = .4         # s without a new picture
DROPPED, OVERLOAD = 5., 3.  # % of the driving model's pictures lost, for so many seconds: back to the drawn road

VERSION = "#version 300 es\n" if TICI else "#version 330 core\n"
HEAD = VERSION + ("#extension GL_OES_EGL_image_external_essl3 : enable\n" if TICI else "") + "precision highp float;\n"

VERTEX = VERSION + """
precision highp float;
in vec3 vertexPosition;
in vec2 vertexTexCoord;
uniform mat4 mvp;
uniform int painting;
out vec2 at;
void main() {
  if (painting == 1) {
    gl_Position = vec4(vertexTexCoord.x*2.0 - 1.0, 1.0 - vertexTexCoord.y*2.0, 0.0, 1.0);
    at = gl_Position.xy*0.5 + 0.5;
  } else {
    gl_Position = mvp*vec4(vertexPosition, 1.0);
    at = vertexPosition.xy;
  }
}
"""

# Points are (ahead, right, up) in metres from the camera's place above the road.
COMMON = HEAD + """
in vec2 at;
out vec4 color;
uniform vec4 camera0, camera1, camera2;
uniform vec4 boxes[%d];
uniform float boxAt[%d];
uniform int boxCount;
uniform vec4 pose;      // north, east, cosine and sine of the heading
uniform vec4 sides;     // left, right, bend, distance driven
const float SPAN = %.1f, AHEAD = %.1f, WALL = %.1f;
""" % (BOXES, BOXES, SPAN, AHEAD, WALL) + ("""
uniform samplerExternalOES texture0;
vec3 picture(vec2 uv) { return pow(texture(texture0, uv).rgb, vec3(1.0/1.28)); }
""" if TICI else """
uniform sampler2D texture0, texture1;
uniform vec2 crop;
vec3 picture(vec2 uv) {
  float y = texture(texture0, uv*crop).r;
  vec2 c = texture(texture1, uv*crop).ra - 0.5;
  return pow(clamp(vec3(y + 1.402*c.y, y - 0.344*c.x - 0.714*c.y, y + 1.772*c.x), 0.0, 1.0), vec3(1.0/1.28));
}
""") + """
vec2 look(vec3 p) {
  vec4 q = vec4(p, 1.0);
  return vec2(dot(camera0, q), dot(camera1, q))/max(dot(camera2, q), 0.05);
}
float seen(vec2 uv, float ahead) {
  vec2 edge = min(uv, vec2(1.0, 0.97) - uv);
  return smoothstep(0.0, 0.05, min(edge.x, edge.y))*smoothstep(6.0, 8.0, ahead);
}
bool inside(vec2 uv, vec4 box) { return uv.x > box.x && uv.x < box.z && uv.y > box.y && uv.y < box.w; }
float side(float right, float ahead) {
  float z = clamp(ahead, 0.0, 60.0);
  // In a bend a side never crosses over to the other one
  return right > 0.0 ? max(sides.y + sides.z*z*z, 2.5) : min(sides.x + sides.z*z*z, -2.5);
}
"""

PAINT = COMMON + """
uniform int walls;
void main() {
  vec3 p;
  float reach;
  if (walls == 1) {
    float d = mod(at.x*SPAN - sides.w - AHEAD + SPAN*0.5, SPAN) - SPAN*0.5;
    float right = at.y < 0.5 ? -1.0 : 1.0;
    p = vec3(d + AHEAD, side(right, d + AHEAD), fract(at.y*2.0)*WALL);
    reach = abs(d);
  } else {
    vec2 middle = pose.xy + AHEAD*pose.zw;
    vec2 d = mod(at*SPAN - middle + SPAN*0.5, SPAN) - SPAN*0.5;
    p = vec3(dot(d, pose.zw) + AHEAD, dot(d, vec2(-pose.w, pose.z)), 0.0);
    reach = max(abs(d.x), abs(d.y));
  }
  // The place where the texture wraps around holds what lies a whole span behind
  if (reach > SPAN*0.46) { color = vec4(0.0); return; }
  vec2 uv = look(p);
  if (p.x < 6.0 || seen(uv, p.x) < 0.5) discard;
  for (int i = 0; i < boxCount; i++) if (p.x > boxAt[i] && inside(uv, boxes[i])) discard;
  color = vec4(picture(uv), 1.0);
}
"""

SHOW = COMMON + """
uniform sampler2D road, beside;
uniform vec4 eye;       // pixels to directions
uniform vec2 stand;     // the viewer: ahead (negative), up
uniform float light;
const float BACK = %.1f;

vec3 onRoad(vec3 p) {
  vec3 q = p;
  // Behind a vehicle its picture would lie stretched on the road. The road before it goes on instead. The farthest first.
  for (int i = 0; i < boxCount; i++) if (q.x > boxAt[i] && inside(look(q), boxes[i])) q.x = boxAt[i] - 1.0;
  vec2 uv = look(q);
  float now = seen(uv, q.x);
  if (now > 0.99) return picture(uv);
  vec4 kept = texture(road, (pose.xy + p.x*pose.zw + p.y*vec2(-pose.w, pose.z))/SPAN);
  vec3 plain = picture(look(vec3(9.0, clamp(p.y, -2.2, 2.2), 0.0)));
  return mix(mix(plain, kept.rgb, smoothstep(0.4, 0.9, kept.a)), picture(uv), now);
}
vec3 upright(vec3 p) {
  vec2 uv = look(p);
  float covered = 0.0;
  for (int i = boxCount - 1; i >= 0; i--) if (p.x > boxAt[i] && inside(uv, boxes[i])) {
    covered = max(covered, (uv.y - boxes[i].y)/(boxes[i].w - boxes[i].y));
    uv.y = boxes[i].y - 0.004;
  }
  uv = clamp(uv, vec2(0.004), vec2(0.996, 0.96));
  if (covered == 0.0) return picture(uv);
  // What a vehicle hides: a soft shade of what is above it
  vec3 sum = vec3(0.0);
  for (int i = -2; i <= 2; i++) sum += picture(clamp(uv + vec2(float(i)*0.03, -0.012*abs(float(i))), 0.004, 0.996));
  return mix(picture(uv), sum*0.2, smoothstep(0.0, 0.25, covered))*(1.0 - 0.45*covered);
}
vec3 onSide(vec3 p) {
  float now = seen(look(p), p.x);
  vec3 present = upright(p);
  if (now > 0.99) return present;
  vec4 kept = texture(beside, vec2((sides.w + p.x)/SPAN, (p.y > 0.0 ? 0.5 : 0.0) + clamp(p.z/WALL, 0.01, 0.99)*0.5));
  return mix(mix(present*0.55, kept.rgb, smoothstep(0.4, 0.9, kept.a)), present, now);
}
void main() {
  float a = at.x*eye.x + eye.y, b = at.y*eye.z + eye.w;  // right and down for one metre ahead
  float ground = b > 0.0001 ? stand.y/b : 1e6;
  float wall = 1e6;
  if (abs(a) > 0.0001) {
    float d = side(a, 0.0)/a;
    for (int i = 0; i < 3; i++) d = max(side(a, stand.x + d)/a, 0.0);
    if (d > 0.5) wall = d;
  }
  float d = min(min(ground, wall), BACK - stand.x);
  vec3 p = vec3(stand.x + d, a*d, stand.y - b*d);
  vec3 c;
  if (d == ground) c = onRoad(p);
  else {
    float far = 400.0;
    vec3 sky = upright(vec3(stand.x + far, a*far, stand.y - b*far));
    float high = d == wall ? smoothstep(WALL*0.55, WALL*0.98, p.z) : smoothstep(1.5, 5.0, p.z);
    c = high > 0.99 ? sky : mix(d == wall ? onSide(p) : upright(p), sky, high);
  }
  // Nothing is known far behind the car
  color = vec4(mix(vec3(0.024, 0.031, 0.039), c*light, d < BACK - stand.x ? smoothstep(-9.0, -4.0, p.x) : 1.0), 1.0);
}
""" % BACK


def camera_rows(view_from_calib, intrinsic, width, height, camera_height):
  """Rows that take (ahead, right, up, 1) to the place in the picture, 0 to 1."""
  matrix = np.diag([1. / width, 1. / height, 1.]) @ np.asarray(intrinsic) @ np.asarray(view_from_calib)[:3, :3]
  return np.column_stack((matrix[:, 0], matrix[:, 1], -matrix[:, 2], matrix[:, 2] * camera_height))


def in_picture(rows, vehicles):
  """[(left, top, right, bottom)], [distance], the farthest first. vehicles: (ahead, right, half width, height, length)."""
  found = []
  for ahead, right, half, high, length in vehicles:
    if not (4. < ahead < 70. and abs(right) < 12.):
      continue
    points = np.array([(ahead + z, right + sign * half * 1.18, up, 1.) for z in (0., length) for sign in (-1, 1) for up in (-.15, high * 1.12)])
    q = points @ rows.T
    if (q[:, 2] < .5).any():
      continue
    uv = q[:, :2] / q[:, 2:]
    low, top = uv.min(axis=0), uv.max(axis=0)
    if top[0] > 0 and low[0] < 1 and top[1] > 0 and low[1] < 1:
      found.append((ahead, (*low, *top)))
  found = sorted(sorted(found)[:BOXES], reverse=True)
  return [box for _, box in found], [ahead - .3 for ahead, _ in found]


class Sides:
  """Where the two sides stand and how the road bends, smoothed."""
  def __init__(self):
    self.left, self.right, self.bend = -BESIDE[0] - 1., BESIDE[0] + 1., 0.

  def update(self, model, dt):
    k = min(1., dt / 1.2)
    edges, stds = model.roadEdges, model.roadEdgeStds
    wanted = [-BESIDE[1] * .7, BESIDE[1] * .7]
    for i, sign in ((0, -1), (1, 1)):
      if len(edges) == len(stds) == 2 and 0 <= stds[i] < .8 and len(edges[i].x) > 2:
        beside = float(np.median(np.interp((8., 12., 18.), edges[i].x, edges[i].y)) - np.interp(12., model.position.x, model.position.y))
        wanted[i] = sign * min(max(sign * beside + MARGIN, BESIDE[0]), BESIDE[1])
    bend = 0.
    if len(model.position.x) > 2 and model.position.x[-1] > 12:
      z = min(float(model.position.x[-1]), 35.)
      bend = min(max(float(np.interp(z, model.position.x, model.position.y)) / z**2, -.012), .012)
    if isfinite(sum(wanted) + bend):
      self.left += (wanted[0] - self.left) * k
      self.right += (wanted[1] - self.right) * k
      self.bend += (bend - self.bend) * min(1., dt / .3)


class LoadGuard:
  """The driving model shares the graphics chip. When it loses pictures the drawn road is shown for the rest of the drive."""
  def __init__(self):
    self.session, self.since, self.blocked = None, None, False

  def update(self, session, dropped, now):
    if session != self.session:
      self.session, self.since, self.blocked = session, None, False
    if dropped is None or not dropped >= DROPPED:
      self.since = None
    elif self.since is None:
      self.since = now
    elif now - self.since >= OVERLOAD:
      self.blocked = True
    return self.blocked


class RealRoad:
  def __init__(self, size=512):
    self.size = size
    self.show = self.paint = None
    self.road = self.beside = None
    self.failed = False
    self.where, self.heading, self.driven = np.zeros(2), 0., 0.
    self.sides = Sides()
    self.guard = LoadGuard()
    self.session = self.frame_time = None
    self.painted_at = -inf
    self.rows = np.zeros((3, 4))
    self.boxes = [], []
    self.textures = None
    self.places = {}

  def _load(self):
    empty = rl.rl_get_shader_id_default()
    self.show, self.paint = rl.load_shader_from_memory(VERTEX, SHOW), rl.load_shader_from_memory(VERTEX, PAINT)
    self.road, self.beside = rl.load_render_texture(self.size, self.size), rl.load_render_texture(self.size, self.size // 2)
    rl.rl_enable_framebuffer(self._target()[0])
    if any(s.id in (0, empty) for s in (self.show, self.paint)) or not all(t.id and rl.rl_framebuffer_complete(t.id) for t in (self.road, self.beside)):
      rl.rl_enable_framebuffer(self._target()[0])
      from openpilot.common.swaglog import cloudlog
      cloudlog.error('The real scene is not available on this graphics chip')
      self.close()
      self.failed = True
      return
    rl.rl_enable_framebuffer(self._target()[0])
    for target in (self.road, self.beside):
      rl.set_texture_filter(target.texture, rl.TextureFilter.TEXTURE_FILTER_BILINEAR)
      rl.set_texture_wrap(target.texture, rl.TextureWrap.TEXTURE_WRAP_REPEAT)
    self._clear()

  def close(self):
    for shader in (self.show, self.paint):
      if shader is not None and shader.id not in (0, rl.rl_get_shader_id_default()):
        rl.unload_shader(shader)
    for target in (self.road, self.beside):
      if target is not None and target.id:
        rl.unload_render_texture(target)
    self.show = self.paint = self.road = self.beside = self.textures = None
    self.places.clear()
    self.painted_at = -inf

  @staticmethod
  def _target():
    """What the UI draws to at the moment: the framebuffer and its size."""
    from openpilot.system.ui.lib.application import gui_app
    target = gui_app._render_texture
    if target is not None and gui_app.render_framebuffer == target.id:
      return target.id, target.texture.width, target.texture.height
    return gui_app.render_framebuffer, rl.get_render_width(), rl.get_render_height()

  def _clear(self):
    previous = self._target()[0]
    rl.rl_draw_render_batch_active()
    for target in (self.road, self.beside):
      rl.rl_enable_framebuffer(target.id)
      rl.clear_background(rl.BLANK)
    rl.rl_enable_framebuffer(previous)

  def _set(self, shader, name, values, kind='FLOAT', count=1):
    key = shader.id, name
    if key not in self.places:
      self.places[key] = rl.get_shader_location(shader, name)
    if self.places[key] >= 0:
      data = rl.ffi.new('int[]' if kind == 'INT' else 'float[]', [int(v) if kind == 'INT' else float(v) for v in values])
      rl.set_shader_value_v(shader, self.places[key], data, getattr(rl.ShaderUniformDataType, 'SHADER_UNIFORM_' + kind), count)

  def _common(self, shader):
    for i, row in enumerate(self.rows):
      self._set(shader, f'camera{i}', row, 'VEC4')
    boxes, distances = self.boxes
    self._set(shader, 'boxCount', [len(boxes)], 'INT')
    if boxes:
      self._set(shader, 'boxes', [v for box in boxes for v in box], 'VEC4', len(boxes))
      self._set(shader, 'boxAt', distances, 'FLOAT', len(boxes))
    self._set(shader, 'pose', (*(self.where % SPAN), cos(self.heading), sin(self.heading)), 'VEC4')
    self._set(shader, 'sides', (self.sides.left, self.sides.right, self.sides.bend, self.driven % SPAN), 'VEC4')
    self._set(shader, 'crop', self.crop, 'VEC2')

  def _quad(self, shader, destination, painting):
    picture, colors = self.textures
    rl.begin_shader_mode(shader)
    self._set(shader, 'painting', [painting], 'INT')
    self._common(shader)
    if colors is not None:
      rl.set_shader_value_texture(shader, self._place(shader, 'texture1'), colors)
    if not painting:
      rl.set_shader_value_texture(shader, self._place(shader, 'road'), self.road.texture)
      rl.set_shader_value_texture(shader, self._place(shader, 'beside'), self.beside.texture)
    rl.draw_texture_pro(picture, rl.Rectangle(0, 0, picture.width, picture.height), destination, rl.Vector2(0, 0), 0., rl.WHITE)
    rl.end_shader_mode()

  def _place(self, shader, name):
    if (shader.id, name) not in self.places:
      self.places[shader.id, name] = rl.get_shader_location(shader, name)
    return self.places[shader.id, name]

  def move(self, speed, turning, dt):
    """turning: rad/s to the right"""
    middle = self.heading + turning * dt / 2
    self.where += speed * dt * np.array((cos(middle), sin(middle)))
    self.heading += turning * dt
    self.driven += speed * dt

  def update(self, now, session, frame_time, rows, picture, colors, crop, speed, turning, model, vehicles):
    """A new picture of the camera. Not within a scissor area: the textures have their own size."""
    if self.failed:
      return
    if self.show is None:
      self._load()
      if self.failed:
        return
    dt = 0. if self.frame_time is None else frame_time - self.frame_time
    if session != self.session or not 0 <= dt < .6:
      self.session, dt = session, 0.
      self.sides = Sides()
      self._clear()
    self.frame_time = frame_time
    self.move(speed, turning, dt)
    if model is not None:
      self.sides.update(model, dt)
    self.rows, self.textures, self.crop = rows, (picture, colors), crop
    self.boxes = in_picture(rows, vehicles)
    if speed > .3 or not self.painted_at > -inf or dt == 0.:
      previous, width, height = self._target()
      rl.rl_draw_render_batch_active()
      rl.rl_disable_color_blend()
      try:
        for walls, target in enumerate((self.road, self.beside)):
          rl.rl_enable_framebuffer(target.id)
          rl.rl_viewport(0, 0, target.texture.width, target.texture.height)
          self._set(self.paint, 'walls', [walls], 'INT')
          self._quad(self.paint, rl.Rectangle(0, 0, 1, 1), 1)
          rl.rl_draw_render_batch_active()
      finally:
        rl.rl_enable_framebuffer(previous)
        rl.rl_viewport(0, 0, width, height)
        rl.rl_enable_color_blend()
    self.painted_at = now

  def ready(self, now):
    return self.show is not None and not self.guard.blocked and 0 <= now - self.painted_at < STALE

  def draw(self, area, rect, style, camera, horizon, light=1.):
    """camera: (ahead, up) of the viewer as the scene's chase_camera()."""
    ahead, up = camera
    self._set(self.show, 'eye', (1000 / (rect.width * 740), -(rect.x * 1000 / rect.width + 435 + 10 * style['lane_x']) / 740,
                                 450 / (rect.height * 740), -(rect.y * 450 / rect.height + horizon + 4.5 * style['lane_y']) / 740), 'VEC4')
    self._set(self.show, 'stand', (ahead, up), 'VEC2')
    self._set(self.show, 'light', [light])
    self._quad(self.show, area, 0)


