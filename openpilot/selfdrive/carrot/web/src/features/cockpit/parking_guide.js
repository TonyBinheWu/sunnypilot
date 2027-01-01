import {sensorWords} from './reverse_view.js';
// Steps for the driver into a painted space: what to do now, the steering wheel, the gear and the way from above. Display only, the driver does it all.
const finite=Number.isFinite,RO=.93,NOSE=.85,HALF=.94,K=46; // m, and units of the picture per m
const numbers=(row,n)=>Array.isArray(row)&&row.length>=n&&row.slice(0,n).every(finite);
const LEVELS=['','#f2c200','#ff7a00','#e8231c'];

export const REASONS={near:'離車格太近，往外開一點',narrow:'這格太窄',angle:'車身再擺正一點',far:'再靠近車格一點',gone:'找不到這一格了',
  lost:'車輛資料中斷，提示已結束',fast:'車速太快，提示已結束',taken:'這格有車，提示已結束',
  away:'開太遠，這格要重新記',unsure:'收不到轉向感應器，位置不準',inward:'車頭朝內停的格子還不能帶',not_now:'現在不能用，請停穩再試'};
// On the way out of a space that is kept: title, words below
const OUT={out:['方框記住了','直直往前開出去'],turn:['轉進走道','開到跟車格垂直'],stop:['停一下','看這裡倒不倒得進去'],ready:['可以了','踩住煞車，按「倒回這格」'],
  ahead:['再往前一點','停穩再看一次'],behind:['再後退一點','停穩再看一次'],near:['這裡倒不進去',REASONS.near],far:['這裡倒不進去',REASONS.far],angle:['這裡倒不進去',REASONS.angle],narrow:['這裡倒不進去',REASONS.narrow]};

/** The answer of the device, null when it is not what we expect. */
export function readGuide(value){
  if(!value||typeof value!=='object')return null;
  if(!value.phase)return {phase:null,ended:REASONS[value.ended]?value.ended:null,reason:REASONS[value.reason]?value.reason:null,offers:(Array.isArray(value.offers)?value.offers:[]).filter(Number.isInteger),keep:value.keep===true};
  if(!['forward','turn','swing','steer','back','straighten','straight','done','kept'].includes(value.phase)||value.phase==='kept'&&!OUT[value.hint])return null;
  if(!numbers(value.pose,3)||!numbers(value.start,3)||!Array.isArray(value.way)||!value.way.every(p=>numbers(p,3))||![value.width,value.depth,value.base,value.angle,value.target].every(finite))return null;
  return {...value,ahead:(Array.isArray(value.ahead)?value.ahead:[]).filter(p=>numbers(p,3)),stop:numbers(value.stop,3)?value.stop:value.start,row:(Array.isArray(value.row)?value.row:[]).filter(r=>numbers(r,4)),zones:Array.isArray(value.zones)&&value.zones.length===6?value.zones:null,left:finite(value.left)?value.left:null,off:numbers(value.off,3)?value.off:[0,0,0],driven:finite(value.driven)?value.driven:0};
}

/** What the driver has to do now: words, the gear that is missing and whether the steering wheel is right. gear: of the car. */
export function guideStep(g,gear){
  const side=g.target>0?'左':'右',more=g.target>g.angle?'左':'右';
  const wheel=g.steady?'方向盤角度正確':more==='左'?'還要再往左':'還要再往右';
  if(g.close)return {title:'停！',sub:'30 公分內有東西',wheel:'先看清楚四周',alarm:true};
  switch(g.phase){
    case 'kept':return {title:OUT[g.hint][0],sub:OUT[g.hint][1],wheel:'',left:g.left,ok:true,ready:g.hint==='ready'};
    case 'forward':{
      const back=g.left<-.15,here=Math.abs(g.left)<=.15;
      if(here)return {stop:true,title:'停',sub:'停穩再打方向盤',wheel:'方向盤先不要動',ok:true};
      return {title:back?'慢慢往後':'慢慢往前',sub:'開到藍框再停',wheel:g.steady?'方向盤保持正的':wheel,ask:back?'reverse':'drive',left:Math.abs(g.left),ok:g.steady};
    }
    case 'turn':return g.steady?{title:'慢慢往前',sub:'方向盤不要動',wheel,ask:'drive',ok:true}
      :{title:side==='左'?'停，往左打':'停，往右打',sub:'先把車頭甩出去',wheel,ask:'drive'};
    case 'swing':return Math.abs(g.left)<=.15||g.left<0?{stop:true,title:'停',sub:'停穩再打方向盤',wheel:'方向盤先不要動',ok:true}
      :{title:'慢慢往前',sub:g.steady?'方向盤不要動':wheel,wheel,ask:'drive',left:g.left,ok:g.steady};
    case 'steer':return g.steady?{title:'換 R 檔',sub:'方向盤不要動',wheel,ask:'reverse',ok:true}
      :{title:g.full?(side==='左'?'停，往左打到底':'停，往右打到底'):(side==='左'?'停，往左打':'停，往右打'),sub:'打好再換 R 檔',wheel,ask:gear==='reverse'?null:'reverse'};
    case 'back':return {title:'慢慢倒車',sub:g.steady?'方向盤不要動':wheel,wheel,ask:'reverse',left:g.left,ok:g.steady};
    case 'straighten':return {stop:true,title:'停，方向盤回正',sub:'回正再繼續倒車',wheel:g.steady?'方向盤角度正確':wheel,ok:g.steady};
    case 'straight':return {title:'直直倒車',sub:g.crooked?'車身有點歪，看後照鏡修正':'看後方慢慢退',wheel:'方向盤保持正的',ask:'reverse',left:g.left,ok:g.steady};
    default:return {title:'停好了',sub:g.kept&&gear==='park'?'跟剛才停的位置比':g.crooked?'車身有點歪，可以再調整':'請打 P 檔',wheel:'方向盤保持正的',ask:'park',ok:true};
  }
}

// The space keeps its place on the picture. Our lane is drawn upwards, so a space on our left lies on the left as well.
function view(g){
  const flip=g.start[2]>0?1:-1; // the open end points to the right of the picture when the space is on our left
  const at=(u,v)=>[flip*(u-2.2)*K,-flip*v*K];
  return {at,turn:h=>-(h+(flip>0?0:Math.PI))*180/Math.PI,flip};
}
const f=n=>n.toFixed(1);
function vehicle(x,y,turn,base,body){
  const length=NOSE+base+RO;
  return `<g transform="translate(${f(x)} ${f(y)}) rotate(${f(turn)})">${body(length)}</g>`;
}
function zoneBands(base,zones){
  if(!zones)return '';
  let out='';
  zones.forEach((level,zone)=>{
    const front=zone<3,side=zone%3-1,d=front?1:-1,cx=front?base+NOSE-.55:-RO+.55;
    for(let band=0;band<3;band++){
      const r=.86+band*.34,lit=level>0&&band>=3-level,at=a=>`${f((cx+d*r*Math.cos(a))*K)} ${f(side*(.39+r*Math.sin(a))*K)}`;
      out+=`<path d="${side?`M${at(.13)}A${f(r*K)} ${f(r*K)} 0 0 ${d*side>0?1:0} ${at(1.2)}`:`M${f((cx+d*r)*K)} ${f(-.36*K)}V${f(.36*K)}`}" stroke="${lit?LEVELS[level]:'#7d8a96'}" stroke-opacity="${lit?.95:.22}"/>`;
    }
  });
  return `<g fill="none" stroke-width="${f(.27*K)}">${out}</g>`;
}
/** How far off the kept space: what the driver sees when he sits in it. In centimetres or inches. */
export function keptResult([side,turned,short],tr=text=>text,metric=true){
  const size=cm=>metric?Math.abs(cm)+' cm':Math.round(Math.abs(cm)/2.54)+' in';
  return {where:`${tr(side>0?'偏左':'偏右')} ${size(side)} · ${tr('歪')} ${Math.abs(turned)}°`,deep:`${tr(short>0?'少倒':'多倒')} ${size(short)}`};
}
/** Wider while the car is far from a kept space. */
export function guideBox(g){
  const box=[-450,-450,840,740];if(g.phase!=='kept')return box.join(' ');
  const [x,y]=view(g).at(g.pose[0],g.pose[1]),pad=5*K,left=Math.min(box[0],x-pad),top=Math.min(box[1],y-pad),right=Math.max(390,x+pad),bottom=Math.max(290,y+pad);
  return [left,top,right-left,bottom-top].map(Math.round).join(' ');
}
/** The picture from above as SVG. */
export function guidePicture(g,alarm=false){
  const {at,turn}=view(g),line=(points,extra)=>`<polyline points="${points.map(p=>at(...p).map(f).join(',')).join(' ')}" fill="none" ${extra}/>`;
  const box=(u,v,h,w,d)=>[[0,-w/2],[0,w/2],[-d,w/2],[-d,-w/2]].map(([a,b])=>[u+a*Math.cos(h)-b*Math.sin(h),v+a*Math.sin(h)+b*Math.cos(h)]);
  const area=(points,extra)=>`<polygon points="${points.map(p=>at(...p).map(f).join(',')).join(' ')}" ${extra}/>`;
  let out='';
  for(const [u,v,h,depth,taken] of g.row){
    out+=line([...box(u,v,h,g.width,depth)].slice(2).concat([box(u,v,h,g.width,depth)[0]]),'class="paint"')+line(box(u,v,h,g.width,depth).slice(1,3),'class="paint"');
    if(taken)out+=area(box(u-.55*Math.cos(h),v-.55*Math.sin(h),h,1.35,4.1),'class="other"');
  }
  out+=area(box(0,0,0,g.width-.16,g.depth),`class="mine${g.kept?' kept':''}"`);
  const trace=(way,end=-RO)=>[-HALF,HALF].map(side=>line(way.map(([u,v,h])=>[u+end*Math.cos(h)-side*Math.sin(h),v+end*Math.sin(h)+side*Math.cos(h)]),`class="way${alarm?' stop':''}"`)).join('');
  const ahead=['forward','turn','swing'].includes(g.phase);
  if(ahead&&g.ahead.length)out+=trace(g.ahead,g.base+NOSE);else if(!ahead&&g.way.length>1)out+=trace(g.way);
  const shape=(pose,body)=>vehicle(...at(pose[0],pose[1]),turn(pose[2]),g.base,body),body=length=>`<rect x="${f(-RO*K)}" y="${f(-HALF*K)}" width="${f(length*K)}" height="${f(2*HALF*K)}" rx="22"`;
  if(g.phase==='turn'||g.phase!=='done'&&ahead&&Math.abs(g.left)>.15)out+=shape(g.stop,l=>body(l)+' class="goal"/>');
  out+=shape(g.pose,l=>zoneBands(g.base,g.zones)+body(l)+' class="own"/>'+`<path class="glass" d="M${f(2.35*K)} ${f(-.74*K)}Q${f(2.75*K)} 0 ${f(2.35*K)} ${f(.74*K)}L${f(1.55*K)} ${f(.62*K)}Q${f(1.75*K)} 0 ${f(1.55*K)} ${f(-.62*K)}ZM${f(-.35*K)} ${f(-.62*K)}Q${f(-.5*K)} 0 ${f(-.35*K)} ${f(.62*K)}L${f(.15*K)} ${f(.56*K)}V${f(-.56*K)}Z"/><path d="M${f(-RO*K+3)} ${f(-.75*K)}v${f(.35*K)}M${f(-RO*K+3)} ${f(.4*K)}v${f(.35*K)}" stroke="#d3150f" stroke-width="6" stroke-linecap="round"/>`);
  return out;
}
/** The steering wheel as it stands now, with an arrow to where it has to go. Angles are told to the left. */
export function guideWheel(g,ok){
  let out='';
  if(!g.steady){
    const d=g.target>g.angle?-1:1,r=112,end=-Math.PI/2+d*Math.min(2,.5+Math.abs(g.target-g.angle)/180),x=r*Math.cos(end),y=r*Math.sin(end);
    out+=`<path d="M0 ${-r}A${r} ${r} 0 0 ${d>0?1:0} ${f(x)} ${f(y)}" fill="none" stroke="#ffb300" stroke-width="15" stroke-linecap="round"/><path transform="translate(${f(x)} ${f(y)}) rotate(${f((end+d*Math.PI/2)*180/Math.PI)})" d="M-4-21L30 0-4 21Z" fill="#ffb300"/>`;
  }
  const c=ok?'#39d08f':'#fff';
  return out+`<g transform="rotate(${f(-g.angle%360)})" fill="none" stroke="${c}"><circle r="74" stroke-width="17"/><path d="M-68 0H68M0 0V68" stroke-width="15"/><circle r="21" fill="${c}" stroke="none"/></g>`;
}

/** Shows it in a box of the page. send(action, space) asks the device. */
export function createParkingGuide(root,{tr=text=>text,send,toast=()=>{},voice=null,now=()=>performance.now()}){
  const find=name=>root.querySelector(`[data-guide=${name}]`),offer=find('offer'),pane=find('pane'),write=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
  let drawn='',shown=null,choice=0,offers=[],busy=false,told=null;
  const ask=async(action,space)=>{if(busy)return;busy=true;try{await send(action,space);if(action!=='stop')voice?.begin(now());}catch(error){toast(tr(REASONS[error?.message]||'沒有成功，請再試一次'));}finally{busy=false;}};
  find('start').onclick=()=>{if(offers.length)ask('start',offers[choice%offers.length]);};
  find('next').onclick=()=>{choice++;};
  find('stop').onclick=()=>{voice?.end();ask('stop');};
  find('keep').onclick=()=>ask('keep');
  find('back').onclick=()=>ask(shown?.phase==='done'?'again':'back');
  return {
    /** value: of the device, car: a valid carState or null. Returns whether the guide is open. */
    update(value,car,metric=true,{lang='zh-tw',quiet=false}={}){
      const g=car?readGuide(value):null,aloud=step=>voice?.update(now(),shown,step,{speed:Math.abs(car?.vEgo||0),lang,metric,quiet,data:!!g,ended:g&&!g.phase&&g.ended?tr(REASONS[g.ended]):''}),slow=car&&Math.abs(car.vEgo)<3.4&&car.gearShifter==='drive';
      if(g&&!g.phase){if(g.ended&&g.ended!==told)toast(tr(REASONS[g.ended]));told=g.ended;}
      shown=g?.phase?g:null;offers=!shown&&slow&&g?g.offers:[];
      const keep=!shown&&g?.keep===true&&car.gearShifter==='park'&&!offers.length;
      offer.hidden=!offers.length&&!keep;find('start').hidden=!offers.length;find('keep').hidden=!keep;find('next').hidden=offers.length<2;pane.hidden=!shown;
      if(!shown){aloud(null);drawn='';if(!offers.length)choice=0;return false;}
      const step=guideStep(g,car.gearShifter);if(step.alarm)step.near=(sensorWords(g.zones)?.where||[]).map(tr).join(' ');aloud(step);
      const key=JSON.stringify([g,car.gearShifter,Math.round(car.vEgo*3.6)]);
      if(key===drawn)return true;drawn=key;
      pane.dataset.alarm=String(step.alarm===true);
      write(find('title'),tr(step.title));const near=step.alarm?sensorWords(g.zones):null;write(find('sub'),near?near.where.map(tr).join(' · ')+'  '+tr(near.away):tr(step.sub));const off=g.kept&&g.phase==='done'?keptResult(g.off,tr,metric):null;
      write(find('wheelText'),off?off.where:g.phase==='kept'?tr('已開')+' '+(metric?g.driven.toFixed(0)+' m':Math.round(g.driven*3.281)+' ft'):tr(step.wheel));
      find('back').hidden=!(off||step.ready);write(find('back'),tr(off?'再試一次':'倒回這格'));write(find('stop'),tr(g.phase==='kept'?'取消':'結束提示'));pane.dataset.kept=String(g.phase==='kept');find('picture').ownerSVGElement?.setAttribute('viewBox',guideBox(g));
      find('wheel').innerHTML=guideWheel(g,step.ok===true);find('picture').innerHTML=guidePicture(g,step.alarm===true);
      for(const b of find('gears').children){const own={P:'park',R:'reverse',N:'neutral',D:'drive'}[b.textContent];b.dataset.on=String(own===car.gearShifter);b.dataset.ask=String(own===step.ask&&own!==car.gearShifter);}
      const far=step.left===undefined||step.left===null?'':metric?step.left.toFixed(1)+' m':Math.round(step.left*3.281)+' ft';
      write(find('left'),far&&tr('約')+' '+far);
      write(find('swing'),off?off.deep:g.phase==='kept'?tr('開超過 60 公尺會失效'):['turn','steer'].includes(g.phase)&&g.swing>=.3?tr((g.target>0)===(g.phase==='steer')?'車頭會往右多掃出':'車頭會往左多掃出')+' '+(metric?g.swing.toFixed(1)+' m':Math.round(g.swing*3.281)+' ft'):g.kept?tr('不知道格子裡有沒有車或人'):tr(g.zones||!['back','straighten','straight'].includes(g.phase)?'方向盤和煞車由你操作':'感應器沒有資料，請自己看'));
      return true;
    },
    spaceOffered:()=>offers.length?offers[choice%offers.length]:null,
    close(){offer.hidden=pane.hidden=true;drawn='';shown=null;},
  };
}
