"""Pack local cluster meshes and original illustrative bodies for the cockpit viewer.
Coordinates in metres, +X forward, +Y left. See assets/showroom/CREDITS.md.
"""
import math
from pathlib import Path
from struct import Struct

CARROT = Path(__file__).resolve().parents[2] / 'openpilot/selfdrive/carrot'
OUTPUT = CARROT / 'web/assets/showroom'
VERTEX = Struct('<hhhbbbB')
BODY, DARK, GLASS, SILVER, TAIL, LIGHT, TIRE, ALLOY = range(8)


def unit(v):
  norm = max(math.hypot(*v), 1e-10)
  return tuple(x / norm for x in v)


def vertex(p, n, material):
  return VERTEX.pack(*(round(x*10000) for x in p), *(round(x*127) for x in unit(n)), material)


def add_rear_lenses(mesh,name):
  # Project separate signal strips onto the rear surface of each source mesh.
  # The simplified Tucson OBJ only preserves the high stop light.
  y0,y1,z0,z1={
    'ev6':(.59,.762,.586,.628), 'ev9':(.601,.703,.844,.911),
    'sportage':(.568,.736,.761,.801), 'carnival':(.552,.752,.814,.853),
    'staria':(.732,.806,1.018,1.114), 'tucson':(.51,.74,.767,.809),
    'ioniq5':(.536,.725,.707,.755),
  }[name]
  points=[(x*.0001,y*.0001,z*.0001) for x,y,z,*_ in VERTEX.iter_unpack(mesh)]
  faces=[points[i:i+3] for i in range(0,len(points),3) if min(p[0] for p in points[i:i+3])<-1.4]

  def surface(y,z):
    best=0
    for (x1,y1,z1),(x2,y2,z2),(x3,y3,z3) in faces:
      det=(z2-z3)*(y1-y3)+(y3-y2)*(z1-z3)
      if abs(det)<1e-9:
        continue
      a=((z2-z3)*(y-y3)+(y3-y2)*(z-z3))/det
      b=((z3-z1)*(y-y3)+(y1-y3)*(z-z3))/det
      if min(a,b,1-a-b)>=-1e-5:
        best=min(best,x3+a*(x1-x3)+b*(x2-x3))
    return (best-.009,y,z) if best else None

  def ribbon(a,b,bottom,top,mat,steps):
    old=None
    for i in range(steps+1):
      t=i/steps
      y=a+(b-a)*t
      row=[surface(y,z[0]+(z[1]-z[0])*t) for z in (bottom,top)]
      if old and all(old+row):
        for pos in (old[0],row[0],row[1],old[0],row[1],old[1]):
          mesh.extend(vertex(pos,(-1,0,.08),mat))
      old=row

  for s in (-1,1):
    ribbon(s*y0,s*y1,(z0,z0),(z1,z1),LIGHT,12)
    if name=='tucson':
      ribbon(0,s*.756,(.991,1.013),(1.022,1.049),TAIL,24)
      for y in (.446,.606):
        ribbon(s*y,s*(y+.128),(.839,.996),(1.007,1.031),TAIL,10)
    elif name=='ioniq5':
      for i in range(5):
        y=.413+i*.064
        ribbon(s*y,s*(y+.053),(.863,.863),(.925,.925),TAIL,4)


def glaze(mesh, model):
  """The sources paint some windows like the body. These become glass."""
  rows = list(VERTEX.iter_unpack(mesh))
  faces = [rows[i:i+3] for i in range(0,len(rows),3)]
  if model == 'ev6':  # the windscreen, a surface of its own
    parent = {}
    def root(p):
      while parent.setdefault(p,p) != p:
        parent[p] = parent[parent[p]]
        p = parent[p]
      return p
    key = lambda v: tuple(round(x/10) for x in v[:3])
    body = [f for f in faces if f[0][6] == BODY]
    for a,b,d in body:
      parent[root(key(a))] = parent[root(key(b))] = root(key(d))
    groups = {}
    for f in body:
      groups.setdefault(root(key(f[0])),[]).append(f)
    glass = {id(f) for g in groups.values() if len(g) > 50 and all(2500 < v[0] < 12800 and 9000 < v[2] < 13600 for f in g for v in f) for f in g}
  else:
    glass = {id(f) for f in faces if f[0][6] == ALLOY and all(v[2] > 9950 and abs(v[1]) < 7700 for v in f)}
  mesh[:] = b''.join(VERTEX.pack(*v[:6], GLASS if id(f) in glass else v[6]) for f in faces for v in f)


def cluster(model):
  name={'stariavan':'staria','stariacamper':'staria','tucsonpremium':'tucson','ioniq5n':'ioniq5'}.get(model,model)
  source = CARROT / 'cluster/assets/models' / ('ev6' if name == 'ev6' else 'others') / f'{name}_cluster.obj'
  vertices, normals, mesh = [], [], bytearray()
  mapping = {'body': BODY, 'Material': SILVER, 'Material.002': GLASS, 'Material.003': DARK, 'light': LIGHT,
             'stop_light': TAIL, 'rgb_808892': BODY, 'rgb_1a1e24': GLASS, 'rgb_333333': DARK, 'rgb_262523': TIRE,
             'rgb_181818': DARK, 'rgb_504e4a': ALLOY, 'rgb_828488': ALLOY, 'rgb_757473': ALLOY,
             'rgb_b7b7b7': SILVER, 'rgb_cfcfcf': SILVER, 'rgb_cacaca': SILVER,
             'rgb_ff0100': TAIL, 'rgb_cf2e2f': TAIL, 'rgb_d70105': TAIL, 'rgb_d7d7d7': SILVER,
             'rgb_acacac': SILVER, 'rgb_fefefe': SILVER, 'rgb_4e4e4e': ALLOY, 'rgb_727276': ALLOY,
             'rgb_6e6f70': ALLOY, 'rgb_ff0000': TAIL, 'rgb_e80606': TAIL, 'rgb_be0000': TAIL}
  for line in source.read_text(encoding='utf8').splitlines():
    if not line or line.startswith('#'):
      continue
    kind, *args = line.split()
    if kind == 'v':
      x, y, z = map(float, args)
      vertices.append((y*4.35, -x*1.82, z*1.35))
    elif kind == 'vn':
      x, y, z = map(float, args)
      normals.append((y/4.35, -x/1.82, z/1.35))
    elif kind == 'usemtl':
      material = mapping.get(args[0], DARK)
    elif kind == 'f':
      if not mesh:
        center = (min(p[0] for p in vertices) + max(p[0] for p in vertices))/2
      assert len(args) == 3
      for index in args:
        i, _, j = index.split('/')
        x, y, z = vertices[int(i)-1]
        slot=material
        if model=='stariavan' and slot==GLASS and x-center<-.22 and abs(y)>.55:
          slot=BODY
        if model=='tucsonpremium' and slot==ALLOY:
          slot=SILVER
        if model=='ioniq5n' and z<.31 and abs(y)>.76 and slot==BODY:
          slot=DARK
        mesh.extend(vertex((x-center, y, z), normals[int(j)-1], slot))
  add_rear_lenses(mesh,name)
  if name in ('ev6','ioniq5'):
    glaze(mesh,name)
  if model in ('stariacamper','ioniq5n'):
    height=max(p[2] for p in VERTEX.iter_unpack(mesh))*.0001
    def trim(x,y,z,l,w,h,mat):
      for a in [(0,1,2),(1,2,0),(2,0,1)]:
        for sign in [-1,1]:
          for i,j in [(-1,-1),(1,-1),(1,1),(-1,-1),(1,1),(-1,1)]:
            d=[0,0,0];d[a[0]]=i;d[a[1]]=j;d[a[2]]=sign
            pos=[c+v*w0/2 for c,v,w0 in zip((x,y,z),d,(l,w,h))]
            mesh.extend(vertex(pos,[sign if k==a[2] else 0 for k in range(3)],mat))
    if model=='stariacamper':
      trim(-.33,0,height-.018,3.51,1.52,.114,DARK)
      trim(-.33,0,height+.072,3.48,1.49,.08,BODY)
      trim(-.29,-.816,height-.015,3.06,.115,.105,ALLOY)
    else:
      trim(-1.833,0,height-.06,.27,1.45,.056,DARK)
      for sign in [-1,1]:
        trim(-1.82,.686*sign,height-.096,.204,.032,.116,DARK)
  return mesh


# Display envelopes, rake and feature groups are artistic fits in metres.
# They do not define a vehicle's physical or sensing dimensions.
PROFILES = {
  # length, width, height, wheelbase, rear glass rake, windscreen shift, wheel pairs
  'picanto': (3.605,1.595,1.485,2.40,.06,-.11,4),
  'stonic': (4.165,1.76,1.52,2.58,.18,-.08,5),
  'palisade': (5.06,1.98,1.805,2.97,-.22,.12,6),
  'kona': (4.35,1.825,1.58,2.66,.26,-.09,5),
  'inster': (3.825,1.61,1.575,2.58,-.18,.08,4),
  'venue': (4.04,1.77,1.59,2.52,-.10,.11,5),
  'santafe': (4.83,1.90,1.77,2.815,-.27,.16,5),
  'mufasa': (4.475,1.85,1.665,2.68,.19,-.07,6),
  'custin': (4.95,1.85,1.734,3.055,-.12,.30,5),
}


def passenger(model):
  length,breadth,height,base,rake,screen,spokes=PROFILES[model]
  mesh=bytearray()
  axles=(-1.3725,1.4425)

  def shape(p):
    x,y,z=p
    arch=min(abs(x-a) for a in axles)
    taper=min(1,max(0,(z-1.05)/.52))
    end=max(0,min(1,(abs(x)-.25)/1.3)) if x<0 else min(1,(x+1)/1.25)
    # Keep tyres circular when fitting a shorter body around the wheelbase.
    ratio=base/2.815
    radius=min(1.075,breadth/1.90)
    sign=1 if x>0 else -1
    axle=axles[int(x>0)]
    distance=abs(x-axle)
    center=axle*ratio
    if arch<.47:
      pos=center+(x-axle)*radius
    elif abs(x)>abs(axle):
      pos=interp([(.47,abs(center)+.47*radius),(2.4075-abs(axle),length/2)],distance)*sign
    else:
      pos=x*(abs(center)-.47*radius)/(abs(axle)-.47)
    slope=(rake if x<0 else screen)*taper*end
    top=z*height/1.70
    if z<.88:
      top=z*radius+(top-z*radius)*max(0,(z-.8)/.08)
    elif model in ('picanto','kona','custin','stonic') and x>1.1:
      top-=.064*min(1,(x-1.1)/1.2)*min(1,(z-.88)/.18)
    return pos+slope,y*breadth/1.90,top

  def emit(a,b,c,d,mat):
    x,y,z = (u-v for u,v in zip(b,a))
    i,j,k = (u-v for u,v in zip(d,a))
    normal = (y*k-z*j,z*i-x*k,x*j-y*i)
    for p in (a,b,c,a,c,d):
      mesh.extend(vertex(p,normal,mat))

  def quad(a,b,c,d,mat):
    emit(*map(shape,(a,b,c,d)),mat)

  def strip(a,b,mat):
    for i in range(1,len(a)):
      quad(a[i-1],a[i],b[i],b[i-1],mat)

  def box(x,y,z,l,w,h,mat):
    corners = [(x+i*l/2,y+j*w/2) for i,j in ((1,1),(-1,1),(-1,-1),(1,-1),(1,1))]
    lo,hi = [[(*p,z+t*h/2) for p in corners] for t in (-1,1)]
    strip(lo,hi,mat)
    quad(*hi[:4],mat)
    quad(*lo[:4],mat)

  def interp(points,t):
    for (a,x),(b,y) in zip(points,points[1:]):
      if t<=b:
        return x+(y-x)*max(0,(t-a)/(b-a))
    return points[-1][1]

  # Rounded shut faces, sculpted rocker and continuous shoulder above the arches.
  profiles = [
    (.185,-2.195,2.15,.825,DARK),(.245,-2.33,2.345,.887,DARK),
    (.305,-2.386,2.378,.923,DARK),(.343,-2.396,2.383,.921,DARK),
    (.38,-2.4,2.39,.912,BODY),(.50,-2.4075,2.398,.925,BODY),
    (.57,-2.395,2.395,.933,BODY),(.66,-2.35,2.379,.927,BODY),
    (.82,-2.35,2.366,.94,BODY),(.952,-2.334,2.35,.95,BODY),
    (.996,-2.33,2.337,.943,BODY),(1.028,-2.32,2.322,.922,BODY),
    (1.046,-2.30,2.29,.894,BODY)]
  def width(z):
    return interp([(r[0],r[3]) for r in profiles],z)

  wheel_z=.377
  def edge(x):
    d=min(abs(x-a) for a in axles)
    return wheel_z+math.sqrt(max(0,.405**2-d*d)) if d<=.40501 else .185

  def side(x,z):
    return width(z)+.012*max(0,1-min(abs(x-a) for a in axles)/.58)*max(0,1-abs(z-.67)/.26)

  xx=sorted([round(v,6) for a in axles for v in
             [a-.41,a+.41,*[a+.405*math.cos(i*math.pi/24) for i in range(25)]]]+[-2,-.7,0,.72,2])
  for s in (-1,1):
    old=None
    for z,back,nose,w,mat in profiles:
      row=[(x,s*side(x,max(edge(x),z)),max(edge(x),z)) for x in xx]
      if old:
        strip(old,row,mat)
      old=row
    for sign in (-1,1):
      old=None
      for z,back,nose,w,mat in profiles:
        end=nose if sign>0 else -back
        row=[(sign*(end-(end-2)*t**4),s*w*(1-(1-t)**3),z) for t in [i/15 for i in range(16)]]
        if old:
          strip(old,row,DARK if sign<0 and z<=.50 else mat)
        old=row

  # Longitudinal bonnet ridges, sloping glasshouse, curved roof and spoiler.
  def crown(x,w,h,k):
    stations=[(0,0),(.34,.002),(.56,.009),(.64,.023),(.69,.016),(.76,.027),(.87,.043),(.95,.052),(1,.073)]
    return [(x,w*s*t,h-d*k) for s in (-1,1) for t,d in (stations[::-1] if s<0 else stations[1:])]
  hood=[crown(x,w,z,k) for x,w,z,k in [(2.29,.894,1.046,0),(2.235,.894,1.083,.5),
                                        (2.1,.894,1.116,.95),(1.5,.894,1.14,1.29),(1.095,.894,1.147,1.38)]]
  for a,b in zip(hood,hood[1:]):
    strip(a,b,BODY)
  for s in (-1,1):
    for a,b in zip(hood,hood[1:]):
      i=0 if s<0 else -1
      quad(a[i],b[i],(b[i][0],s*.894,1.045),(a[i][0],s*.894,1.045),BODY)
  # A few transverse stations define the beltline, A/D pillars and window rake.
  rings=[(1.046,-2.30,1.175,.894,BODY),(1.087,-2.282,1.14,.874,BODY),
         (1.106,-2.263,1.108,.868,SILVER),(1.125,-2.246,1.078,.865,DARK),
         (1.24,-2.176,.93,.84,GLASS),(1.42,-2.058,.654,.795,GLASS),
         (1.535,-1.966,.449,.759,GLASS),(1.57,-1.929,.358,.743,DARK),
         (1.594,-1.897,.297,.726,BODY),(1.62,-1.823,.208,.662,BODY),
         (1.639,-1.76,.138,.566,BODY)]
  def window_width(z):
    return interp([(r[0],r[3]) for r in rings],z)
  for s in (-1,1):
    prev=None
    for z,back,nose,w,mat in rings:
      row=[(back+.14*t**3,s*w*(1-(1-t)**3),z) for t in [i/12 for i in range(13)]]
      row.extend((nose-.11*t**3,s*w*(1-(1-t)**3),z) for t in [i/12 for i in range(12,-1,-1)])
      if prev:
        strip(prev,row,mat)
      prev=row
  quad((-1.76,-.566,1.639),(.138,-.566,1.639),(.138,.566,1.639),(-1.76,.566,1.639),BODY)
  box(-.736,0,1.641,1.58,1.11,.008,GLASS)
  box(-.678,0,1.646,.022,1.11,.005,DARK)
  box(-2.018,0,1.574,.304,1.45,.043,DARK)
  box(-2.003,0,1.603,.34,1.44,.021,BODY)
  box(-2.176,0,1.572,.018,.49,.024,TAIL)
  for s in (-1,1):
    quad((-1.51,0,1.645),(-1.685,s*.03,1.645),(-1.669,0,1.70),(-1.644,0,1.70),DARK)
    # Rails and polished side glass perimeter.
    path=[(-1.879,1.61),(-1.73,1.665),(-1.595,1.685),(-.12,1.685),(.14,1.664),(.334,1.586)]
    strip([(x,s*.642,z) for x,z in path],[(x,s*.642,z-.034) for x,z in path],ALLOY)
    strip([(x,s*.642,z) for x,z in path],[(x,s*.60,z) for x,z in path],SILVER)
    def panel(points,mat,offset=.006):
      def line(a,b):
        pieces=8 if abs(a[1]-b[1])>.18 else 1
        return [(a[0]+(b[0]-a[0])*i/pieces,a[1]+(b[1]-a[1])*i/pieces) for i in range(pieces+1)]
      def curve(a,b):
        return [(x,s*(window_width(z)+offset),z) for x,z in line(a,b)]
      left,right=curve(points[0],points[3]),curve(points[1],points[2])
      if len(left)==len(right):
        strip(left,right,mat)
      else:
        quad(left[0],right[0],right[-1],left[-1],mat)
    panel([(.844,1.1),(1.024,1.1),(.286,1.562),(.185,1.562)],BODY,.019)
    panel([(-.184,1.1),(-.068,1.1),(-.196,1.56),(-.303,1.56)],DARK)
    panel([(-1.196,1.1),(-1.095,1.1),(-1.037,1.56),(-1.127,1.56)],DARK)
    panel([(-2.138,1.09),(-1.748,1.09),(-1.235,1.573),(-1.809,1.573)],BODY,.018)
    panel([(-1.76,1.103),(-1.712,1.103),(-1.21,1.55),(-1.253,1.55)],SILVER,.025)
    panel([(-1.32,1.1),(-1.11,1.1),(-1.092,1.253),(-1.132,1.237)],SILVER,.016)
    panel([(-1.74,1.10),(-1.65,1.149),(-1.128,1.122),(-1.05,1.10)],SILVER,.018)
    for a,b in [(-1.25,.219),(.22,.299)]:
      panel([(a,1.537),(b,1.537),(b,1.551),(a,1.551)],SILVER,.016)
    # Door seams, recessed handles, sill brightwork and two-piece mirrors.
    for low,high,z0 in [(-.965,-1.144,.417),(-.115,-.129,.32),(.889,.901,.32)]:
      a=[]; b=[]
      for z in [z0,.55,.67,.82,.952,.996,1.027,1.045,1.09]:
        x=low+(high-low)*(z-z0)/(1.09-z0)
        w=side(x,z) if z<1.046 else window_width(z)
        a.append((x,s*(w+.003),z))
        b.append((x+.006,s*(w+.003),z))
      strip(a,b,DARK)
    for x in (-.956,.064):
      box(x,.948*s,.99,.158,.019,.037,DARK)
      box(x,.96*s,1.005,.178,.021,.022,SILVER)
    box(0,.931*s,.323,1.824,.018,.03,SILVER)
    box(.884,.91*s,1.133,.092,.182,.04,DARK)
    box(.848,1.002*s,1.191,.129,.211,.088,DARK)
    box(.84,1.01*s,1.237,.123,.188,.036,BODY)
    box(.915,1.01*s,1.196,.008,.184,.013,LIGHT)
    box(.78,1.01*s,1.193,.008,.177,.068,GLASS)

    # Rear bumper return and quarter-panel fuel door.
    quad((-2.256,s*.893,.278),(-1.802,s*.948,.25),(-1.812,s*.95,.337),(-2.123,s*.948,.5),DARK)
    if s==1:
      for x in (-1.523,-1.293):
        box(x,.953,.925,.006,.004,.129,DARK)
      for z in (.86,.99):
        box(-1.408,.953,z,.23,.004,.006,DARK)
    for x in axles:
      # Segmented wheel arches with a dark liner behind each tyre.
      def arc(radius,y,steps=36):
        return [(x+radius*math.cos(i*math.pi/steps),s*y,wheel_z+radius*math.sin(i*math.pi/steps)) for i in range(steps+1)]
      strip(arc(.405,.766),arc(.405,.957),DARK)
      strip(arc(.405,.957),arc(.456,.955),DARK)
      strip(arc(.456,.955),arc(.473,.934),BODY)
      for sign in (-1,1):
        box(x+.432*sign,s*.932,.31,.054,.05,.135,DARK)
      def wheel(radius,y,angle):
        return (x+radius*math.cos(angle),s*y,.377+radius*math.sin(angle))
      profile=[(0,.707),(.345,.707),(.377,.732),(.377,.909),(.364,.936),(.338,.942),(.26,.938),
               (.254,.944),(.242,.943),(.234,.914),(.083,.909),(.07,.949),(.048,.952),(0,.952)]
      steps=48
      for j in range(steps):
        u,v=j*math.tau/steps,(j+1)*math.tau/steps
        for i,((r,h),(r2,h2)) in enumerate(zip(profile,profile[1:])):
          mat=TIRE if i<6 else (ALLOY,SILVER,DARK,DARK,DARK,ALLOY,DARK)[i-6]
          quad(wheel(r,h,u),wheel(r,h,v),wheel(r2,h2,v),wheel(r2,h2,u),mat)
      for j in range(spokes):
        t=j*math.tau/spokes
        for direction in (-1,1):
          def spoke(r,angle,y):
            return wheel(r,y,t+direction*angle)
          quad(spoke(.063,0,.947),spoke(.226,.13,.945),spoke(.244,.52,.944),spoke(.075,.36,.946),GLASS)
          quad(spoke(.075,.24,.95),spoke(.24,.39,.949),spoke(.244,.49,.949),spoke(.095,.36,.95),ALLOY)
          quad(spoke(.162,.16,.948),spoke(.242,.14,.95),spoke(.243,.38,.95),spoke(.222,.37,.95),SILVER)

  # Fascias are laid over the curved body. Each coordinate pair is (lateral, height).
  def face(front,points,mat,offset=.008):
    def place(y,z):
      x=interp([(r[0],r[2] if front else -r[1]) for r in profiles],z)
      w=width(z)
      t=1-max(0,1-abs(y)/w)**(1/3)
      return ((1 if front else -1)*(x-(x-2)*t**4+offset),y,z)
    def section(t):
      a,b,c,d=points
      def sample(start,end):
        return place(*(v+(w-v)*t for v,w in zip(start,end)))
      return [sample(a,d),sample(b,c)]
    pieces=5 if abs(points[0][1]-points[3][1])>.10 else 1
    span=8 if abs(points[0][0]-points[1][0])>.7 else 1
    def row(t):
      a,b=section(t)
      return [place(points[0][0]*(1-t)*(1-u/span)+points[1][0]*(1-t)*u/span
                    +points[3][0]*t*(1-u/span)+points[2][0]*t*u/span,
                    a[2]+(b[2]-a[2])*u/span) for u in range(span+1)]
    for j in range(pieces):
      strip(row(j/pieces),row((j+1)/pieces),mat)

  def rect(front,y0,y1,z0,z1,mat,offset=.008):
    face(front,[(y0,z0),(y1,z0),(y1,z1),(y0,z1)],mat,offset)

  # Black trapezoidal grille with faceted inserts and bumper intakes.
  face(True,[(-.51,.703),(.51,.703),(.665,1.005),(-.665,1.005)],DARK,.016)
  for j in range(5):
    for i in range(-8-j//2,9+j//2):
      z=.742+j*.054
      y=i*.058
      face(True,[(y-.023,z),(y,z+.019),(y+.023,z),(y,z-.006)],GLASS,.024)
      face(True,[(y-.023,z),(y,z+.019),(y+.023,z),(y,z+.013)],ALLOY,.026)
  face(True,[(-.76,.345),(.76,.345),(.687,.579),(-.687,.579)],DARK,.012)
  rect(True,-.255,.255,.495,.612,SILVER,.017)
  rect(True,-.533,.533,.282,.31,ALLOY,.012)
  # Liftgate number plate recess, narrow shut lines and brushed skid plate.
  face(False,[(-.492,.765),(.492,.765),(.351,.962),(-.351,.962)],ALLOY,.009)
  face(False,[(-.333,.772),(.333,.772),(.308,.944),(-.308,.944)],DARK,.015)
  rect(False,-.236,.236,.79,.912,SILVER,.021)
  rect(False,-.633,.633,.591,.607,DARK,.013)
  rect(False,-.56,.56,.562,.584,GLASS,.012)
  for s in (-1,1):
    def end(front,points,mat,d=.012):
      face(front,[(y*s,z) for y,z in points],mat,d)
    if model in ('palisade','mufasa'):
      rect(True,.646*s,.862*s,.65,1.032,DARK,.026)
      for k in range(5):
        rect(True,.678*s,.837*s,.68+.069*k,.728+.069*k,LIGHT,.037)
      rect(True,.575*s,.602*s,.67,1.032,ALLOY,.032)
    elif model in ('kona','inster','venue'):
      rect(True,.611*s,.829*s,.577,.797,DARK,.025)
      for j in range(24):
        def pixel(radius,j):
          return (s*(.724+radius*math.cos(j*math.tau/24)),.691+radius*math.sin(j*math.tau/24))
        face(True,[pixel(.094,j),pixel(.094,j+1),pixel(.066,j+1),pixel(.066,j)],LIGHT,.036)
      rect(True,0 if model=='kona' else .543*s,.861*s,.967,.993,LIGHT,.039)
    elif model=='santafe':
      rect(True,.46*s,.829*s,.759,.972,DARK,.026)
      for y in (.496,.748):
        rect(True,y*s,(y+.045)*s,.782,.951,LIGHT,.035)
      rect(True,0,.764*s,.852,.885,LIGHT,.04)
    else:
      end(True,[(.412,.879),(.766,.822),(.867,1.018),(.403,.981)],DARK,.026)
      for i in range(3):
        rect(True,(.524+i*.089)*s,(.587+i*.089)*s,.881,.948,LIGHT,.044)
      rect(True,.49*s,.828*s,.961,.987,LIGHT,.038)
      if model=='picanto':
        rect(True,.785*s,.829*s,.7,.979,LIGHT,.043)
    if model=='custin':
      box(-1.51,.95*s,.947,1.04,.012,.022,DARK)
    rect(True,.78*s,.832*s,.345,.575,DARK,.026)
    end(True,[(.55,.265),(.809,.269),(.706,.377),(.559,.366)],SILVER,.027)
    if model=='santafe':
      rect(False,.365*s,.825*s,.494,.656,DARK,.028)
      for y in (.415,.73):
        rect(False,s*y,s*(y+.05),.51,.644,TAIL,.04)
      rect(False,.435*s,.754*s,.558,.589,TAIL,.042)
      rect(False,.536*s,.709*s,.61,.637,LIGHT,.043)
    elif model=='palisade':
      rect(False,.661*s,.856*s,.659,1.085,DARK,.025)
      for j in range(6):
        rect(False,.69*s,.83*s,.68+j*.064,.725+j*.064,TAIL,.037)
      rect(False,.634*s,.669*s,.702,1.03,LIGHT,.038)
    elif model in ('kona','inster','mufasa'):
      rect(False,0,.84*s,.95,1.072,DARK,.029)
      if model=='inster':
        for k in range(5):
          rect(False,(.409+k*.082)*s,(.474+k*.082)*s,.977,1.044,TAIL,.041)
      else:
        rect(False,0,.836*s,1.015,1.051,TAIL,.041)
      rect(False,.643*s,.841*s,.572,.746,DARK,.028)
      rect(False,.673*s,.818*s,.64,.702,TAIL,.04)
      rect(False,.673*s,.818*s,.589,.62,LIGHT,.043)
      if model=='mufasa':
        rect(False,.799*s,.835*s,.66,1.029,TAIL,.051)
        rect(False,0,.799*s,.644,.674,TAIL,.044)
    else:
      rect(False,.526*s,.858*s,.793,1.012,DARK,.029)
      rect(False,.555*s,.837*s,.938,.997,TAIL,.036)
      rect(False,.555*s,.837*s,.803,.842,TAIL,.036)
      rect(False,.781*s,.838*s,.811,.99,TAIL,.043)
      rect(False,.596*s,.756*s,.864,.904,LIGHT,.042)
      if model in ('custin','picanto'):
        rect(False,0,.62*s,.945,.969,TAIL,.042)
      if model=='picanto':
        rect(False,.776*s,.832*s,.755,1.094,TAIL,.049)
    end(False,[(.546,.41),(.788,.41),(.818,.441),(.586,.443)],TAIL,.039)
    end(False,[(0,.267),(.756,.264),(.812,.39),(0,.355)],SILVER,.034)
    end(False,[(.305,.249),(.622,.251),(.694,.326),(.35,.315)],DARK,.043)
    end(False,[(.383,.263),(.586,.263),(.619,.297),(.383,.297)],GLASS,.046)
    end(False,[(.585,.608),(.599,.612),(.636,.742),(.625,.748)],DARK,.016)
  if model in ('picanto','stonic'):
    # Small reflective strokes on the centre of the hatch.
    for y0,z0,y1,z1 in [(-.099,0,-.099,.042),(-.099,0,-.032,.042),(-.032,.042,-.032,0),
                        (-.032,0,.032,.042),(.019,0,.091,.042),(.091,.042,.091,0)]:
      face(False,[(y0-.006,1.006+z0),(y0+.006,1.006+z0),(y1+.006,1.006+z1),(y1-.006,1.006+z1)],SILVER,.021)
  else:
    for j in range(24):
      def oval(a,b,j):
        return a*math.cos(j*math.tau/24),1.005+b*math.sin(j*math.tau/24)
      face(False,[oval(.081,.04,j),oval(.081,.04,j+1),oval(.071,.031,j+1),oval(.071,.031,j)],SILVER,.053)
  return mesh


def illustrative(model):
  if model in PROFILES:
    return passenger(model)
  # Half-length, half-width, height, axle centres, tyre radius, roof ends and base of windscreen.
  length, width, height, rear, front, radius, start, end, hood = {
    'porter2': (2.51,.87,1.97,-1.22,1.43,.34,.62,1.89,2.36),
    'qt500': (2.63,1.03,2.32,-1.28,1.55,.395,.57,2.12,2.57),
    'k2500': (2.44,.86,1.97,-1.17,1.45,.33,.72,1.89,2.36),
  }[model]
  truck = model in ('qt500','porter2','k2500')
  mesh = bytearray()

  def quad(a, b, c, d, material):
    x, y, z = (u-v for u, v in zip(b, a))
    i, j, k = (u-v for u, v in zip(d, a))
    normal = (y*k-z*j, z*i-x*k, x*j-y*i)
    for p in (a,b,c,a,c,d):
      mesh.extend(vertex(p, normal, material))

  def box(x, y, z, dx, dy, dz, mat):
    corners = [(x+i*dx/2, y+j*dy/2) for i,j in ((1,1),(-1,1),(-1,-1),(1,-1))]
    bot, top = [[(*p, z+h) for p in corners] for h in (-dz/2,dz/2)]
    quad(*top, mat)
    quad(*bot[::-1], mat)
    for i in range(4):
      quad(bot[i-1],bot[i],top[i],top[i-1],mat)

  # Rounded rectangular sections for the rocker, belt line and window frames.
  def loft(rings):
    prev = None
    for z, a, b, w, r, mat in rings:
      points = []
      for corner,(x,y) in enumerate(((b-r,w-r),(a+r,w-r),(a+r,-w+r),(b-r,-w+r))):
        for k in range(10):
          angle = (corner+k/9)*math.pi/2
          points.append((x+r*math.cos(angle),y+r*math.sin(angle),z))
      if prev:
        for i in range(len(points)):
          quad(prev[i-1],prev[i],points[i],points[i-1],mat)
      prev = points
    for i in range(1,len(prev)-1):
      quad(prev[0],prev[i],prev[i+1],prev[i+1],mat)

  belt = height*.63
  a = start-.11
  w = width
  loft([(.18,a+.12,length-.12,w-.07,.18,DARK),(.28,a,length,w,.2,DARK),
        (.32,a,length-.02,w-.02,.18,SILVER),(.46,a,length,w-.012,.2,BODY),
        (belt-.18,a+.04,length-.04,w,.21,BODY),(belt-.1,a+.06,length-.1,w-.012,.23,BODY),
        (belt,a+.08,hood,w-.05,.14,BODY)])
  loft([(belt,a+.08,hood,w-.05,.14,DARK),(belt+.04,a+.11,hood-.05,w-.06,.13,SILVER),
        (height-.11,start,end,w-.15,.16,GLASS),(height-.08,start,end,w-.15,.16,DARK),
        (height-.035,start+.03,end-.03,w-.17,.17,BODY),(height,start+.16,end-.16,w-.26,.19,BODY)])
  if truck:
    box((a-length)/2,0,.69,length+a,width*2,.16,DARK)
    box(-length,0,.9,.06,width*2,.36,BODY)
    for s in (-1,1):
      box((a-length)/2,s*width,.92,length+a,.06,.36,BODY)
      for i in range(5):
        box(-2.24+i*.65,s*(width+.037),.93,.046,.02,.34,SILVER)
  for s in (-1,1):
    for x0,x1,thickness,mat in [(a+.18,start+.06,.13,BODY),(hood-.12,end-.11,.068,BODY)] + (
        [] if truck else [(-.14,-.14,.1,DARK),(a+.83,start+.43,.085,DARK)]):
      def post(x,z,y):
        return [(x+d*thickness,s*y,z) for d in (-.5,.5)]
      quad(*post(x0,belt,w-.04),*post(x1,height-.085,w-.136)[::-1],mat)
    if not truck:
      for x in (-.32,-1.17):
        box(x,s*(w-.009),belt-.145,.15,.035,.031,SILVER)
      box(-.3,s*(w-.22),height+.018,end-start-.1,.042,.04,ALLOY)
    box(hood-.21,s*(w+.024),belt+.07,.204,.19,.08,DARK)
    box(hood-.18,s*(w+.024),belt+.104,.188,.18,.05,BODY)
    for x in (front,rear):
      # Recessed wheel faces, rim lip, spoke pairs and arch trim.
      depth = w+.036
      def wheel(r, offset, angle):
        return (x+radius*r*math.cos(angle),s*(depth+offset),radius*(1+r*math.sin(angle)))
      for j in range(128):
        u,v = j*math.tau/128,(j+1)*math.tau/128
        for r1,d1,r2,d2,mat in [(1,-.22,1,-.018,TIRE),(1,-.018,.93,0,TIRE),(.93,0,.74,.003,DARK),
                                (.74,.003,.69,.007,ALLOY),(.69,.007,.65,.006,SILVER),(.65,.006,.18,.001,DARK),
                                (.18,.001,.15,.016,ALLOY),(.15,.016,0,.016,SILVER)]:
          quad(wheel(r1,d1,u),wheel(r1,d1,v),wheel(r2,d2,v),wheel(r2,d2,u),mat)
        if j < 64:
          quad(wheel(1.12,-.022,u),wheel(1.12,-.022,v),wheel(.99,-.022,v),wheel(.99,-.022,u),DARK)
      for j in range(10):
        u = j*math.tau/10
        quad(wheel(.14,.012,u),wheel(.68,.012,u+.07),wheel(.68,.012,u+.22),wheel(.14,.012,u+.36),SILVER)
    box(-length+.03,s*.65,.536,.14,.436,.21,DARK)
    box(-length-.048,s*.593,.546,.024,.17,.107,TAIL)
    box(-length-.048,s*.751,.546,.024,.111,.107,LIGHT)
    box(a+.12,s*(w+.01),belt-.144,.102,.021,.042,ALLOY)
    for j in range(9):
      box(-length+.155+j*(length+a-.325)/8,0,.779,.032,2*w-.08,.013,ALLOY)
    for x in (a+.04,hood-.12):
      box(x,s*w,.85,.009,.008,.72,DARK)
    for i in range(8):
      box((a-length)/2,s*(width+.033),.80+.031*i,length+a-.05,.009,.009,ALLOY)
    box(length-.022,s*(w-.22),belt-.225,.09,.29,.085,LIGHT)
    if model == 'picanto':
      box(length-.035,s*(w-.154),belt-.29,.1,.048,.252,LIGHT)
  box(-length+.22,0,.472,.28,1.86,.08,ALLOY)
  box(-length+.18,0,.573,.24,.513,.146,SILVER)
  box(-.38,0,.477,3.01,1.19,.24,DARK)
  box(length-.015,0,belt-.25,.058,1.02,.24,DARK)
  for i in range(5):
    box(length+.016,0,belt-.35+i*.048,.008,.98,.009,ALLOY)
  box(length+.026,0,belt-.23,.018,.16,.04,SILVER)
  box(length,0,.37,.045,1.22,.105,DARK)
  return mesh


if __name__ == '__main__':
  OUTPUT.mkdir(parents=True, exist_ok=True)
  import json
  import hashlib
  imported = json.loads((CARROT / "web/src/features/cockpit/sorento_parts.json").read_text())
  for car in json.loads((OUTPUT/'catalog.json').read_text(encoding='utf8')):
    if car in imported:
      # The source downloads remain outside git. Only the explicit importer
      # regenerates these meshes, together with their articulation ranges.
      data = (OUTPUT / f'{car}.bin').read_bytes()
      info = imported[car]
      if len(data) != sum(info['triangles'])*30 or hashlib.sha256(data).hexdigest() != info['sha256']:
        raise ValueError(f'{car} does not match its rig')
      print(car, len(data)//30, 'imported triangles')
      continue
    data = illustrative(car) if car in PROFILES or car in ('porter2','qt500','k2500') else cluster(car)
    if not data or len(data)>600000 or len(data)%30:
      raise ValueError(car)
    (OUTPUT / f'{car}.bin').write_bytes(data)
    print(car, len(data)//30, 'triangles')
