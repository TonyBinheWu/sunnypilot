import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const connection=readFileSync(new URL('../js/realtime/compact_connection.js',import.meta.url),'utf8');
const bundle=readFileSync(new URL('../js/generated/cockpit.js',import.meta.url),'utf8');
const html=readFileSync(new URL('../cockpit.html',import.meta.url),'utf8');
function harness({ready=true,wide=false}={}){
  const nodes=new Map(),writes=[],pages=[],hud=[],intervals=[],timers=new Map(),events={},docEvents={};let timerId=0;let mode=3,clock=0,seq=0,rejectPost=false;
  function element(id=''){
    const classes=new Set(),listeners={};
    return {id,hidden:false,dataset:{},textContent:'',disabled:false,href:'/css/cockpit-embedded.css',
      classList:{contains:x=>classes.has(x),toggle(x,force){const next=force??!classes.has(x);if(next)classes.add(x);else classes.delete(x);return next;},add:x=>classes.add(x),remove:x=>classes.delete(x)},
      addEventListener:(name,fn)=>{listeners[name]=fn;},emit:name=>listeners[name]?.(),append(){},replaceChildren(...children){this.children=children;},setAttribute(name,value){this[name]=value;},removeAttribute(name){delete this[name];},focus(){},
      close(){this.open=false;listeners.close?.();},showModal(){this.open=true;},getBoundingClientRect:()=>({width:480,height:320}),getContext:()=>new Proxy({measureText:()=>({width:20})},{get:(t,k)=>t[k]??(()=>{}),set:(t,k,v)=>(t[k]=v,true)})};
  }
  for(const [,id] of html.matchAll(/id="([^"]+)"/g))nodes.set(id,element(id));
  for(const [,id,content] of html.matchAll(/<select id="(cockpit\w+)">([\s\S]*?)<\/select>/g)){
    const select=nodes.get(id);
    select.options=[...content.matchAll(/<option value="([^"]+)"/g)].map(([,value])=>({value}));
    select.value=select.options[0].value;
  }
  const buttons=[1,2,3,4].map(mode=>Object.assign(element(),{dataset:{mode:String(mode)}}));
  const panels=['navigation','vision','logs','setting','tools'].map(panel=>Object.assign(element(),{dataset:{panel}}));
  const document={hidden:false,body:element(),documentElement:{...element(),style:{setProperty(){}}},head:element(),
    getElementById:id=>nodes.get(id),querySelector:s=>s==='.dock [data-panel="logs"]'?panels[2]:null,querySelectorAll:s=>s==='[data-mode]'?buttons:['button[data-panel]','.dock [data-panel]'].includes(s)?panels:[],
    addEventListener:(name,fn)=>{
      const prior=docEvents[name];
      docEvents[name]=prior&&name==='visibilitychange'?event=>{prior(event);fn(event);}:fn;
    },createElement:()=>element(),createElementNS:()=>element()};
  const innerDocument={...document,documentElement:{...element(),hasAttribute:()=>true}};
  nodes.get('features').contentWindow={addEventListener:(name,fn)=>{events['core:'+name]=fn;},location:{origin:'http://fixture'},document:innerDocument,showPage:p=>pages.push(p),
    DriveVisionHudContent:{update:p=>hud.push(p)},
    CarrotLocalVoice:{findSettings:(...a)=>a.join('|'),cruise:(...a)=>a.join('|'),result:id=>id}};
  for(const p of panels)if(['logs','tools'].includes(p.dataset.panel))p.closest=()=>nodes.get('apps');
  nodes.get('navigation').contentWindow={location:{origin:'http://fixture'}};
  nodes.get('navigation').contentDocument=innerDocument;
  const sockets=[];
  const context={document,location:{origin:'http://fixture',host:'fixture',protocol:'http:'},performance:{now:()=>clock},
    matchMedia:query=>({matches:wide && query.includes('min-aspect-ratio'),addEventListener(){}}),
    devicePixelRatio:1,console,Date,Proxy,AbortController,localStorage:{getItem:()=>null,setItem(){}},
    addEventListener:(name,fn)=>{events[name]=fn;},setTimeout:(fn,ms)=>{const id=++timerId;timers.set(id,{fn,at:clock+ms});return id;},clearTimeout:id=>timers.delete(id),setInterval:fn=>(intervals.push(fn),1),
    WebSocket:class {readyState=1;listeners={};sent=[];constructor(){sockets.push(this);}addEventListener(n,f){this.listeners[n]=f;}removeEventListener(n){delete this.listeners[n];}send(data){this.sent.push(data);}close(){this.readyState=3;this.onclose?.();}},
    CarrotVisionCompact:{decodeFrames:data=>data.frames},
    async fetch(url,options){
      if (url === '/api/planner/status?display=1') return {ok: true, json: async () => ({})};
      if(options?.method==='POST'){const body=JSON.parse(options.body);writes.push(body);mode=body.value;if(rejectPost)throw Error('lost response');}
      return {ok:true,json:async()=>({values:{MyDrivingMode:mode,MyDrivingModeAuto:0}})};
    },
    confirm(){throw Error('Native confirm dialogs must not be used');}};
  document.defaultView=context;
  nodes.get('kiaParked').querySelectorAll=()=>[];
  nodes.get('kiaParked').style={};
  nodes.get('kiaCluster').style={setProperty(){}};
  nodes.get('kiaCluster').querySelector=()=>element();
  context.window=context;vm.runInNewContext(connection,context);vm.runInNewContext(bundle,context);
  if(ready)nodes.get('features').emit('load');
  function send(service,decoded){const data=new Uint8Array(1);data.frames=[{service,decoded,sequence:seq++}];sockets.at(-1).onmessage({data});}
  function park(){send('carState',{gearShifter:'park',vEgo:0,vEgoCluster:0});send('selfdriveState',{enabled:false});send('carControl',{latActive:false,longActive:false});}
  return {docEvents,frame:nodes.get('features').contentWindow,register:(id,node)=>nodes.set(id,node),sockets,events,timers,run(ms){for(let end=clock+ms;clock<end;){clock=Math.min(end,clock+1000);for(const [id,t] of [...timers])if(t.at<=clock){timers.delete(id);t.fn();}}},el:id=>nodes.get(id),mode:n=>buttons[n-1],panel:p=>panels.find(b=>b.dataset.panel===p),writes,pages,send,park,context,
    advance:ms=>{clock+=ms;},tick:()=>intervals.forEach(fn=>fn()),hud,reject:()=>{rejectPost=true;},flush:()=>new Promise(setImmediate)};
}
test('camera-independent cockpit sends one explicit expiry and never retains its last speed',()=>{
  const h=harness();h.tick();assert.equal(h.hud.length,0);
  assert.equal(h.pages.at(-1),'carrot');
  for(const ceiling of [50,60,70,60,50]){
    h.send('carState',{gearShifter:'drive',vEgoCluster:10,vCruiseCluster:ceiling});h.tick();
    assert.equal(h.hud.at(-1).vEgoKph,36);
    assert.equal(String(h.el('visionSetSpeed').textContent),String(ceiling));
  }
  h.advance(1600);h.tick();assert.equal(h.hud.at(-1).sourceStale,true);assert.equal(h.hud.at(-1).vEgoKph,undefined);
  const count=h.hud.length;h.tick();assert.equal(h.hud.length,count);
  h.send('carState',{gearShifter:'park',vEgoCluster:0,vCruiseCluster:90});h.tick();assert.equal(h.hud.at(-1).vEgoKph,0);assert.equal(h.hud.at(-1).sourceStale,undefined);
});

test('cockpit management shortcuts open the shared overview and existing model selector',()=>{
  const h=harness();let selections=0;
  h.frame.CarrotCockpitModels=()=>{selections++;};
  h.events['core:carrot:managementnavigate']({detail:'overview'});
  assert.equal(h.pages.at(-1),'overview');
  h.el('drivingModelsShortcut').onclick();
  assert.equal(h.pages.at(-1),'tools');assert.equal(selections,1);
  h.events['core:carrot:managementnavigate']({detail:'deviceVision'});
  assert.equal(h.pages.at(-1),'carrot');assert.deepEqual(h.writes,[]);
});

test('a partial planner feed retains fresh speed and cruise but cannot turn the default Carrot limit into a road sign',async()=>{
  const h=harness();
  h.send('carState',{canValid:true,gearShifter:'drive',vEgo:12,vCruiseCluster:79});
  h.send('carrotMan',{nRoadLimitSpeed:30});
  h.tick();await h.flush();h.tick();
  assert.equal(h.el('speed').textContent,43);
  assert.equal(h.el('visionSetSpeed').textContent,79);
  assert.equal(h.el('visionLimit').textContent,'—');
  h.advance(505);h.tick();
  assert.equal(h.el('speed').textContent,'—');
  assert.equal(h.el('visionSetSpeed').textContent,'—');
  h.send('carState',{canValid:false,gearShifter:'drive',vEgo:22,vCruiseCluster:92});
  h.tick();assert.equal(h.el('speed').textContent,'—');
});

test('onroad defaults to client perception; only an explicit mirror request acquires the device frame',()=>{
  for(const status of [403,404]){
    const h=harness(),batches=[];
    h.frame.CarrotVisionRaw={applyCompactFrames:frames=>batches.push(frames)};
    h.el('features').emit('load');
    const start=()=>{h.send('deviceState',{started:true});h.send('carState',{gearShifter:'drive',vEgo:9});h.tick();};
    start();assert.equal(h.pages.at(-1),'carrot');
    assert.ok(!h.pages.includes('deviceVision'));assert.ok(h.frame.CarrotCockpitSharedServices.includes('radarState'));
    h.send('modelV2',{frameId:31});assert.equal(batches.at(-1)[0].decoded.frameId,31);
    assert.equal(h.frame.document.body.dataset.cockpitPassiveVision,'true');
    h.el('deviceMirror').onclick();assert.equal(h.pages.at(-1),'deviceVision');
    assert.equal(h.frame.CarrotCockpitSharedServices,null);
    h.park();h.tick();assert.equal(h.pages.at(-1),'carrot');
    start();assert.equal(h.pages.at(-1),'carrot');
    h.el('deviceMirror').onclick();
    h.events['core:carrot:devicescreenunavailable']({detail:status});assert.equal(h.pages.at(-1),'carrot');
    h.frame.CarrotVisionReplay={status:()=>({active:true})};
    const count=batches.length;h.send('modelV2',{frameId:32});assert.equal(batches.length,count);
    h.context.CarrotCockpit.pause();assert.equal(h.pages.at(-1),'setting');assert.deepEqual(h.writes,[]);
  }
});

test('opening navigation starts address entry only for a known empty trip',()=>{
  const h=harness(), nav=h.el('navigation');
  let trip, focused=0;
  h.register('query',{focus:()=>focused++,blur(){}});
  nav.contentWindow.CarrotNavigationView={snapshot:()=>trip,refresh(){trip={...trip,busy:true};}};
  for (const state of [{known:false},{known:true,active:true},{known:true,mapReady:true},{known:true,busy:true}]) {
    trip=state;h.panel('navigation').onclick();
    assert.equal(focused,0);
  }
  trip={known:true,active:false,mapReady:false};h.panel('navigation').onclick();
  assert.equal(focused,1);
  assert.equal(h.el('searchNav')['aria-expanded'],'true');
  assert.deepEqual(h.writes,[]);
});

test('hardware Back dismisses the focused nested dialog before its opener',()=>{
  const h=harness(), outer=h.el('visionSettings'), inner=h.el('intersectionDialog');
  inner.querySelector=()=>({removeAttribute(){}});
  outer.showModal();inner.showModal();
  h.context.document.activeElement={closest:()=>inner};
  assert.equal(h.context.CarrotCockpit.back(),true);
  assert.equal(inner.open,false);assert.equal(outer.open,true);
});
test('leaving navigation closes its search sheet before it becomes a mini map',()=>{
  const h=harness(),body=h.el('navigation').contentDocument.body;
  body.classList.add('search-open');h.panel('vision').onclick();
  assert.equal(body.classList.contains('search-open'),false);assert.equal(h.writes.length,0);
});
test('mobile navigation search closes without refocusing its hidden input; Back and panel changes dismiss it',()=>{
  const h=harness();let focused=0,blurred=0;h.register('query',{focus:()=>focused++,blur:()=>blurred++});
  h.panel('navigation').onclick();h.el('searchNav').onclick();assert.equal(focused,1);assert.equal(h.el('searchNav')['aria-expanded'],'true');
  h.el('searchNav').onclick();assert.equal(focused,1);assert.equal(blurred,1);assert.equal(h.el('searchNav')['aria-expanded'],'false');
  h.el('searchNav').onclick();assert.equal(h.context.CarrotCockpit.back(),true);assert.equal(blurred,2);assert.equal(h.context.document.body.dataset.panel,'navigation');
  h.el('searchNav').onclick();h.panel('vision').onclick();assert.equal(blurred,3);assert.equal(h.el('searchNav')['aria-expanded'],'false');assert.equal(h.writes.length,0);
});

test('road shortcuts open the cockpit scene and preserve visual preferences',()=>{
  const h=harness();
  h.frame.CarrotWebSettingsState={vision_object_detection:true,vision_presentation:'bev'};
  let cameraStarts=0;h.register('btnStartVision',{disabled:false,click:()=>cameraStarts++});
  for(const entry of ['expand','sceneMode']){
    h.panel('navigation').onclick();h.el('appsButton').onclick();h.el(entry).onclick();h.tick();
    assert.equal(h.context.document.body.dataset.panel,'vision');
    assert.equal(h.context.document.body.classList.contains('scene-full'),false);
    assert.equal(h.el('features').hidden,false);assert.equal(h.pages.at(-1),'carrot');
    assert.equal(h.el('apps').open,false);
    assert.equal(h.frame.CarrotWebSettingsState.vision_object_detection,true);
    assert.equal(h.frame.CarrotWebSettingsState.vision_presentation,'bev');
  }
  assert.equal(h.writes.length,0);assert.equal(cameraStarts,0);
});
test('profile selection stages, cancel does not write, apply verifies one absolute existing setting',async()=>{
  const h=harness();h.park();h.el('profile').onclick();await h.flush();h.mode(1).onclick();
  assert.equal(h.el('modeConfirm').hidden,false);assert.equal(h.writes.length,0);
  h.el('modeCancel').onclick();await h.el('modeApply').onclick();assert.equal(h.writes.length,0);
  h.mode(2).onclick();await h.el('modeApply').onclick();
  assert.deepEqual(h.writes,[{name:'MyDrivingMode',value:2,source:'cockpit'}]);
  assert.match(h.el('profileStatus').textContent,/已確認儲存/);
});
test('drive transition and stale state cancel a pending mode without a POST',async()=>{
  const h=harness();h.park();h.mode(1).onclick();h.send('carState',{gearShifter:'drive',vEgo:0});
  await h.el('modeApply').onclick();assert.equal(h.writes.length,0);
  h.park();h.mode(1).onclick();h.advance(1501);await h.el('modeApply').onclick();assert.equal(h.writes.length,0);
});
test('lost response is reported unknown and never automatically resubmitted',async()=>{
  const h=harness();h.park();h.mode(1).onclick();h.reject();await h.el('modeApply').onclick();
  assert.match(h.el('profileStatus').textContent,/結果未確認/);await h.el('modeApply').onclick();assert.equal(h.writes.length,1);
});
test('existing feature pages and the complete native voice API stay routed to the same origin',()=>{
  const h=harness();h.panel('tools').onclick();h.panel('vision').onclick();
  assert.deepEqual(h.pages.slice(-2),['tools','carrot']);
  assert.equal(h.context.CarrotLocalVoice.findSettings('速度','id'),'速度|id');
  assert.equal(h.context.CarrotLocalVoice.cruise('set',80),'set|80');
  assert.equal(h.context.CarrotLocalVoice.result('id'),'id');
});


test('controls toggles its panel and the app drawer launches existing pages without settings writes',()=>{
  const h=harness();h.panel('setting').onclick();assert.equal(h.context.document.body.dataset.panel,'setting');
  h.panel('setting').onclick();assert.equal(h.context.document.body.dataset.panel,'vision');
  h.panel('navigation').onclick();h.panel('setting').onclick();h.el('closePanel').onclick();
  assert.equal(h.context.document.body.dataset.panel,'navigation');
  h.el('appsButton').onclick();assert.equal(h.el('apps').open,true);
  h.panel('logs').onclick();assert.equal(h.el('apps').open,false);assert.equal(h.context.document.body.dataset.panel,'logs');
  h.el('appsButton').onclick();h.panel('tools').onclick();assert.equal(h.el('apps').open,false);
  assert.equal(h.context.document.body.dataset.panel,'tools');assert.equal(h.writes.length,0);
});

// A half-open WebSocket may never emit close. Recovery must not depend on it.
test('silent socket is detached and replaced without reloading features or replaying writes',()=>{
 const h=harness();h.park();const old=h.sockets[0],late=old.onmessage,count=h.pages.length;
 h.run(14000);assert.equal(h.sockets.length,2);assert.equal(old.readyState,3);assert.equal(old.onmessage,null);
 assert.equal(h.writes.length,0);assert.equal(h.pages.length,count);
 const data=new Uint8Array(1);data.frames=[{service:'carState',sequence:999,decoded:{vEgoCluster:99,gearShifter:'drive'}}];late({data});h.tick();assert.equal(h.el('speed').textContent,'—');
 h.park();h.tick();assert.equal(h.el('gear').textContent,'P');
});
test('native pause and online/pageshow events cannot reopen background sockets',()=>{
 const h=harness();h.context.CarrotCockpit.pause();const count=h.sockets.length;
 h.el('features').emit('load');assert.equal(h.pages.at(-1),'setting');
 h.events.online();h.events.pageshow();h.run(60000);assert.equal(h.sockets.length,count);assert.equal(h.timers.size,0);
 h.context.CarrotCockpit.resume();assert.equal(h.pages.at(-1),'carrot');assert.equal(h.sockets.length,count+1);h.park();h.tick();assert.equal(h.el('gear').textContent,'P');assert.equal(h.writes.length,0);
});

test('object detection settings require explicit action and never start a camera or write driving parameters',async()=>{
 const h=harness(),saved=[];let cameraStarts=0;
 h.frame.CarrotWebSettingsState={vision_object_detection:false,vision_road_detection:false};
 h.frame.setWebSettingByKey=async(key,value)=>{saved.push([key,value]);h.frame.CarrotWebSettingsState[key]=value;return value;};
 const camera={disabled:false,click:()=>{cameraStarts++;}};h.register('btnStartVision',camera);
 h.tick();assert.equal(cameraStarts,0);assert.equal(saved.length,0);assert.equal(h.el('visionTools').textContent,'視覺設定');assert.match(h.el('visionTools')['aria-label'],/未啟用/);
 h.el('detectionObjects').checked=true;await h.el('detectionObjects').onchange();h.tick();
 assert.deepEqual(saved,[['vision_object_detection',true]]);assert.equal(cameraStarts,0);assert.match(h.el('visionDiagnostic').textContent,/等待前鏡頭/);
 assert.equal(h.el('connectVision'),undefined);assert.doesNotMatch(h.el('visionCameraStatus').textContent,/請先按/);
 h.el('detectionObjects').checked=false;await h.el('detectionObjects').onchange();assert.equal(h.writes.length,0);
});

test('font storage updates reach the same-origin navigation frame without writes',()=>{
  const h=harness(),applied=[];h.el('navigation').contentWindow.CarrotDisplayPreferences={apply:value=>applied.push(value.web_text_scale)};
  h.context.localStorage.getItem=key=>key==='carrot_web_text_scale'?'125':null;
  h.events.storage({key:'carrot_web_text_scale'});assert.deepEqual(applied,[125]);assert.equal(h.writes.length,0);
  h.el('navigation').contentWindow.location.origin='https://other.example';h.events.storage({key:'carrot_web_text_scale'});assert.deepEqual(applied,[125]);
});

test('tools navigation returns to the cockpit while modified link clicks keep native behavior',()=>{
  const h=harness(),link={};h.frame.document.querySelector=selector=>selector==='#toolsPrimaryActions a[href="/navigation"]'?link:null;h.el('features').emit('load');
  let prevented=0;link.onclick({button:0,preventDefault(){prevented++;}});assert.equal(prevented,1);assert.equal(h.context.document.body.dataset.panel,'navigation');
  h.panel('tools').onclick();link.onclick({button:0,metaKey:true,preventDefault(){prevented++;}});assert.equal(prevented,1);assert.equal(h.context.document.body.dataset.panel,'tools');assert.equal(h.writes.length,0);
});


test('Back consumes an embedded drawer/detail before leaving controls',()=>{
 const h=harness();h.frame.history={state:{page:'setting',screen:'detail'},back(){this.state.screen=this.state.screen==='detail'?'items':'groups';}};h.panel('setting').onclick();
 assert.equal(h.context.CarrotCockpit.back(),true);assert.equal(h.context.document.body.dataset.panel,'setting');
 assert.equal(h.context.CarrotCockpit.back(),true);assert.equal(h.context.document.body.dataset.panel,'setting');
 assert.equal(h.context.CarrotCockpit.back(),true);assert.equal(h.context.document.body.dataset.panel,'vision');assert.equal(h.writes.length,0);
});
test('a parked confirmation is visibly withdrawn as soon as telemetry expires',()=>{
 const h=harness();h.park();h.mode(1).onclick();assert.equal(h.el('modeConfirm').hidden,false);h.advance(1501);h.tick();
 assert.equal(h.el('modeConfirm').hidden,true);assert.match(h.el('profileStatus').textContent,/已取消/);assert.equal(h.writes.length,0);
});
test('navigation card awaits the real end result and does not infer destination from a save button',async()=>{
 const h=harness();let finish;const api={snapshot:()=>({known:true,busy:false,active:true,label:'現有目的地'}),end:()=>new Promise(r=>finish=r)};
 h.el('navigation').contentWindow.CarrotNavigationView=api;h.tick();assert.equal(h.el('routeName').textContent,'現有目的地');assert.equal(h.el('routeEnd').disabled,false);
 const request=h.el('routeEnd').onclick();assert.match(h.el('routeFeedback').textContent,/正在結束/);finish({ended:true});await request;assert.match(h.el('routeFeedback').textContent,/已結束/);
 api.end=async()=>{throw Error('連線中斷');};await h.el('routeEnd').onclick();assert.match(h.el('routeFeedback').textContent,/未確認結束：連線中斷/);assert.equal(h.writes.length,0);
 api.snapshot=()=>({known:true,busy:true,active:true,label:'現有目的地'});h.tick();assert.equal(h.el('routeEnd').disabled,true);assert.equal(h.context.document.body.dataset.hasRoute,'true');
});
test('cockpit uses its native layout and waiting telemetry is not green',()=>{
 const h=harness();assert.equal(h.el('fullscreen'),undefined);
 h.sockets[0].onmessage({data:JSON.stringify({mode:'carrot-state-v1'})});h.tick();assert.equal(h.el('connection').dataset.state,'waiting');assert.equal(h.writes.length,0);
});


test('feature bootstrap timeout exposes a read-only retry and first-run setup owns the layout',()=>{
 const h=harness();h.frame.showPage=undefined;h.el('features').emit('load');h.run(41000);
 assert.equal(h.el('retryPanel').hidden,false);assert.match(h.el('panelStatusText').textContent,/尚未就緒/);
 h.panel('tools').onclick();assert.equal(h.el('retryPanel').hidden,false);assert.equal(h.writes.length,0);
 h.el('features').src='http://fixture/?cockpit_embed=1';h.el('retryPanel').onclick();assert.equal(h.el('features').src,'http://fixture/?cockpit_embed=1');assert.equal(h.writes.length,0);
 h.frame.__CARROT_BOOTSTRAP__={intro:{shouldShow:true}};h.el('features').emit('load');assert.equal(h.context.document.body.dataset.panel,'setting');assert.equal(h.el('panelStatus').hidden,true);assert.equal(h.el('panelTitle').textContent,'首次引導設定');
});


test('phone app shortcuts retain sound controls and camera-view reset without driving writes',async()=>{
 const h=harness(),sections=[];let resets=0;
 h.frame.loadSettings=async()=>{};h.frame.switchSettingTab=async()=>{};h.frame.selectGroup=id=>sections.push(id);h.el('features').emit('load');h.frame.CarrotVisionView={reset:()=>resets++};
 h.el('appsButton').onclick();h.el('soundShortcut').onclick();assert.equal(h.el('apps').open,false);assert.equal(h.context.document.body.dataset.panel,'setting');await h.flush();assert.deepEqual(sections,['SYS_SOUND']);
 h.el('resetViewSetting').onclick();assert.equal(resets,1);assert.match(h.el('visionSettingFeedback').textContent,/回到前方/);assert.equal(h.writes.length,0);
});

test('returning from an Apps dialog restores the originating shortcut and scroll',()=>{
  for(const [shortcut,dialog] of [['vehicleShortcut','vehicleDetails'],['visionShortcut','visionSettings'],['profileShortcut','profiles'],['displayShortcut','displaySettings']]){
    const h=harness(),apps=h.el('apps'),child=h.el(dialog);let focused=false;
    h.el(shortcut).focus=()=>{focused=true;};
    apps.scrollTop=90;h.el('appsButton').onclick();assert.equal(apps.scrollTop,0);
    apps.scrollTop=120;h.el(shortcut).onclick();
    assert.equal(apps.open,false);assert.equal(child.open,true);
    apps.scrollTop=0;child.close();h.docEvents.close({target:child});
    assert.equal(apps.open,true);assert.equal(apps.scrollTop,120);assert.equal(focused,true);
    assert.equal(h.writes.length,0);
  }
  const h=harness();
  h.el('appsButton').onclick();h.el('vehicleShortcut').onclick();h.el('routeOpen').onclick();
  h.docEvents.close({target:h.el('vehicleDetails')});
  assert.equal(h.el('apps').open,false);assert.equal(h.context.document.body.dataset.panel,'navigation');
});

test('the log destination highlights its visible entry as the screen changes size',()=>{
  const h=harness(),logs=h.panel('logs'),apps=h.el('appsButton');
  logs.offsetWidth=68;logs.onclick();
  assert.equal(logs['aria-current'],'page');assert.equal(apps['aria-current'],'false');
  logs.offsetWidth=0;h.events.resize();
  assert.equal(apps['aria-current'],'page');assert.equal(logs['aria-current'],'false');
});

test('a narrow navigation pane stays full screen while guidance and thumbnails change',()=>{
  const h=harness(),nav=h.el('navigation');let snapshot={known:true,active:false};
  h.register('map',{naturalWidth:512,hidden:false});
  nav.contentWindow.CarrotNavigationView={snapshot:()=>snapshot,refresh(){},refreshIfDue(){}};
  const value=()=>{h.tick();return h.context.document.body.dataset.hasRoute;};
  assert.equal(value(),'false');snapshot.active=true;assert.equal(value(),'true');
  snapshot={known:true,active:false,mapReady:true};assert.equal(value(),'true');
  snapshot.known=false;assert.equal(value(),'false');
  h.panel('navigation').onclick();assert.equal(h.el('features').hidden,true);
  snapshot={known:true,active:true};value();assert.equal(h.el('features').hidden,true);
  assert.equal(h.pages.at(-1),'setting');assert.ok(!h.pages.includes('deviceVision'));
});

test('panorama keeps the single map visible beside road telemetry without requiring a route',()=>{
  const h=harness({wide:true}), nav=h.el('navigation'), core=h.el('features');
  const active=[];nav.contentWindow.CarrotNavigationView={snapshot:()=>({known:true,active:false}),refresh(){},setCockpitVisible:visible=>active.push(visible)};
  h.panel('vision').onclick();h.tick();assert.equal(nav.hidden,false);assert.equal(core.hidden,false);
  assert.equal(h.context.document.body.dataset.panorama,'true');
  h.panel('navigation').onclick();assert.equal(core.hidden,false);assert.equal(active.at(-1),true);
  h.panel('setting').onclick();assert.equal(nav.hidden,true);assert.equal(active.at(-1),false);
  h.panel('vision').onclick();h.context.CarrotCockpit.pause();assert.equal(active.at(-1),false);
  h.context.CarrotCockpit.resume();assert.equal(active.at(-1),true);assert.deepEqual(h.writes,[]);
});

test('an early sound shortcut opens its section after the embedded page is ready',async()=>{
  const h=harness({ready:false}),sections=[];
  h.el('soundShortcut').onclick();
  h.frame.loadSettings=async()=>{};h.frame.switchSettingTab=async()=>{};h.frame.selectGroup=key=>sections.push(key);
  h.el('features').emit('load');await h.flush();assert.deepEqual(sections,['SYS_SOUND']);
  h.el('features').emit('load');await h.flush();assert.deepEqual(sections,['SYS_SOUND']);
  h.el('soundShortcut').onclick();h.panel('vision').onclick();
  h.frame.loadSettings=async()=>{};h.frame.switchSettingTab=async()=>{};h.frame.selectGroup=key=>sections.push(key);
  h.el('features').emit('load');await h.flush();assert.deepEqual(sections,['SYS_SOUND']);
});

test('All settings opens the original Carrot groups and clears a previous search', async()=>{
  const h=harness(),calls=[];
  h.frame.loadSettings=async()=>{};
  h.frame.switchSettingTab=async tab=>calls.push(tab);
  h.frame.exitSettingInlineSearchSurface=()=>calls.push('clear');
  h.frame.showSettingScreen=screen=>calls.push(screen);
  h.frame.history={replaceState(entry){this.state=entry;}};
  const button=h.panel('setting');
  button.closest=()=>h.el('apps');
  button.onclick();
  await h.flush();
  assert.deepEqual(calls,['carrot','clear','groups']);
  assert.equal(h.frame.history.state.screen,'groups');
  assert.equal(h.writes.length,0);
});

test('single navigation hides the scene and retains the chosen map theme',()=>{
  const h=harness();
  h.el('cockpitLayout').value='single';h.el('cockpitLayout').onchange();
  h.panel('navigation').onclick();
  assert.equal(h.el('features').hidden,true);
  assert.equal(h.el('navigation').hidden,false);
  h.el('cockpitMap').value='night';h.el('cockpitMap').onchange();
  assert.equal(h.el('navigation').contentDocument.documentElement.classList.contains('cockpit-night'),true);
});

test('automatic cockpit camera uses fresh speed and hysteresis',()=>{
  const h=harness(),urls=[];
  h.context.fetch=async url=>{if(url.includes('/camera/'))urls.push(url);return new Promise(()=>{});};
  h.el('cockpitSource').value='speed';h.el('cockpitSource').onchange();
  const speed=kph=>{h.send('carState',{canValid:true,vEgo:kph/3.6});h.tick();};
  speed(52);speed(45);speed(38);
  assert.deepEqual(urls,['/api/cockpit/camera/wide','/api/cockpit/camera/road','/api/cockpit/camera/wide']);
});

test('console expands either live frame without persisting layout or writing to the car',()=>{
  const h=harness({wide:true}),body=h.context.document.body;
  assert.equal(body.dataset.consoleHome,'true');
  for (const [id,panel] of [['ccMap','navigation'],['ccDrive','vision']]){
    h.el(id).onclick();
    assert.equal(body.dataset.panel,panel);
    assert.equal(body.dataset.consoleFocus,'true');
    assert.equal(body.dataset.panorama,'false');
    assert.equal(h.el('cockpitLayout').value,'auto');
    h.el('ccShrink').onclick();
    assert.equal(body.dataset.consoleHome,'true');
    h.el(id).onclick();
    assert.equal(h.context.CarrotCockpit.back(),true);
    assert.equal(body.dataset.consoleHome,'true');
    assert.equal(body.dataset.panel,'vision');
  }
  assert.deepEqual(h.writes,[]);
});
test('Home restores the two-pane home from single mode without overwriting the startup preference',()=>{
  const h=harness({wide:true}),layout=h.el('cockpitLayout');
  layout.value='single';layout.onchange();
  assert.equal(h.context.document.body.dataset.panorama,'false');
  h.el('ccHome').onclick();
  assert.equal(h.context.document.body.dataset.consoleHome,'true');
  assert.equal(layout.value,'single');
  h.el('ccQuickShortcut').onclick();
  assert.equal(h.el('ccQuick').open,true);
  assert.equal(h.el('ccSplit')['aria-pressed'],'true');
  assert.deepEqual(h.writes,[]);
});
test('wide Live View checks availability once and stops only its own camera on back / pause / panel switch',async()=>{
  for (const action of ['back','pause','setting','local','hidden']){
    const h=harness({wide:true}),w=h.frame,body=h.context.document.body;
    let starts=0,stops=0;
    w.CarrotVisionState={active:false,available:false};
    w.CarrotVisionStart=options=>{assert.equal(options.cockpitLive,true);starts++;w.CarrotVisionState.active=true;};
    w.CarrotVisionStop=()=>{stops++;w.CarrotVisionState.active=false;};
    let checks=0;
    w.CarrotVisionSyncAvailability=async()=>{checks++;w.CarrotVisionState.available=true;};
    h.el('ccLive').onclick();h.tick();
    assert.equal(body.dataset.consoleLive,'true');
    assert.equal(w.document.body.dataset.cockpitLive,'true');
    assert.equal(h.el('navigation').hidden,false);
    assert.equal(h.el('ccStream').disabled,true);
    assert.equal(starts,0);
    await h.flush();h.tick();
    assert.equal(checks,1);
    assert.equal(starts,1);
    if(action==='back')assert.equal(h.context.CarrotCockpit.back(),true);
    if(action==='pause')h.context.CarrotCockpit.pause();
    if(action==='setting')h.panel('setting').onclick();
    if(action==='local')h.el('ccLocal').onclick();
    if(action==='hidden'){h.context.document.hidden=true;h.events.pagehide();}
    assert.equal(stops,1,action);
    if(action!=='hidden')assert.equal(body.dataset.consoleLive,'false');
    assert.deepEqual(h.writes,[]);
  }
});
test('wide Live View never takes over recorded replay or another camera owner',async()=>{
  const h=harness({wide:true}),w=h.frame;
  w.CarrotVisionState={active:true,available:true};
  w.CarrotVisionStart=()=>assert.fail('unexpected start');
  w.CarrotVisionStop=()=>assert.fail('unexpected stop');
  w.CarrotVisionReplay={isActive:()=>true};
  h.el('ccLive').onclick();assert.notEqual(h.context.document.body.dataset.consoleLive,'true');
  w.CarrotVisionReplay=null;
  h.el('ccLive').onclick();await h.el('ccStream').onclick();h.el('ccLocal').onclick();
  assert.equal(w.document.body.dataset.cockpitLive,'false');
});

test('Live View expands in place, returns to split on Back, and Home ends only the owned stream',async()=>{
  const h=harness({wide:true}),w=h.frame,body=h.context.document.body;
  let starts=0,stops=0;
  w.CarrotVisionState={active:false,available:true};
  w.CarrotVisionStart=async()=>{starts++;w.CarrotVisionState.active=true;};
  w.CarrotVisionStop=()=>{stops++;w.CarrotVisionState.active=false;};
  h.el('ccLive').onclick();h.tick();
  await h.flush();
  h.el('ccLiveFull').onclick();
  assert.equal(body.dataset.liveFull,'true');
  assert.equal(h.el('ccLiveFull').textContent,'縮小');
  assert.equal(h.el('navigation').hidden,true);
  assert.equal(h.context.CarrotCockpit.back(),true);
  assert.equal(h.el('navigation').hidden,false);
  assert.equal(body.dataset.consoleLive,'true');
  assert.equal(stops,0);
  h.el('ccLiveFull').onclick();h.el('ccHome').onclick();
  assert.equal(body.dataset.consoleHome,'true');
  assert.equal(body.dataset.liveFull,'false');
  assert.equal(body.dataset.consoleLive,'false');
  assert.equal(h.el('navigation').hidden,false);
  assert.equal(starts,1);assert.equal(stops,1);
});

test('one Live View tap starts the camera, manual stop survives rendering and visibility',async()=>{
  const h=harness({wide:true}),w=h.frame;
  let starts=0,stops=0;
  w.CarrotVisionState={active:false,available:true};
  w.CarrotVisionStart=()=>{starts++;w.CarrotVisionState.active=true;};
  w.CarrotVisionStop=()=>{stops++;w.CarrotVisionState.active=false;};
  h.tick();assert.equal(starts,0);
  h.el('ccLive').onclick();h.el('ccLive').onclick();await h.flush();
  assert.equal(starts,1);
  w.CarrotVisionState.controlState='live';h.tick();
  assert.equal(h.el('ccStreamState').textContent,'即時影像');
  h.el('ccStream').onclick();h.tick();h.tick();
  assert.equal(stops,1);assert.equal(starts,1);
  await h.el('ccStream').onclick();assert.equal(starts,2);
  h.el('ccHome').onclick();assert.equal(stops,2);
});
test('late camera availability cannot start after exit, timeout, replay or a newer entry',async()=>{
  for(const action of ['home','pause','replay','timeout','new','hide']){
    const h=harness({wide:true}),w=h.frame;
    let release,starts=0;
    w.CarrotVisionState={active:false,available:false};
    w.CarrotVisionStart=()=>{starts++;w.CarrotVisionState.active=true;};
    w.CarrotVisionSyncAvailability=()=>new Promise(resolve=>{release=resolve;});
    h.el('ccLive').onclick();
    if(action==='home'||action==='new')h.el('ccHome').onclick();
    if(action==='hide'){h.context.document.hidden=true;h.events.pagehide();h.context.document.hidden=false;}
    if(action==='pause')h.context.CarrotCockpit.pause();
    if(action==='timeout')h.run(8500);
    if(action==='replay')w.CarrotVisionReplay={isActive:()=>true};
    w.CarrotVisionState.available=true;
    if(action==='new'){h.el('ccLive').onclick();await h.flush();h.el('ccStream').onclick();}
    release();await h.flush();h.tick();
    assert.equal(starts,action==='new'?1:0,action);
    assert.equal(h.writes.length,0);
  }
});
test('camera disabled or rejected gives feedback and explicit retry, no setting writes',async()=>{
  const h=harness({wide:true}),w=h.frame;
  let starts=0;
  w.CarrotVisionState={active:false,available:false,environment:{carrotVisionEnabled:0}};
  w.CarrotVisionStart=async()=>{starts++;throw Error('offline');};
  h.el('ccLive').onclick();await h.flush();h.tick();
  assert.match(h.el('ccStreamState').textContent,/啟用 Carrot Vision/);
  assert.equal(starts,0);assert.equal(h.el('ccStream').disabled,false);
  w.CarrotVisionState.available=true;
  await h.el('ccStream').onclick();h.tick();h.tick();
  assert.match(h.el('ccStreamState').textContent,/失敗/);
  assert.equal(starts,1);assert.deepEqual(h.writes,[]);
});

test('early Live View tap waits once for the feature frame and honours cancellation',async()=>{
  for(const action of ['ready','cancel','timeout','home','pause']){
    const h=harness({wide:true,ready:false}),w=h.frame;
    let starts=0;
    w.CarrotVisionState={active:false,available:true};
    w.CarrotVisionStart=()=>{starts++;w.CarrotVisionState.active=true;};
    h.el('ccLive').onclick();
    if(action==='cancel')h.el('ccLive').onclick();
    if(action==='timeout')h.run(9000);
    if(action==='home')h.el('ccHome').onclick();
    if(action==='pause')h.context.CarrotCockpit.pause();
    h.el('features').emit('load');await h.flush();h.tick();
    assert.equal(starts,action==='ready'?1:0,action);
  }
});

test('a visible projected tap resumes a paused cockpit once, hidden and synthetic events do not',async()=>{
  const h=harness({wide:true}),w=h.frame,doc=h.context.document;
  let starts=0,stops=0;
  w.CarrotVisionState={active:false,available:true};
  w.CarrotVisionStart=()=>{starts++;w.CarrotVisionState.active=true;};
  w.CarrotVisionStop=()=>{stops++;w.CarrotVisionState.active=false;};
  h.context.CarrotCockpit.pause();
  const count=h.sockets.length;
  doc.hidden=true;
  h.el('ccLive').onclick({isTrusted:true});
  doc.hidden=false;
  h.el('ccLive').onclick({isTrusted:false});
  h.tick();
  assert.equal(starts,0);
  assert.equal(h.sockets.length,count);
  assert.match(h.el('panelStatusText').textContent,/暫停/);
  h.el('ccLive').onclick({isTrusted:true});
  await h.flush();h.tick();
  assert.equal(h.sockets.length,count);            // a short pause keeps the connection
  assert.equal(starts,1);
  assert.equal(doc.body.dataset.consoleLive,'true');
  assert.equal(h.el('liveNotice').hidden,false);
  w.CarrotVisionState.controlState='live';
  h.tick();assert.equal(h.el('liveNotice').hidden,true);
  h.context.CarrotCockpit.pause();
  h.context.CarrotCockpit.pause();
  assert.equal(stops,1);
  assert.equal(w.CarrotVisionState.active,false);
  assert.deepEqual(h.writes,[]);
});

test('expanded cluster enters fullscreen Live View, exposes errors and recovers without a second session',async()=>{
  const h=harness({wide:true}),w=h.frame,body=h.context.document.body;
  let starts=0;
  w.CarrotVisionState={active:false,available:false,environment:{carrotVisionEnabled:0}};
  w.CarrotVisionStart=()=>{starts++;w.CarrotVisionState.active=true;};
  h.el('ccDrive').onclick();
  h.el('ccLive').onclick({isTrusted:true});
  await h.flush();h.tick();
  assert.equal(body.dataset.liveFull,'true');
  assert.equal(starts,0);
  assert.equal(h.el('liveNotice').hidden,false);
  assert.match(h.el('liveNotice').textContent,/啟用 Carrot Vision/);
  w.CarrotVisionState.available=true;
  await h.el('ccStream').onclick();
  h.el('ccLiveFull').onclick();
  assert.equal(body.dataset.consoleHome,'true');
  assert.equal(body.dataset.liveFull,'false');
  assert.equal(starts,1);
  h.el('ccHome').onclick();
  assert.equal(h.el('liveNotice').hidden,true);
});

test('a foreground return recreates the Kia canvas without tapping Live View',()=>{
  const h=harness({wide:true}),cluster=h.el('kiaCluster');
  Object.assign(cluster,{clientWidth:900,clientHeight:500,prepend(){}});
  h.el('kiaParked').querySelector=()=>({lastChild:{},setAttribute(){}});
  let created=0,destroyed=0,drawn=0;
  h.frame.CarrotCreateDrivingScene3D=()=>{
    const id=++created;
    return {canvas:{classList:{add(){}}},render(){drawn=id;return true;},pause(){},destroy(){destroyed++;}};
  };
  h.tick();
  assert.equal(drawn,1);
  h.context.CarrotCockpit.pause();
  h.context.CarrotCockpit.pause();
  h.tick();
  assert.equal(destroyed,1);
  assert.equal(created,1);
  h.context.CarrotCockpit.resume();
  assert.equal(drawn,2);
  h.context.document.hidden=true;
  h.docEvents.visibilitychange();
  assert.equal(destroyed,2);
  h.context.document.hidden=false;
  h.docEvents.visibilitychange();
  assert.equal(drawn,3);
  assert.deepEqual(h.writes,[]);
});
