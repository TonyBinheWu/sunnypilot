// Clips of the road video: marked while driving, watched when the car stands.
const REASONS={'not recording':'車機目前沒有在錄影',full:'片段已滿，請先刪除舊的',storage:'車機儲存空間不足'};
export const markText=error=>error?REASONS[error]||'沒有儲存，請確認車機連線':'已標記：前 3 分鐘與後 1 分鐘';
const two=n=>String(n).padStart(2,'0');
/** What a saved clip is called and whether it can be watched. */
export function clipRow(clip){
  const at=new Date(clip.time*1000),s=clip.seconds||0;
  return {title:`${at.getMonth()+1}/${at.getDate()} ${two(at.getHours())}:${two(at.getMinutes())}`,
    note:clip.state==='saving'?'儲存中，約 2 分鐘內完成':clip.state==='failed'?'沒有取得影片':`${Math.floor(s/60)} 分 ${two(s%60)} 秒　${(clip.parts.reduce((n,p)=>n+p.size,0)/1e6).toFixed(0)} MB`,
    ready:clip.state==='ready'&&clip.parts.length>0};
}

/** page: where the list lives. moving(): no video while the car drives. */
export function createClips(doc,target,{page,json,tr=text=>text}){
  const list=doc.createElement('div'),note=doc.createElement('p'),video=doc.createElement('video');
  note.setAttribute('role','status');video.controls=true;video.playsInline=true;video.hidden=true;video.className='cab-clip-video';
  page.append(video,note,list);
  let playing=null,part=0,timer=null,open=false,blocked=false,asked='',generation=0;
  const say=text=>{const t=tr(text);if(note.textContent!==t)note.textContent=t;};
  const button=(text,run)=>{const b=doc.createElement('button');b.type='button';b.textContent=tr(text);b.onclick=run;return b;};
  function stop(){playing=null;video.pause();video.removeAttribute('src');video.load();video.hidden=true;}
  function load(index,begin=true){
    part=index;const p=playing.parts[index];
    video.src=p.url;video.onloadedmetadata=()=>{if(p.from>0)video.currentTime=p.from;if(begin)video.play()?.catch(()=>{});};
  }
  const next=()=>{if(!playing)return;if(part+1<playing.parts.length)load(part+1);else video.pause();};
  video.addEventListener('timeupdate',()=>{const p=playing?.parts[part];if(p&&p.to<59.5&&video.currentTime>=p.to&&!video.paused)next();});
  video.addEventListener('ended',next);
  video.addEventListener('error',()=>{if(playing)say('這個裝置無法播放，請下載後觀看');});
  function show(clips){
    list.replaceChildren(...clips.map(clip=>{
      const row=clipRow(clip),div=doc.createElement('div'),name=doc.createElement('span'),small=doc.createElement('small'),keys=doc.createElement('div');
      div.className='cab-row';keys.className='cab-segments';small.textContent=tr(row.note);name.append(row.title,small);
      if(row.ready){
        const play=button('播放',()=>{if(blocked)return;playing=clip;video.hidden=false;say(row.title);load(0);page.scrollIntoView?.({block:'start'});});play.disabled=blocked;play.dataset.play='';
        const save=button('下載',()=>{clip.parts.forEach((p,i)=>target.setTimeout(()=>{const a=doc.createElement('a');a.href=p.url+'?download=1';a.download='';doc.body.append(a);a.click();a.remove();},i*600));say('一分鐘一個檔案。座艙 APP 內無法下載時，請用手機瀏覽器開啟');});
        keys.append(play,save);
      }
      if(clip.state!=='saving'){
        const remove=button(asked===clip.id?'再按一次刪除':'刪除',async()=>{
          if(asked!==clip.id){asked=clip.id;show(clips);return;}
          asked='';if(playing?.id===clip.id)stop();
          try{await json('/api/clips/'+clip.id,{method:'DELETE'});}catch{say('沒有刪除，請重試');}
          void refresh();
        });keys.append(remove);
      }
      div.append(name,keys);return div;
    }));
  }
  async function refresh(){
    const mine=++generation;target.clearTimeout(timer);
    try{
      const {clips}=await json('/api/clips');
      if(!open||mine!==generation)return;
      show(clips);
      if(!playing)say(clips.length?blocked?'停車後可以播放':'':'還沒有片段。在實況畫面按「儲存」，會留下前 3 分鐘與後 1 分鐘。');
      if(clips.some(c=>c.state==='saving'))timer=target.setTimeout(refresh,5000);
    }catch{if(open&&mine===generation){say('無法讀取片段，請確認車機連線');timer=target.setTimeout(refresh,5000);}}
  }
  return {
    open(){if(open)return;open=true;void refresh();},
    close(){open=false;asked='';generation++;target.clearTimeout(timer);if(playing)stop();},
    block(moving){
      if(moving===blocked)return;blocked=moving;
      if(moving&&playing)stop();
      if(open){say(moving?'停車後可以播放':'');for(const b of list.querySelectorAll('[data-play]'))b.disabled=moving;}
    },
  };
}
