// The test of the steering wheel for parking, on the settings page. Asks the device and shows what it says, the device and the Panda decide.
export const WHY={
  unknown:'還沒認出車子，發動後再試',car:'',off:'先打開上面的開關',piggyback:'方向燈設定要先改成「搭載發送（EV6）」',offroad:'車子要發動',restart:'已打開，熄火再發動後生效',
  no_answer_device:'車機沒有回應，請再試一次',can:'車輛訊號不正常',silent:'收不到方向盤或停車電腦的訊號',openpilot:'先關閉輔助駕駛',gear:'只能在 D 或 R 檔，測試中不要換檔',moving:'車子要停著',
  brake:'煞車要一直踩住',gas:'不要踩油門',belt:'請繫安全帶',door:'請關好車門',parking:'原車自動停車在使用中',lamp:'請關閉方向燈',fault:'方向機回報故障',hands:'你握住了方向盤，已停止',
  turned:'方向盤先轉回正的附近',no_answer:'方向機沒有答應。請確認車門都關好，再試一次',let_go:'方向機一直放掉',not_following:'方向盤沒有跟著轉',stopped:'已停止',done:'完成'};
const WAY=['往左 20 度','往右 20 度','轉回原位'];

/** Words for the last or running test. */
export function testWords(last){
  if(!last)return {title:'',good:null};
  const gear=last.gear==='reverse'?'R':last.gear==='drive'?'D':'';
  if(last.running)return {title:last.phase==='steer'?WAY[last.step]||'':'正在請方向機接手',good:null,gear};
  const followed=last.left>=15&&last.right>=15;
  return {title:WHY[last.reason]||'已停止',good:last.reason==='done'?followed:false,gear};
}

/** Whether the parking computer can be asked to be quiet. In P, and nothing moves. */
export const HOLD_WHY={...WHY,not_park:'要在 P 檔',hands:'手不要轉方向盤',no_answer:'停車電腦沒有回答',stays:'停車電腦沒有恢復，請熄火再發動',fault:'方向機回報故障，請熄火再發動',too_soon:'請等 20 秒再測一次',quiet:'停車電腦可以暫停，也恢復了',refused:'停車電腦拒絕暫停',goes_on:'停車電腦答應了，但還在送訊號'};
export function createParkHoldTest(root,{json,post,tr=text=>text,every=(f,ms)=>setInterval(f,ms)}){
  const find=name=>root.querySelector(`[data-hold=${name}]`),write=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
  let value=null,asking=false,shown=false,note='';
  function draw(){
    const why=value?.unavailable,last=value?.last,running=last?.running===true;
    root.hidden=!value||why==='car'||why==='unknown';
    find('start').hidden=running;find('stop').hidden=!running;find('start').disabled=asking||!!why;
    write(find('note'),tr(note||HOLD_WHY[why]||'坐在車上、P 檔、繫安全帶、關好車門。約 10 秒，請停車電腦暫停一下再恢復，車子不會動'));
    find('result').hidden=!last;
    if(last){
      write(find('title'),tr(running?'測試中':HOLD_WHY[last.reason]||'已停止'));find('result').dataset.good=String(running?null:last.reason==='quiet');
      write(find('answers'),last.said?.length?`${tr('回答')}：${last.said.join(' ')}`:'');
    }
  }
  async function read(){if(!shown||asking)return;try{value=await json('/api/parking/hold-test');}catch{value=null;}draw();}
  async function ask(action){
    if(asking)return;asking=true;note='';draw();
    try{const answer=await post('/api/parking/hold-test',{action});value={...value,last:answer.last};}
    catch(error){note=HOLD_WHY[error?.message]||'沒有成功，請再試一次';}
    asking=false;draw();
  }
  find('start').onclick=()=>ask('start');find('stop').onclick=()=>ask('stop');
  every(read,400);
  return {show(on){if(on!==shown){shown=on;note='';if(on)read();}},draw,read};
}

export function createParkSteerTest(root,{json,post,tr=text=>text,every=(f,ms)=>setInterval(f,ms)}){
  const find=name=>root.querySelector(`[data-steer=${name}]`),write=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
  let value=null,asking=false,shown=false,note='';
  function draw(){
    const why=value?.unavailable,last=value?.last,running=last?.running===true,words=testWords(last);
    root.hidden=!value||why==='car'||why==='unknown';
    find('start').hidden=running;find('stop').hidden=!running;find('start').disabled=asking||!!why;
    write(find('note'),tr(note||WHY[why]||'踩住煞車、手離開方向盤，方向盤會左右各轉約 20 度'));
    find('result').hidden=!last;
    if(last){
      write(find('title'),(words.gear?words.gear+'　':'')+tr(words.title));find('result').dataset.good=String(words.good);
      write(find('angles'),`${tr('左')} ${Math.max(0,last.left||0).toFixed(0)}°　${tr('右')} ${Math.max(0,last.right||0).toFixed(0)}°　${tr('放掉')} ${last.drops||0} ${tr('次')}`);
    }
  }
  async function read(){if(!shown||asking)return;try{value=await json('/api/parking/steer-test');}catch{value=null;}draw();}
  async function ask(action){
    if(asking)return;asking=true;note='';draw();
    try{const answer=await post('/api/parking/steer-test',{action});value={...value,last:answer.last};}
    catch(error){note=WHY[error?.message]||'沒有成功，請再試一次';}
    asking=false;draw();
  }
  find('start').onclick=()=>ask('start');find('stop').onclick=()=>ask('stop');
  every(read,400);
  return {show(on){if(on!==shown){shown=on;note='';if(on)read();}},draw,read};
}
