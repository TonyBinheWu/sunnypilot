import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const read=path=>readFileSync(new URL('../'+path,import.meta.url),'utf8'),wait=()=>new Promise(r=>setTimeout(r,5));
const node=tag=>({tag,style:{},children:[],attrs:{},textContent:'',isConnected:true,setAttribute(k,v){this.attrs[k]=v;},append(...n){this.children.push(...n);}});
async function page(value,answer={ok:true,last:{running:true,code:1}}){
  const sent=[];let tick;const context=vm.createContext({LANG:'zh-tw',document:{createElement:node,hidden:false},setInterval:f=>{tick=f;return 1;},clearInterval(){},
    fetch:async(url,o)=>({json:async()=>{if(o.method==='POST'){sent.push(JSON.parse(o.body));return answer;}return value;}})});
  vm.runInContext(read('js/pages/cluster_icons.js')+'\nglobalThis.TEXT=CLUSTER_ICON_TEXT;globalThis.make=clusterIconCard;',context);
  const card=context.make();await wait();const [,,,say,all,row]=card.children;return {card,say,all,row,sent,TEXT:context.TEXT,tick:async()=>{tick();await wait();}};
}
test('it plays all codes or one, and says which one is shown',async()=>{
  const p=await page({ok:true,unavailable:null,last:null});assert.notEqual(p.card.style.display,'none');
  p.all.onclick();await wait();assert.deepEqual(p.sent[0],{codes:[1,2,3,4,5,6,7]});assert.match(p.say.textContent,/代碼 1/);assert.equal(p.all.textContent,'停止');
  p.all.onclick();await wait();assert.deepEqual(p.sent[1],{codes:[]});p.row.children[4].onclick();await wait();assert.deepEqual(p.sent[2],{codes:[5]});
});
test('other cars do not see it, a refusal is told',async()=>{
  assert.equal((await page({ok:true,unavailable:'car',last:null})).card.style.display,'none');
  const p=await page({ok:true,unavailable:null,last:null},{ok:false,error:'no_answer'});p.all.onclick();await wait();assert.match(p.say.textContent,/沒有回應/);
});
test('every reason has words in every language',async()=>{
  const {TEXT}=await page({ok:true,unavailable:'car',last:null}),source=read('../../car/cluster_icon_test.py')+read('../server/features/cluster_icons.py');
  const reasons=new Set([...source.matchAll(/, '([a-z_]+)'\)[,\n]/g),...source.matchAll(/'(stopped|done|unknown|offroad|no_answer)'/g)].map(m=>m[1]));assert.ok(reasons.size>=8);
  for(const t of Object.values(TEXT)){assert.deepEqual(Object.keys(t).sort(),Object.keys(TEXT.en).sort());assert.deepEqual([...reasons].filter(r=>!(r in t.why)),[]);}
});
