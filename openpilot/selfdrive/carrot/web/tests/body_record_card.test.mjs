import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const read=path=>readFileSync(new URL('../'+path,import.meta.url),'utf8');
const wait=()=>new Promise(r=>setTimeout(r,5));
const items=['window_fl','window_fr','window_rl','window_rr','mirrors','locks','tailgate'];
const base={ok:true,active:false,onroad:true,items,times:3,saving:false,results:{},file:false};
const going={...base,active:true,logging:true,parked:true,plan:items,item:'window_rl',at:2,done:2,wait:0};
async function page(first,{lang='zh-tw',answer}={}){
  const sent=[];let tick,now=0;
  const node=tag=>({tag,style:{},dataset:{},children:[],textContent:'',isConnected:true,setAttribute(k,v){this[k]=v;},append(...n){this.children.push(...n);},replaceChildren(...n){this.children=n;}});
  const state={value:first};
  const context=vm.createContext({LANG:lang,performance:{now:()=>now},document:{createElement:node,hidden:false},setInterval:f=>{tick=f;return 1;},clearInterval(){},
    fetch:async(url,options)=>{if(options.method==='POST'){sent.push(JSON.parse(options.body));return {json:async()=>answer||state.value};}if(!state.value)throw Error('away');return {json:async()=>state.value};}});
  vm.runInContext(read('js/pages/body_record.js')+'\nglobalThis.TEXT=BODY_RECORD_TEXT;globalThis.make=bodyRecordCard;globalThis.GROUPS=BODY_RECORD_GROUPS;',context);
  const card=context.make();await wait();
  const all=n=>[n,...(n.children||[]).flatMap(all)],[,,say,body]=card.children;
  return {card,say,body,sent,state,TEXT:context.TEXT,GROUPS:context.GROUPS,words:()=>all(body).map(n=>n.textContent).join('|'),key:t=>all(body).find(n=>n.tag==='button'&&n.textContent.includes(t)),
    keys:t=>all(body).filter(n=>n.tag==='button'&&n.textContent===t),tick:async(ms=400)=>{now+=ms;tick();await wait();}};
}

test('before the first recording there are the four groups, and one group can be recorded alone',async()=>{
  const p=await page(base);assert.match(p.words(),/車窗（四扇/);assert.equal(p.keys('錄這項').length,4);
  p.keys('錄這項')[0].onclick();await wait();assert.deepEqual(p.sent,[{action:'start',items:items.slice(0,4)}]);
  p.key('全部錄一次').onclick();await wait();assert.deepEqual(p.sent[1],{action:'start'});
  const off=await page({...base,onroad:false});assert.equal(off.key('全部錄一次').disabled,true);assert.match(off.say.textContent,/發動/);
});

test('one movement at a time, and the press names the item it was made for',async()=>{
  const p=await page(going);assert.match(p.words(),/第 3 項，共 7 項/);assert.match(p.words(),/左後車窗：降到底/);
  p.key('做完了（第 2 次').onclick();await wait();assert.deepEqual(p.sent,[{action:'done',item:'window_rl'}]);
  const up=await page({...going,done:3});assert.match(up.words(),/升到頂/);assert.match(up.words(),/第 2 次/);
});

test('the key waits for the quiet start and the pause after a movement',async()=>{
  const p=await page({...going,item:'window_fl',at:0,done:0,wait:4.2});assert.match(p.words(),/不要碰任何東西/);assert.equal(p.key('再等 5 秒').disabled,true);
  p.state.value={...going,wait:.8};await p.tick();assert.equal(p.key('記錄中').disabled,true);
  p.state.value={...going,wait:0};await p.tick();assert.equal(p.key('做完了').disabled,false);
});

test('not parked, not listening and a lost device stop the key',async()=>{
  const p=await page({...going,parked:false});assert.equal(p.key('做完了').disabled,true);assert.match(p.say.textContent,/P 檔/);
  p.state.value={...going,logging:false};await p.tick();assert.equal(p.key('做完了').disabled,true);
  p.state.value=null;for(let i=0;i<4;i++)await p.tick();assert.match(p.say.textContent,/沒有回應/);
  const q=await page(going,{answer:{ok:false,error:'moved'}});q.key('做完了').onclick();await wait();assert.match(q.say.textContent,/從頭再做/);
  await q.tick(7000);assert.equal(q.say.textContent,'');
});

test('the same answer leaves the keys in place, so that a press is not lost',async()=>{
  const p=await page(going),key=p.key('做完了');await p.tick();await p.tick();assert.equal(p.key('做完了'),key);
});

test('results, the place of the signals and the file',async()=>{
  const p=await page({...base,file:true,results:{window_fl:{result:'found',signals:[{bus:0,address:0x411,bit:19}],count:1},mirrors:{result:'none',signals:[],count:0}}});
  assert.match(p.words(),/左前車窗\|找到訊號/);assert.match(p.words(),/後照鏡\|這條線上沒有/);assert.match(p.words(),/0 · 0x411 · 19/);assert.equal(p.keys('錄這項').length,7);
  assert.ok(p.body.children.some(n=>n.href==='/api/body_record/file'));
});

test('every language has every word, item and refusal',async()=>{
  const {TEXT,GROUPS}=await page(base),shape=v=>v&&typeof v==='object'?Object.fromEntries(Object.entries(v).sort(([a],[b])=>a<b?-1:1).map(([k,x])=>[k,shape(x)])):typeof v;
  const server=read('../server/features/body_record.py'),source=read('../body_record.py');
  const reasons=[...server.matchAll(/Refused\('([a-z_]+)'\)/g)].map(m=>m[1]).filter(r=>r!=='invalid');assert.ok(reasons.length>6);
  assert.deepEqual([...Object.values(GROUPS)].flat().join(),items.join());for(const i of items)assert.ok(source.includes(`'${i}'`));
  for(const text of Object.values(TEXT)){assert.deepEqual(shape(text),shape(TEXT['zh-tw']));assert.deepEqual(reasons.filter(r=>!text.why[r]),[]);assert.deepEqual(items.filter(i=>!text.items[i]),[]);}
  const html=read('index.html');assert.ok(html.indexOf('body_record.js')<html.indexOf('pages/setting.js"'));
});
