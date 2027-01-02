// Why the map does not show, said as it is and with the button that helps. The navigation itself goes on without the picture.
const ZONES={'Asia/Taipei':'taiwan','Asia/Seoul':'south-korea','Europe/Andorra':'andorra','Europe/Luxembourg':'luxembourg'};
const FAILED={space:'車機空間不足，請先刪除不用的檔案',unavailable:'地圖伺服器暫時不能下載，車機之後會再試',failed:'下載失敗，請確認車機的網路後再試',invalid:'地圖檔案損壞，請重新下載'};
const mb=n=>Math.round(n/1048576)+' MB';
const busy=s=>['downloading','verifying','uploading'].includes(s?.stage);

/** What to tell. reason: as the map gives it. maps: /api/navigation/offline or null. Returns {title, text, button, action} or null. */
export function mapHelp(reason,maps,{parked=false}={}){
  if(reason==='drawing')return {title:'這台裝置無法顯示地圖',text:'瀏覽器不支援 3D 繪圖，導航仍可使用',button:'改看鏡頭實況',action:'camera'};
  if(reason==='position')return {title:'正在等待 GPS 定位',text:'車機還沒收到位置，請開到空曠處',button:'',action:''};
  if(reason!=='tiles')return null;
  if(busy(maps))return {title:'正在下載離線地圖',text:maps.stage==='downloading'&&maps.total?mb(maps.received||0)+' / '+mb(maps.total):'完成後會自動顯示',button:'',action:''};
  if(!maps)return {title:'地圖暫時載不到',text:'導航可以照常使用，車機會自動再試',button:'',action:''};
  if(maps.installed)return {title:'這裡沒有地圖資料',text:'已下載的地圖不包含這裡，車機也連不上網路',button:'',action:''};
  return {title:'還沒下載離線地圖',text:FAILED[maps.stage]||(parked?'導航可以照常使用。下載約 175 MB，建議車機連上 Wi‑Fi 再下載':'導航可以照常使用。停車並讓車機連上 Wi‑Fi 後再下載'),button:parked?'下載離線地圖':'',action:'download'};
}
export const countryOf=zone=>ZONES[zone]||'';

/** box: title, text, button and close. open(view) leads to another page. */
export function createMapHelp(target,{box,json,post,tr,open,zone=()=>Intl.DateTimeFormat().resolvedOptions().timeZone}){
  const [title,text,keys]=box.children,[go,later]=keys.children;
  let since=-Infinity,why='',maps=null,next=0,closed='',action='',drawn='';
  async function read(){try{maps=await json('/api/navigation/offline');}catch{maps=null;}}
  go.onclick=async()=>{
    if(action==='camera'){open('camera');return;}
    const country=countryOf(zone());
    if(!country){open('maps');return;} // more than one country could be meant
    go.disabled=true;
    try{maps=await post('/api/navigation/offline',{country});next=0;}catch{maps={...maps,stage:'failed'};}finally{go.disabled=false;}
  };
  later.onclick=()=>{closed=why;box.hidden=true;};
  return {
    /** visible: the map is open and the device answers. Returns whether it is shown. */
    update(at,{visible,reason,parked}){
      if(!visible||!reason||reason==='loading'){why='';since=-Infinity;box.hidden=true;if(!reason)closed='';return false;}
      if(reason!==why){why=reason;since=at;next=0;}
      if(reason==='tiles'&&at>=next){next=at+(busy(maps)?1500:10000);void read();}
      // A moment without it is normal when the cockpit opens
      const help=at-since<3000||closed===reason?null:mapHelp(reason,maps,{parked});
      box.hidden=!help;if(!help)return false;
      const key=[help.title,help.text,help.button,tr('稍後')].join('|');
      if(key!==drawn){drawn=key;title.textContent=tr(help.title);text.textContent=tr(help.text);go.textContent=tr(help.button);go.hidden=!help.button;later.textContent=tr('稍後');}
      action=help.action;
      return true;
    }};
}
