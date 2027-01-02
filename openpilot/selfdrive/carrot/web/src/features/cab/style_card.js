// The driving style within reach in the driving view: a small button over the speed, a tap opens the four styles. It closes by itself.
import {STYLES} from './driving_style.js';

const LOOK=2500,OPEN=9000;
const BRIEF={3:'不超車',2:'車距較遠',1:'一般',0:'車距較近'};

export function createStyleCard(doc,{drive,card,style,tr=t=>t,more,now=()=>performance.now()}){
  const make=(tag,className,text='')=>{const n=doc.createElement(tag);if(className)n.className=className;if(tag==='button')n.type='button';n.textContent=text;return n;};
  const write=(node,text)=>{if(node.textContent!==text)node.textContent=text;};
  const chip=make('button','cab-style-chip');chip.id='styleChip';chip.hidden=true;drive.prepend(chip);
  const head=make('header'),title=make('b'),close=make('button'),box=make('div','cab-style-keys'),say=make('p'),rest=make('button','cab-style-more');
  box.setAttribute('role','group');say.setAttribute('role','status');head.append(title,rest,close);card.append(head,box,say);card.hidden=true;
  const keys=STYLES.map(([key,text])=>{const b=make('button'),name=make('b'),small=make('small');b.append(name,small);b.onclick=()=>{until=now()+OPEN;void style.choose({style:key}).then(draw);draw();};box.append(b);return {b,name,small,key,text};});
  let until=-Infinity,next=-Infinity,shown=false;
  const shut=()=>{until=-Infinity;draw();},toggle=()=>{until=now()<until?-Infinity:now()+OPEN;draw();};
  chip.onclick=toggle;close.onclick=shut;rest.onclick=()=>{shut();more();};
  function draw(){
    const value=style.value,ready=shown&&!!value?.styles,open=ready&&now()<until;
    chip.hidden=!ready;card.hidden=!open;chip.setAttribute('aria-expanded',String(open));
    if(!ready)return;
    const current=STYLES.find(([key])=>key===value.style);
    write(chip,tr(current?current[1]:'駕駛風格'));
    if(!open)return;
    write(title,tr('駕駛風格'));card.setAttribute('aria-label',tr('駕駛風格'));write(close,tr('關閉'));write(rest,tr('其他開關'));
    const note=style.failed?'車機沒有確認，請重試':value.style===null?'目前照原本的跟車設定':'';say.hidden=!note;write(say,tr(note));
    for(const k of keys){write(k.name,tr(k.text));write(k.small,tr(BRIEF[k.key]));k.b.setAttribute('aria-pressed',String(value.style===k.key));k.b.disabled=style.busy;}
  }
  return {shut,
    tick(at,visible){
      if(visible!==shown){shown=visible;until=-Infinity;next=-Infinity;}
      if(shown&&at>=next){next=at+LOOK;void style.read().then(draw);}
      draw();
    }};
}
