// Why the driver took over: asked once when the car drives calmly again, and a list to fill in while parked. An answer is never needed.
export const REASONS=[['lane','壓線、偏離車道'],['brake','煞車太晚'],['turn','轉彎不對'],['other','其他']];
export const FINE=['fine','不是問題'];
const WHAT={brake:'你踩了煞車',steer:'你轉了方向盤',off:'輔助自己結束'};
const two=n=>String(n).padStart(2,'0'),NUMBER=/^\d{10,17}$/;

/** [number, seconds left] of the device, null for anything else. */
export function readAsk(value){
  return Array.isArray(value)&&NUMBER.test(value[0])&&value[1]>0&&value[1]<=8?{id:value[0],left:value[1]}:null;
}

/** The question while driving. It goes by itself, with every warning and once it is answered. */
export function createTakeoverAsk(doc,target,{box,post,tr=text=>text}){
  let shown='',done='',until=0,thanks=0;
  const head=doc.createElement('p'),title=doc.createElement('b'),note=doc.createElement('small'),keys=doc.createElement('div'),line=doc.createElement('i');
  head.append(title,note);box.append(head,keys,line);
  const buttons=REASONS.map(([reason,name])=>{
    const b=doc.createElement('button');b.type='button';b.dataset.reason=reason;b.dataset.name=name;
    b.onclick=async()=>{
      if(!shown||done===shown)return;const id=done=shown;
      try{await post('/api/takeovers',{id,reason});title.textContent=tr('已記下');}catch{title.textContent=tr('沒有記下，停車後可以補填');}
      note.textContent='';keys.hidden=true;thanks=target.performance.now()+1500;
    };
    keys.append(b);return b;
  });
  return {
    /** ask: readAsk(), allowed: no warning and a page with the road. Returns whether it is on the screen. */
    update(ask,allowed){
      const now=target.performance.now();
      if(thanks&&now>=thanks){thanks=0;shown='';}
      if(ask&&allowed&&!thanks&&ask.id!==done){
        if(shown!==ask.id){
          shown=ask.id;keys.hidden=false;title.textContent=tr('剛才為什麼接手？');note.textContent=tr('可以不理它');
          for(const b of buttons)b.textContent=tr(b.dataset.name);
        }
        until=now+ask.left*1000;line.style.transform=`scaleX(${Math.min(1,ask.left/8).toFixed(3)})`;
      }else if(!thanks&&(!allowed||!ask||now>until))shown='';
      if(!allowed){shown='';thanks=0;}
      box.hidden=!shown;return !!shown;
    },
  };
}

/** What a line of the list says. */
export function takeoverRow(row){
  const at=new Date(row.time*1000),reason=[...REASONS,FINE].find(([id])=>id===row.reason)?.[1];
  return {title:`${at.getMonth()+1}/${at.getDate()} ${two(at.getHours())}:${two(at.getMinutes())}`,reason:reason||'還沒填',answered:!!reason,what:WHAT[row.what]||'',speed:Number.isFinite(row.speed)?row.speed:null};
}

/** page: where the list lives. speed(km/h): text in the unit of the driver. */
export function createTakeovers(doc,target,{page,json,post,tr=text=>text,speed=v=>v+' km/h'}){
  const note=doc.createElement('p'),video=doc.createElement('video'),list=doc.createElement('div'),foot=doc.createElement('div');
  note.setAttribute('role','status');video.controls=true;video.playsInline=true;video.hidden=true;video.className='cab-clip-video';foot.className='cab-row';
  page.append(note,video,list,foot);
  let open=false,blocked=false,rows=[],changing='',asked=false,generation=0;
  const say=text=>{note.textContent=tr(text);};
  const button=(text,run)=>{const b=doc.createElement('button');b.type='button';b.textContent=tr(text);b.disabled=blocked;b.onclick=run;return b;};
  const stop=()=>{video.pause();video.removeAttribute('src');video.load();video.hidden=true;};
  async function give(row,reason){
    try{await post('/api/takeovers',{id:row.id,reason});row.reason=reason;changing='';say('');show();}catch{say('沒有記下，請重試');}
  }
  const minutes=()=>[...new Set(rows.filter(r=>r.segment&&r.reason!=='fine').slice(0,10).map(r=>r.segment))];
  function show(){
    list.replaceChildren(...rows.map(row=>{
      const v=takeoverRow(row),div=doc.createElement('div'),name=doc.createElement('span'),small=doc.createElement('small'),keys=doc.createElement('div');
      div.className='cab-row';keys.className='cab-segments';name.append(v.title+'　'+tr(v.reason));
      small.textContent=[tr(v.what),v.speed===null?'':speed(v.speed)].filter(Boolean).join('　');name.append(small);
      if(!v.answered||changing===row.id)keys.append(...[...REASONS,FINE].map(([id,text])=>{const b=button(text,()=>void give(row,id));b.setAttribute('aria-pressed',String(row.reason===id));return b;}));
      else keys.append(button('更改',()=>{changing=row.id;show();}));
      if(row.segment)keys.append(button('看影片',()=>{
        video.hidden=false;video.src='/api/dashcam/video/'+encodeURIComponent(row.segment);video.onloadedmetadata=()=>{video.currentTime=Math.max(0,(row.at||0)-8);video.play()?.catch(()=>{});};
        page.scrollIntoView?.({block:'start'});
      }));
      div.append(name,keys);return div;
    }));
    const some=minutes();foot.hidden=!some.length;
    if(some.length){
      const text=doc.createElement('span'),small=doc.createElement('small');text.append(tr('傳送這些片段'));
      small.textContent=tr('每筆傳一分鐘的影片和紀錄，內容含位置。會傳到網頁設定裡的上傳伺服器');text.append(small);
      foot.replaceChildren(text,button(asked?'再按一次傳送':'傳送',async()=>{
        if(!asked){asked=true;show();return;}
        asked=false;
        try{await post('/api/dashcam/upload/start',{segments:some});say('已開始傳送，進度在「行程回放」');}catch{say('沒有開始傳送，請確認網路');}
        show();
      }));
    }
  }
  async function refresh(){
    const mine=++generation;
    try{
      const value=await json('/api/takeovers');if(!open||mine!==generation)return;
      rows=(Array.isArray(value.rows)?value.rows:[]).filter(r=>NUMBER.test(r?.id));
      say(blocked?'停車後可以補填':rows.length?'不填也可以。只存在車機和行車紀錄':'還沒有接手紀錄');show();
    }catch{if(open&&mine===generation)say('無法讀取，請確認車機連線');}
  }
  video.addEventListener('error',()=>{if(!video.hidden)say('這個裝置無法播放這段影片');});
  return {open(){open=true;asked=false;changing='';void refresh();},close(){if(!open)return;open=false;generation++;stop();},
    block(next){blocked=next;if(open){if(next)stop();void refresh();}}};
}
