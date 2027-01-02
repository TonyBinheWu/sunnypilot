// Updates of the device and of the cockpit itself, which the device serves: one git pull brings both. It is used after a restart of the device, so that
// a drive never mixes two versions, and then this page loads itself again. The Android app around the page has its own update.
const LEFT='carrot_cab_updated';
const short=hash=>String(hash||'').slice(0,7)||'—';

/** What the page says and offers. git: /api/tools/git_status, running: the version in use. */
export function updateView({git,running,parked,busy,failed}){
  if(busy)return {text:'正在更新，請不要熄火或拔掉電源',pull:false,restart:false};
  if(!git)return {text:'讀不到版本，請確認車機連線',pull:false,restart:false};
  const waiting=!!running&&!!git.head&&!git.head.startsWith(running)&&!running.startsWith(git.head),behind=Math.max(0,Number(git.behind)||0);
  const offline=git.state!=='ok',text=failed?'更新沒有完成，原本的版本還在':behind&&!offline?'有新版可以更新':waiting?'新版已經下載，重開車機後使用':offline?'車機連不上網路，無法檢查新版':'車機和座艙都是最新版';
  return {text,behind,waiting,offline,pull:parked===true&&behind>0&&!offline,restart:parked===true&&waiting,note:!parked&&(behind>0||waiting)?waiting?'熄火後會自動重開並套用':'停妥並排入 P 檔後可以更新，熄火後也會自動更新':''};
}

export function createUpdateCenter(doc,win,{panel,json,post,tr=t=>t,parked=()=>false,app=()=>false}){
  const make=(tag,className='',text='')=>{const n=doc.createElement(tag);if(className)n.className=className;if(tag==='button')n.type='button';if(text)n.textContent=tr(text);return n;};
  const wait=ms=>new Promise(done=>win.setTimeout(done,ms));
  let git=null,running='',busy=false,failed='',open=false,restarting=false,shown='',next=0;
  const view=()=>updateView({git,running,parked:parked(),busy,failed});
  function draw(force=false){
    if(!open)return;
    const v=view(),key=JSON.stringify([v,git?.head,running,failed,restarting]);if(key===shown&&!force)return;shown=key;
    const key_=(text,press,on,go=false)=>{const b=make('button',go?'link-go':'',text);b.disabled=!on;b.onclick=press;return b;};
    const head=make('section','link-state');head.dataset.state=v.pull||v.waiting?'pending':'paired';
    head.append(make('b','',restarting?'車機正在重開，約一分鐘後自動回來':v.text));if(failed)head.append(make('small','',failed));if(v.note)head.append(make('small','',v.note));
    const keys=make('div','link-keys');
    if(!restarting)keys.append(key_(busy?'更新中…':'更新車機與座艙',()=>void pull(),v.pull,true),...(v.waiting?[key_('現在重開車機',()=>void restart(),v.restart,true)]:[]),key_('檢查新版',()=>void read(true),!busy));
    const facts=make('div','cab-facts'),fact=(name,value)=>{const d=make('div');d.append(make('small','',name),make('b','',value));facts.append(d);};
    fact('使用中的版本',short(running));if(v.waiting)fact('已下載的版本',short(git.head));if(v.behind)fact('還沒更新的修改',String(v.behind));fact('分支',git?.branch||'—');
    const rows=[head,keys,facts];
    if(app()){const row=make('div','cab-row'),text=make('span','','座艙 APP');text.append(make('small','','外殼程式另外更新，平常不用動'));const a=make('a','link-plain','檢查 APP');a.href='carrotassist://app/menu';row.append(text,a);rows.push(row);}
    rows.push(make('p','','等同在車機執行 git pull。設定、行程和收藏都會保留'));
    panel.replaceChildren(...rows);
  }
  async function read(force=false){
    try{
      const [status,params]=await Promise.all([json('/api/tools/git_status'+(force?'?force=1':'')),json('/api/params_bulk?names=GitCommit')]);
      git=status;running=String(params.values?.GitCommit||'');if(force)failed='';
    }catch{git=null;}
    draw();return git;
  }
  async function pull(){
    if(busy||!view().pull)return;
    busy=true;failed='';draw();
    try{
      const {job_id:id}=await post('/api/tools/start',{action:'git_pull'});let job=null,lost=0;
      do{
        await wait(900);
        // A job that failed also answers with an error. Only a lost connection is tried again
        try{const r=await win.fetch('/api/tools/job?id='+encodeURIComponent(id),{cache:'no-store'});job=await r.json();lost=0;}catch(e){if(++lost>20)throw e;}
      }while(!job?.done);
      const result=job.result||job;
      if(result.ok===false||job.ok===false)failed='請稍後再試，或檢查車機的網路';
    }catch{failed='和車機的連線中斷，請重新檢查';}
    busy=false;const kept=failed;await read(true);failed=kept;draw(true);
  }
  async function restart(){
    if(!view().restart||!win.confirm(tr('要現在重開車機嗎？約一分鐘後會自動連回來')))return;
    try{
      await post('/api/tools/start',{action:'reboot'});
      restarting=true;try{win.sessionStorage.setItem(LEFT,git.head);}catch{}draw(true);
    }catch{failed='車機沒有重開，請確認已排入 P 檔';draw(true);}
  }
  return {read,show(){open=true;shown='';draw();void read(true);},close(){open=false;},
    /** Called about once a second. linked: the device answers. */
    async tick(at,linked){
      if(restarting&&linked&&at>next){
        next=at+4000;const before=git?.head;await read();
        if(git&&running&&before?.startsWith(running)){restarting=false;win.location.reload();}
      }
      draw();
    }};
}
