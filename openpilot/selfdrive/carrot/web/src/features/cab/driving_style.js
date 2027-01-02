// Driving style, passing, turning and lane changes for the route by itself, and how long the indicator button holds. The device keeps them, they can be changed at any time.
export const STYLES=[[3,'慢活'],[2,'適度'],[1,'標準'],[0,'趕時間']];
const SAYS={3:'車距約 2.0 秒，加速和緩，不超車',2:'車距約 1.7 秒，加速和緩，前車明顯慢才換道',1:'車距約 1.45 秒',0:'車距約 1.25 秒，加速較快，早一點換道'};
const WHY={planner:'目前的巡航不支援，請在「全部設定」把巡航速度規劃改成 1、2 或 3',route:'要先打開「照導航提前換好車道」',car:'目前只支援有後方角雷達的 EV6',lamp:'方向燈輸出還沒就緒，請先在「全部設定」打開',unknown:'還沒認出車子，發動後再試'};
const ASK={auto:'打開後，在高速公路上前車慢而旁邊車道有空位時，車子會自己打方向燈，約 3 秒後換過去超車。內側車道超完就離開。',route:'打開後，車子會照導航自己打方向燈，提前換到出口、岔路或轉彎那一側的車道。'};
const SAFE=['標線要是白色虛線才會做。駕駛監控關閉時也會自己換，請自己看好四周。雷達可能漏看車輛，請隨時準備接手。踩煞車、轉方向盤或撥方向燈桿都會停止。','會同時打開「台灣標線規則」和「等後方來車」。要打開嗎？'];

// The six rules of navigation/road_manners.py
const MANNERS={signals:['紅黃綠燈','紅燈停在停止線前；黃燈時來得及溫和停下就準備停，來不及就不加速通過；綠燈再走。看不清燈色或紅燈同時有綠色箭頭時不介入','照原本由模型判斷'],junction:['路口淨空','有紅綠燈的路口，前方塞住、過不完時停在停止線前。平交道也一樣，不停在鐵軌上。踩油門就照常走','照原本跟著前車走，可能停在路口中間'],tunnel:['長隧道規則','一公里以上的隧道裡，跟車拉到約 2.2 秒，不自己超車','隧道裡和平常一樣'],bikes:['機車優先起步','停等時機車在車頭前方，讓它先走；旁邊有機車時保持在車道中間、起步不超過 15 公里，市區跟機車多留 0.3 秒','和平常一樣起步和跟車'],bus:['公車出站先讓它','右前方停著的公車打左方向燈時，溫和減速，最多等約 8 秒。踩油門就照常走。白天的錄影確認過，夜間還沒有','照原本開過去'],queue:['出口排隊排在隊尾','出口前 1.5 公里內，右邊車道排隊時提早從隊尾排進去，需要時降到 80 公里','照原本的距離靠過去']};

/** hosts: places on different pages that show the same. */
export function createDrivingStyle(doc,hosts,{json,post,tr=t=>t,ask=text=>globalThis.confirm(text)}){
  let value=null,busy=false,note='',queued=null;const views=[];
  const make=(tag,className)=>{const n=doc.createElement(tag);if(className)n.className=className;if(tag==='button')n.type='button';return n;};
  const write=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
  const row=(parent,title,choices)=>{
    const head=make('h3'),box=make('div','cab-segments'),say=make('p');box.setAttribute('role','group');say.setAttribute('role','status');
    const keys=choices.map(([key,text,body])=>{const b=make('button');b.onclick=()=>void choose(body);box.append(b);return {b,key,text};});
    parent.append(head,box,say);return {head,title,box,say,keys};
  };
  for(const host of hosts){
    views.push({host,style:row(host,'駕駛風格',[...STYLES.map(([n,t])=>[n,t,{style:n}]),[null,'原本設定',{style:null}]]),
      auto:row(host,'高速公路自己超車（測試中）',[[false,'關閉',{auto:false}],[true,'開啟',{auto:true}]]),
      turns:row(host,'路口照導航打燈轉彎',[[false,'關閉',{turns:false}],[true,'開啟',{turns:true}]]),
      route:row(host,'照導航提前換好車道（測試中）',[[false,'關閉',{route:false}],[true,'開啟',{route:true}]]),
      hold:row(host,'方向燈按鈕亮多久',[[false,'閃 7 下',{hold:false}],[true,'換完車道才熄',{hold:true}]])});
    const title=make('h2');write(title,'台灣路況（測試中）');host.append(title);views.at(-1).title=title;
    for(const [name,[text]] of Object.entries(MANNERS))views.at(-1)[name]=row(host,text,[[false,'關閉',{[name]:false}],[true,'開啟',{[name]:true}]]);
  }
  function draw(){
    for(const v of views){
      v.host.hidden=!value;if(!value)continue;
      const say={style:!value.styles?'目前的巡航不支援，請在「全部設定」把巡航速度規劃改成 1、2 或 3':value.style===null?'照原本的跟車設定。方向盤的車距鍵也能切換風格':SAYS[value.style],
        auto:value.autoReason?WHY[value.autoReason]||WHY.unknown:value.auto?'依所在車道從有空位的一側超，左邊優先，內側車道超完就離開。踩煞車、轉方向盤或撥燈桿都會停止':'只建議，由你打方向燈',
        turns:value.turnsReason?WHY[value.turnsReason]||WHY.unknown:value.turns?'路口前約 100 公尺先打燈再轉，從加速車道匯入主線也會打燈。撥燈桿就由你決定':'路口不會自己打燈，也不會照導航轉彎',
        route:value.autoReason?WHY[value.autoReason]||WHY.unknown:value.route?'往出口、岔路或轉彎那一側提早換，車道縮減時也會打燈匯入，塞車會等空檔':'由你換車道',
        hold:value.hold?'等到可以換才換，換完自動熄滅，最久 90 秒。再按一次關閉':'閃 7 下後熄滅，換到一半會亮到換完'};
      write(v.title,tr('台灣路況（測試中）'));
      const why=Object.fromEntries(Object.keys(MANNERS).map(n=>[n,n==='queue'?value.queueReason:value.styles?null:'planner']));
      for(const [n,[,on,off]] of Object.entries(MANNERS))say[n]=why[n]?WHY[why[n]]||WHY.unknown:value[n]?on:off;
      for(const name of ['style','auto','turns','route','hold',...Object.keys(MANNERS)]){
        const r=v[name],off=name==='style'&&!value.styles||['auto','route'].includes(name)&&!!value.autoReason||name==='turns'&&!!value.turnsReason||!!why[name];
        write(r.head,tr(r.title));r.box.setAttribute('aria-label',tr(r.title));write(r.say,tr(note||say[name]));
        for(const k of r.keys){write(k.b,tr(k.text));k.b.setAttribute('aria-pressed',String(value[name]===k.key));k.b.disabled=off;}
      }
    }
  }
  async function read(){if(busy)return;try{const v=await json('/api/driving-style');if(!busy)value=v;}catch{/* The next look may work. */}draw();}
  async function choose(body){
    const alone=Object.keys(ASK).find(k=>body[k]===true);
    if(busy&&!alone){queued={...queued,...body};value={...value,...body};draw();return;} // pressed again before the device answered
    if(busy||alone&&!ask([ASK[alone],...SAFE].map(t=>tr(t)).join('\n\n')))return;
    const before=value;busy=true;note='';if(value)value={...value,...body};draw(); // at once, the device confirms it
    try{value=await post('/api/driving-style',body);}catch{value=before;note='車機沒有確認，請重試';}
    busy=false;const more=queued;queued=null;if(more)value={...value,...more};draw();
    if(more)await choose(more);
  }
  draw();
  return {read,choose,draw,get value(){return value;},get busy(){return busy;},get failed(){return !!note;}};
}
