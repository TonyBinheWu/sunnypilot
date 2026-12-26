// Drivers kept on the device: the same layout on every phone or box they choose their name on.
const ERRORS={full:'駕駛已達上限',name:'請輸入名稱',missing:'這位駕駛已被刪除',storage:'車機儲存空間不足'};
export function createDrivers(target,{prefs,json,post,changed}){
  let rows=[],timer=null,waiting=null,problem='';
  const current=()=>rows.find(r=>r.id===prefs.get('driver'));
  async function send(body){problem='';try{const v=await post('/api/cab/drivers',body);rows=v.drivers;return v.driver;}catch(e){problem=ERRORS[e.message]||'沒有儲存，請確認車機連線';return null;}finally{changed();}}
  async function flush(){timer=null;const layout=waiting;waiting=null;if(layout&&current())await send({action:'layout',id:prefs.get('driver'),layout});}
  return {get rows(){return rows;},get problem(){return problem;},get current(){return current();},
    /** Read the drivers. The layout saved on the device wins, unless a change made here is still on its way. */
    async refresh(){
      try{rows=(await json('/api/cab/drivers')).drivers;problem='';}catch{return false;}
      const me=current();if(me&&!waiting&&JSON.stringify(me.layout)!==JSON.stringify(prefs.layout())){prefs.use(me.layout);}
      changed();return true;
    },
    /** A change on this screen: kept for the driver after a moment without another one. */
    save(layout){if(!prefs.get('driver'))return;waiting=layout;target.clearTimeout(timer);timer=target.setTimeout(()=>void flush(),900);},
    choose(id){if(waiting){target.clearTimeout(timer);void flush();}prefs.set('driver',id);const me=current();if(me)prefs.use(me.layout);changed();},
    async add(name){const row=await send({action:'add',name,layout:prefs.layout()});if(row){prefs.set('driver',row.id);changed();}return !!row;},
    rename:(id,name)=>send({action:'rename',id,name}),
    async remove(id){const row=await send({action:'remove',id});if(row&&prefs.get('driver')===id){prefs.set('driver','');changed();}return !!row;},
  };
}
