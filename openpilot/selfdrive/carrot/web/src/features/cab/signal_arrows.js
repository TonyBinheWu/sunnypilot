// Turn signals under the map: two arrows that only light the lamps, and who signals or why nobody does.
import {distanceText} from './route.js';

const REPEAT=1000,LOOK=700,NO_LIGHT=3500;
const WAITS={off:'目前沒有打燈',failed:'燈有異常，已停用',op:'等 op 啟動',bus:'收不到車輛訊號',route:'沒有導航',none:'下個路口不用打燈',done:'這個路口由你打燈'};

/** What the middle tells. tr gets every text as a whole, so that each language keeps its own order. */
export function signalText({on,by,driver,auto}={},km=true,tr=t=>t){
  if(on)return tr((by==='nav'?'導航：':'座艙：')+(on==='left'?'打左燈':'打右燈'));
  if(driver)return tr({left:'左方向燈亮著',right:'右方向燈亮著',both:'雙黃燈亮著'}[driver]);
  const [why,side,metres]=auto||[];
  return why==='wait'?tr(side==='left'?'N 後打左燈':'N 後打右燈').replace('N',()=>tr(distanceText(metres,km))):tr(WAITS[why]||'');
}

/** The car ends a press that is not repeated, so the lamp goes off when this screen is gone. */
export function createSignalArrows(target,{bar,json,post,tr,metric}){
  const arrows=[...bar.querySelectorAll('[data-arrow]')],middle=bar.querySelector('[data-auto]'),[text,small]=middle.children;
  let value=null,next=0,reading=false,press=null,note='',noteUntil=0;
  const release=()=>{if(press)target.clearInterval(press.timer);press=null;};
  const say=words=>{note=words;noteUntil=target.performance.now()+4000;show();};
  function show(){
    bar.hidden=!value;if(!value)return;
    for(const b of arrows){const side=b.dataset.arrow;b.setAttribute('aria-pressed',String(value.on===side));b.dataset.lit=String([side,'both'].includes(value.on||value.driver));b.dataset.waiting=String(press?.side===side&&!press.lit);}
    const on=value.auto?.[0]!=='off';
    text.textContent=note&&target.performance.now()<noteUntil?tr(note):signalText(value,metric(),tr);
    small.textContent=tr(on?'自動打燈：開':'自動打燈：關');middle.setAttribute('aria-pressed',String(on));
  }
  async function look(){
    if(reading)return;reading=true;
    try{
      const v=await json('/api/hyundai/signals');value=v.supported?v.signals:null;
      if(press?.id){
        if(value?.on===press.side)press.lit=true;
        else if(press.lit)release(); // the car ended it: the lever or a minute
        else if(target.performance.now()-press.since>NO_LIGHT){release();void post('/api/hyundai/signals/press',{side:''}).catch(()=>{});say('車機沒有打燈');}
      }
    }catch{value=null;}finally{reading=false;show();}
  }
  async function push(side){
    const off=press?press.side===side:value?.on===side;release();
    const mine=off?null:{side,since:target.performance.now(),id:0,lit:false};press=mine;show();
    try{
      const {id}=await post('/api/hyundai/signals/press',{side:off?'':side});
      if(mine&&press===mine){
        mine.id=id;
        mine.timer=target.setInterval(()=>post('/api/hyundai/signals/press',{repeat:id}).then(v=>{if(!v.id&&press===mine)release();},()=>{}),REPEAT);
      }
    }catch{if(press===mine)release();say(off?'沒有關閉，請用撥桿':'車機沒有打燈');}
    next=0;
  }
  for(const b of arrows)b.onclick=()=>push(b.dataset.arrow);
  middle.onclick=async()=>{
    if(!value)return;
    const on=value.auto?.[0]==='off';value={...value,auto:on?['']:['off']};show();
    try{await post('/api/hyundai/signals/automatic',{on});}catch{say('車機沒有確認，請重試');}
    next=0;
  };
  return {get pressed(){return press?.side||'';},look,
    tick(at,visible){
      if(!visible)bar.hidden=true;
      if((visible||press)&&at>=next){next=at+LOOK;void look().then(()=>{if(!visible)bar.hidden=true;});}
    }};
}
