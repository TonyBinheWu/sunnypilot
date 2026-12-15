"""Sorento MQ4 display mesh, authored in metres in the showroom's +X forward basis."""
from collections import defaultdict
from math import cos, sin, tau, sqrt

BODY, DARK, GLASS, SILVER, TAIL, LIGHT, TIRE, ALLOY = range(8)


def loft(strip, rows):
  prev = None
  for row, material in rows:
    if prev:
      strip(prev, row, material)
    prev = row


def upper(quad, strip):
  # The glazed area narrows under the roof. Roll both ends of each cross
  # section into the side windows, with a painted surround on the backlight.
  rings = [
    (1.046,-2.30,1.175,.894,BODY,.58), (1.087,-2.282,1.14,.874,BODY,.65),
    (1.106,-2.263,1.108,.868,BODY,.70), (1.125,-2.246,1.078,.865,DARK,.736),
    (1.155,-2.229,1.04,.859,GLASS,.749), (1.24,-2.176,.93,.84,GLASS,.74),
    (1.42,-2.058,.654,.795,GLASS,.685), (1.535,-1.966,.449,.759,GLASS,.637),
    (1.57,-1.929,.358,.743,DARK,.609), (1.594,-1.897,.297,.726,BODY,.58),
    (1.62,-1.823,.208,.662,BODY,.529), (1.639,-1.76,.138,.566,BODY,.425)]
  for s in (-1, 1):
    prev = None
    for z, back, nose, w, mat, glass in rings:
      row = []
      for i in range(13):
        u = i/12
        y = u*glass
        lift = max(0, 1-abs(z-1.106)/.129)*(.023*u**3) * min(1,(z-1.046)/.06)
        row.append((back+.066*(y/w)**2+.235*(y/w)**16, s*y, z+lift))
      for i in range(1, 7):
        t = i/6
        y = glass+(w-glass)*t
        x = back+.066*(y/w)**2+.235*(y/w)**16
        row.append((x, s*y, z+lift*(1-t*t)))
      row.append((nose-.155, s*w, z))
      row.extend((nose-.085*u*u-.07*u**12, s*w*u, z) for u in [i/14 for i in range(13,-1,-1)])
      if prev:
        strip(prev[:13], row[:13], mat)
        strip(prev[12:19], row[12:19], BODY)
        strip(prev[18:21], row[18:21], SILVER if z==1.106 else mat)
        strip(prev[20:], row[20:], mat)
      prev = row
    # Longitudinal creases in the bonnet fade into the upper grille.
    def bonnet(x, z, k, end):
      row = []
      for u,d in [(0,0),(.28,.001),(.54,.007),(.63,.019),(.69,.004),(.71,.003),
                  (.78,.013),(.87,.022),(.92,.032),(.97,.050),(1,.079)]:
        row.append((x-end*u**8, .894*s*u, max(1.046,z-k*d)))
      return row
    front_edge = [(2.29-.29*t**4, s*.894*(1-(1-t)**3), 1.046) for t in [i/15 for i in range(16)]]
    strip(front_edge, [(1.99,y,1.047) for _,y,_ in front_edge], BODY)
    hood = [bonnet(*v) for v in [(2.29,1.046,0,.29),(2.20,1.095,.62,.20),(2,1.123,1,0),
                                  (1.51,1.15,1.32,0),(1.036,1.144,1.24,.087)]]
    loft(strip, [(row,BODY) for row in hood])
    for a,b in zip(hood,hood[1:]):
      quad(a[-1],b[-1],(*b[-1][:2],1.046),(*a[-1][:2],1.046),BODY)

    quad((.138,s*.566,1.639),(.138,s*.662,1.62),(-1.76,s*.662,1.62),(-1.76,s*.566,1.639),BODY)
    # Flush channel, rail and a solid crown with a stamped liftgate seam.
    sections = [(-1.76,0),(-1.706,.32),(-1.695,.33),(-1.45,.68),(-.89,1),(-.37,.88),(-.06,.59),(.138,0)]
    loft(strip, [([(x,s*.566*u,1.639+.022*k*(1-u*u)) for u in [i/10 for i in range(11)]],
                  ALLOY if x==-1.695 else BODY) for x,k in sections])
    rail = [(-1.867,1.597),(-1.73,1.646),(-1.57,1.655),(-.15,1.66),(.12,1.643),(.276,1.603)]
    loft(strip, [([(x,s*y,z+d) for x,z in rail],mat) for y,d,mat in
                 [(.586,-.04,BODY),(.591,-.015,ALLOY),(.602,-.002,SILVER),(.616,0,BODY),
                  (.637,-.004,BODY),(.646,-.015,ALLOY),(.651,-.05,BODY)]])
    # Tapered spoiler, smoked underside and recessed high-mounted stop lamp.
    us = [i/20 for i in range(21)]
    def lip(x,z,bend,fall,w):
      return [(x+bend*(.35*u*u+.65*u**7), s*u*w, z-fall*u**4) for u in us]
    loft(strip, [(lip(x,z,d,h,w),m) for x,z,d,h,w,m in [
      (-1.76,1.639,.01,.027,.68,BODY),(-1.91,1.636,.051,.042,.698,BODY),
      (-2.052,1.621,.112,.043,.701,BODY),(-2.126,1.596,.155,.028,.695,BODY),
      (-2.14,1.581,.165,.023,.689,BODY),(-2.133,1.57,.161,.026,.685,DARK),
      (-2.089,1.516,.104,.017,.65,DARK),(-1.936,1.515,.04,.014,.63,DARK)]])
    loft(strip, [([(-2.138+d+.016*u*u, s*.366*u, z-.002*u*u) for u in us],TAIL)
                 for d,z in [(0,1.568),(.007,1.552),(.019,1.541)]])
    quad((-1.91,s*.699,1.59),(-1.974,s*.689,1.556),(-1.985,s*.65,1.499),(-1.835,s*.63,1.501),DARK)
    # Shark fin.
    path = [(-1.676,.024,1.646),(-1.663,.039,1.657),(-1.647,.013,1.7),
            (-1.624,.009,1.698),(-1.508,.018,1.66),(-1.496,.009,1.646)]
    ridge = [(x,0,z) for x,y,z in path]
    outline = [(x,s*y,z-.004) for x,y,z in path]
    strip(ridge,outline,BODY)
    strip(outline,[(x,s*y,1.638) for x,y,z in path],ALLOY)


def mirror(quad, strip, s):
  def oval(x,y,z,a,b):
    return [(x+a*cos(i*tau/20),s*(y+b*sin(i*tau/20)),z) for i in range(21)]
  loft(strip, [(oval(.848,.918,1.098,.058,.073),DARK),(oval(.823,.987,1.17,.049,.081),DARK)])
  loft(strip, [(oval(.814,1.01,z,a,b),mat) for z,a,b,mat in [
    (1.141,.01,.018,DARK),(1.157,.061,.084,DARK),(1.189,.079,.114,DARK),
    (1.206,.081,.115,DARK),(1.231,.075,.109,BODY),(1.254,.056,.087,BODY),(1.264,.001,.002,BODY)]])
  for side,mat in [(1,LIGHT),(-1,GLASS)]:
    loft(strip, [([(.814+side*.083*cos(t),s*(1.01+.117*sin(t)),1.199+h*cos(t)) for t in
                  [(i-6)*.21 for i in range(13)]],mat) for h in ([-.006,.006] if side==1 else [-.043,.045])])


def detailing(quad, strip, face):
  # Stepped lower intake, staggered hexagons and the shallow central notch.
  def panel(points, mat, offset):
    face(True,points,mat,offset)
  panel([(-.70,.354),(.70,.354),(.63,.588),(-.63,.588)],DARK,.014)
  for i in range(4):
    z = .367+.039*i
    panel([(-.64,z),(.64,z),(.64,z+.013),(-.64,z+.013)],GLASS,.024)
  for s in (-1,1):
    def half(points, mat, offset):
      panel([(s*y,z) for y,z in points],mat,offset)
    half([(0,.731),(.53,.682),(.67,1.014),(0,1.014)],DARK,.014)
    half([(.17,.706),(.523,.671),(.53,.677),(.19,.714)],BODY,.042)
    half([(.166,.72),(.533,.69),(.525,.702),(.21,.724)],SILVER,.029)
    half([(.153,.736),(.206,.71),(.23,.721),(.172,.748)],SILVER,.033)
    half([(0,.734),(.165,.734),(.174,.748),(0,.748)],SILVER,.031)
    half([(0,.978),(.482,.978),(.59,1.012),(0,1.018)],GLASS,.03)
    half([(0,.284),(.56,.277),(.623,.344),(0,.344)],SILVER,.035)
    half([(.24,.262),(.5,.267),(.59,.322),(.29,.311)],DARK,.046)
    half([(.12,.386),(.14,.386),(.14,.498),(.12,.498)],DARK,.037)
    half([(.543,.392),(.684,.392),(.675,.418),(.532,.418)],LIGHT,.035)
    # The marker and side vent run back into the front quarter.
    quad((2.308,s*.847,1.005),(1.94,s*.943,1.019),(1.873,s*.936,1.046),(2.295,s*.854,1.047),GLASS)
    quad((2.301,s*.852,1.012),(1.977,s*.945,1.021),(1.938,s*.944,1.035),(2.293,s*.864,1.031),LIGHT)
    quad((.693,s*.955,.942),(1.081,s*.955,.942),(1.195,s*.955,.99),(.628,s*.955,.99),SILVER)
    quad((.715,s*.958,.961),(.928,s*.958,.965),(.996,s*.958,.98),(.674,s*.958,.98),ALLOY)
    strip([(x,s*.944,z) for x,z in [(-.961,.219),(-.82,.219),(.793,.219),(.97,.219)]],
          [(x,s*.944,z) for x,z in [(-.961,.297),(-.82,.356),(.793,.356),(.97,.297)]],DARK)
    quad((-.872,.947*s,.304),(.877,.947*s,.304),(.763,.947*s,.339),(-.756,.947*s,.339),SILVER)
  panel([(-.53,.418),(.53,.418),(.53,.536),(-.53,.536)],DARK,.032)
  # Recessed four-row grille with raised bevels, staggered cells and a lower step.
  for s in (-1,1):
    def section(y0,y1,z0,z1,m,d):
      panel([(y0*s,z0),(y1*s,z0),(y1*s,z1),(y0*s,z1)],m,d)
    section(.731,.825,.696,.978,GLASS,.037)
    for i in range(4):
      z=.713+.067*i
      section(.743,.818,z,z+.053,ALLOY,.045)
      section(.751,.812,z+.008,z+.043,LIGHT,.052)
    section(.78,.827,.384,.54,GLASS,.04)
    for i in range(3):
      section(.245,.549,.363+.039*i,.37+.039*i,ALLOY,.043)
    section(.24,.252,.36,.461,GLASS,.045)
    section(.704,.84,.992,1.014,DARK,.04)
    for i in range(3):
      section(.52,.629,.375+i*.025,.386+i*.025,SILVER,.042)
    section(.089,.101,.363,.476,DARK,.045)
    section(.338,.352,.363,.476,DARK,.045)
  for j in range(4):
    for i in range(-5,6):
      y=.121*(i+.5*(j%2))
      if abs(y)>.478+.045*j:
        continue
      z=.765+.063*j
      outer=[(y-.057,z+.026),(y+.057,z+.026),(y+.044,z-.023),(y-.044,z-.023)]
      inner=[(y-.048,z+.016),(y+.048,z+.016),(y+.039,z-.016),(y-.039,z-.016)]
      panel(outer,GLASS,.038)
      for k in range(4):
        panel([outer[k-1],outer[k],inner[k],inner[k-1]],ALLOY if k==1 else DARK,.046)
      panel([(y-.037,z+.003),(y+.04,z+.003),(y+.039,z-.002),(y-.038,z-.002)],ALLOY,.05)
  quad((2.456,-.214,.463),(2.456,.214,.463),(2.456,.214,.61),(2.456,-.214,.61),DARK)
  quad((2.46,-.205,.475),(2.46,.205,.475),(2.46,.205,.597),(2.46,-.205,.597),SILVER)
  # Thin raised chrome emblem along the leading edge.
  for y0,z0,y1,z1 in [(-.099,0,-.099,.042),(-.099,0,-.032,.042),(-.032,.042,-.032,0),
                      (-.032,0,.032,.042),(.019,0,.091,.042),(.091,.042,.091,0)]:
    def badge(y,z):
      return (2.24-z,y,1.084+.55*z)
    quad(badge(y0-.007,z0),badge(y0+.007,z0),badge(y1+.007,z1),badge(y1-.007,z1),SILVER)


def flank(quad, strip, width, s):
  # Trace the rising belt, swept quarter window and radiused A/D pillars.
  # Each station is shared by the paint, glass and bright reveal.
  stations = [(-1.883,1.223,1.228),(-1.843,1.211,1.248),(-1.73,1.19,1.339),
              (-1.50,1.17,1.444),(-1.30,1.159,1.516),(-1.11,1.15,1.548),
              (-.95,1.145,1.554),(-.20,1.115,1.56),(.09,1.104,1.553),
              (.222,1.10,1.533),(.395,1.097,1.468),(.62,1.094,1.346),
              (.825,1.091,1.207),(.936,1.09,1.113),(.951,1.09,1.091)]
  def line(x,z,extra=0):
    return (x,s*(width(z)+extra),z)
  def ribbon(section,offset):
    return [line(x,z,offset) for x,z in section]
  lower = [(x,z) for x,z,_ in stations]
  upper = [(x,z) for x,_,z in stations]
  strip(ribbon([(x,1.045) for x,_ in lower],.002),ribbon(lower,.01),BODY)
  for curve,sign in [(lower,1),(upper,-1)]:
    strip(ribbon(curve,.018),ribbon([(x,z+sign*.017) for x,z in curve],.018),SILVER)
    strip(ribbon([(x,z+sign*.017) for x,z in curve],.018),
          ribbon([(x,z+sign*.029) for x,z in curve],.015),DARK)
  def fill_band(curve,edge):
    # Match the tumblehome on the base shell.
    loft(strip, [([line(x,z+(edge-z)*t/5,.011) for x,z in curve],BODY) for t in range(6)])
  fill_band(upper[3:10],1.578)
  strip(ribbon(upper[:6],.014),ribbon([(-2.158,1.152),(-2.107,1.247),(-2.035,1.348),
        (-1.94,1.465),(-1.85,1.557),(-1.106,1.588)],.012),BODY)
  strip(ribbon(upper[-6:],.014),ribbon([(.241,1.573),(.415,1.446),(.61,1.309),
        (.866,1.18),(.977,1.111),(.982,1.09)],.013),BODY)
  quad(line(-2.158,1.152,.014),line(-1.91,1.226,.014),line(-1.844,1.057,.015),line(-2.107,1.08,.013),BODY)
  for x,t,w in [(-.125,-.17,.1),(-1.184,-.98,.092)]:
    strip([line(x+(t-x)*i/8,1.147 if i==0 and x<-1 else 1.128+i*.05,.022) for i in range(9)],
          [line(x+w+(t-x)*i/8,1.147 if i==0 and x<-1 else 1.128+i*.05,.022) for i in range(9)],DARK)
  quad(line(-1.396,1.175,.024),line(-1.172,1.154,.024),line(-1.103,1.301,.024),line(-1.187,1.289,.024),SILVER)
  # Close the reveal under the point of the rear quarter light.
  quad(line(-1.905,1.23,.012),line(-1.873,1.213,.011),line(-1.81,1.053,.01),line(-1.93,1.053,.01),BODY)
  for x in (-.933,.082):
    # Rounded handle cups and machined grab rails.
    for r,h,y,m in [(.124,.033,.955,DARK),(.118,.024,.964,BODY),(.087,.007,.969,ALLOY)]:
      z0 = 1.017 if x>0 else 1.036
      loft(strip, [([(x+r*cos(a),s*(y+.007*sin(a)**2),z0+v*h*sin(a))
                     for a in [i*tau/24 for i in range(13)]],m) for v in (-1,0,1)])
  # Rounded shoulder wraps between the windshield and A pillar.
  for (x,z),(v,h) in zip(upper[9:],upper[10:]):
    quad(line(x,z,.01),line(v,h,.01),line(v+.051,h+.021,-.034),line(x+.051,z+.021,-.034),BODY)
  # Wheel-arch return into the lower bumper.
  strip([(x,s*y,z) for x,y,z in [(-2.386,.696,.463),(-2.31,.885,.445),(-2.04,.942,.412),(-1.83,.956,.305)]],
        [(x,s*y,z) for x,y,z in [(-2.365,.684,.235),(-2.292,.878,.199),(-2.04,.941,.18),(-1.83,.956,.181)]],DARK)


def alloy(quad, wheel):
  # Five pairs of bevelled spokes. The machined tips sit proud of the barrel.
  for k in range(40):
    a,b = k*tau/40,(k+1)*tau/40
    for r,depth,m in [(.193,.929,ALLOY),(.221,.926,DARK)]:
      quad(wheel(r-.029,depth,a),wheel(r,depth,a),wheel(r,depth,b),wheel(r-.029,depth,b),m)
  for k in range(48):
    a = k*tau/48
    quad(wheel(.342,.942,a),wheel(.374,.921,a+.019),wheel(.374,.921,a+.028),wheel(.342,.942,a+.008),DARK)
  for j in range(5):
    def rim(r,a,y):
      return wheel(r,y,j*tau/5+a)
    def blade(coords,mat):
      quad(*(rim(*p) for p in coords),mat)
    blade([(.047,-.55,.964),(.086,-.47,.956),(.086,.47,.956),(.047,.55,.964)],DARK)
    for s in [-1,1]:
      a=(.072,.05*s,.961)
      b=(.234,.21*s,.957)
      c=(.239,.53*s,.949)
      d=(.11,.55*s,.944)
      blade([a,b,c,d],DARK)
      blade([a,(.174,.198*s,.968),b,(.17,.052*s,.951)],ALLOY)
      blade([(.171,.192*s,.969),(.235,.208*s,.965),(.24,.457*s,.963),(.209,.302*s,.965)],SILVER)
      blade([(.171,.192*s,.969),(.209,.302*s,.965),c,d],GLASS)
      blade([a,d,(.126,.481*s,.969),(.095,.27*s,.969)],ALLOY)
      blade([a,(.095,.27*s,.969),(.126,.481*s,.969),(.17,.20*s,.969)],GLASS)
    blade([(.046,-.143,.966),(.061,-.114,.966),(.061,.114,.966),(.046,.143,.966)],SILVER)
    blade([(.027,-.625,.963),(.034,-.627,.963),(.034,.627,.963),(.027,.625,.963)],ALLOY)
    blade([(.002,-.62,.964),(.027,-.63,.964),(.027,.63,.964),(.002,.62,.964)],DARK)


def rear(quad, strip, profiles):
  def width(z):
    for (lo,_,_,a,_),(hi,_,_,b,_) in zip(profiles,profiles[1:]):
      if z<=hi:
        return a+(b-a)*(z-lo)/(hi-lo)
    return profiles[-1][3]

  for s in (-1,1):
    # Back panel cross-sections: character line, tapered inlay, lower return
    # and the recessed valance. Keep the side edge aligned with the quarters.
    rows = []
    for z,x,inset,depth,mat in [
        (.185,-2.195,.54,0,DARK),(.245,-2.33,.54,0,DARK),(.305,-2.386,.54,0,DARK),
        (.343,-2.396,.54,0,DARK),(.38,-2.4,.54,0,DARK),(.419,-2.393,.54,0,DARK),
        (.455,-2.39,.54,0,DARK),(.482,-2.399,.54,0,BODY),(.50,-2.398,.54,0,BODY),
        (.536,-2.397,.54,0,BODY),(.554,-2.37,.54,0,BODY),(.562,-2.369,.54,0,DARK),
        (.57,-2.386,.54,0,BODY),(.632,-2.387,.54,0,BODY),(.66,-2.385,.54,0,BODY),
        (.685,-2.359,.54,.005,BODY),(.706,-2.35,.528,.047,BODY),(.82,-2.346,.416,.063,BODY),
        (.87,-2.345,.367,.069,BODY),(.89,-2.345,.347,.068,BODY),(.93,-2.352,.34,.015,BODY),
        (.952,-2.359,.34,0,BODY),(.978,-2.353,.34,0,BODY),(.996,-2.341,.34,0,BODY),
        (1.028,-2.32,.34,0,BODY),(1.046,-2.30,.34,0,BODY)]:
      w = width(z)
      row = []
      for y in [0,.123,.231,inset-.025,inset,inset+.041,.61,.658,.699,.712,.74,.762,
                .926*w,.94*w,.96*w,.975*w,.987*w,.995*w,w]:
        u = y/w
        shift = depth*max(0,min(1,(inset+.041-y)/.066))
        upsweep = max(0,1-abs(.96-z)/.12)*.046*u**4
        if .5<z<.64:
          upsweep += .086*max(0,min(1,(y-.54)/.21))*min(1,(.64-z)/.072,(z-.5)/.053)
        row.append((x+.066*u*u+(-x-2.066)*u**16+shift,s*y,z+upsweep))
      rows.append((row,mat))
    loft(strip, rows)
    # Two folded satin skid-plate surfaces with raised outboard ends.
    def skid(z,x):
      return [(x+.022*u*u+.043*u**9,s*u*.814,z+.019*u**3+.049*min(1,max(0,(u-.56)*7)))
              for u in [i/24 for i in range(25)]]
    skid_rows = [(skid(z,x),mat) for z,x,mat in [(.17,-2.19,DARK),(.185,-2.305,DARK),(.205,-2.37,ALLOY),
                 (.243,-2.407,ALLOY),(.27,-2.402,SILVER),(.311,-2.413,SILVER),(.326,-2.405,ALLOY),
                 (.31,-2.17,DARK)]]
    loft(strip, skid_rows)
    edge = [r[-1] for r,_ in skid_rows]
    strip(edge,[(-2.18,s*.814,p[2]) for p in edge],ALLOY)
    quad((-2.393,s*.55,.36),(-2.336,s*.80,.367),(-2.339,s*.785,.396),(-2.392,s*.603,.39),TAIL)
    # Painted plate well, reverse camera and floating emblem.
    quad((-2.309,s*.219,.763),(-2.309,0,.763),(-2.306,0,.867),(-2.306,s*.219,.867),SILVER)
    quad((-2.346,s*.033,.893),(-2.346,0,.893),(-2.35,0,.908),(-2.35,s*.033,.908),DARK)
    if s>0:
      for y,z,v,h in [(-.105,1.,-.105,.946),(-.105,.946,-.032,1.),(-.032,1.,-.032,.946),
                      (-.032,.946,.035,1.),(.022,.946,.105,1.),(.105,1.,.105,.946)]:
        quad((-2.363,y-.007,z),(-2.363,y+.007,z),(-2.363,v+.007,h),(-2.363,v-.007,h),SILVER)
    # Split vertical light signatures follow the wraparound corners.
    def lens(y,z,d):
      u = y/width(z)
      return (-2.369+.062*u*u+.282*u**16-d,s*y,z+.05*(y-.68))
    def blade(a,b,lo,hi,d,mat):
      row = []
      for i in range(9):
        y = a+(b-a)*i/8
        t = (y-.68)/.2
        z = lo+.021*t
        top = hi+.041*t
        bevel = .009*max(0,1-min(i,8-i)/2)
        row.append([lens(y,z+bevel+v*(top-z-2*bevel),d-bevel) for v in [0,.11,.43,.77,.94,1]])
      loft(strip, [(path,mat) for path in row])
    for a,b in [(.685,.762),(.799,.894)]:
      blade(a,b,.672,.967,.011,DARK)
      blade(a+.008,b-.008,.688,.953,.022,TAIL)
      blade(a+.023,b-.023,.711,.936,.032,TAIL)
    blade(.689,.875,.921,.965,.035,TAIL)
    blade(.757,.799,.694,.911,.026,LIGHT)
    quad(lens(.897,.698,.018),(-2.143,s*.947,.701),(-2.144,s*.954,.903),lens(.897,.902,.018),TAIL)
    quad(lens(.897,.902,.018),(-2.144,s*.954,.903),(-1.967,s*.954,.973),lens(.897,.979,.018),TAIL)


def finish(mesh, vertex):
  """Remove collapsed wheel-well triangles and weld shading across curved panels."""
  groups = defaultdict(list)
  corners = []
  vertices = vertex.iter_unpack(mesh)
  for a,b,c in zip(vertices,vertices,vertices):
    u = [b[i]-a[i] for i in range(3)]
    v = [c[i]-a[i] for i in range(3)]
    n = [u[i-2]*v[i-1]-u[i-1]*v[i-2] for i in range(3)]
    length = sqrt(sum(k*k for k in n))
    if not length:
      continue
    normal = tuple(k/length for k in n)
    for vert in (a,b,c):
      key = (*vert[:3],vert[-1])
      groups[key].append(normal)
      corners.append((key,normal))
  result = bytearray()
  for key,normal in corners:
    n = [0.,0.,0.]
    for other in groups[key]:
      dot = sum(i*j for i,j in zip(normal,other))
      if abs(dot)>.82:
        for i,k in enumerate(other):
          n[i] += k if dot>0 else -k
    length = sqrt(sum(k*k for k in n))
    result.extend(vertex.pack(*key[:3],*(round(k*127/length) for k in n),key[-1]))
  return result
