// FormosaLink in the cockpit: what it is for, and binding this device to an account. The QR code is for another phone, the button for this one.
export const SITE='https://formosapilot.dinglu-t.com',APP_PAGE='https://github.com/TonyBinheWu/sunnypilot/releases/tag/formosalink-tw-v1.0.1';
const SEEN='carrot_cab_link_invite';
export const USES=[
  ['M4 16v-4l2-5h12l2 5v4Zm0-4h16M7 16v2m10-2v2','隨時看車況','電量、車門和停車位置，人不在車上也看得到'],
  ['M2 7h13v11H2Zm13 4 7-4v11l-7-4','停車看鏡頭','停車熄火後看車外和車內畫面，要裝 comma power'],
  ['M12 3 4 6v6c0 5 3.500 8 8 9 4.500-1 8-4 8-9V6Z','停車哨兵通知','有動靜就存下片段並通知手機'],
  ['M5 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4Zm14-14a2 2 0 1 0 0-4 2 2 0 0 0 0 4ZM7 19h8a4 4 0 0 0 0-8H9a3 3 0 0 1 0-6h8','行程紀錄','每趟去了哪裡、輔助駕駛用了多少'],
  ['M4 7h9m4 0h3M4 17h3m4 0h9M15 5v4M9 15v4','遠端改設定','停車熄火時，在家就能開車機的網頁和貼膜中心'],
  ['M8 11a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm8 0a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM2 20c0-4 3-6 6-6s6 2 6 6m2-6c3 0 6 2 6 6','和家人共用','把車分享給家人的帳號，隨時可以收回'],
];
const STATES={paired:'這台車機已經綁定帳戶',pending:'等你在手機上登入並確認',revoked:'綁定已解除，可以重新綁定',none:'這台車機還沒綁定帳戶',unknown:'已有綁定資料，目前沒有連上伺服器'};
const ERRORS={offroad_required:'請先熄火再綁定',busy:'請稍等幾秒再試',unreachable:'連不上伺服器，請確認車機有網路'};

/** The invitation on the map: once, parked, and only for a device without an account. */
export function inviteDue({parked,state,seen}){return parked===true&&state==='none'&&!seen;}

export function createLinkGuide(doc,win,{panel,json,post,tr=t=>t,now=()=>Date.now()}){
  const make=(tag,className='',text='')=>{const n=doc.createElement(tag);if(className)n.className=className;if(tag==='button')n.type='button';if(text)n.textContent=tr(text);return n;};
  let value=null,offer=null,busy=false,problem='',open=false,next=0;
  const seen=()=>{try{return win.localStorage.getItem(SEEN)==='1';}catch{return true;}};
  const link=(text,href,className='')=>{const a=make('a',className,text);a.href=href;a.target='_blank';a.rel='noopener';return a;};
  function code(url){
    const box=make('div','link-qr');
    if(typeof win.qrcode!=='function')return box;
    const qr=win.qrcode(0,'M');qr.addData(url);qr.make();box.innerHTML=qr.createSvgTag({cellSize:4,margin:16,scalable:true});
    box.setAttribute('role','img');box.setAttribute('aria-label',tr('綁定用的 QR Code'));return box;
  }
  function draw(){
    if(!open)return;
    const state=value?.state,head=make('section','link-state');head.dataset.state=state||'';
    head.append(make('b','',value?STATES[state]||STATES.unknown:problem||'正在讀取'),make('small','',state==='paired'?value.online?'目前連線中，用下面的網站或 APP 就能看':'用下面的網站或 APP 就能看':'綁定只開放查看車況，不能遠端開車。遠端網頁要在車機上另外允許'));
    const way=make('section','link-way');
    if(offer?.url){
      const left=Math.max(0,Math.ceil(offer.expires-now()/1000)),text=make('div');
      text.append(make('b','','用手機掃描，或直接在這裡開啟'),make('small','',tr('登入 GitHub 帳號，按下確認就完成')+(left?'　'+Math.ceil(left/60)+' '+tr('分鐘內有效'):'')),link('在這台裝置開啟',offer.url,'link-go'),again());
      way.append(code(offer.url),text);
    }else if(state!=='paired'&&value){
      const list=make('ol');for(const t of ['車子熄火，車機連上網路','按「綁定帳戶」，用手機掃描 QR Code','登入 GitHub 帳號並確認'])list.append(make('li','',t));
      way.append(list,again());
    }
    if(problem)way.append(make('p','cab-caution',problem));
    const uses=make('section','link-uses');
    for(const [path,title,text] of USES){const card=make('div');card.innerHTML=`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>`;card.append(make('b','',title),make('small','',text));uses.append(card);}
    const get=make('section','link-get');get.append(link('開啟 FormosaLink 網站',value?.site||SITE),link('下載 Android APP',APP_PAGE),make('small','','iPhone 用 Safari 開啟網站，再加入主畫面'));
    panel.replaceChildren(head,way,make('h3','','可以做什麼'),uses,get);
  }
  function again(){const b=make('button','link-go',offer?'重新產生':value?.state==='unknown'?'檢查綁定':'綁定帳戶');b.disabled=busy||value?.offroad===false&&value?.state!=='unknown';b.onclick=()=>void(value?.state==='unknown'&&!offer?read(true):bind());
    if(value?.offroad===false&&value?.state!=='unknown')b.textContent=tr('熄火後才能綁定');return b;}
  async function read(ask=false){try{value=await json('/api/formosalink'+(ask?'?ask=1':''));problem='';}catch{value=null;problem='讀不到車機，請確認連線';}if(value?.state==='paired')offer=null;draw();}
  async function bind(){
    if(busy)return;
    busy=true;problem='';draw();
    try{const row=await post('/api/formosalink/pair',{});offer=row.url?{url:row.url,expires:row.expires}:null;if(row.state==='paired')await read(true);}
    catch(e){problem=ERRORS[e.message]||ERRORS.unreachable;}
    busy=false;draw();
  }
  return {read,get state(){return value?.state;},
    show(){open=true;draw();void read(true);},close(){open=false;offer=null;problem='';},
    due:parked=>inviteDue({parked,state:value?.state,seen:seen()}),
    later(){try{win.localStorage.setItem(SEEN,'1');}catch{}},
    /** While a code is shown the server is asked whether somebody has confirmed it. */
    tick(at){
      if(!open||!offer||at<next)return;
      next=at+5000;
      if(offer.expires*1000<=now()){offer=null;problem='QR Code 已過期，請重新產生';draw();return;}
      void read(true);
    }};
}
