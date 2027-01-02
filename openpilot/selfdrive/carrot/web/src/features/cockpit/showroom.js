import {frontLampLevels} from './vehicle_lamps.js';
import joints from './sorento_parts.json' with {type:'json'};
import {bodySize,wrapGlsl,wrapValues} from './wrap.js';
import catalog from '../../../assets/showroom/catalog.json' with {type:'json'};
// All IDs are from the local asset catalog. Never build a URL from a vehicle name.
export const showroomModels=Object.freeze(catalog);
export const finishes=['gloss','matte','roof','stripe'];
export const liveries=['none','stripe','rally','ridge','pixel','aurora'];
// Earlier versions stored racing stripes as an exclusive finish.
export function paintOptions(finish,livery){
  return {finish:finish==='stripe'?'gloss':finishValue(finish),
    livery:liveries.includes(livery)?livery:finish==='stripe'?'stripe':'none'};
}
export function liveryIndex(skin){
  return Math.max(0,liveries.indexOf(skin.livery??(skin.finish==='stripe'?'stripe':'none')));
}
export function finishValue(id){
  return finishes.includes(id)?id:'gloss';
}
// The MQ4 reflector mesh has openings. Span them with a continuous 18 mm
// guide sampled along the front fascia. Append after validation so the
// original panel ranges stay intact and the new triangles use joint zero.
export function withFrontGuides(data,id){
  if(id!=='sorento')return data;
  const arc=[
    [2.269,.47,.962],[2.241,.52,.964],[2.205,.58,.968],[2.161,.64,.972],
    [2.117,.70,.978],[2.081,.74,.982],[2.037,.78,.988],[1.985,.80,.994],
    [1.929,.83,1.001],[1.872,.855,1.009],[1.799,.865,1.016],
  ];
  const bytes=new Uint8Array(data.byteLength+2*(arc.length-1)*6*10);
  bytes.set(new Uint8Array(data));
  const view=new DataView(bytes.buffer);
  let offset=data.byteLength;
  function vertex([x,y,z],side,dz){
    view.setInt16(offset,Math.round(x*10000),true);
    view.setInt16(offset+2,Math.round(y*side*10000),true);
    view.setInt16(offset+4,Math.round(z*10000)+dz,true);
    view.setInt8(offset+6,90);
    view.setInt8(offset+7,90*side);
    view.setUint8(offset+9,8);
    offset+=10;
  }
  for(const side of [-1,1])for(let i=1;i<arc.length;i++){
    const a=arc[i-1],b=arc[i];
    vertex(a,side,-90);vertex(b,side,-90);vertex(a,side,90);
    vertex(a,side,90);vertex(b,side,-90);vertex(b,side,90);
  }
  return bytes.buffer;
}
const vert=`#version 300 es
layout(location=0) in vec3 pos;
layout(location=1) in vec3 normal;
layout(location=2) in float slot;
uniform vec3 rightDir,upDir,eye;
uniform vec2 scale;
out vec3 n,p;
flat out int m;
void main(){
  p=pos*.0001;
  n=normal;
  m=int(slot);
  vec3 q=p-vec3(0.,0.,.77);
  gl_Position=vec4(dot(q,rightDir)*scale.x,dot(q,upDir)*scale.y,-dot(q,eye)*.25,1.);
}`;
export const showroomFragment=`#version 300 es
precision highp float;
in vec3 n,p;
flat in int m;
uniform vec3 eye,paint;
uniform int finish,livery;
uniform float roof;
uniform bool sorento,facelift,tailOn;
uniform vec4 lamps;
uniform vec3 frontLight;
// The wrap: 1 on, 2 with another roof, 4 with other rims
uniform int wrapOn,wrapPattern,wrapFilm_;
uniform vec3 wrapSecond,wrapAccent,wrapRoof,wrapRims,wrapBody;
uniform float wrapGlass;
out vec4 color;
${wrapGlsl}
// Coordinates stay in the closed body frame as the panels articulate.
// The mask is applied only to painted panels, before lighting and reflections.
vec3 bodyPaint(){
  if(livery==0)return paint;
  vec3 ink=mix(vec3(.055,.079,.11),vec3(.91,.94,.97),1.-smoothstep(.22,.48,dot(paint,vec3(.3,.59,.11))));
  float x=p.x,z=p.z;
  if(livery==1)return abs(abs(p.y)-.16)<.09 && z>.59 ? ink : paint;
  if(livery==5){
    float wave=clamp(.46-.21*x+.34*(z-.82),0.,1.);
    vec3 fade=mix(vec3(.02,.76,.77),vec3(.38,.16,.78),smoothstep(.35,1.,wave));
    return mix(paint,fade,.9*smoothstep(.08,.91,wave));
  }
  // Continue side graphics onto the tailgate and around the bumper corners.
  if(z<.25 || z>1.18)return paint;
  float u=x+max(0.,abs(x)-1.88)*sign(x)*(.83-abs(p.y));
  if(livery==2){
    float band=z+.17*u;
    if(band<.61)return ink;
    if(band<.68)return vec3(1.,.34,.085);
    if(band<.72)return ink;
  }else if(livery==3){
    float peak=max(.99-.52*abs(u+.64),.83-.38*abs(u-.55));
    peak=max(peak,.81-.46*abs(u+1.9));
    float ridge=max(.73-.31*abs(u+.18),.65-.36*abs(u+1.44));
    if(z<ridge)return vec3(.035,.16,.20);
    if(z<peak)return mix(ink,paint,.38);
    if(z<peak+.018)return ink;
  }else if(livery==4){
    vec2 tile=floor(vec2(u+.35*z,z)*9.);
    float row=mod(tile.x+tile.y,2.);
    float edge=.74-.105*u;
    if(tile.y/9.<edge && row>.5)return ink;
    if(tile.y/9.<edge-.24)return vec3(.03,.66,.72);
  }
  return paint;
}
// The MQ4 facelift has separate ribbed emitters on either side of the
// liftgate seam. Use closed-panel coordinates so they travel with the hatch.
vec3 faceliftLens(bool turn,float band){
  float u=abs(p.y)-.637+.22*(p.x+2.269);
  float h=p.z-.86;
  float stop=step(.9,lamps.x);
  float a=clamp(fwidth(h),.0006,.012);
  float b=clamp(fwidth(u),.0006,.012);
  bool inside=u<.089;
  float origin=inside?.015:.116;
  float width=inside?.056:.058;
  float across=(u-origin)/width;
  float aperture=smoothstep(-b,b,u-origin)*(1.-smoothstep(width-b,width+b,u-origin));
  float rows=inside?8.:9.;
  float pitch=.022;
  float v=(h-(inside?.014:.023)-.021*clamp(across,0.,1.))/pitch;
  float cell=abs(fract(v)-.5);
  float aa=clamp(a/pitch,.02,.19);
  float rib=1.-smoothstep(.38-aa,.38+aa,cell);
  // Blend the slots at distance to avoid a moving moire pattern.
  rib=mix(rib,.82,smoothstep(.005,.016,fwidth(h)));
  float blades=aperture*rib*step(0.,v)*step(v,rows);
  float top=.242+.047*u;
  float hook=max(u-.015,0.);
  float lower=min(top-.014,.185+max(hook-.005,0.)*1.32);
  float upper=smoothstep(lower-a,lower+a,h)*(1.-smoothstep(top-a,top+a,h));
  float rail=smoothstep(.181-b,.181+b,u)*(1.-smoothstep(.202-b,.202+b,u));
  float foot=smoothstep(.119-b,.119+b,u)*(1.-smoothstep(.202-b,.202+b,u))*
             (1.-smoothstep(.006+.47*(u-.119)-a,.006+.47*(u-.119)+a,h));
  float surround=max(foot,max(upper,rail*step(h,top)))*smoothstep(.002,.009,h)*smoothstep(.001,.008,u)*(1.-smoothstep(.195,.21,u));
  vec3 lens=vec3(.095,.014,.023)+.025*band;
  lens+=vec3(.145,.006,.009)*blades;
  // The red guide wraps over the top and down the outside. Braking
  // lights the entire guide even with the position lamps switched off.
  float guideDistance=min(abs(h-top+.007),min(abs(u-.191),length(vec2(max(0.,.136-u),h-.018))));
  float halo=exp(-guideDistance*78.)*(1.-smoothstep(.205,.24,u));
  vec3 guide=tailOn?vec3(.76,.028,.022):vec3(.32,.017,.029);
  lens+=vec3(1.,.018,.012)*halo*(.32*stop+(tailOn?.09:0.));
  if(!inside)lens+=stop*vec3(.30,.016,.006)*blades;
  lens=mix(lens,mix(guide,vec3(1.,.085,.045)+.105*halo,stop),surround);
  if(inside&&turn){
    float spill=exp(-max(0.,abs(across-.5)-.42)*4.-max(0.,abs(v-rows*.5)-rows*.42)*1.6);
    vec3 amber=vec3(1.,.66,.023);
    lens=mix(lens+.29*spill*amber,amber+vec3(.14,.055,.018)*(1.-cell*2.),blades);
  }
  return lens;
}
// MQ4 front lens in metres. The light guide curves from the grille towards
// the fender, then branches down alongside the four white projectors.
vec3 frontLens(vec3 base){
  float y=abs(p.y);
  float arc=2.267-.53*(y-.45)-.93*(y-.45)*(y-.45);
  float recess=clamp(arc-p.x,0.,.18)*(1.-smoothstep(.77,.82,y));
  float u=y-.45+.7*(2.275-p.x-recess);
  // Project the recessed horizontal lens onto a common arc so gaps between
  // the cover and the reflectors do not break the sweep.
  u=mix(1.42*(y-.45),u,smoothstep(.67,.82,y));
  float h=p.z;
  float top=.961+.020*u+.067*u*u-.07*recess;
  float corner=.829-.010*(h-.95);
  float bar=length(vec2(max(0.,max(.028-u,u-.785)),h-top));
  float leg=length(vec3(y-corner,max(0.,max(.742-h,h-top+.003)),max(0.,1.882-p.x)));
  float dist=min(bar,leg);
  float aa=clamp(fwidth(leg),.001,.011);
  float strip=m==8?1.:1.-smoothstep(.009-aa,.009+aa,leg);
  float travel=(m==8||bar<=leg)?u/.80:(.57+.83*(top-h))/.80;
  float sweep=p.y>0.?frontLight.x:frontLight.y;
  float wave=sweep>0.?1.-smoothstep(sweep-.03,sweep+.02,travel):0.;
  float beam=step(.5,lamps.y);
  float high=frontLight.z;
  vec3 white=vec3(.78,.89,1.);
  vec3 amber=vec3(1.,.29,.008)+vec3(0.,.105,.012)*exp(-dist*165.);
  vec3 lens=m==5?vec3(.048,.062,.082):base;
  // Projectors stay white while the amber guide sweeps across the lens.
  float row=clamp(floor((h-.73)/.055),0.,3.);
  vec2 q=vec2(y-.782,h-.758-.055*row);
  float d=length(max(abs(q)-vec2(.012,.006),vec2(0.)));
  float spot=1.-smoothstep(.006,.011+min(.01,fwidth(d)),d);
  float power=beam*mix(.92,1.22,high);
  lens+=white*(power*.44*exp(-d*56.));
  lens=mix(lens,white*(.17+power+.14*exp(-d*210.)),spot);
  float running=sweep>=0.?0.:beam;
  vec3 guide=mix(vec3(.14,.16,.18),white*1.03,running);
  lens+=exp(-dist*76.)*(wave*amber*.53+running*white*.19);
  return mix(lens,mix(guide,amber,wave),strip);
}
void main(){
  vec3 N=normalize(n);
  if(dot(N,eye)<0.)N=-N;
  vec3 R=reflect(-eye,N);
  float gloss=1.;
  float shade=.43+.40*max(0.,dot(N,normalize(vec3(.58,.5,.9))))+.12*N.z;
  float sky=smoothstep(-.15,.46,R.z);
  float strip=pow(max(0.,1.-abs(R.z-.45)*6.),2.)+.5*pow(max(0.,1.-abs(R.z+.24)*12.),3.);
  vec3 env=mix(vec3(.09,.12,.16),vec3(.78,.89,1.),sky);
  vec3 base=paint,more=vec3(0.);
  vec3 q=p/wrapBody*vec3(2.18,.86,1.44);
  bool rims=(wrapOn&4)!=0 && (m==3||m==7) && q.z<.66 && abs(q.y)>.62 && abs(abs(q.x)-1.27)<.42;
  if(m==0&&wrapOn!=0){
    base=(wrapOn&2)!=0&&q.z>1.267?wrapRoof:wrapArt(wrapPattern,paint,wrapSecond,wrapAccent,q);
    wrapFilm(wrapFilm_,wrapAccent,q,N,eye,R,base,gloss,more);
  }else if(m==0){
    base=bodyPaint();
    if(finish==1)gloss=.22;
    if(!sorento && finish==2 && p.z>roof*.88)base=vec3(.08,.10,.13);
  }else if(m==1||m==6){
    base=vec3(.092,.106,.125);gloss=.15;
  }else if(m==2){
    base=wrapOn!=0?mix(vec3(.10,.17,.23),vec3(.012,.016,.022),wrapGlass):vec3(.03,.07,.105);gloss=.8;
  }else if(m==3||m==7){
    base=rims?wrapRims:vec3(.55,.59,.65);gloss=rims?.9:1.4;
  }else if(m==4){
    base=vec3(.46,.027,.05);gloss=.35;
  }else if(m==5){
    base=vec3(.49,.55,.63);
  }
  vec3 rgb=base*shade+gloss*(env*(.12+.18*pow(1.-clamp(dot(N,eye),0.,1.),3.))+strip*vec3(.24,.25,.26))+more;
  rgb*=.69+.31*smoothstep(0.,.52,p.z);
  if(m==4)rgb+=lamps.x*vec3(.74,.055,.03);
  if(m==5 && p.x>0.)rgb+=lamps.y*vec3(.55,.62,.66);
  bool turn=(p.y>0.?lamps.z:lamps.w)>.5;
  if(m==5 && p.x<0.)rgb*=.42;
  if(sorento){
    // Long soft highlights over the paint, with a separate smoked high stop lens.
    float band=exp(-pow(abs(R.z-.48)*4.,2.))+.5*exp(-pow(abs(R.z+.15)*9.,2.));
    float rim=pow(1.-clamp(dot(N,eye),0.,1.),3.);
    // MQ4 wheel finishes are independent of paint, roof and body graphics.
    vec2 hub=vec2(p.x>0.?1.4825:-1.3325,.37055);
    if(rims){
      // as in any other car
    }else if(facelift && abs(p.y)>.70 && length(p.xz-hub)<.291 && m!=6){
      vec2 offset=p.xz-hub;
      float radius=length(offset);
      float sweep=exp(-abs(offset.y-.42*offset.x+.11*R.x-.05)*19.);
      float shine=.30*band+.18*sky+.14*rim+.15*sweep;
      // Keep the outer lip black even on earlier, silver-lipped meshes.
      if(radius>.279)rgb=vec3(.014,.016,.019)+shine*.07;
      else if(m==3)rgb=vec3(.76,.77,.79)+.12*N.z+.08*band+.17*sweep+.12*offset.y;
      else if(m==7)rgb=vec3(.055,.061,.074)+shine*.44+.06*max(N.z,0.)+.12*step(radius,.035);
      else if(m==2)rgb=vec3(.105,.108,.115)+shine*.25+.15*step(radius,.075);
      else rgb=vec3(.022,.025,.031)+shine*.16;
    }else if(m==0){
      float value=.634+.136*N.z+.098*max(0.,dot(N,normalize(vec3(-.48,.3,1.))))+.048*R.z;
      value+=.037*cos(p.y*5.)-.07*(1.-smoothstep(.24,.61,p.z));
      value+=.046*exp(-pow(abs(abs(p.y)-.49)*8.,2.))*smoothstep(1.54,1.64,p.z);
      if(p.z>1.655 && p.x< -1.50)value-=.24;
      float side=smoothstep(.71,.95,abs(N.y));
      float belt=.71+.045*p.x;
      value+=side*(.14*exp(-abs(p.z-belt)*15.)-.08*exp(-abs(p.z-belt-.10)*15.));
      float sweep=exp(-abs(R.z+.045-.09*R.x)*15.);
      float shoulder=exp(-abs(p.z-1.015+.036*p.x)*20.)*side;
      rgb=base*value+gloss*(.052*env+(.127*band+.144*rim+.126*sweep+.122*shoulder)*vec3(.88,.95,1.))+more;
      // The glass option follows the roof crown between the rails. Leave the
      // painted rear crosspiece, fin and the stop-light spoiler in body colour.
      if(finish==2 && wrapOn==0 && p.z>1.625 && abs(p.y)<.58 && p.x> -1.195 && p.x<.164){
        float pane=step(.008,abs(p.x+.49))*step(abs(p.y),.541);
        float reflection=smoothstep(-.22,-.145,p.x-.41*p.y)-smoothstep(.015,.091,p.x-.41*p.y);
        rgb=vec3(.025,.029,.038)+pane*vec3(.043,.052,.064)+(.035*band+.063*reflection)*pane;
      }
    }else if(m==3||m==7){
      bool wheel=abs(p.y)>.84 && p.z<.70 && abs(p.x)>.96 && abs(p.x)<1.81;
      rgb+=vec3(.15,.16,.17)*smoothstep(.14,.33,p.z);
      if(wheel)rgb=mix(vec3(.16,.165,.176),rgb,m==3?.73:.32);
      if(p.x>2.21 && p.z>.72 && p.z<1.008 && abs(p.y)<.63 && m==7)rgb*=.42;
      if(p.x< -2.18 && p.z<.43)rgb+=vec3(.16);
      if(abs(p.x)>2.27 && abs(p.y)<.245 && m==3 && ((p.x<0. && p.z>.91 && p.z<1.05)||(p.x>0. && p.z>.46 && p.z<.61)))
        rgb=vec3(.73,.76,.79)*(.82+.15*sky);
      if(abs(p.y)<.13 && p.z>.924)rgb=vec3(.8,.84,.88)-.28*band;
    }else if(m==2){
      float horizon=smoothstep(.14,.6,R.z)*(p.x< -1.85?.33:1.);
      rgb=vec3(.043,.051,.064)+(.064*band+.075*rim+.026*sky+.096*horizon)*vec3(.69,.84,1.);
      if(abs(p.y)>.71 && p.z>1.13 && p.z<1.55){
        float sheen=smoothstep(1.18,1.55,p.z)*.18+.11*exp(-abs(p.z-.17*p.x-1.37)*18.);
        rgb+=sheen*vec3(.84,.91,1.);
      }
    }else if(m==1 && abs(p.y)>.946 && p.z<.65 && abs(p.x)>.96 && abs(p.x)<1.75){
      rgb+=vec3(.079,.081,.09);
    }else if(m==6){
      rgb+=.044*sky;
    }else if(m==5 && p.x>0.){
      rgb+=.14*vec3(.86,.94,1.);
    }else if(facelift && (m==4||m==5) && p.x< -1.9 && p.z>.80 && p.z<1.18){
      rgb=faceliftLens(turn,band);
    }else if(facelift && m==4 && p.z<.65){
      rgb=vec3(.25,.015,.022)+.022*band;
    }else if(m==4){
      // Low reflectors do not light with the brakes.
      float brake=step(.9,lamps.x);
      float centre=abs(p.y)<.775?.721:.853;
      float led=1.-smoothstep(.005,.042,abs(abs(p.y)-centre));
      led=max(led,smoothstep(.925,.955,p.z));
      if(p.z>1.35)rgb=vec3(.085,.036,.044)+brake*vec3(1.,.06,.075);
      else rgb=vec3(.17+.204*led,.013,.029)+.048*band+lamps.x*vec3(.49+.41*led,.016+.097*led,.018);
      if(abs(p.y)>.90)rgb*=.41;
      else if(p.z<1.01 && p.z>.697){
        float row=fract((p.z-.44*abs(p.y))*37.);
        float crisp=1.-smoothstep(.004,.014,fwidth(p.z));
        float rib=smoothstep(.08,.19,row)-smoothstep(.31,.43,row);
        rgb*=mix(1.,.49+.43*rib+.37*lamps.x,crisp);
        rgb.r+=.24*rib*crisp;
        if(abs(p.y)<.77)rgb*=.78;
      }
      if(p.z<.45)rgb=vec3(.27,.018,.029);
    }else if(m==5 && p.x<0.)rgb=vec3(.071,.062,.068)+.037*band;
  }
  if(facelift && p.x< -1.9){
    float y=abs(p.y);
    if(p.z>1.33){
      // Thin stop bar under the spoiler, independent of position lamps.
      float d=length(vec2(max(0.,y-.352),p.z-1.55));
      if(lamps.x>.9){
        rgb+=vec3(.62,.014,.009)*exp(-d*35.);
        if(p.x< -2.08)rgb=mix(rgb,vec3(1.,.165,.069),1.-smoothstep(.007,.013,d));
      }
    }else if(p.z>.68 && p.z<1.29 && (m==0||m==1||m==2)){
      float dz=max(0.,abs(p.z-.978)-.088);
      if(lamps.x>.9)rgb+=vec3(.26,.009,.005)*exp(-length(vec2(y-.818,dz))*31.);
      if(turn)rgb+=vec3(.42,.144,.002)*exp(-length(vec2(y-.671,dz))*24.);
    }
  }else if(!facelift && sorento && lamps.x>.9 && p.x< -1.94 && (m==0||m==2||m==1)){
    float lens=length(vec2(max(0.,abs(p.y)-.33),p.z-1.546));
    float edge=length(vec2(abs(abs(p.y)-.794),max(0.,abs(p.z-.835)-.115)));
    rgb+=vec3(.39,.012,.021)*(exp(-lens*24.)+.56*exp(-edge*13.));
  }
  if(facelift && abs(p.y)>.96 && p.z>1.18 && p.z<1.25 && p.x>.55 && p.x<.76){
    if(m==5||m==7)rgb=turn?vec3(1.,.69,.04):vec3(.37,.39,.43);
    if(turn){
      float tip=smoothstep(.98,1.041,abs(p.y));
      rgb+=tip*vec3(1.2,.66,.012)*exp(-abs(p.z-1.214)*76.);
    }
  }else if(facelift && p.x>1.66 && abs(p.y)>.42 && p.z>.70 && p.z<1.05 && (m==1||m==2||m==5||m==7||m==8)){
    rgb=frontLens(rgb);
  }else if(turn && m==5 && abs(p.y)>.5 && !facelift)rgb=vec3(1.,.58,.035);
  color=vec4(rgb,1.);
}`;

// Only these two pre-baked models use the larger, fixed-size articulated mesh.
export function validMesh(data,id) {
  if(Object.hasOwn(joints,id)){
    const bytes=joints[id].triangles.reduce((sum,n)=>sum+30*n,0);
    return Object.prototype.toString.call(data)==='[object ArrayBuffer]' && bytes<=3900000 && data.byteLength===bytes;
  }
  return Object.prototype.toString.call(data)==='[object ArrayBuffer]' && data.byteLength>=30 && data.byteLength<=600000 && data.byteLength%30===0;
}
let gpu=null, request=null, failed='', revision=0;
export const showroomRevision=()=>revision;
function createGPU(doc){
  const canvas=doc.createElement('canvas');
  const gl=canvas.getContext('webgl2',{alpha:true,antialias:true});
  if(!gl)throw Error('WebGL unavailable');
  const program=gl.createProgram();
  for(const [kind,src] of [[gl.VERTEX_SHADER,vert],[gl.FRAGMENT_SHADER,showroomFragment]]){
    const shader=gl.createShader(kind);
    gl.shaderSource(shader,src);gl.compileShader(shader);
    gl.attachShader(program,shader);gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);gl.enable(gl.DEPTH_TEST);
  gl.bindBuffer(gl.ARRAY_BUFFER,gl.createBuffer());
  for(const [i,size,type,offset] of [[0,3,gl.SHORT,0],[1,3,gl.BYTE,6],[2,1,gl.UNSIGNED_BYTE,9]]){
    gl.enableVertexAttribArray(i);
    gl.vertexAttribPointer(i,size,type,i===1,10,offset);
  }
  const loc=name=>gl.getUniformLocation(program,name);
  canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();revision++;});
  canvas.addEventListener('webglcontextrestored',()=>{gpu=null;revision++;});
  return {gl,canvas,loc,id:'',count:0};
}
// Bound by the fixed catalog. Retain packed bytes, but only upload the selected
// car to the shared GPU. A late load must never replace a newer selection.
const buffers=new Map();
function readMesh(id){
  if(!Object.hasOwn(showroomModels,id))return Promise.reject(Error('Unknown model'));
  if(!buffers.has(id)){
    const controller=new AbortController();
    const timer=setTimeout(()=>controller.abort(),8000);
    const fetchMesh=async url=>{
      const response=await fetch(url,{signal:controller.signal,cache:'no-cache',credentials:'same-origin'});
      if(!response.ok)throw Error('Missing model');
      const data=await response.arrayBuffer();
      if(!validMesh(data,id))throw Error('Invalid mesh');
      return data;
    };
    const pending=fetchMesh('/assets/showroom/'+id+'.bin')
      .catch(error=>{
        // A previous APK may supply the old chassis with different joint ranges.
        if(id!=='sorento'||controller.signal.aborted)throw error;
        return fetchMesh('/cockpit/models/sorento.bin');
      })
      .catch(error=>{buffers.delete(id);throw error;}).finally(()=>clearTimeout(timer));
    buffers.set(id,pending);
  }
  return buffers.get(id);
}
export async function preloadShowroom(){
  const queue=Object.keys(showroomModels);
  async function fill(){
    while(queue.length){
      try{await readMesh(queue.shift());}catch{/* The next selection can retry. */}
    }
  }
  await Promise.all([fill(),fill()]);
}
function load(id,doc){
  if(request?.id===id || failed===id)return;
  const pending={id};
  request=pending;
  readMesh(id).then(data=>{
      if(request!==pending)return;
      gpu??=createGPU(doc);
      const {gl}=gpu;
      if(gl.isContextLost())return;
      const geometry=withFrontGuides(data,id);
      gl.bufferData(gl.ARRAY_BUFFER,geometry,gl.STATIC_DRAW);
      const body=bodySize(data);
      Object.assign(gpu,{id,count:geometry.byteLength/10,height:body[2],body,data});
      revision++;
      doc.dispatchEvent(new Event('carrot:showroomready'));
    }).catch(()=>{if(request===pending)failed=id;})
    .finally(()=>{if(request===pending)request=null;});
}

// Copy the same rendered view to the existing Canvas surface, preserving gesture and hotspot coordinates.
export function drawShowroom(ctx,project,skin,lamps={}){
  const id=skin?.id,doc=ctx.canvas?.ownerDocument;
  if(!doc || !Object.hasOwn(showroomModels,id))return false;
  if(request && request.id!==id)request=null;
  if(gpu?.id!==id){load(id,doc);return false;}
  const {gl,canvas,loc,count,height,body}=gpu;
  if(gl.isContextLost())return false;
  const [x,y,z]=project.view, r=Math.hypot(x,y);
  const w=ctx.canvas.width,h=ctx.canvas.height;
  if(!r||!w||!h)return false;
  if(w!==canvas.width||h!==canvas.height){canvas.width=w;canvas.height=h;}
  gl.viewport(0,0,w,h);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  gl.uniform3f(loc('rightDir'),-y/r,x/r,0);
  gl.uniform3f(loc('upDir'),-x*z/r,-y*z/r,r);
  gl.uniform3f(loc('eye'),x,y,z);
  const fit=id==='qt500'?1.23:id.startsWith('staria')?1.08:1;
  const scale=(project.zoom||1)*Math.min(w/5.35,h/(z>.4?3.96:2.94))/fit;
  gl.uniform2f(loc('scale'),2*scale/w,2*scale/h);
  gl.uniform1f(loc('roof'),height);
  gl.uniform1i(loc('sorento'),Object.hasOwn(joints,id)?1:0);
  gl.uniform1i(loc('facelift'),id==='sorento'?1:0);
  gl.uniform1i(loc('tailOn'),lamps.tail?1:0);
  gl.uniform1i(loc('finish'),finishes.indexOf(finishValue(skin.finish)));
  gl.uniform1i(loc('livery'),liveryIndex(skin));
  const wrap=wrapValues(skin.wrap);
  for(const name of ['wrapOn','wrapPattern','wrapFilm_'])gl.uniform1i(loc(name),wrap[name]);
  for(const name of ['wrapSecond','wrapAccent','wrapRoof','wrapRims'])gl.uniform3fv(loc(name),wrap[name]);
  gl.uniform1f(loc('wrapGlass'),wrap.wrapGlass);
  gl.uniform3fv(loc('wrapBody'),body);
  const hex=skin.paint||'#e7edf4';
  gl.uniform3fv(loc('paint'),[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255));
  gl.uniform3fv(loc('frontLight'),frontLampLevels(lamps));
  gl.uniform4f(loc('lamps'),lamps.brake?1:lamps.tail ? .32 : 0,lamps.highBeam||lamps.lowBeam?1:0,lamps.left?1:0,lamps.right?1:0);
  gl.drawArrays(gl.TRIANGLES,0,count);
  ctx.save();ctx.resetTransform();ctx.drawImage(canvas,0,0);ctx.restore();
  return true;
}

// The cluster and vehicle inspector share a single decoded asset and request.
export function drivingSurface(doc,id){
  if(!Object.hasOwn(showroomModels,id))return null;
  if(gpu?.id!==id){load(id,doc);return null;}
  return {id,height:gpu.height,body:gpu.body,data:gpu.data};
}
