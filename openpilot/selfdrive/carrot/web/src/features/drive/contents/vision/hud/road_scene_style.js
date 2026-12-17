// Display geometry in vehicle metres (forward, right, up).
// Both renderers sample only between consecutive observations.
export const roadColors = night => night
  ? {sky:'#313338',road:'#242529',verge:'#404145',edge:'#757579',lane:'#d2d2cf',path:'#40546b',near:'#47617b',chevron:'#6985a1'}
  : {sky:'#505257',road:'#333438',verge:'#56575a',edge:'#818184',lane:'#e7e5df',path:'#465b72',near:'#506c87',chevron:'#728eaa'};

const segmentCache=new WeakMap();
function segments(path) {
  if(!path||typeof path!=='object')return [];
  const cached=segmentCache.get(path);
  if(cached)return cached;
  const result=[];
  let lastEnd=-Infinity;
  for(let i=1;i<Math.min(path?.x?.length||0,path?.y?.length||0,256);i++){
    const a=path.x[i-1], b=path.x[i], y=path.y[i-1], z=path.y[i];
    if([a,b,y,z].every(Number.isFinite)&&a>=0&&a>=lastEnd&&b>a&&b<=100&&Math.abs(y)<=30&&Math.abs(z)<=30){
      result.push([a,b,y,z]);
      lastEnd=b;
    }
  }
  segmentCache.set(path,result);
  return result;
}

export function pathLateral(path,x) {
  for(const [a,b,y,z] of segments(path))if(x>=a&&x<=b)return y+(z-y)*(x-a)/(b-a);
  return null;
}

export function nearPathCar(object,path) {
  if(!['car','vehicle','truck','bus'].includes(object.kind)||(object.state && object.state!=='confirmed'))return false;
  const lateral=pathLateral(path,object.x);
  return lateral!==null&&Math.abs(lateral-object.y)<=1.25;
}

export function pathChevrons(path) {
  const triangles=[];
  const changing=Number.isFinite(path?.laneChangeFrame);
  const phase=changing?(path.laneChangeFrame%20)*3.5/20:0;
  for(let tip=3+phase;tip<=(changing?46:24);tip+=3.5){
    const base=tip+(changing?-1:1),tipY=pathLateral(path,tip),baseY=pathLateral(path,base);
    if(tipY===null||baseY===null)continue;
    // Reject a missing sample inside the glyph as well as at its endpoints.
    const contiguous=segments(path).filter(([a,b])=>a<Math.max(base,tip)&&b>Math.min(base,tip));
    if(!contiguous.length||contiguous.some((s,i)=>i&&s[0]!==contiguous[i-1][1]))continue;
    const z=.045, mid=[tip,tipY,z], back=[tip+(changing?-.64:.64),tipY+(baseY-tipY)*.64,z];
    for(const side of [-1,1]){
      const end=[base,baseY+side*.76,z], inner=[base,baseY+side*.42,z];
      triangles.push(...mid,...end,...inner,...mid,...inner,...back);
    }
  }
  return triangles;
}

export function nearPathSurface(path) {
  const out=[];
  for(const [a,b,y,z] of segments(path)){
    if(a>=13)break;
    const end=Math.min(b,13), ey=y+(z-y)*(end-a)/(b-a);
    const p=[a,y-.83,.034], q=[a,y+.83,.034], r=[end,ey+.83,.034], s=[end,ey-.83,.034];
    out.push(...p,...q,...r,...p,...r,...s);
  }
  return out;
}

export function forEachDash(path,dots,visit) {
  const period=dots?2:6;
  for(const [a,b,y,z] of segments(path)){
    const lateral=x=>y+(z-y)*(x-a)/(b-a);
    for(let start=Math.floor(a/period)*period;start<b;start+=period){
      const s=Math.max(a,start),e=Math.min(b,start+(dots ? .22 : 2.75));
      if(e>s)visit(s,lateral(s),e,lateral(e));
    }
  }
}

export function dashedRibbon(path,left,right,dots=false) {
  const points=[];
  forEachDash(path,dots,(s,y,e,z)=>{
    const sl=[s,y+left,.03],sr=[s,y+right,.03],el=[e,z+left,.03],er=[e,z+right,.03];
    points.push(...sl,...sr,...er,...sl,...er,...el);
  });
  return points;
}

export function isDashed(code){return Number.isInteger(code)&&code>=10&&code<=38&&code%10===0;}

// Project the four observed boundaries with a metric paint width, including the crossbars.
export function parkingOutline(corners, out=new Float32Array(72)) {
  if(!Array.isArray(corners)||corners.length!==4||!corners.every(p=>Array.isArray(p)&&p.length===2&&p.every(Number.isFinite)))return null;
  for(let i=0;i<4;i++){
    const [x,y]=corners[i],[endX,endY]=corners[(i+1)%4];
    const dx=endX-x,dy=endY-y,length=Math.hypot(dx,dy);
    if(length<.01)return null;
    const nx=-dy*.055/length,ny=dx*.055/length;
    const a=[x-nx,y-ny,.065],b=[x+nx,y+ny,.065],c=[endX+nx,endY+ny,.065],d=[endX-nx,endY-ny,.065];
    out.set([...a,...b,...c,...a,...c,...d],i*18);
  }
  return out;
}
