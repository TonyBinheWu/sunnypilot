// Doors, locks, tailgate and mirrors of the car, and the keys to lock, unlock and move the tailgate. The device only shows what the car told it, and the
// keys only ask: the car's process and the Panda decide. See selfdrive/car/body_control.py.
const HOLD=1000,PIN=6;
const TILES=[['locked','車門鎖'],['doors','四個車門'],['tailgate','尾門'],['mirrors','後照鏡']];
const DOOR_NAMES={fl:'左前',fr:'右前',rl:'左後',rr:'右後'};
export const WHY={
  off:'先打開「車門與尾門控制」，熄火再發動後生效',restart:'已打開，熄火再發動後生效',offroad:'車子發動後才能用',no_answer:'這次發動時問過，車身電腦沒有回答，所以沒有控制按鈕',not_asked:'這次發動時沒有問車身電腦，熄火再發動一次',
  network:'請用和車機同一個 Wi-Fi 的手機開啟',password:'車機熱點還在用預設密碼，請先更改',password_unknown:'讀不到熱點密碼，暫時不能用',
  pin:'請輸入 PIN',pin_none:'先在車機的 FormosaLink 設定移車 PIN',pin_wrong:'PIN 不對',pin_blocked:'錯太多次，請到車機重新設定 PIN',
  can:'車輛訊號不正常',not_park:'要在 P 檔',moving:'車子要停著',openpilot:'先關閉輔助駕駛',too_soon:'請等兩秒再按',no_answer_device:'車機沒有回應',
  refused:'車身電腦拒絕了',no_change:'車子收到了，但沒有動作',done:'完成'};
/** One line for a result. A missing answer of the car is another thing than a missing answer at the start. */
export function resultText(last){return last?.running?'正在請車子動作…':last?.reason==='no_answer'?'車身電腦沒有回答':last?.reason?WHY[last.reason]||'沒有成功':'';}

/** [text, tone] of every tile. Unknown is a dash, never a guess. */
export function bodyView(state){
  const open=Object.entries(state?.doors||{}).filter(([,v])=>v===true).map(([k])=>k),known=Object.values(state?.doors||{}).some(v=>v!==null);
  return {locked:state?.locked===true?['已上鎖','good']:state?.locked===false?['未上鎖','']:['—',''],
    doors:!known?['—','']:open.length?['開著','warn',open]:['都關好','good'],
    tailgate:{open:['開著','warn'],moving:['移動中','warn'],closed:['關好','good']}[state?.tailgate]||['—',''],
    mirrors:{open:['打開',''],folded:['收起','warn']}[state?.mirrors]||['—','']};
}
/** What to say while the car moves. Only what the car tells right now. */
export function openWarning(state,speed){
  if(!state?.fresh||!(speed>1))return '';
  if(['open','moving'].includes(state.tailgate))return '尾門沒關好';
  return Object.values(state.doors||{}).includes(true)?'車門沒關好':'';
}

export function createBody(doc,win,{root,notice,json,post,tr=t=>t,draw=()=>false,speed=()=>null}){
  const make=(tag,className='',text='')=>{const n=doc.createElement(tag);if(className)n.className=className;if(tag==='button')n.type='button';if(text)n.textContent=tr(text);return n;};
  const write=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
  const now=()=>win.performance.now();
  let value=null,shown=false,asked=-1e9,looking=false,busy=false,key=null,said='',saidUntil=0,pin=null,painted=false,holding=0,pressed=0;
  const car=make('canvas','body-car'),grid=make('div','body-tiles'),old=make('p','body-old'),keys=make('div','body-keys'),say=make('p','body-say'),heard=make('p','body-old'),pad=make('div','body-pad'),
    row=make('div','cab-row'),label=make('span','','車門與尾門控制'),help=make('small','','只有 P 檔停妥能用，解鎖和尾門要輸入遙控移車的 PIN'),turn=make('button');
  say.setAttribute('role','status');label.append(help);row.append(label,turn);
  const tiles=Object.fromEntries(TILES.map(([id,name])=>{const box=make('div'),small=make('small','',name),b=make('b');box.append(small,b);grid.append(box);return [id,b];}));
  const buttons=Object.fromEntries([['lock','上鎖'],['unlock','解鎖'],['tailgate','尾門']].map(([id,name])=>{
    const b=make('button','',''),text=make('span','',name),small=make('small','',id==='lock'?'':'按住 1 秒');b.append(text,small);b.dataset.action=id;keys.append(b);return [id,b];}));
  const side=make('div','body-side');side.append(grid,old,keys,say,pad,heard);root.append(car,side,row);root.hidden=true;notice.hidden=true;pad.hidden=true;

  const tell=text=>{said=text;saidUntil=now()+8000;};
  const time=age=>{const d=new Date(Date.now()-age*1000);return String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');};
  function render(){
    const state=value?.state,why=value?.unavailable,view=bodyView(state),last=value?.last;
    root.hidden=!state;if(!state)return;
    for(const [id] of TILES){const [text,tone,open]=view[id];write(tiles[id],open?open.map(k=>tr(DOOR_NAMES[k])).join('、')+' '+tr(text):tr(text));tiles[id].dataset.tone=tone;}
    old.hidden=state.fresh;if(!state.fresh)write(old,tr('收不到車子的訊號，這是最後看到的狀態')+' '+time(state.age));
    keys.hidden=why!==null||!state.fresh;row.hidden=['car','no_answer','not_asked'].includes(why);
    write(turn,tr(why==='off'?'啟用':'停用'));turn.disabled=busy;
    for(const b of Object.values(buttons))b.disabled=busy||last?.running===true;
    write(buttons.tailgate.children[0],tr(state.tailgate==='closed'?'開尾門':'關尾門'));
    write(say,now()<saidUntil?tr(said):last&&(last.running||pressed&&now()-pressed<8000)?tr(resultText(last)):why&&why!=='car'?tr(WHY[why]||''):'');
    // Nothing else beside the digits, a wide screen has no room below
    // Which computers of the car can be reached at all
    heard.hidden=why!=='no_answer'||!value.answered?.length;if(!heard.hidden)write(heard,tr('發動時的回答')+' '+value.answered.map(([id,said])=>id.toUpperCase()+' '+(said||'—')).join('　'));
    pad.hidden=pin===null;grid.hidden=pin!==null;if(pin){keys.hidden=true;row.hidden=true;}
    if(!painted&&shown)painted=draw(car)===true;
  }
  async function look(){
    if(looking||busy)return;looking=true;
    try{const found=await json('/api/body');if(!busy)value=found;}catch{value=value&&{...value,state:value.state&&{...value.state,fresh:false}};}
    finally{looking=false;}
  }
  async function ask(action,digits){
    if(busy)return;busy=true;said='';pressed=now();render();
    try{
      const response=await win.fetch('/api/body',{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json'},body:JSON.stringify({action,...(key?{key}:{}),...(digits?{pin:digits}:{})})}),answer=await response.json();
      if(answer.key)key=answer.key;
      if(answer.ok){value={...value,last:answer.last};pin=null;}
      else if(['pin','pin_wrong'].includes(answer.error)){key=null;pin={action,text:''};if(answer.error==='pin_wrong')tell(WHY.pin_wrong);dots();}
      else{pin=null;tell(answer.error==='no_answer'?WHY.no_answer:WHY[answer.error]||'沒有成功');}
    }catch{pin=null;tell('車機沒有回應');}
    finally{busy=false;asked=-1e9;render();}
  }
  // ---- the PIN
  const head=make('p'),marks=make('div','body-dots'),digits=make('div','body-digits');head.textContent=tr(WHY.pin);pad.append(head,marks,digits);
  for(let i=0;i<PIN;i++)marks.append(make('i'));
  const dots=()=>[...marks.children].forEach((d,i)=>{d.dataset.on=String(i<(pin?.text.length||0));});
  for(const text of ['1','2','3','4','5','6','7','8','9','取消','0','←']){
    const b=make('button','',text);
    b.onclick=()=>{
      if(!pin||busy)return;
      if(text==='取消'){pin=null;render();return;}
      if(text==='←')pin.text=pin.text.slice(0,-1);else if(pin.text.length<PIN)pin.text+=text;
      dots();if(pin.text.length===PIN){const {action,text:entered}=pin;void ask(action,entered);}
    };
    digits.append(b);
  }
  // ---- locking at once, the others have to be held
  buttons.lock.onclick=()=>void ask('lock');
  for(const id of ['unlock','tailgate']){
    const b=buttons[id],stop=()=>{win.clearTimeout(holding);holding=0;b.dataset.held='false';};
    b.onpointerdown=event=>{if(b.disabled)return;event.preventDefault?.();stop();b.dataset.held='true';holding=win.setTimeout(()=>{stop();void ask(id);},HOLD);};
    b.onpointerup=b.onpointercancel=b.onpointerleave=stop;b.oncontextmenu=()=>false;
  }
  turn.onclick=async()=>{
    if(busy)return;const on=value?.unavailable==='off';busy=true;render();
    try{await post('/api/body/switch',{on});tell(on?WHY.restart:'已關閉');}catch{tell('沒有成功');}
    finally{busy=false;asked=-1e9;}
  };
  return {
    show(next){if(next&&!shown){asked=-1e9;painted=false;}if(!next&&shown){pin=null;win.clearTimeout(holding);holding=0;}shown=next;},
    repaint(){painted=false;},
    /** Called some times a second. quiet: something more important is on the screen. */
    tick({visible=true,quiet=false}={}){
      const every=shown?(value?.last?.running?250:700):value&&!value.state?60000:1500;
      if(visible&&now()-asked>every){asked=now();void look();}
      if(shown)render();
      const text=quiet?'':openWarning(value?.state,speed());
      notice.hidden=!text;if(text)write(notice,tr(text));
    }};
}
