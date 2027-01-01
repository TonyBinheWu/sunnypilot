// Driving style, lane changes by itself and how long the indicator button holds. The device keeps them, they can be changed at any time.
const STYLES=[[3,'慢活'],[2,'適度'],[1,'標準'],[0,'趕時間']];
const SAYS={3:'車距約 2.0 秒，加速和緩，不建議換道',2:'車距約 1.7 秒，加速和緩，前車明顯慢才建議換道',1:'車距約 1.45 秒',0:'車距約 1.25 秒，加速較快，早一點建議換道'};
const WHY={car:'目前只支援有後方角雷達的 EV6',lamp:'方向燈輸出還沒就緒，請先在「全部設定」打開',unknown:'還沒認出車子，發動後再試'};
const ASK=['打開後，前車慢而旁邊有空位時，車子會自己打方向燈，約 3 秒後自己換車道。','只在時速 60 公里以上、標線是白色虛線，而且鏡頭看到你注視前方時才會做。雷達可能漏看車輛，請隨時準備接手。踩煞車、轉方向盤或撥方向燈桿都會停止。','會同時打開「台灣標線規則」和「等後方來車」。要打開嗎？'];

/** hosts: places on different pages that show the same. */
export function createDrivingStyle(doc,hosts,{json,post,tr=t=>t,ask=text=>globalThis.confirm(text)}){
  let value=null,busy=false,note='';const views=[];
  const make=(tag,className)=>{const n=doc.createElement(tag);if(className)n.className=className;if(tag==='button')n.type='button';return n;};
  const write=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
  const row=(parent,title,choices)=>{
    const head=make('h3'),box=make('div','cab-segments'),say=make('p');box.setAttribute('role','group');say.setAttribute('role','status');
    const keys=choices.map(([key,text,body])=>{const b=make('button');b.onclick=()=>void choose(body);box.append(b);return {b,key,text};});
    parent.append(head,box,say);return {head,title,box,say,keys};
  };
  for(const host of hosts){
    views.push({host,style:row(host,'駕駛風格',[...STYLES.map(([n,t])=>[n,t,{style:n}]),[null,'原本設定',{style:null}]]),
      auto:row(host,'自己換車道（測試中）',[[false,'關閉',{auto:false}],[true,'開啟',{auto:true}]]),
      hold:row(host,'方向燈按鈕亮多久',[[false,'閃 7 下',{hold:false}],[true,'換完車道才熄',{hold:true}]])});
  }
  function draw(){
    for(const v of views){
      v.host.hidden=!value;if(!value)continue;
      const say={style:!value.styles?'目前的巡航不支援，請在「全部設定」把巡航速度規劃改成 1、2 或 3':value.style===null?'照原本的跟車設定。方向盤的車距鍵也能切換風格':SAYS[value.style],
        auto:value.autoReason?WHY[value.autoReason]||WHY.unknown:value.auto?'會先打燈約 3 秒再換。踩煞車、轉方向盤或撥燈桿都會停止':'只建議，由你打方向燈',
        hold:value.hold?'等到可以換才換，換完自動熄滅，最久 90 秒。再按一次關閉':'閃 7 下後熄滅，換到一半會亮到換完'};
      for(const name of ['style','auto','hold']){
        const r=v[name],off=busy||name==='style'&&!value.styles||name==='auto'&&!!value.autoReason;
        write(r.head,tr(r.title));r.box.setAttribute('aria-label',tr(r.title));write(r.say,tr(note||say[name]));
        for(const k of r.keys){write(k.b,tr(k.text));k.b.setAttribute('aria-pressed',String(value[name]===k.key));k.b.disabled=off;}
      }
    }
  }
  async function read(){if(busy)return;try{const v=await json('/api/driving-style');if(!busy)value=v;}catch{/* The next look may work. */}draw();}
  async function choose(body){
    if(busy||body.auto===true&&!ask(ASK.map(t=>tr(t)).join('\n\n')))return;
    busy=true;note='';draw();
    try{value=await post('/api/driving-style',body);}catch{note='車機沒有確認，請重試';}
    busy=false;draw();
  }
  draw();
  return {read,choose,draw};
}
