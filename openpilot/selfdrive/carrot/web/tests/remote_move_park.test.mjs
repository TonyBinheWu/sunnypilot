import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const read=path=>readFileSync(new URL('../'+path,import.meta.url),'utf8');

/** The card in a page made of nothing but what it uses, with a device that says `creep` */
function page(lang='zh-tw',answer={ok:true},posts=[]){
  const node=tag=>{const n={tag,dataset:{},children:[],style:{},hidden:false,isConnected:true,textContent:'',listeners:{},attributes:{},
    append(...c){n.children.push(...c);},appendChild(c){n.children.push(c);return c;},replaceChildren(...c){n.children=c;},setAttribute(k,v){n.attributes[k]=v;},
    addEventListener(k,f){n.listeners[k]=f;},getClientRects:()=>[1],getBoundingClientRect:()=>({left:0,right:9,top:0,bottom:9}),setPointerCapture(){}};return n;};
  const sent=[],socket={readyState:1,bufferedAmount:0,send:v=>sent.push(JSON.parse(v)),close(){}};
  const context=vm.createContext({LANG:lang,performance,navigator:{},location:{protocol:'http:',host:'c4'},confirm:()=>true,setInterval:f=>{context.tick=f;return 1;},clearInterval(){},JSON,
    window:{addEventListener(){},removeEventListener(){}},document:{createElement:node,createElementNS:(_,t)=>node(t),addEventListener(){},removeEventListener(){},hidden:false},
    fetch:async(url,o)=>{if(o.body)posts.push([url,JSON.parse(o.body)]);return {ok:true,json:async()=>answer};}});
  vm.runInContext(read('js/pages/remote_move.js')+'\nglobalThis.TEXT=REMOTE_MOVE_TEXT;globalThis.make=remoteMoveCard;',context);
  const card=context.make({connect:()=>socket}),[head,say,body]=card.children;
  if(answer.back!==undefined)return {body,tick:()=>context.tick(),posts,TEXT:context.TEXT};
  body.children.find(c=>c.className==='remote-move-start').onclick();
  const say_=(creep,more={})=>socket.onmessage({data:JSON.stringify({type:'status',tick:1,state:'ready',way:null,reason:null,zones:null,near:[],radar:null,
    blocked:{forward:null,back:null},moved:0,tries:5,token:'a'.repeat(32),delay:20,result:null,creep:{session:false,moving:false,speed:0,reason:null,park:true,ready:true,phase:null,gear:'park',missing:[],...creep},...more})});
  const ways=()=>Object.fromEntries(body.children.filter(c=>c.dataset.way).map(c=>[c.dataset.way,c]));
  return {say,head,body,sent,status:say_,ways,TEXT:context.TEXT};
}

test('from P both buttons are there, and a held one names its way',()=>{
  const p=page();p.status({});
  assert.equal(p.ways().back.hidden,false);assert.match(p.say.textContent,/按住前進或後退/);
  p.ways().back.listeners.pointerdown({preventDefault(){},pointerId:1});
  assert.equal(p.sent.at(-1).type,'hold');assert.equal(p.sent.at(-1).way,'back');
  p.status({session:true,moving:true,phase:'go',gear:'neutral'},{state:'moving',way:'back'});assert.match(p.say.textContent,/換檔中/);
  p.status({session:true,moving:true,phase:'go',gear:'reverse',speed:.2},{state:'moving',way:'back'});assert.match(p.say.textContent,/後退中/);
  p.ways().back.listeners.pointerup();assert.equal(p.sent.at(-1).type,'release');
  p.status({session:true,phase:'end',gear:'reverse',ready:false,reason:'door'},{state:'stopped',way:'back',reason:'driving',blocked:{forward:'driving',back:'driving'}});
  assert.match(p.say.textContent,/車門開著.*排回 P 檔/);assert.equal(p.say.dataset.tone,'stop');assert.equal(p.ways().back.attributes['aria-disabled'],'true');
});

test('within a cruise there is only forward, as before',()=>{
  const p=page();p.status({park:undefined,session:true},{blocked:{forward:null,back:'unsupported'}});
  assert.equal(p.ways().back.hidden,true);assert.match(p.say.textContent,/鬆開煞車/);
  assert.equal(p.body.children[0].textContent,'');p.status({park:undefined,restart:true});assert.match(p.body.children[0].textContent,/熄火再發動/);
});

test('a car that does not answer is told with what was silent',()=>{
  const p=page();p.status({reason:'no_answer',missing:['2b5']});assert.match(p.say.textContent,/沒有回應.*2b5/);
});

test('it says loudly when the driver has to shift to P',()=>{
  const p=page();p.status({session:true,phase:'end',shift:true,ready:false,gear:'drive',reason:'let_go'});assert.match(p.say.textContent,/自己排到 P 檔/);assert.equal(p.say.dataset.tone,'stop');
});

test('a reason of the cruise is never shown as a code',()=>{
  const p=page();p.status({reason:'need_engage',ready:false});assert.doesNotMatch(p.say.textContent,/[a-z]_[a-z]/);
});

test('every reason has words in every language',()=>{
  const {TEXT}=page(),source=read('../../car/park_move.py');
  const reasons=new Set([...source.matchAll(/, '([a-z_]+)'\),\n/g),...source.matchAll(/_stop\('([a-z_]+)'/g)].map(m=>m[1]).concat('lost','slow','close','sensors'));
  assert.ok(reasons.size>22);
  for(const [lang,text] of Object.entries(TEXT)){assert.deepEqual([...reasons].filter(r=>!text.creep.park.why[r]),[],lang);assert.deepEqual(Object.keys(text.creep.park).sort(),Object.keys(TEXT.en.creep.park).sort());}
});

test('who switched it on for going forward is asked again before it goes back',async()=>{
  const state={ok:true,refused:null,creep:true,back:false,pin:'locked',still:true,sensors:'off'},wait=()=>new Promise(r=>setTimeout(r,5));
  const p=page('zh-tw',state),more=p.body.children.find(c=>/後退/.test(c.textContent));assert.equal(more.hidden,true);
  p.tick();await wait();assert.equal(more.hidden,false);
  more.onclick();await wait();assert.deepEqual(p.posts,[['/api/move/creep',{on:true}]]);
  const q=page('zh-tw',{...state,back:true});q.tick();await wait();assert.equal(q.body.children.find(c=>/後退/.test(c.textContent)).hidden,true);
});
