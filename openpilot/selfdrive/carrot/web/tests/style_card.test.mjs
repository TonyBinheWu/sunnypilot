import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createStyleCard} from '../src/features/cab/style_card.js';
import {KNOWN} from '../src/features/cab/i18n.js';

const node=tag=>({tag,children:[],attrs:{},textContent:'',hidden:false,setAttribute(k,v){this.attrs[k]=v;},append(...n){this.children.push(...n);},prepend(...n){this.children.unshift(...n);}});
function make(value){
  let time=0,more=0;const sent=[],drive=node('div'),card=node('section'),style={value,busy:false,failed:false,read:async()=>{},choose:async body=>{sent.push(body);style.value={...style.value,...body};}};
  const view=createStyleCard({createElement:node},{drive,card,style,more:()=>more++,now:()=>time});
  return {view,card,style,sent,chip:drive.children[0],keys:card.children[1].children,rest:card.children[0].children[1],close:card.children[0].children[2],to(t){time=t;view.tick(t,true);},get more(){return more;}};
}
const VALUE={styles:true,style:1};

test('a tap opens the styles, another one takes effect at once, and it closes by itself',async()=>{
  const c=make(VALUE);c.to(0);assert.equal(c.chip.hidden,false);assert.equal(c.chip.textContent,'標準');assert.equal(c.card.hidden,true);
  c.chip.onclick();assert.equal(c.card.hidden,false);assert.equal(c.keys[2].attrs['aria-pressed'],'true');
  c.keys[0].onclick();await 0;await 0;assert.deepEqual(c.sent,[{style:3}]);assert.equal(c.chip.textContent,'慢活');
  c.to(8000);assert.equal(c.card.hidden,false);c.to(9100);assert.equal(c.card.hidden,true);
  c.chip.onclick();c.close.onclick();assert.equal(c.card.hidden,true);
  c.chip.onclick();c.rest.onclick();assert.equal(c.card.hidden,true);assert.equal(c.more,1);
});

test('only in the driving view and with a cruise that has styles',()=>{
  const c=make(VALUE);c.to(0);c.chip.onclick();c.view.tick(10,false);assert.ok(c.chip.hidden&&c.card.hidden);c.to(20);assert.ok(!c.chip.hidden&&c.card.hidden);
  const other=make({styles:false,style:null});other.to(0);assert.equal(other.chip.hidden,true);
  const plain=make({styles:true,style:null});plain.to(0);assert.equal(plain.chip.textContent,'駕駛風格');
});

test('its words are translated',()=>{
  const words=[...readFileSync(new URL('../src/features/cab/style_card.js',import.meta.url),'utf8').replace(/\/\/.*$/gm,'').matchAll(/'([^'<>]*[一-鿿][^'<>]*)'/g)].map(m=>m[1]);
  assert.ok(words.length>6);assert.deepEqual(words.filter(w=>!KNOWN.has(w)),[]);
});
