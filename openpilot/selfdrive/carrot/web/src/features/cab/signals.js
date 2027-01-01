// Indicators and blind spots at the edges of the screen. The device and the car stay the ones that warn.
/** {left, right: {lamp, near}, text}. Without fresh data nothing is shown. */
export function sideView(car,on=true){
  const side=(lamp,near)=>({lamp:car?.[lamp]===true,near:on&&car?.[near]===true}),left=side('leftBlinker','leftBlindspot'),right=side('rightBlinker','rightBlindspot');
  const hazard=left.lamp&&right.lamp;
  return {left,right,text:hazard?'':left.lamp&&left.near?'左側有車':right.lamp&&right.near?'右側有車':''};
}

/** Two large keys for the indicators of a supported Hyundai or Kia. The controller on the device decides whether a press is accepted. */
export function createSignalKeys(target,{keys,say,json,post}){
  let open=false,next=0,busy=false;
  const show=value=>{for(const k of keys)k.setAttribute('aria-pressed',String(value?.active===true&&value.side===k.dataset.side));};
  for(const key of keys)key.onclick=async()=>{
    if(busy)return;busy=true;for(const k of keys)k.disabled=true;
    try{const v=await post('/api/hyundai/parked-indicator/'+key.dataset.side,{});say(v.mode==='off'?'已關閉':'已送出');}
    catch{say('未能開啟，請到「設定 → 全部設定 → 現代／起亞」查看原因');}
    finally{busy=false;for(const k of keys)k.disabled=false;next=0;}
  };
  return {open(){open=true;next=0;say('');},close(){open=false;},
    /** Follows the lamps while the panel is open. */
    tick(at){
      if(!open||at<next)return;next=at+500;
      void json('/api/hyundai/indicator').then(v=>{if(!open)return;show(v);if(v.active)say(v.changing?'變道中，完成後自動關閉':v.auto?'車子自己打燈，準備換車道':v.untilChanged?'等可以換車道，換完自動關閉':'閃爍中');}).catch(()=>{});
    }};
}
