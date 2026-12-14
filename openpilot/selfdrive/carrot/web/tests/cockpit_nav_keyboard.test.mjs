import {test} from 'node:test';
import assert from 'node:assert/strict';
import {navCandidates,editNavText,installNavKeyboard} from '../src/features/cockpit/nav_keyboard.js';

test('Taiwan address entry ranks exact single readings and places with optional tones',()=>{
  for(const [raw,word] of Object.entries({'ㄊㄞ':'台','ㄅㄟ':'北','ㄕ':'市','ㄌㄨ':'路','ㄊㄞㄅㄟ':'台北','ㄊㄞˊㄅㄟˇ':'台北',
    'ㄊㄨˇㄔㄥˊ':'土城','ㄍㄠㄒㄩㄥ':'高雄','ㄅㄢㄑㄧㄠ':'板橋','ㄓㄨㄥㄕㄢ':'中山'})){
    assert.equal(navCandidates(raw)[0],word,raw);
  }
  assert.ok(navCandidates('ㄊㄞˊ').includes('臺'));
  assert.ok(!navCandidates('ㄊㄞˋ').includes('台'));
  assert.ok(navCandidates('ㄓㄨㄥ').length>6);
  assert.deepEqual(navCandidates(''),[]);
});
test('cursor, selection, backspace and length limit never split a supplementary character',()=>{
  assert.deepEqual(editNavText('台北市',1,2,'中',80),{value:'台中市',cursor:2});
  assert.equal(editNavText('台北',2,2,'市',2),null);
  assert.deepEqual(editNavText('甲𠮷乙',3,3,'',80,'back'),{value:'甲乙',cursor:1});
  assert.equal(editNavText('甲𠮷乙',3,3,'',80,'left').cursor,1);
  assert.equal(editNavText('甲𠮷乙',1,1,'',80,'right').cursor,3);
  assert.deepEqual(editNavText('台北',0,0,'',80,'clear'),{value:'',cursor:0});
});

test('cockpit uses the original read-only text fields and submits only on an explicit keyboard search',()=>{
  const ids={},events=[];
  function node(id=''){
    const el={id,value:'',dataset:{},children:[],handlers:{},maxLength:200,selectionStart:0,selectionEnd:0,
      setAttribute(key,value){this[key]=value;},
      append(...nodes){this.children.push(...nodes);},
      replaceChildren(...nodes){this.children=nodes;},
      addEventListener(type,fn){this.handlers[type]=fn;},
      dispatchEvent(e){events.push(id+':'+e.type);},
      focus(){},blur(){},click(){events.push(id+':click');},
      setSelectionRange(a,b){this.selectionStart=a;this.selectionEnd=b;},
    };
    if(id)ids[id]=el;
    return el;
  }
  for(const id of ['ccRoutes','form','query','favoriteName','favoriteQuery','favoriteForm','mapConfig','search'])node(id);
  const sheet=ids.ccRoutes.parentElement=node();
  const doc={getElementById:id=>ids[id],body:{classList:{contains:()=>true}},createElement:()=>node(),
    defaultView:{MutationObserver:class {observe(){}},innerWidth:1800,Event,addEventListener(){}}};
  const kb=installNavKeyboard(doc);
  for(const input of [ids.query,ids.favoriteName,ids.favoriteQuery]){
    assert.equal(input.readOnly,true);
    assert.equal(input.inputmode,'none');
  }
  kb.open();
  const pad=sheet.children[0];
  function key(label){
    const find=el=>el.dataset.action&&el.textContent===label?el:el.children.map(find).find(Boolean);
    const target=find(pad);
    assert.ok(target,label);
    pad.handlers.click({target:{closest:()=>target}});
  }
  for(const letter of ['ㄊ','ㄞ','ㄅ','ㄟ','台北','空白','123','1','0','1'])key(letter);
  assert.equal(ids.query.value,'台北 101');
  assert.ok(events.every(e=>e==='query:input'));
  key('搜尋');
  assert.equal(events.at(-1),'search:click');
  assert.equal(kb.back(),true);
  assert.equal(kb.back(),false);
  assert.equal(pad.hidden,true);
  assert.equal(sheet.dataset.keypad,undefined);
});
