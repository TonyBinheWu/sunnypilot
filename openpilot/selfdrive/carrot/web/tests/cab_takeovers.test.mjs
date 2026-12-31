import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {FINE,REASONS,createTakeoverAsk,readAsk,takeoverRow} from '../src/features/cab/takeovers.js';

class Node{
  constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.style={};this.hidden=false;this.textContent='';}
  append(...n){this.children.push(...n);}
}
function screen(){
  let now=0;const sent=[],box=new Node('div');box.hidden=true;let fail=false;
  const ask=createTakeoverAsk({createElement:t=>new Node(t)},{performance:{now:()=>now}},{box,post:async(url,v)=>{sent.push([url,v]);if(fail)throw Error();}});
  const [head,keys]=box.children;
  return {box,sent,title:()=>head.children[0].textContent,keys,wait:ms=>{now+=ms;},broken(){fail=true;},update:(value,allowed=true)=>ask.update(readAsk(value),allowed)};
}
const one=['1799000000000',6];

test('only a real question of the device is asked',()=>{
  assert.deepEqual(readAsk(one),{id:'1799000000000',left:6});
  for(const bad of [null,undefined,[],['x',5],['1799000000000',0],['1799000000000',90],[1799000000000,'a'],'1799'])assert.equal(readAsk(bad),null);
});

test('it is asked, answered once and goes',async()=>{
  const s=screen();assert.equal(s.update(null),false);assert.equal(s.update(one),true);assert.equal(s.keys.children.length,4);
  await s.keys.children[0].onclick();await s.keys.children[1].onclick();
  assert.deepEqual(s.sent,[['/api/takeovers',{id:'1799000000000',reason:'lane'}]]);assert.equal(s.title(),'已記下');assert.equal(s.keys.hidden,true);
  assert.equal(s.update(one),true);s.wait(1600);assert.equal(s.update(one),false);
  assert.equal(s.update(['1799000009999',8]),true);assert.equal(s.keys.hidden,false);
});

test('a warning takes its place at once',()=>{
  const s=screen();s.update(one);assert.equal(s.update(one,false),false);assert.equal(s.box.hidden,true);
});

test('without an answer it goes when the device stops asking',()=>{
  const s=screen();s.update(one);s.wait(300);assert.equal(s.update(null),false);assert.equal(s.sent.length,0);
});

test('an answer that did not arrive is said',async()=>{
  const s=screen();s.broken();s.update(one);await s.keys.children[2].onclick();assert.match(s.title(),/停車後可以補填/);
});

test('rows of the list',()=>{
  const row=takeoverRow({time:1799000000,what:'steer',speed:62,reason:'lane'});
  assert.equal(row.reason,'壓線、偏離車道');assert.equal(row.answered,true);assert.equal(row.what,'你轉了方向盤');
  assert.deepEqual([takeoverRow({time:1,reason:null}).reason,takeoverRow({time:1,reason:'<b>'}).answered,takeoverRow({time:1,what:'x'}).what],['還沒填',false,'']);
});

test('the page has the place for both and every word in four languages',()=>{
  const read=name=>readFileSync(new URL(name,import.meta.url),'utf8'),html=read('../cab.html');
  for(const part of ['id="takeoverAsk"','data-trip="taken"','data-trip-page="taken"'])assert.ok(html.includes(part));
  const words=new Map(read('../src/features/cab/i18n.js').split(/\r?\n/).filter(l=>l.split('|').length===4).map(l=>[l.split('|')[0],l]));
  for(const [,text] of [...REASONS,FINE])assert.ok(words.has(text),text);
  const used=[...read('../src/features/cab/takeovers.js').matchAll(/(?:say|tr|button)\((?:[^'()]*\?)?'([^']+)'/g)].map(m=>m[1]);
  assert.ok(used.length>10);for(const text of used)assert.ok(words.has(text),text);
});
