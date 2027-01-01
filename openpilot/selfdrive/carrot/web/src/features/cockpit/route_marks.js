// The next turn of the route in the 3D driving view: standing arrows into the other road and a plate with its name. Display only.
// The same route and plate as in the live picture, see cab/ar_route.js.
import {standingPlaces} from '../drive/contents/vision/ar_arrows.js';

const POOL=6,SIZE=1.5,WIDE=512,TALL=168,FAR=85,ASIDE=11,BLUE='#35b6ff'; // m: where the plate of a turn stands that is still too far to be seen
const ARROW=[[-.75,1],[0,1],[.75,0],[0,-1],[-.75,-1],[0,0]];
const SIGN=[[-.42,.5],[-.42,-.12],[-.2,-.36],[.12,-.36],[.12,-.62],[.58,-.2],[.12,.22],[.12,-.06],[-.1,-.06],[-.1,.5]];

export function createRouteMarks(T,doc){
  const group=new T.Group(),arrows=[],shape=new T.Shape(ARROW.map(([u,v])=>new T.Vector2(u,v))),face=new T.ShapeGeometry(shape);
  // The shape stands across the road: its width is y, its height z
  face.applyMatrix4(new T.Matrix4().set(0,0,1,0, 1,0,0,0, 0,1,0,0, 0,0,0,1));
  const fill=new T.MeshBasicMaterial({color:BLUE,side:T.DoubleSide,depthTest:false,transparent:true,fog:false}),edge=new T.MeshBasicMaterial({color:'#eaf8ff',side:T.DoubleSide,depthTest:false,transparent:true,fog:false});
  for(let i=0;i<POOL;i++){
    const node=new T.Group(),rim=new T.Mesh(face,edge),body=new T.Mesh(face,fill);
    rim.scale.setScalar(1.14);rim.renderOrder=23;body.renderOrder=24;node.add(rim,body);node.visible=false;group.add(node);arrows.push(node);
  }
  const canvas=doc.createElement('canvas');canvas.width=WIDE;canvas.height=TALL;
  const texture=new T.CanvasTexture(canvas);texture.colorSpace=T.SRGBColorSpace;
  const plate=new T.Sprite(new T.SpriteMaterial({map:texture,depthTest:false,depthWrite:false,transparent:true,fog:false}));
  plate.renderOrder=25;plate.visible=false;group.add(plate);group.visible=false;
  let written='';
  function write(sign,side){
    const key=[sign.name,sign.far,side].join('|');if(key===written)return;written=key;
    const c=canvas.getContext('2d');if(!c)return;
    c.clearRect(0,0,WIDE,TALL);c.beginPath();c.roundRect(5,5,WIDE-10,TALL-10,30);c.fillStyle='#15497f';c.fill();c.lineWidth=6;c.strokeStyle='#fff';c.stroke();
    c.textAlign='left';c.textBaseline='middle';const room=WIDE-200,line=(text,size,y,color)=>{c.font=`700 ${size}px system-ui,sans-serif`;c.fillStyle=color;c.fillText(text,34,y,room);};
    if(sign.name){line(sign.name,66,60,'#fff');line(sign.far,46,121,'#cfe6fa');}else line(sign.far,72,TALL/2+2,'#fff');
    const flip=side==='left'?-1:1;c.beginPath();SIGN.forEach(([u,v],i)=>c[i?'lineTo':'moveTo'](WIDE-80+flip*u*92,TALL/2+v*92));c.closePath();c.fillStyle='#fff';c.fill();
    texture.needsUpdate=true;
  }
  return {group,
    /** route: as for the live picture, null for none. moved: m driven since it was worked out. */
    update(route,moved=0){
      const sign=route?.sign?.far&&route.side?route.sign:null,places=sign&&route.along?standingPlaces(route):[];
      arrows.forEach((node,i)=>{
        const p=places[i],x=p?p.x-moved:0;node.visible=!!p&&x>2;
        if(node.visible){node.position.set(x,p.y,1.1*SIZE);node.scale.set(1,route.side==='left'?-SIZE:SIZE,SIZE);}
      });
      plate.visible=!!sign;
      if(sign){
        write(sign,route.side);
        const first=places[0],side=route.side==='left'?-1:1,x=Math.max(14,first?first.x-moved:FAR),y=first?first.y+side*3:side*ASIDE,wide=Math.max(8,Math.min(26,x*.25+5));
        plate.position.set(x,y,3.4+wide*.28);plate.scale.set(wide,wide*TALL/WIDE,1);
      }
      group.visible=!!sign;return group.visible;
    },
    dispose(){face.dispose();fill.dispose();edge.dispose();texture.dispose();plate.material.dispose();group.clear();}};
}
