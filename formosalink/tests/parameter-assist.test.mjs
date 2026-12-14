import assert from 'node:assert/strict';
import test from 'node:test';
import {setImmediate} from 'node:timers/promises';
import {parameterAssistance} from '../web/parameter-assist.js';

function element(tag,textContent){
  return {tag,textContent,style:{},children:[],setAttribute(){},
    append(...nodes){this.children.push(...nodes);},
    replaceChildren(...nodes){this.children=nodes;},
    find(text){return this.children.find(n=>n.textContent===text);}};
}
globalThis.Option=class {constructor(text,value){Object.assign(this,{text,value});}};
const opts={element,language:()=>'zh-TW',active:()=>true,ask:async()=>true};

test('owner can decline a grant and explicitly revoke an active permission',async()=>{
  const panel=element('article'),calls=[];
  let consent=false,grant=null;
  const api=async(path,body)=>{
    assert.equal(path,'/devices/A/parameter-assist');
    if(body){calls.push(body.mode);grant=body.mode==='off'?null:{mode:body.mode,expires:1900000000};}
    return {available:true,grant};
  };
  parameterAssistance({...opts,api,panel,device:{id:'A'},ask:async()=>consent});
  await setImmediate();
  await panel.find('允許檢視及調整').onclick();
  assert.deepEqual(calls,[]);
  consent=true;
  await panel.find('僅供檢視').onclick();
  await panel.find('立即取消授權').onclick();
  assert.deepEqual(calls,['view','off']);
});

for(const mode of ['view','edit'])test('administrator controls match '+mode+' grant',async()=>{
  const panel=element('article'),writes=[];
  const api=async(path,body)=>{
    if(path==='/admin/parameter-assist')return {devices:[{device:'A',mode,id:'g',expires:1900000000}]};
    assert.equal(path,'/admin/parameter-assist/A/g');
    if(body)writes.push(body);
    return {revision:'r',values:{ShowLaneInfo:body?2:1,NNFF:1},targets:{ShowLaneInfo:2},options:{ShowLaneInfo:[0,1,2]}};
  };
  parameterAssistance({...opts,api,panel});
  await setImmediate();
  await panel.find('查看參數').onclick();
  const [display,readonly]=panel.children.at(-1).children;
  assert.equal(readonly.find('儲存'),undefined);
  if(mode==='view')assert.equal(display.find('儲存'),undefined);
  else{
    display.children[1].value='2';
    await display.find('儲存').onclick();
    assert.deepEqual(writes,[{revision:'r',changes:{ShowLaneInfo:2}}]);
    assert.match(panel.children[1].textContent,/已由車機回讀確認/);
  }
});
