import lexicon from './nav_lexicon.json' with {type:'json'};

const tones=/[ˇˊ˙ˋ]/g;
const bare=reading=>reading.replace(tones,'');
const keys={
  zh:['ㄅㄉˇˋㄓˊ˙ㄚㄞㄢㄦ','ㄆㄊㄍㄐㄔㄗㄧㄛㄟㄣ','ㄇㄋㄎㄑㄕㄘㄨㄜㄠㄤ','ㄈㄌㄏㄒㄖㄙㄩㄝㄡㄥ'],
  en:['QWERTYUIOP','ASDFGHJKL','ZXCVBNM'],
  num:['1234567890','-.,/()#&+','縣市區鄉鎮村里','路街段巷弄號樓'],
};
const numberShortcuts=['之','鄰','座','室','棟','附','甲','乙','丙','丁','樓之','地下'];
const shortcuts=['路','段','巷','弄','號','市','區','縣','街','鄉','鎮','樓'];
let readings;
function dictionary(){
  if(!readings){
    const all=Object.entries(lexicon.chars).map(([sound,chars])=>[sound,[...chars]]);
    for(const [sound,place] of lexicon.places)all.push([sound,[place]]);
    readings=all.map(([sound,words])=>({sound,words,key:bare(sound)}));
  }
  return readings;
}

// Tones are optional. Do not conflate explicitly entered tones or search
// online while composing. Exact readings precede longer place completions.
export function navCandidates(raw){
  const input=bare(raw);
  if(!input)return [];
  const groups=[[],[],[],[]];
  for(const {sound,words,key} of dictionary()){
    if(!key.startsWith(input))continue;
    let pos=0;
    for(const c of sound){
      if(c===raw[pos])pos++;
      else if(!'ˇˊˋ˙'.includes(c))break;
    }
    if(pos!==raw.length)continue;
    const exact=input===key;
    const tier=exact?(words[0].length>1?0:1):(words[0].length>1?2:3);
    groups[tier].push(words);
  }
  // Interleave alternative tones instead of burying common characters.
  const results=new Set();
  collect: for(const [tier,lists] of groups.entries()){
    let more=true;
    for(let i=0;more;i++){
      more=false;
      for(const list of lists)if(i<list.length){
        more=true;results.add(list[i]);
        if(tier>=2&&results.size>=96)break collect;
      }
    }
  }
  const priority={'ㄊㄞ':'台臺','ㄊㄨ':'土','ㄔㄥ':'城成','ㄔㄜ':'車','ㄒㄧㄤ':'鄉巷','ㄌㄧ':'里','ㄕㄣ':'深','ㄍㄨㄥ':'公工','ㄌㄡ':'樓','ㄧ':'義一','ㄅㄢ':'板','ㄑㄧㄠ':'橋','ㄅㄟ':'北','ㄕ':'市','ㄌㄨ':'路','ㄓㄨㄥ':'中','ㄋㄢ':'南','ㄍㄠ':'高','ㄉㄨㄥ':'東','ㄒㄧ':'西','ㄑㄩ':'區','ㄐㄧㄝ':'街','ㄏㄠ':'號','ㄒㄧㄣ':'新信','ㄩㄢ':'園院','ㄓㄢ':'站','ㄉㄚ':'大','ㄕㄢ':'山'};
  const common=[...(priority[input]||'')].filter(c=>results.has(c));
  return [...new Set([...common,...results])];
}

export function editNavText(value,start,end,text,max,action='insert'){
  const chars=[...value.slice(0,start)];
  if(action==='clear')return {value:'',cursor:0};
  if(action==='back'&&start===end)start-=chars.at(-1)?.length||0;
  if(action==='left')return {value,cursor:start===end?start-(chars.at(-1)?.length||0):start};
  if(action==='right')return {value,cursor:start===end?end+([...value.slice(end)][0]?.length||0):end};
  const result=value.slice(0,start)+text+value.slice(end);
  return result.length<=max?{value:result,cursor:start+text.length}:null;
}

/** host: where the keys go on the new page. It has no favourites form and tells itself when keys are shown. */
export function installNavKeyboard(doc,{host=null,changed=()=>{}}={}){
  const get=id=>doc.getElementById(id);
  const query=get('query'),sheet=host||get('ccRoutes')?.parentElement;
  if(!sheet||!query)return null;
  const win=doc.defaultView;
  const name=get('favoriteName'),address=get('favoriteQuery'),editor=get('favoriteForm');
  const node=(tag,cls,text='')=>{
    const el=doc.createElement(tag);el.className=cls;el.textContent=text;return el;
  };
  const button=(text,action,label,cls='')=>{
    const key=node('button',cls,text);
    key.type='button';key.dataset.action=action;
    if(label)key.setAttribute('aria-label',label);
    return key;
  };
  const pad=node('div','nav-pad');
  pad.id='navKeyboard';pad.hidden=true;
  pad.setAttribute('role','group');pad.setAttribute('aria-label','導航虛擬鍵盤');
  const bar=node('div','nav-suggestions'),grid=node('div','nav-key-grid'),bottom=node('div','nav-key-row nav-foot');
  pad.append(bar,grid,bottom);sheet.append(pad);
  const quick=node('div','nav-quick');
  for(const word of ['停車場','加油站','充電站','便利商店','車站','醫院'])quick.append(button(word,'place'));
  const browse=button('我的最愛與導航','hide',null,'nav-browse');
  get('ccRoutes')?.append(quick,browse);
  const notice=node('details','nav-notice');
  notice.append(node('summary','','注音字表授權'),node('small','',lexicon.credits));
  get('mapConfig').append(notice);
  let field=null,mode='zh',lower=false,buffer='',options=[],page=0;
  const pageSize=()=>win.innerWidth<620?4:6;
  const reset=()=>{buffer='';page=0;options=[];};
  function renderBar(){
    const size=pageSize(),list=buffer?options:mode==='num'?numberShortcuts:shortcuts;
    page=Math.min(page,Math.max(0,Math.ceil(list.length/size)-1));
    const reading=node('output','nav-reading',buffer||({zh:'注音',en:'英文',num:'數字'})[mode]);
    reading.setAttribute('aria-live','polite');
    const prev=button('‹','prev','上一頁候選字'),next=button('›','next','下一頁候選字');
    prev.disabled=page===0;next.disabled=(page+1)*size>=list.length;
    const items=node('div','nav-choices');
    for(const word of list.slice(page*size,(page+1)*size)){
      const b=button(word,'pick',null,word.length>2?'long':'');items.append(b);
    }
    if(!list.length)items.append(node('span','','請調整注音'));
    bar.replaceChildren(reading,prev,items,next);
  }
  function renderGrid(){
    grid.replaceChildren();
    pad.dataset.language=mode;
    for(const [i,line] of keys[mode].entries()){
      const row=node('div','nav-key-row');
      if(mode==='en'&&i===2)row.append(button('⇧','shift',lower?'切換大寫':'切換小寫','function'));
      for(const key of line){
        const letter=lower&&mode==='en'?key.toLowerCase():key;
        row.append(button(letter,mode==='zh'?'compose':'type',null,'ˊˇˋ˙'.includes(letter)?'tone':''));
      }
      if(i===keys[mode].length-1)row.append(button('⌫','back','退格','function'));
      grid.append(row);
    }
    const primary=field===query?'搜尋':field===name?'下一欄':'完成';
    bottom.replaceChildren(
      button(mode==='zh'?'ABC':'注音',mode==='zh'?'en':'zh'),
      button(mode==='num'?'ABC':'123',mode==='num'?'en':'num'),
      button('清除','clear'),button('‹','left','游標向左'),
      button('空白','space',null,'space'),button('›','right','游標向右'),
      button('收起','hide','收起鍵盤'),button(primary,'enter','鍵盤'+primary,'enter')
    );
    renderBar();
  }
  function show(input){
    if(!doc.body.classList.contains('search-open')||input.disabled)return;
    if(field!==input){reset();mode='zh';}
    field=input;
    sheet.dataset.keypad=input===query?'search':'favorite';
    pad.hidden=false;changed(true);
    renderGrid();
    field.focus({preventScroll:true});
    if(field!==query)field.scrollIntoView({block:'nearest'});
  }
  function hide(){
    const previous=field;field=null;reset();pad.hidden=true;changed(false);
    delete sheet.dataset.keypad;
    previous?.blur();
  }
  function edit(text='',action='insert'){
    if(!field||field.disabled)return false;
    const change=editNavText(field.value,field.selectionStart,field.selectionEnd,text,field.maxLength,action);
    if(!change)return false;
    const changed=field.value!==change.value;
    field.value=change.value;
    field.focus({preventScroll:true});
    field.setSelectionRange(change.cursor,change.cursor);
    if(changed)field.dispatchEvent(new win.Event('input',{bubbles:true}));
    return true;
  }
  function commit(text=options[0]){
    if(!text||!edit(text))return false;
    reset();renderBar();return true;
  }
  function submit(){
    if(buffer&&!commit())return;
    if(field===query){if(!get('search').disabled)get('search').click();}
    else if(field===name)show(address);
    else hide();
  }
  function run(action,text){
    if(!field||field.disabled)return;
    switch(action){
      case 'compose':{
        const tone='ˊˇˋ˙'.includes(text);
        if((!buffer&&tone)||buffer.length>24)return;
        if(!buffer&&field===query){
          // Invalidate an in-flight result even before a syllable is committed.
          query.dispatchEvent(new win.Event('input',{bubbles:true}));
        }
        const raw=(tone?buffer.replace(/[ˇˊ˙ˋ]$/,''):buffer)+text;
        const matches=navCandidates(raw);
        if(!matches.length&&tone)return;
        if(!matches.length&&options.length&&!tone){
          if(!commit())return;
          buffer=text;options=navCandidates(text);
        }else{buffer=raw;options=matches;}
        page=0;renderBar();return;
      }
      case 'pick':commit(text);return;
      case 'prev':page--;renderBar();return;
      case 'next':page++;renderBar();return;
      case 'back':
        if(!buffer){edit('','back');return;}
        buffer=buffer.slice(0,-1);page=0;options=navCandidates(buffer);renderBar();return;
      case 'clear':reset();edit('','clear');renderBar();return;
      case 'hide':hide();return;
      case 'enter':submit();return;
      case 'space':if(buffer)commit();else edit(' ');return;
      case 'shift':lower=!lower;renderGrid();return;
      case 'place':reset();field.select();edit(text);renderBar();return;
    }
    if(buffer&&!commit())return;
    if(Object.hasOwn(keys,action)){mode=action;renderGrid();}
    else if(action==='type')edit(text);
    else if(action==='left'||action==='right')edit('',action);
  }
  function onKey(e){
    const target=e.target.closest('button[data-action]');
    if(target&&!target.disabled)run(target.dataset.action,target.textContent);
  }
  for(const el of [pad,quick,browse]){
    el.addEventListener('pointerdown',e=>{if(e.target.closest('button'))e.preventDefault();});
    el.addEventListener('click',onKey);
  }
  for(const input of [query,name,address].filter(Boolean)){
    input.readOnly=true;
    input.setAttribute('inputmode','none');
    input.setAttribute('autocomplete','off');
    input.setAttribute('aria-controls',pad.id);
    input.spellcheck=false;
    input.addEventListener('click',()=>show(input));
    input.addEventListener('focus',()=>{if(input!==field)show(input);});
    input.addEventListener('keydown',e=>{
      if(e.ctrlKey||e.metaKey||e.altKey||e.isComposing)return;
      const action={Backspace:'back',ArrowLeft:'left',ArrowRight:'right',Enter:'enter',Escape:'hide'}[e.key];
      if(action||e.key.length===1){
        e.preventDefault();run(action||'type',e.key);
      }
    });
    input.addEventListener('paste',e=>{
      const text=e.clipboardData?.getData('text/plain');
      if(text){e.preventDefault();run('type',text.replace(/[\r\n]+/g,' '));}
    });
  }
  if(!host)query.placeholder='輸入地點或地址';
  query.setAttribute('aria-label','目的地');
  get('form').addEventListener('submit',e=>{
    if(field===query&&buffer&&!commit()){e.preventDefault();e.stopImmediatePropagation();return;}
    if(query.value.trim().length>=2)hide();
  },true);
  editor?.addEventListener('submit',e=>{
    if(field&&field!==query&&buffer&&!commit()){e.preventDefault();e.stopImmediatePropagation();}
  },true);
  if(editor)new win.MutationObserver(()=>{
    if(editor.hidden){if(field&&field!==query)hide();}
    else if(doc.body.classList.contains('search-open')&&field!==name&&field!==address)show(name);
  }).observe(editor,{attributes:true,attributeFilter:['hidden']});
  win.addEventListener('resize',()=>{if(field)renderBar();});
  return {hide,open:()=>show(query),back:()=>{if(!field)return false;hide();return true;}};
}
