// The saved vehicles in the cockpit: one tap on the car at the top left. Changes need P, loading another car needs the ignition off.
import {vehicleProfiles} from '../management/console_model.js';

export const MESSAGES={park_required:'請排入 P 檔並停妥後再變更',moving:'請先停妥車輛',controls_active:'請先解除輔助駕駛',already_saved:'這輛車已經儲存過',vehicle_limit:'儲存的車輛已達上限',vehicle_unavailable:'車機還沒認出車輛，請先發動一次',name_required:'請輸入名稱'};

/** What the button and the sheet show. value: /api/vehicle/settings, or null when the device does not answer. */
export function vehicleView(value){
  if(!value)return{label:'',rows:[],save:null,note:'讀不到車輛設定檔，請確認車機連線',locked:true,loadLocked:true};
  const parked=value.offroad===true,manage=value.manage===true,rows=vehicleProfiles(value).map(r=>({...r,detail:r.new?'發現新車，從預設設定開始':r.active?r.model:[r.model,r.date?r.date.toLocaleDateString('zh-TW'):'尚未使用'].filter(Boolean).join('，')}));
  const present=value.present,save=present&&!present.saved&&value.vehicles.length<value.limit?present.platform.replaceAll('_',' '):null;
  return{label:rows.find(r=>r.active)?.name||(save?'儲存這輛車':''),rows,save,locked:!manage,loadLocked:!parked,attention:rows.some(r=>r.new&&r.active),
    note:!rows.length&&!save?'先發動一次讓車機認出車輛，在 P 檔就能儲存':!manage?'排入 P 檔並解除輔助駕駛後才能變更':!parked&&rows.some(r=>!r.active)?'P 檔可以新增、改名和刪除，套用另一輛車需要熄火':value.auto?'發動時認出車輛，會自動套用它的設定':'自動切換已關閉'};
}

export function createVehicles(document,{button,panel,json,post,tr=text=>text}){
  let value,shown='',busy=false,naming=null,removing=null,problem='';
  const make=(tag,props={},...children)=>{const n=document.createElement(tag);Object.assign(n,props);if(props.textContent&&!props.raw)n.textContent=tr(props.textContent);n.append(...children);return n;};
  const key=(text,onclick,disabled=false)=>make('button',{type:'button',textContent:text,onclick,disabled});
  async function send(body){
    if(busy)return;
    busy=true;problem='';draw();
    try{await post('/api/vehicle/settings',body);naming=removing=null;}catch(e){problem=MESSAGES[e.message]||'沒有變更，請再試一次';}
    busy=false;await refresh();draw();
  }
  function nameField(id,text){
    const input=make('input',{type:'text',value:text,maxLength:40});input.setAttribute('aria-label',tr('車輛名稱'));
    const save=()=>input.value.trim()&&void send(id?{action:'rename',id,name:input.value}:{action:'save',name:input.value});
    input.onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)save();};
    const row=make('div',{className:'cab-row cab-name'},input,make('span',{className:'cab-keys'},key('儲存',save,busy),key('取消',()=>{naming=null;draw();})));
    row.focusName=()=>{input.focus();input.select();};
    return row;
  }
  function draw(){
    const v=vehicleView(value);
    button.hidden=!v.label;button.querySelector('span').textContent=tr(v.label);button.dataset.attention=String(Boolean(v.attention));
    if(panel.hidden){shown='';return;}
    const signature=JSON.stringify([value,busy,naming,removing,problem,tr('套用')]);
    if(signature===shown)return;
    shown=signature;
    const off=v.locked||busy,rows=v.rows.map(r=>naming===r.id?nameField(r.id,r.name):make('div',{className:'cab-row'},
      make('span',{},r.name,make('small',{textContent:r.detail})),
      make('span',{className:'cab-keys'},...(removing===r.id
        ?[key('確定刪除',()=>void send({action:'remove',id:r.id}),off),key('取消',()=>{removing=null;draw();})]
        :[r.active&&!r.new?make('b',{textContent:'使用中'}):r.active?'':key('套用',()=>void send({action:'load',id:r.id}),v.loadLocked||busy),
          key(r.new?'命名並保留':'改名',()=>{naming=r.id;removing=null;draw();},off),key('刪除',()=>{removing=r.id;naming=null;draw();},off)].filter(Boolean)))));
    if(v.save!==null)rows.push(naming==='new'?nameField('',v.save):make('div',{className:'cab-row'},make('span',{},v.save,make('small',{textContent:'還沒有儲存'})),key('儲存這輛車',()=>{naming='new';draw();},off)));
    if(v.rows.length){
      const auto=make('div',{className:'cab-segments'},...[[true,'開'],[false,'關']].map(([on,text])=>{const b=key(text,()=>void send({action:'auto',on}),off);b.setAttribute('aria-pressed',String(value.auto===on));return b;}));
      rows.push(make('div',{className:'cab-row'},make('span',{textContent:'自動切換'}),auto));
    }
    const note=make('p',{textContent:problem||v.note});note.setAttribute('role','status');
    panel.replaceChildren(note,...rows);
    panel.querySelector('.cab-name')?.focusName?.();
  }
  async function refresh(){try{value=await json('/api/vehicle/settings');}catch{value=null;}draw();}
  return{refresh,close(){naming=removing=null;problem='';shown='';}};
}
