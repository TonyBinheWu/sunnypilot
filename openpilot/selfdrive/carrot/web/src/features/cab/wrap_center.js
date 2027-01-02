// The wrap center: our own car on a stage, colors, films, patterns and details below it. Nothing is saved before "套用". It only changes the car that
// the cockpit, the device and FormosaLink draw.
import {drawShowroom,showroomModels} from '../cockpit/showroom.js';
import {VEHICLE_SKINS} from '../cockpit/vehicle.js';
import {VEHICLE_PAINTS,vehiclePaint} from '../cockpit/vehicle_paint.js';
import {FILMS,MOST,PATTERNS,SAVED,SETS,SETTING,designText,plainDesign,readDesign,readWrap,savedDesigns,savedText,wrapText} from '../cockpit/wrap.js';

const TABS=[['sets','整車套裝'],['color','顏色'],['film','材質'],['pattern','花樣'],['detail','細部'],['saved','我的收藏']];
const VIEWS=[['front','正面',.62,.17],['side','側面',Math.PI/2,.08],['rear','車尾',2.42,.19],['top','車頂',.7,.85]];
const PARTS=[['color','主色'],['second','副色'],['accent','點綴']];
export const SWATCHES=['#e7edf4','#f7eef0','#c9bda7','#aab5c3','#616b78','#3a424c','#14181e','#a72d39','#742339','#ff5a1f','#c47a3d','#e3b444','#ffe14d','#526b61','#8b9a86','#138786','#27d3c3','#a5cbdc','#355d8b','#1c3056','#2b2fa8','#766593','#c9557d','#f27fa3'];
const RIMS=[['-','原樣'],['#14171b','黑'],['#d3d9e0','亮銀'],['#8f98a4','灰'],['#b08d57','古銅'],['#e3b444','金'],['#a72d39','紅'],['#ff5a1f','橘']];
const ROOFS=[['-','同車身'],['#14171b','黑'],['#e7edf4','白'],['#3a424c','灰'],['#a72d39','紅'],['#1c3056','藍']];
const GLASS=[[10,'透明'],[35,'淺'],[60,'深'],[90,'全黑']];

/** The design for a pattern: with its own colors, or with those that were chosen before. */
export function withPattern(design,id,keep){
  const row=PATTERNS.find(r=>r.id===id);
  if(!row)return design;
  const [color,second,accent]=!keep&&row.colors.length?row.colors:[design.color,design.second,design.accent];
  return {...design,pattern:id,color,second,accent};
}
/** What is stored on the device. A car as it came needs no wrap. */
export function settingsOf(design){
  const plain=wrapText({...design,second:'#14181e',accent:'#ff5a1f'})===wrapText(plainDesign(design.color));
  const named=Object.entries(VEHICLE_PAINTS).find(([,hex])=>hex===design.color)?.[0];
  return {vision_vehicle_color:named||design.color,[SETTING]:plain?'':wrapText(design)};
}
export function designOf(settings){
  const color=VEHICLE_PAINTS[vehiclePaint(settings.vision_vehicle_color)]||vehiclePaint(settings.vision_vehicle_color),wrap=readWrap(settings[SETTING]);
  return wrap?{color,...wrap}:plainDesign(color);
}
/** The car that the showroom draws: what was chosen, else what the device found. */
export const modelOf=(settings,found)=>showroomModels[settings.vision_vehicle_model]?settings.vision_vehicle_model:settings.vision_vehicle_model&&settings.vision_vehicle_model!=='auto'?null:showroomModels[found]?found:null;

export function createWrapCenter(doc,win,{root,json,post,tr=t=>t,found=()=>null,held=()=>'',changed=()=>{},closed=null}){
  const make=(tag,className='',text='')=>{const n=doc.createElement(tag);if(className)n.className=className;if(tag==='button')n.type='button';if(text)n.textContent=tr(text);return n;};
  const button=(text,press,className='')=>{const b=make('button',className,text);b.onclick=press;return b;};
  let settings={},design=null,tab='pattern',part='color',keep=false,busy=false,bearing=2.42,elevation=.19,frame=0,thumbs=[],open=false,asking=false;
  const head=make('header'),title=make('h1'),name=make('small'),tools=make('div','wrap-keys'),stage=make('canvas'),views=make('div','wrap-views'),tabs=make('nav','wrap-tabs'),rail=make('div','wrap-rail'),say=make('p','wrap-say');
  const apply=button('套用到愛車',()=>void save(),'wrap-go'),keepIt=button('收藏',()=>void store()),back=button('還原',()=>{keep=false;set(plainDesign('#e7edf4'));tell('已改回原本外觀，按套用才會儲存');});
  root.classList.add('wrap');root.setAttribute('role','dialog');stage.tabIndex=0;say.setAttribute('role','status');tabs.setAttribute('role','tablist');
  head.append(title,tools);tools.append(back,keepIt,apply);if(closed)tools.append(button('關閉',()=>shut(),'wrap-close'));
  root.append(head,stage,views,tabs,rail,say);root.hidden=true;
  for(const [,text,b,e] of VIEWS)views.append(button(text,()=>{bearing=b;elevation=e;schedule();}));
  for(const [id,text] of TABS){const b=button(text,()=>{tab=id;rail.scrollLeft=0;fill();});b.dataset.tab=id;b.setAttribute('role','tab');tabs.append(b);}
  const tell=text=>{say.textContent=text?tr(text):'';};
  const model=()=>modelOf(settings,found());
  const skinOf=d=>({id:model(),paint:d.color,finish:'gloss',livery:'none',wrap:d});
  const camera=(b,e,zoom)=>({view:[Math.cos(b)*Math.cos(e),Math.sin(b)*Math.cos(e),Math.sin(e)],zoom});

  function picture(canvas,d,b,e,zoom){
    const w=Math.round(canvas.clientWidth*Math.min(win.devicePixelRatio||1,2)),h=Math.round(canvas.clientHeight*Math.min(win.devicePixelRatio||1,2));
    if(!w||!h)return false;
    if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h;}
    const ctx=canvas.getContext('2d');ctx.clearRect(0,0,w,h);
    return drawShowroom(ctx,camera(b,e,zoom),skinOf(d),{});
  }
  function draw(){
    frame=0;
    if(!open||!design||doc.hidden||!model())return;
    if(!picture(stage,design,bearing,elevation,1.3))return; // the model is on its way and tells when it is there
    // One small picture per frame keeps turning the car smooth
    const next=thumbs.find(t=>!t.done);
    if(next){next.done=picture(next.canvas,next.design,2.42,.19,1.14);schedule();}
  }
  const schedule=()=>{if(open)frame||=win.requestAnimationFrame(draw);};
  function set(next){design=next;fill();}
  function chosen(b,on){b.setAttribute('aria-pressed',String(on));return b;}
  function tile(d,text,on,press){
    const b=make('button','wrap-tile'),canvas=make('canvas');b.append(canvas,make('span','',text));b.onclick=press;thumbs.push({canvas,design:d,done:false});return chosen(b,on);
  }
  function swatch(hex,text,on,press){
    const b=make('button','wrap-swatch'),i=make('i');if(hex!=='-')i.style.background=hex;else i.dataset.none='true';b.append(i);if(text)b.append(make('span','',text));else b.setAttribute('aria-label',hex);b.onclick=press;return chosen(b,on);
  }
  function group(text,...nodes){const g=make('section','wrap-group');g.append(make('b','',text),...nodes);return g;}
  const row=(...nodes)=>{const r=make('div','wrap-row');r.append(...nodes);return r;};
  const PAGES={
    sets:()=>SETS.map(s=>{const d=readDesign(s.design);return tile(d,s.name,designText(d)===designText(design),()=>{keep=false;set(d);});}),
    pattern:()=>PATTERNS.map(p=>tile(withPattern(design,p.id,keep),p.name,design.pattern===p.id,()=>set(withPattern(design,p.id,keep)))),
    film:()=>FILMS.map(f=>tile({...design,film:f.id},f.name,design.film===f.id,()=>set({...design,film:f.id}))),
    color(){
      const which=row(...PARTS.map(([id,text])=>chosen(button(text,()=>{part=id;fill();}),part===id))),own=make('input');
      own.type='color';own.value=design[part];own.setAttribute('aria-label',tr('自訂顏色'));own.onchange=()=>{keep=true;set({...design,[part]:own.value.toLowerCase()});};
      const colors=make('div','wrap-colors');
      colors.append(...SWATCHES.map(hex=>swatch(hex,'',design[part]===hex,()=>{keep=true;set({...design,[part]:hex});})),own);
      const note=part!=='color'&&design.pattern==='plain'&&design.film!=='flip'?[make('small','','素色只用主色，選了花樣才看得到副色和點綴')]:part==='second'&&design.film==='flip'&&design.pattern==='plain'?[make('small','','變色龍用主色和點綴')]:[];
      const g=make('section','wrap-group');g.append(which,colors,...note);return [g];
    },
    detail:()=>[group('車頂',row(...ROOFS.map(([hex,text])=>swatch(hex,text,design.roof===hex,()=>set({...design,roof:hex}))))),
      group('輪圈',row(...RIMS.map(([hex,text])=>swatch(hex,text,design.rims===hex,()=>set({...design,rims:hex}))))),
      group('車窗膜',row(...GLASS.map(([value,text])=>chosen(button(text,()=>set({...design,glass:value})),GLASS.reduce((a,b)=>Math.abs(b[0]-design.glass)<Math.abs(a[0]-design.glass)?b:a)[0]===value))))],
    saved(){
      const rows=savedDesigns(settings[SAVED]),nodes=rows.map(d=>{
        const box=make('div','wrap-kept');box.append(tile(d,PATTERNS.find(p=>p.id===d.pattern).name,designText(d)===designText(design),()=>{keep=true;set(d);}),button('刪除',()=>void send({[SAVED]:savedText(rows.filter(x=>designText(x)!==designText(d)))},'已刪除')));return box;});
      const g=make('section','wrap-group'),code=make('input');code.type='text';code.value=designText(design);code.maxLength=90;code.spellcheck=false;code.setAttribute('aria-label',tr('設計碼'));
      g.append(make('b','','設計碼'),code,row(button('複製',()=>{code.select();try{doc.execCommand('copy');tell('已複製，傳給朋友就能貼上同一款');}catch{tell('請長按文字複製');}}),
        button('使用這組碼',()=>{const d=readDesign(code.value);if(d){keep=true;set(d);tell('');}else tell('這組設計碼不完整');})));
      return [...nodes,...(rows.length?[]:[make('p','','還沒有收藏。調好後按「收藏」，最多 12 款')]),g];
    },
  };
  function fill(){
    title.textContent=tr('貼膜中心')+' ';name.textContent=model()?VEHICLE_SKINS[model()].name:'';title.append(name);
    for(const b of tabs.children)b.setAttribute('aria-selected',String(b.dataset.tab===tab));
    for(const b of [apply,keepIt,back])b.disabled=busy||!model();
    thumbs=[];views.hidden=!model();
    if(model())rail.replaceChildren(...PAGES[tab]());
    else{
      // No model of this car: any of the showroom may stand for it
      const pick=make('select');pick.append(...[['','請選擇車型'],...Object.keys(showroomModels).map(id=>[id,VEHICLE_SKINS[id].name])].map(([id,text])=>{const o=make('option','',text);o.value=id;return o;}));
      pick.onchange=()=>{if(pick.value){settings={...settings,vision_vehicle_model:pick.value};fill();}};
      const g=make('section','wrap-group');g.append(make('b','','這台車還沒有 3D 模型'),make('small','','可以先選一款外形接近的車'),pick);rail.replaceChildren(g);stage.getContext('2d').clearRect(0,0,stage.width,stage.height);
    }
    schedule();
  }
  async function send(values,done){
    if(busy)return false;
    const why=held();if(why){tell(why);return false;}
    busy=true;fill();let good=false;
    try{
      const saved=(await post('/api/web_settings',values)).settings||{};
      good=Object.entries(values).every(([key,value])=>saved[key]===value);
      if(good)settings={...settings,...saved,vision_vehicle_model:values.vision_vehicle_model??settings.vision_vehicle_model};
    }catch{}
    busy=false;fill();tell(good?done:'車機沒有確認，請重試');return good;
  }
  async function save(){
    const model_=settings.vision_vehicle_model;
    if(await send({...settingsOf(design),...(model_?{vision_vehicle_model:model_}:{})},'已套用，車機和座艙幾秒內換上'))changed(settings);
  }
  async function store(){
    const rows=savedDesigns(settings[SAVED]),code=designText(design);
    if(rows.some(d=>designText(d)===code)){tell('這款已經收藏過');return;}
    if(rows.length>=MOST){tell('收藏已滿，請先刪除一款');return;}
    await send({[SAVED]:savedText([design,...rows])},'已收藏');
  }
  let pointer=null,at=[0,0];
  stage.onpointerdown=e=>{if(pointer!==null||e.button!==0)return;pointer=e.pointerId;at=[e.clientX,e.clientY];stage.setPointerCapture(pointer);};
  stage.onpointermove=e=>{
    if(e.pointerId!==pointer)return;
    bearing+=(at[0]-e.clientX)*.011;elevation=Math.min(1.3,Math.max(.02,elevation+(e.clientY-at[1])*.007));at=[e.clientX,e.clientY];schedule();
  };
  for(const type of ['lostpointercapture','pointercancel'])stage.addEventListener(type,()=>{pointer=null;});
  stage.onkeydown=e=>{const d={ArrowLeft:.2,ArrowRight:-.2}[e.key];if(d){e.preventDefault();bearing+=d;schedule();}};
  doc.addEventListener('carrot:showroomready',schedule);doc.addEventListener('visibilitychange',schedule);
  win.addEventListener('resize',()=>{for(const t of thumbs)t.done=false;schedule();});
  function shut(){open=false;root.hidden=true;win.cancelAnimationFrame(frame);frame=0;closed?.();}
  return {
    get open(){return open;},shut,
    async show(){
      const why=held();if(why)return why;
      if(asking)return '';
      open=true;asking=true;root.hidden=false;title.textContent=tr('貼膜中心');tell('');stage.setAttribute('aria-label',tr('車身模型，左右拖曳轉車，上下拖曳看車頂'));
      try{settings=(await json('/api/web_settings')).settings||{};design=designOf(settings);keep=Boolean(readWrap(settings[SETTING]));fill();}
      catch{tell('讀不到車機設定，請確認連線');}
      asking=false;return '';
    },
    tick(){if(open&&held())shut();},redraw:()=>design&&fill(),
  };
}
