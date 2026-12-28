export const STEPS=[
  ['lamps','方向燈','停在 P 檔、RSPA 關閉。依序打左燈、右燈、雙黃燈，各約 5 秒。'],
  ['back_left','倒車入庫，車位在左邊','用 RSPA 停進左邊的車位，留意原廠有沒有打方向燈。'],
  ['back_right','倒車入庫，車位在右邊','用 RSPA 停進右邊的車位。'],
  ['parallel','路邊停車','用 RSPA 停進路邊的車位。'],
  ['pause','中途踩煞車','RSPA 移動時踩煞車讓它暫停，放開後讓它繼續停完。'],
  ['takeover','中途接手','RSPA 移動時踩住煞車，再轉方向盤或按按鈕取消。'],
  ['box','遇到空紙箱（選做）','旁邊沒有人時，在倒車路線上放一個大空紙箱。腳放在煞車上，原廠沒有先停就自己踩。'],
];
const ERRORS={car_off:'車子沒有發動，或車機還沒開始錄影',already_running:'已經在錄製',not_running:'錄製已結束',write_failed:'車機存不進去，請再試一次'};

/** The last result of every step. */
export function results(marks){const last={};for(const m of marks||[])last[m.step]=m.result;return last;}

/** What the page shows for an answer of the device. */
export function view(state){
  if(!state)return {text:'連不到車機',main:'開始錄製',ready:false,steps:false,keys:false,files:[]};
  const moving=typeof state.speed==='number'&&Math.abs(state.speed)>.2;
  const files=[];
  if(!state.active&&state.route&&Number.isInteger(state.first)&&Number.isInteger(state.last))for(let i=state.first;i<=state.last;i++)files.push(`${state.route}--${i}`);
  const time=`${Math.floor(state.seconds/60)} 分 ${state.seconds%60} 秒`;
  const text=state.active?(state.logging?`錄製中 ${time}，已存 ${state.pictures} 張畫面${moving?'。車子移動中，請看路':''}`:state.seconds<12?'正在啟動…':'還沒有寫入，請確認車子已發動'):
    state.onroad?'可以開始':'請先發動車子';
  return {text,main:state.active?'結束錄製':'開始錄製',ready:state.active?!moving:state.onroad===true,steps:state.active,keys:state.active&&state.logging&&!moving,files,wait:state.onroad===true};
}

function start(){
  const el=id=>document.getElementById(id),rows=new Map();let state=null,busy=false,asked=0;
  const make=(tag,text)=>{const e=document.createElement(tag);e.textContent=text;return e;};
  for(const [id,name,help] of STEPS){
    const row=make('div','');row.className='step';const keys=make('div','');keys.className='keys';
    for(const [result,label] of [['running','開始這一步'],['done','完成'],['aborted','取消'],['unavailable','車子不給用']]){
      const key=make('button',label);key.dataset.result=result;key.onclick=()=>void send({action:'mark',step:id,result});keys.append(key);
    }
    row.append(make('h3',name),make('p',help),keys);el('list').append(row);rows.set(id,row);
  }
  function show(error=''){
    const v=view(state),last=results(state?.marks),running=Object.keys(last).find(k=>last[k]==='running');
    el('status').textContent=error||v.text;el('main').textContent=v.main;el('main').disabled=busy||!v.ready;el('steps').hidden=!v.steps;
    for(const [id,row] of rows){
      row.dataset.result=last[id]||'';
      for(const key of row.querySelectorAll('button')){
        const begins=key.dataset.result==='running'||key.dataset.result==='unavailable';
        key.disabled=busy||!v.keys||(begins?running!==undefined&&!(running===id&&key.dataset.result==='unavailable'):running!==id);
      }
    }
    el('files').hidden=!v.files.length;
    if(v.files.length){
      el('filesNote').textContent=v.wait?'請先熄火，最後一段才會存完整，之後這裡會出現下載連結。':`共 ${v.files.length} 段，每段約 1 分鐘。請全部下載，一起傳給協助解讀的人。`;
      const names=v.wait?'':v.files.join();
      if(el('links').dataset.names!==names){el('links').dataset.names=names;
        el('links').replaceChildren(...(v.wait?[]:v.files).map(name=>{const a=make('a',`${name}--rlog`);a.href=`/api/dashcam/download/${encodeURIComponent(name)}/rlog`;a.download='';return a;}));}
    }
  }
  async function call(body){
    const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),4000);
    try{
      const r=await fetch('/api/parking_record',{cache:'no-store',signal:abort.signal,...(body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});
      const value=await r.json();if(!value.ok)throw new Error(ERRORS[value.error]||'沒有成功，請再試一次');return value;
    }finally{clearTimeout(timer);}
  }
  async function send(body){
    if(busy)return;busy=true;asked++;show();let error='';
    try{state=await call(body);}catch(e){error=e.name==='AbortError'?'車機沒有回應，請再試一次':e.message;}
    busy=false;show(error);
  }
  async function poll(){
    const mine=asked;
    if(!busy)try{const value=await call();if(mine===asked){state=value;show();}}catch{if(mine===asked){state=null;show();}}
    setTimeout(poll,1000);
  }
  el('main').onclick=()=>void send({action:state?.active?'end':'start'});
  void poll();
}
if(typeof document!=='undefined'&&document.getElementById('list'))start();
