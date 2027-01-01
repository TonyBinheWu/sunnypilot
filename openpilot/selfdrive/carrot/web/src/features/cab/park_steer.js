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
