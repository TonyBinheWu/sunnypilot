// Each permission belongs to a single live signed device connection.
export function parameterAssistance({panel,device,api,element,language,ask,active}){
  const text=(zh,en)=>language()==='zh-TW'?zh:en;
  const heading=text('停車參數協助','Parked settings assistance');
  const hint=text('請停車熄火，保持車機在線並開啟「遠端 Carrot 網頁」。','Park, switch off ignition and keep the device online with Carrot web enabled.');
  const failed=text('未確認，請重新整理檢查授權、車機版本與目前值。','Unconfirmed. Refresh to check permission, device version and current values.');
  const modes={view:text('僅供檢視','View only'),edit:text('允許檢視及調整','View and edit'),off:text('立即取消授權','Revoke now')};
  const show=v=>v==null?'—':typeof v==='boolean'?(v?'ON':'OFF'):String(v);
  const expires=g=>modes[g.mode]+' · '+text('到期 ','Expires ')+new Date(g.expires*1000).toLocaleTimeString();
  const status=element('p');
  status.setAttribute('role','status');
  function button(label,run){
    const b=element('button',label,'secondary');
    b.type='button';
    b.onclick=async()=>{
      b.disabled=true;
      try{await run();}
      catch{status.textContent=failed;}
      finally{b.disabled=false;}
    };
    return b;
  }

  async function inspect(route,box,editable,state){
    const data=state||await api(route);
    if(!active())return;
    box.replaceChildren();
    for(const [key,current] of Object.entries(data.values)){
      const row=element('div');
      row.style.cssText='display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:7px 0';
      const label=element('span',key+' · '+show(current));
      label.style.cssText='flex:1;overflow-wrap:anywhere;min-width:155px';
      row.append(label);
      if(editable&&Array.isArray(data.options[key])){
        const select=element('select');
        select.setAttribute('aria-label',key);
        select.append(new Option('—',''));
        for(const value of data.options[key]){
          select.append(new Option(show(value)+(value===data.targets[key]?text(' 建議',' Suggested'):''),JSON.stringify(value)));
        }
        const save=button(text('儲存','Save'),async()=>{
          if(!select.value)return;
          const value=JSON.parse(select.value);
          if(current===value||!await ask(key+'  '+show(current)+' → '+show(value)+'\n'+text('部分設定在下次啟動生效。','Some settings apply at next start.'))||!active())return;
          const reply=await api(route,{revision:data.revision,changes:{[key]:value}});
          if(!active())return;
          if(reply.values[key]!==value)throw new Error('unconfirmed');
          status.textContent=text('已由車機回讀確認 ','Device verified ')+key+' · '+show(value);
          await inspect(route,box,editable,reply);
        });
        row.append(select,save);
      }
      box.append(row);
    }
  }

  async function load(){
    const route=device?'/devices/'+encodeURIComponent(device.id)+'/parameter-assist':'/admin/parameter-assist';
    const result=await api(route);
    if(!active())return;
    status.textContent='';
    panel.replaceChildren(element('h3',heading),status);
    if(device){
      if(!result.available){status.textContent=hint;return;}
      const notice=text('僅本次連線，有效 15 分鐘。管理者可查看顯示、巡航、轉向與雷達等指定參數。允許調整時，可逐項修改顯示及相容的巡航設定（含純視覺規劃與 DEC）。','Valid for 15 minutes on this connection. The administrator can see selected display, cruise, steering and radar settings. Editing also allows individual display and compatible cruise changes including vision planning and DEC.');
      panel.append(element('p',notice));
      if(result.grant)status.textContent=expires(result.grant);
      for(const mode of result.grant?['off']:['view','edit']){
        panel.append(button(modes[mode],async()=>{
          if(mode!=='off'&&!await ask(modes[mode]+'\n'+notice))return;
          if(!active())return;
          await api(route,{mode});
          await load();
        }));
      }
    }else{
      if(!result.devices.length)status.textContent=text('目前沒有有效授權。','No active permissions.');
      for(const grant of result.devices){
        const box=element('div');
        const path=route+'/'+encodeURIComponent(grant.device)+'/'+encodeURIComponent(grant.id);
        panel.append(element('p',grant.device+' · '+expires(grant)),button(text('查看參數','Inspect settings'),()=>inspect(path,box,grant.mode==='edit')),box);
      }
    }
  }
  panel.append(element('h3',heading),status);
  load().catch(()=>{status.textContent=failed;});
}
