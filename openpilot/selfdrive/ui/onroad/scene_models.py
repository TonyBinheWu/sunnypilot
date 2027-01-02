"""Solid vehicles, people and traffic lights of the 3D scene, drawn by the GPU with depth. Display only.

The meshes come from tools/scene_models/build.py, our own car from build_own.py. They stay on the GPU, a frame only sends one matrix and one color for each of them.
"""
from math import cos, pi, sin
from pathlib import Path

import numpy as np
import pyray as rl

from openpilot.selfdrive.ui.own_wrap import GLSL
from openpilot.system.hardware import TICI

FILE = Path(__file__).resolve().parents[2] / 'assets/vehicle_models/scene_models.npz'
MODEL = {'car': 'sedan', 'van': 'mpv', 'truck': 'truck', 'bus': 'bus', 'motorcycle': 'motorcycle', 'bicycle': 'bicycle', 'person': 'person'}
LENGTH = {'car': 4.6, 'van': 5., 'truck': 7.3, 'bus': 10.6, 'motorcycle': 1.85, 'bicycle': 1.9, 'person': .5}  # m, as drawn
OWN = FILE.parent / 'own'        # one file for each car of the cockpit's showroom
OWN_LENGTH = 4.7
OWN_SIZE = 1.88, 1.5, OWN_LENGTH  # m, width, height and length at the scale 1
NEAR, FAR = 18., 45.  # m from the viewer to the detailed and from the simple mesh
CLAY = ((.98, .985, .995), (1., 1.01, 1.04))  # (day, night)
SKIN = ((.60, .62, .65), (.84, .85, .87))
FOG = ((.958, .963, .970), (.043, .047, .055))
LAMP = {'red': (1., .16, .18, 1.), 'yellow': (1., .78, .10, 1.), 'green': (.10, .93, .50, 1.)}
UNLIT = (.10, .115, .13, 1.)
UNKNOWN = (.55, .60, .65, 1.)  # lamps of a light of which only the place is known
FLAT, PAINTED, GREY = 2., 1., 0.  # how a mesh is colored

WRAP_UNIFORMS = ('wrapBody', 'wrapKind', 'wrapSecond', 'wrapAccent', 'wrapRoof', 'wrapRims')

VERSION = "#version 300 es\nprecision highp float;\n" if TICI else "#version 330 core\n"
VERTEX = VERSION + """
in vec3 vertexPosition; in vec3 vertexNormal; in vec4 vertexColor;
uniform mat4 clip; uniform mat4 matModel;
out vec3 normal; out vec4 color; out float away; out float up; out float side; out vec3 at; out vec3 local;
void main() {
  vec4 p = matModel * vec4(vertexPosition, 1.0);
  normal = mat3(matModel) * vertexNormal;
  color = vertexColor;
  side = vertexPosition.x;
  local = vertexPosition;
  away = p.z;
  up = p.y;
  at = p.xyz;
  gl_Position = clip * p;
}
"""
FRAGMENT = VERSION + """
in vec3 normal; in vec4 color; in float away; in float up; in float side; in vec3 at; in vec3 local;
uniform vec4 tint; uniform vec4 fog; uniform vec4 look; uniform vec3 camera;
// The wrap of our own car: body (half length, half width, height, glass), kind (pattern, film, 1 on + 2 roof + 4 rims)
uniform vec4 wrapBody; uniform vec3 wrapKind; uniform vec3 wrapSecond; uniform vec3 wrapAccent; uniform vec3 wrapRoof; uniform vec3 wrapRims;
out vec4 result;
""" + GLSL + """
void main() {
  if (look.x > 1.5) { result = vec4(tint.rgb, tint.a * color.a); return; }
  vec3 n = normalize(normal);
  if (look.x > 0.5) {  // our own car. The alpha tells the material, see tools/scene_models/build_own.py
    float code = floor(color.a * 255.0 + 0.5);
    bool paint = code < 1.0;
    vec3 eye = normalize(camera - at);
    if (dot(n, eye) < 0.0) n = -n;
    vec3 back = reflect(-eye, n);
    float sky = smoothstep(-0.15, 0.46, back.y), edge = 1.0 - clamp(dot(n, eye), 0.0, 1.0);
    float strip = pow(max(0.0, 1.0 - abs(back.y - 0.45) * 6.0), 2.0) + 0.5 * pow(max(0.0, 1.0 - abs(back.y + 0.24) * 12.0), 3.0);
    float gloss = paint ? 1.0 : code < 242.0 ? 0.8 : code < 247.0 ? 1.3 : code < 252.0 ? 0.35 : 0.15;
    float lit = 0.46 + 0.40 * max(dot(n, normalize(vec3(-0.5, 0.9, -0.58))), 0.0) + 0.14 * n.y;
    vec3 base = paint ? tint.rgb : color.rgb, more = vec3(0.0);
    int on = int(wrapKind.z + 0.5);
    if (on > 0) {
      vec3 q = vec3(local.z, -local.x, local.y) / wrapBody.xyz * vec3(2.18, 0.86, 1.44);
      if (paint) {
        base = (on & 2) != 0 && q.z > 1.267 ? wrapRoof : wrapArt(int(wrapKind.x + 0.5), tint.rgb, wrapSecond, wrapAccent, q);
        wrapFilm(int(wrapKind.y + 0.5), wrapAccent, q, vec3(n.z, -n.x, n.y), vec3(eye.z, -eye.x, eye.y), vec3(back.z, -back.x, back.y), base, gloss, more);
      } else if (code > 237.0 && code < 242.0) base = mix(vec3(0.08, 0.13, 0.18), vec3(0.012, 0.016, 0.022), wrapBody.w);
      else if ((on & 4) != 0 && code > 242.0 && code < 247.0 && q.z < 0.66 && abs(q.y) > 0.62 && abs(abs(q.x) - 1.27) < 0.42) { base = wrapRims; gloss = 0.9; }
    }
    vec3 shown = base * lit + more;
    shown += gloss * (mix(vec3(0.09, 0.12, 0.16), vec3(0.78, 0.89, 1.0), sky) * (0.10 + 0.18 * edge * edge * edge) + strip * vec3(0.20, 0.21, 0.22));
    shown *= mix(0.70, 1.0, smoothstep(0.0, 0.52, up));
    bool turn = (side < 0.0 ? mod(look.w, 2.0) : floor(look.w / 2.0)) > 0.5 && abs(side) > 0.48;
    if (code > 247.0 && code < 252.0) shown = turn ? vec3(1.0, 0.66, 0.10) : look.z > 1.0 ? vec3(1.0, 0.20, 0.16) : shown;
    if (code > 232.0 && code < 238.0) shown = turn ? vec3(1.0, 0.66, 0.10) : color.rgb * 0.95;
    result = vec4(mix(shown, fog.rgb, clamp((away - 20.0) / 75.0, 0.0, 1.0) * fog.a), tint.a);
    return;
  }
  vec3 base = mix(dot(color.rgb, vec3(0.3333)), 1.0, look.y) * tint.rgb;
  float light = 0.52 + 0.30 * max(dot(n, normalize(vec3(-0.35, 1.0, -0.42))), 0.0) + 0.22 * (n.y * 0.5 + 0.5);
  light *= mix(0.72, 1.0, clamp(up / 0.7, 0.0, 1.0));
  vec3 shown = base * light;
  result = vec4(mix(shown, fog.rgb, clamp((away - 20.0) / 75.0, 0.0, 1.0) * fog.a), tint.a);
}
"""


def matrix(rows):
  """raylib keeps its matrices row by row in memory."""
  m = rl.ffi.new('Matrix *')
  rl.ffi.cast('float *', m)[0:16] = [float(v) for row in rows for v in row]
  return m[0]


def cells(m):
  return np.array([[getattr(m, f'm{row + 4 * column}') for column in range(4)] for row in range(4)])


def screen(rect, camera_z, camera_height, horizon, left, top, heights=1.):
  """(right, up, forward, 1) to the pixel, times the distance: the projection of RealityScene.geometry()."""
  a, b = rect.x + rect.width * (.435 + left), rect.y + rect.height * (horizon / 450 + top)
  across, down = rect.width * .74, rect.height * 740 / 450
  return np.array([[across, 0, a, -a * camera_z], [0, -down * heights, b, down * camera_height - b * camera_z],
                   [0, 0, 0, 0], [0, 0, 1, -camera_z]], dtype=float)


def upload(where, normal, color, index=None):
  mesh = rl.ffi.new('Mesh *')
  mesh.vertexCount, mesh.triangleCount = len(where), (len(where) if index is None else len(index)) // 3
  for name, values, kind in (('vertices', np.float32(where), 'float *'), ('normals', np.float32(normal), 'float *'),
                             ('colors', np.uint8(color), 'unsigned char *'), ('indices', index, 'unsigned short *')):
    if values is not None:
      data = values.tobytes()
      memory = rl.mem_alloc(len(data))
      rl.ffi.memmove(memory, data, len(data))
      setattr(mesh, name, rl.ffi.cast(kind, memory))
  rl.upload_mesh(mesh, False)
  return mesh


def cube():
  where, normal = [], []
  for axis in range(3):
    for side in (-1, 1):
      n, u, v = np.zeros((3, 3))
      n[axis], u[(axis + 1) % 3], v[(axis + 2) % 3] = side, .5, .5
      corner = [n / 2 + a * u + b * v for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
      where += [corner[i] for i in (0, 1, 2, 0, 2, 3)]
      normal += [n] * 6
  return np.array(where), np.array(normal), np.full((36, 4), 255)


def disc(rings, n=28, flat=True, power=1.):
  """A round plate, opacity by radius. Lies on the ground, or stands and faces the viewer."""
  where, color = [], []
  for (r, a), (s, b) in zip(rings, rings[1:], strict=False):
    for i in range(n):
      t, u = 2 * pi * i / n, 2 * pi * (i + 1) / n
      def at(radius, angle):
        x, y = cos(angle), sin(angle)
        return [radius * abs(x) ** power * (1 if x > 0 else -1), radius * abs(y) ** power * (1 if y > 0 else -1)]
      corner = [(*at(r, t), a), (*at(s, t), b), (*at(s, u), b), (*at(r, u), a)]
      for k in (0, 1, 2, 0, 2, 3):
        x, y, alpha = corner[k]
        where.append([x, 0, y] if flat else [x, y, 0])
        color.append([255, 255, 255, alpha])
  return np.array(where), np.tile([0., 1., 0.] if flat else [0., 0., -1.], (len(where), 1)), np.array(color)


class SolidModels:
  def __init__(self, path=FILE):
    self.meshes, self.sizes = {}, {}
    with np.load(path) as data:
      for name in sorted({key.split('/')[0] for key in data.files}):
        where = data[name + '/where'] * float(data[name + '/unit'])
        self.meshes[name] = upload(where, data[name + '/normal'] / 127., data[name + '/color'], data[name + '/index'])
        self.sizes[name] = np.ptp(where, axis=0)
    self.own_name, self.own_fit = None, None
    self.meshes['cube'] = upload(*cube())
    self.meshes['shadow'] = upload(*disc(((0., 255), (.92, 255), (1.5, 0)), power=.55))
    self.meshes['lens'] = upload(*disc(((0., 255), (1., 255)), n=20, flat=False))
    self.meshes['glow'] = upload(*disc(((0., 255), (.35, 150), (1., 0)), n=24, flat=False))
    self.shader = rl.load_shader_from_memory(VERTEX, FRAGMENT)
    self.at = {name: rl.get_shader_location(self.shader, name) for name in ('clip', 'tint', 'fog', 'look', 'camera')}
    if min(self.at.values()) < 0:
      raise RuntimeError('scene model shader')
    self.wrap, self.wrapped, self.own_body = None, None, (1., 1., 1.)
    self.wrap_at = {name: rl.get_shader_location(self.shader, name) for name in WRAP_UNIFORMS}
    self.material = rl.load_material_default()
    self.material.shader = self.shader
    self.tint, self.look = rl.ffi.new('float[4]'), rl.ffi.new('float[4]')
    self.place = rl.ffi.new('Matrix *')
    self.cells = rl.ffi.cast('float *', self.place)
    self.cells[0:16] = [0.] * 15 + [1.]
    self.night = 1.

  def fit(self, name):
    """Takes this car of the showroom as our own. Its (length, width, height) against OWN_SIZE, or None without such a car."""
    if name != self.own_name:
      if (old := self.meshes.pop('own', None)) is not None:
        rl.unload_mesh(old[0])
      self.own_name, self.own_fit = name, None
      if name:
        try:
          with np.load(OWN / f'{name}.npz') as data:
            self.meshes['own'] = upload(data['where'] * float(data['unit']), data['normal'] / 127., data['color'], data['index'])
            self.own_fit = tuple(float(data['size'][k]) / OWN_SIZE[k] for k in (2, 0, 1))
            self.own_body = float(data['size'][2]) / 2, float(data['size'][0]) / 2, float(data['size'][1])
        except (OSError, ValueError, KeyError):
          pass
    return self.own_fit

  def _put(self, mesh, x, up, z, *, heading=0., scale=(1., 1., 1.), tint=(1., 1., 1., 1.), look=(FLAT, 0., 1., 0.)):
    c, s = cos(heading), sin(heading)
    a, b, d = scale
    self.cells[0:12] = [c * a, 0., s * d, x, 0., b, 0., up, -s * a, 0., c * d, z]
    self.tint[0:4], self.look[0:4] = tint, look
    kind = rl.ShaderUniformDataType.SHADER_UNIFORM_VEC4
    rl.set_shader_value(self.shader, self.at['tint'], self.tint, kind)
    rl.set_shader_value(self.shader, self.at['look'], self.look, kind)
    rl.draw_mesh(self.meshes[mesh][0], self.material, self.place[0])

  def _wrap(self):
    """Tells the shader about the wrap, when something changed."""
    key = self.wrap, self.own_name
    if key == self.wrapped:
      return
    self.wrapped = key
    w = self.wrap
    rgb = lambda color: tuple(((color or 0) >> shift & 255) / 255 for shift in (16, 8, 0))  # noqa: E731
    parts = 0 if w is None else 1 + 2 * (w.roof is not None) + 4 * (w.rims is not None)
    rows = {'wrapKind': (0., 0., 0.)} if w is None else {
      'wrapBody': (*self.own_body, w.glass), 'wrapKind': (w.pattern, w.film, parts),
      'wrapSecond': rgb(w.second), 'wrapAccent': rgb(w.accent), 'wrapRoof': rgb(w.roof), 'wrapRims': rgb(w.rims)}
    for name, values in rows.items():
      kind = rl.ShaderUniformDataType.SHADER_UNIFORM_VEC4 if len(values) == 4 else rl.ShaderUniformDataType.SHADER_UNIFORM_VEC3
      rl.set_shader_value(self.shader, self.wrap_at[name], rl.ffi.new('float[]', [float(v) for v in values]), kind)

  def _mix(self, pair):
    return tuple(a + (b - a) * self.night for a, b in zip(*pair, strict=True))

  def draw(self, to_screen, actors, own, signals, night, camera_z, front=False):
    """actors: (kind, z, x, heading, opacity, scale, riding[, still: 0 to 1, darker]). own: None or (z, car of fit() or None, scale, paint, (brake, left, right)[, right]).
    signals: (z, x, height, horizontal, color, fraction). night: 0 to 1. front: before everything drawn until now."""
    self.night = night
    rl.rl_draw_render_batch_active()
    # What raylib does with 2D points now, also inside a texture or a scaled window
    clip = cells(rl.rl_get_matrix_projection()) @ cells(rl.rl_get_matrix_modelview()) @ to_screen
    seen = clip[[0, 1, 3]]  # these are all zero at the camera
    camera = rl.ffi.new('float[3]', np.linalg.solve(seen[:, :3], -seen[:, 3]).tolist())
    near, far = 1., 260.
    p, q = (far + near) / (far - near), -2 * far * near / (far - near)
    clip[2] = p * to_screen[3] + (0, 0, 0, q)
    if front:
      clip[2] = .05 * clip[2] - .94 * to_screen[3]
    fog = rl.ffi.new('float[4]', (*self._mix(FOG), .9))
    rl.set_shader_value_matrix(self.shader, self.at['clip'], matrix(clip))
    rl.set_shader_value(self.shader, self.at['fog'], fog, rl.ShaderUniformDataType.SHADER_UNIFORM_VEC4)
    rl.set_shader_value(self.shader, self.at['camera'], camera, rl.ShaderUniformDataType.SHADER_UNIFORM_VEC3)
    rl.rl_disable_backface_culling()
    rl.rl_enable_depth_test()
    try:
      rl.rl_disable_depth_mask()
      self._shadows(actors, own)
      rl.rl_enable_depth_mask()
      for actor in sorted(actors, key=lambda row: (row[4] < 1., -row[1] if row[4] < 1. else row[1])):
        self._actor(*actor[:7], camera_z, *actor[7:])
      if own is not None:
        self._own(*own)
      for signal in signals:
        self._signal(*signal, camera_z)
    finally:
      rl.rl_enable_depth_mask()
      rl.rl_disable_depth_test()
      rl.rl_enable_backface_culling()

  def _shadows(self, actors, own):
    dark = .26 + .22 * self.night
    for kind, z, x, heading, opacity, scale, *_ in actors:
      size = self.sizes[MODEL[kind] + '_lod1'] if kind != 'person' else (.7, 0, .7)
      self._put('shadow', x, .01, z, heading=heading or 0., scale=(size[0] / 2 * scale, 1., size[2] / 2 * scale), tint=(0., 0., 0., dark * opacity))
    if own is not None:
      z, _, scale, _, lamps, *aside = own
      x = aside[0] if aside else 0.
      blue = (.12, .42, 1., .50) if self.night > .5 else (0., 0., 0., .34)
      self._put('shadow', x, .015, z + OWN_LENGTH / 2 * scale[2], scale=(1. * scale[0], 1., 2.3 * scale[2]), tint=blue)
      if lamps[0]:
        self._put('shadow', x, .02, z - .35, scale=(.95 * scale[0], 1., .7), tint=(1., .16, .12, .30 + .15 * self.night))

  def _actor(self, kind, z, x, heading, opacity, scale, riding, camera_z, still=0.):
    away = z - camera_z
    level = 0 if away < NEAR else 1 if away < FAR else 2
    dark = 1. - (.24 + .16 * self.night) * still
    grey = tuple(dark * part for part in self._mix(SKIN if kind == 'person' else CLAY))
    self._put(f'{MODEL[kind]}_lod{level}', x, 0., z, heading=heading or 0., scale=(scale,) * 3, tint=(*grey, opacity),
              look=(GREY, .46 - .24 * self.night, 1., 0.))
    if riding and kind in ('motorcycle', 'bicycle'):
      self._put('person_lod1' if level < 2 else 'person_lod2', x, .52 * scale, z - .1, heading=heading or 0., scale=(.95 * scale, .68 * scale, .95 * scale),
                tint=(*self._mix(SKIN), opacity), look=(GREY, .46 - .24 * self.night, 1., 0.))

  def _own(self, z, name, scale, paint, lamps, x=0.):
    brake, left, right = lamps
    if name is not None and name == self.own_name and self.own_fit is not None:
      color = tuple((paint >> shift & 255) / 255 for shift in (16, 8, 0))
      length, width, height = self.own_fit
      self._wrap()
      self._put('own', x, 0., z + OWN_LENGTH / 2 * scale[2], scale=(scale[0] / width, scale[1] / height, scale[2] / length), tint=(*color, 1.),
                look=(PAINTED, 0., 1.35 if brake else .8, float(bool(left)) + 2. * bool(right)))
      return
    self._put('suv_lod0', x, 0., z + OWN_LENGTH / 2 * scale[2], scale=scale, tint=(*self._mix(CLAY), 1.), look=(GREY, .5, 1., 0.))
    width, height = .92 * scale[0], scale[1]
    if brake:
      self._put('cube', x, 1.36 * height, z + .55 * scale[2], scale=(.5, .05, .05), tint=(1., .2, .2, 1.))
    for side, on in ((-1, left), (1, right)):
      if brake:
        self._put('cube', x + side * .66 * width, .95 * height, z - .02, scale=(.42, .09, .05), tint=(1., .2, .2, 1.))
      if on:
        self._put('cube', x + side * .90 * width, .84 * height, z + .01, scale=(.26, .13, .08), tint=(1., .69, .13, 1.))
        self._put('cube', x + side * 1.06 * width, 1.02 * height, z + 3.0 * scale[2], scale=(.10, .12, .16), tint=(1., .69, .13, 1.))

  def _signal(self, z, x, height, horizontal, color, fraction, camera_z):
    grow = max(1., min(2.2, (z - camera_z) * .026))  # readable in the distance
    wide, high = (1.9, .72) if horizontal else (.72, 1.9)
    case = (.17, .22, .31, 1.) if self.night > .5 else (.33, .36, .41, 1.)
    self._put('cube', x, max(.1, height - high * grow / 2) / 2, z + .1, scale=(.09, max(.1, height - high * grow / 2), .09), tint=(.45, .47, .5, .8))
    self._put('cube', x, height, z + .1, scale=(wide * grow, high * grow, .2), tint=case)
    lit = min(2, int(fraction * 3)) if color in LAMP else -1
    for i in range(3):
      a, b = ((i - 1) * .58 * grow, 0.) if horizontal else (0., (1 - i) * .58 * grow)
      self._put('lens', x + a, height + b, z - .02, scale=(.25 * grow,) * 3, tint=LAMP[color] if i == lit else UNLIT if lit >= 0 else UNKNOWN)
    if lit >= 0:
      a, b = ((lit - 1) * .58 * grow, 0.) if horizontal else (0., (1 - lit) * .58 * grow)
      self._put('glow', x + a, height + b, z - .05, scale=(1.3 * grow,) * 3, tint=(*LAMP[color][:3], .5))

  def close(self):
    for mesh in self.meshes.values():
      rl.unload_mesh(mesh[0])
    self.meshes = {}
    rl.unload_shader(self.shader)
