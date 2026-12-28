// SCC-V and SCC-M in the offline map menu: slow down ahead of a bend while the small model of the device drives.
const ROWS=[
  ['SunnyVisionCurve','SCC-V 비전 커브 감속','SCC-V Vision curve speed','카메라 모델이 예측한 커브 전에 감속합니다.','Slows down before a bend the driving model sees.'],
  ['SunnyMapCurve','SCC-M 지도 커브 감속','SCC-M Map curve speed','오프라인 지도의 앞쪽 커브 전에 감속합니다. 경로가 없어도 됩니다.','Slows down before a bend on the offline map, also without a route.'],
];
export function createCurveSwitches(document,host,tr,fetcher=(...a)=>fetch(...a)){
  const box=document.createElement('div'),note=document.createElement('p'),buttons=new Map();
  box.className='curve-switches';note.className='note';note.setAttribute('role','status');
  const hint=()=>tr('기기 내장 소형 모델로 주행할 때만 작동하며 다음 주행부터 적용됩니다.','Only while the small model on the device drives. Applies from the next drive.');
  const json=async(url,options)=>{const r=await fetcher(url,{cache:'no-store',...options}),v=await r.json();if(!r.ok||v?.ok===false)throw Error();return v;};
  const read=async()=>(await json('/api/params_bulk?names='+ROWS.map(r=>r[0]).join(','))).values;
  function show(values){
    for(const [name,button] of buttons){
      const on=Number(values[name])===1;button.disabled=false;button.setAttribute('aria-checked',String(on));button.lastChild.textContent=on?tr('켜짐','On'):tr('꺼짐','Off');
    }
  }
  async function refresh(){
    try{show(await read());note.textContent=hint();}
    catch{for(const b of buttons.values())b.disabled=true;note.textContent=tr('장치 연결을 확인하세요.','Check the connection to the device.');}
  }
  async function change(name,button){
    const value=button.getAttribute('aria-checked')==='true'?0:1;button.disabled=true;
    try{
      await json('/api/param_set',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name,value,source:'offline_map'})});
      const values=await read();show(values);if(Number(values[name])!==value)throw Error();
      note.textContent=hint();
    }catch{button.disabled=false;note.textContent=tr('장치가 확인하지 않았습니다. 다시 시도하세요.','The device did not confirm the change. Try again.');}
  }
  for(const [name,ko,en,koText,enText] of ROWS){
    const button=document.createElement('button'),words=document.createElement('span'),title=document.createElement('b'),small=document.createElement('small'),state=document.createElement('i');
    button.type='button';button.disabled=true;button.setAttribute('role','switch');button.setAttribute('aria-checked','false');
    title.textContent=tr(ko,en);small.textContent=tr(koText,enText);state.textContent='—';
    words.append(title,small);button.append(words,state);button.onclick=()=>change(name,button);
    buttons.set(name,button);box.append(button);
  }
  box.append(note);host.append(box);
  return {refresh};
}
