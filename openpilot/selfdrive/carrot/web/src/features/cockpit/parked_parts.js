import * as T from 'three';

// Display geometry in sensor axes (+X forward, +Y right). Split the preloaded
// triangles against convex panel volumes once, preserving material slots and
// interpolating normals at every cut. Never move a whole triangle by centroid.
function split(poly,planes,rest){
  const distance=(q,v)=>q[0]*v[0]+q[1]*v[1]+q[2]*v[2]-q[3];
  for(const q of planes){
    if(poly.every(v=>distance(q,v)>0)){rest.push(poly);return null;}
  }
  for(const q of planes){
    if(poly.every(v=>distance(q,v)<=0))continue;
    const inside=[],outside=[];
    let a=poly[poly.length-1],da=distance(q,a);
    for(const b of poly){
      const db=distance(q,b);
      if((da<=0)!==(db<=0)){
        const p=a.map((n,i)=>n+(b[i]-n)*da/(da-db));
        inside.push(p);outside.push(p);
      }
      (db<=0?inside:outside).push(b);
      a=b;da=db;
    }
    if(outside.length>=3)rest.push(outside);
    if(inside.length<3)return null;
    poly=inside;
  }
  return poly;
}
const box=(x,X,y,Y,z,Z)=>[[1,0,0,X],[-1,0,0,-x],[0,1,0,Y],[0,-1,0,-y],[0,0,1,Z],[0,0,-1,-z]];

// The two imports retain the source panels as consecutive triangle ranges.
// Their joint attribute is already on the GPU, including glass, mirrors and
// trim. Pivot positions below are in metres in the mirrored scene basis.
function importedSorento(geometry,pe){
  const matrices=Array.from({length:8},()=>new T.Matrix4());
  const back=new T.Matrix4();
  function pivot(i,x,y,z,axis,angle){
    const matrix=matrices[i];
    if(!angle){matrix.identity();return;}
    if(axis==='z')matrix.makeRotationZ(angle);else matrix.makeRotationY(angle);
    matrix.setPosition(x,y,z).multiply(back.makeTranslation(-x,-y,-z));
  }
  function update({driver=0,door=0,frunk=0,trunk=0,charge=0}){
    pivot(1,.925,-.887,0,'z',1.23*driver);
    pivot(2,.925,.887,0,'z',-1.12*door);
    pivot(3,-.113,-.902,0,'z',.96*door);
    pivot(4,-.113,.902,0,'z',-.96*door);
    pivot(5,1.17,0,1.132,'y',-1.01*frunk);
    pivot(6,-1.825,0,1.577,'y',1.64*trunk);
    const side=pe?-1:1;
    pivot(7,-1.382,side*.925,1.01,'z',-side*1.29*charge);
  }
  return {geometry,matrices,update,shellCount:geometry.attributes.position.count};
}

export function buildParkedParts(source,id){
  if(id==='sorento'||id==='sorento2022')return importedSorento(source,id==='sorento');
  const {position,normal,slot}=source.attributes;
  source.computeBoundingBox();
  const {min,max}=source.boundingBox;
  const L=(max.x-min.x)/2,H=max.z;
  // Exclude projecting mirrors from the side sheet reference.
  let W=0;
  for(let i=0;i<position.count;i++)if(position.getZ(i)<H*.57)W=Math.max(W,Math.abs(position.getY(i)));
  const truck=['qt500','k2500','porter2'].includes(id);
  const van=id.startsWith('staria')||id==='carnival'||id==='custin';
  const sliding=van;
  const sport=['ev6','ioniq5','ioniq5n','sportage','tucson','tucsonpremium'].includes(id);
  const portRight=['ev6','ev9','ioniq5','ioniq5n'].includes(id);
  const side=portRight?1:-1;
  const portX=truck?.46:-.603,portZ=truck?.524:.553;
  const front=truck?.855:van?.50:.414,post=truck?.31:van?.035:-.055;
  const hood=truck?.88:van?.62:.465;
  const rear=truck?-.96:sport?-.645:van?-.82:-.749;
  const regions=[];
  const add=(bone,planes)=>regions.push({bone,planes});
  add(7,box(portX-.06,portX+.06,side===1?.8:-1.3,side===1?1.3:-.8,portZ-.052,portZ+.052));
  for(const s of [-1,1]){
    const y=s<0?[-1.4,-.61]:[.61,1.4];
    add(s<0?1:2,[...box(post,front,...y,truck?.38:.225,.918),
      [1,0,truck?.4:.88,front+.88*.67],[-1,0,-.19,-post-.19*.225]]);
    if(!truck)add(s<0?3:4,[...box(-.474,post,...y,.225,.918),
      [-1,0,-.51,.193],[1,0,0,post-.012]]);
  }
  add(5,[...box(hood,.954,-.76,.76,truck?.47:.535,.77),[.145,0,-1,truck?-.365:-.44]]);
  add(6,truck?box(-1.05,-.965,-1.01,1.01,.328,.58):
    [...box(-1.05,rear,-.686,.686,.37,1.04),[1,0,-(sport?.52:van?.25:.36),rear-(sport?.52:van?.25:.36)*.91]]);
  const vertices=[],normals=[],materials=[],bones=[];
  function emit(poly,bone,mat){
    for(let j=2;j<poly.length;j++)for(const v of [poly[0],poly[j-1],poly[j]]){
      vertices.push(v[0]*L,v[1]*W,v[2]*H);
      normals.push(v[3],v[4],v[5]);materials.push(mat);bones.push(bone);
    }
  }
  for(let i=0;i<position.count;i+=3){
    const face=[];
    for(let j=i;j<i+3;j++)face.push([position.getX(j)/L,position.getY(j)/W,position.getZ(j)/H,
      normal.getX(j),normal.getY(j),normal.getZ(j)]);
    let remaining=[face];
    const mat=slot.getX(i);
    if(face.some(v=>v[2]>.22))for(const region of regions){
      const rest=[];
      for(const poly of remaining){
        const panel=split(poly,region.planes,rest);
        if(panel)emit(panel,region.bone,mat);
      }
      remaining=rest;
      if(!remaining.length)break;
    }
    for(const p of remaining)emit(p,0,mat);
  }
  const shellCount=bones.length;
  // Cabin, stowage wells, inside door trim and socket sit behind the skin.
  function block(x,y,z,dx,dy,dz,mat=1,bone=0){
    const c=[x,y,z],r=[dx/2,dy/2,dz/2];
    for(let k=0;k<3;k++)for(const sign of [-1,1]){
      const n=[0,0,0];n[k]=k===1?-sign:sign;
      emit([[-1,-1],[1,-1],[1,1],[-1,1]].map(([a,b])=>{
        const v=[...c];v[k]+=sign*r[k];
        for(const [d,value] of [[1,a],[2,b]])v[(k+d)%3]+=value*r[(k+d)%3];
        return [...v,...n];
      }),bone,mat);
    }
  }
  const seat=truck?.48:.074;
  block(seat,0,truck?.42:.225,truck?.42:.98,1.55,.07);
  for(const s of [-1,1]){
    for(const x of truck?[seat]:[seat,-.30]){
      const z=truck?.16:0;
      block(x,s*.42,.355+z,.20,.47,.10,2);
      block(x-.09,s*.42,.51+z,.052,.46,.31);
      block(x-.095,s*.42,.715+z,.052,.26,.104,2);
      block(x-.094,s*.42,.66+z,.023,.12,.06,3);
    }
    const door=s<0?1:2;
    block((front+post)/2,s*.885,truck?.493:.433,(front-post)*.77,.055,truck?.14:.307,2,door);
    block((front+post)/2,s*.83,truck?.51:.457,.15,.054,.036,1,door);
    if(!truck)block(-.231,s*.888,.44,.229,.065,.274,2,door+2);
  }
  if(!truck){
    block(.40,0,.49,.13,1.48,.205);
    block((hood+.934)/2,0,.411,.934-hood,1.46,.068);
    for(const s of [-1,1])block((hood+.934)/2,s*.662,.505,.934-hood,.085,.167,2);
    block(.906,0,.49,.04,1.33,.152);
    block(-.693,0,.38,.477,1.41,.077);
    block(-.473,0,.527,.087,1.37,.34,2);
    for(const s of [-1,1])block(-.68,s*.668,.51,.37,.068,.24,1);
  }
  // A recessed socket and the cap's inner facing make the open angle legible.
  block(portX,side*.973,portZ,.105,.012,.086,2,7);
  block(portX,side*.89,portZ,.122,.061,.109,1);
  block(portX,side*.931,portZ,.056,.025,.067,2);
  for(const s of [-1,1])block(portX+.014*s,side*.95,portZ,.009,.026,.032,3);
  const geometry=new T.BufferGeometry();
  geometry.setAttribute('position',new T.Float32BufferAttribute(vertices,3));
  geometry.setAttribute('normal',new T.Float32BufferAttribute(normals,3));
  geometry.setAttribute('slot',new T.Uint8BufferAttribute(materials,1));
  geometry.setAttribute('joint',new T.Uint8BufferAttribute(bones,1));
  const matrices=Array.from({length:8},()=>new T.Matrix4());
  const translation=new T.Matrix4();
  function hinge(i,x,y,z,axis,angle){
    const m=matrices[i];
    if(axis==='z')m.makeRotationZ(angle);else m.makeRotationY(angle);
    m.setPosition(x*L,y*W,z*H);
    m.multiply(translation.makeTranslation(-x*L,-y*W,-z*H));
  }
  function update({door=0,frunk=0,trunk=0,charge=0}){
    for(const s of [-1,1]){
      const swing=1.11*door;
      hinge(s<0?1:2,front,s*.94,0,'z',-s*swing);
      const i=s<0?3:4;
      if(sliding)matrices[i].makeTranslation(-L*.36*door,s*.15*Math.min(1,4*door),0);
      else hinge(i,post,s*.94,0,'z',-s*.95*door);
    }
    hinge(5,hood,0,truck?.63:.666,'y',-1.01*frunk);
    hinge(6,rear,0,truck?.345:.935,'y',(truck?1.45:1.64)*trunk);
    hinge(7,portX+.06,side*.99,0,'z',-side*1.29*charge);
  }
  return {geometry,matrices,update,shellCount};
}
