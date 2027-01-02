// The doors, locks and tailgate of the cockpit as a card of the settings page. The same code, words and limits.
import {createBody} from '../features/cab/body.js';
import {LANGUAGES,translate} from '../features/cab/i18n.js';

async function json(url,options){const r=await fetch(url,{cache:'no-store',...options}),value=await r.json().catch(()=>null);if(!r.ok||value?.ok===false)throw Error(value?.error||String(r.status));return value;}

export function bodyCard(doc=document,win=window,lang='zh-tw'){
  const words=LANGUAGES.includes(lang)?lang:'en',card=doc.createElement('section'),root=doc.createElement('div');
  card.className='setting body-card';card.id='bodyCard';card.hidden=true;root.className='body';
  const title=doc.createElement('strong');title.textContent=translate('車門與尾門',words);card.append(title,root);
  // No picture and no notice here: the page is for a phone beside the car
  const body=createBody(doc,win,{root,notice:doc.createElement('p'),json,tr:text=>translate(text,words),
    post:(url,value)=>json(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(value)})});
  let gone=0;
  const clock=win.setInterval(()=>{
    if(!card.isConnected){body.show(false);if(++gone>20)win.clearInterval(clock);return;}
    gone=0;body.show(!doc.hidden);body.tick({visible:!doc.hidden});
    card.hidden=root.hidden;  // a car without these signals has no card
  },250);
  return card;
}
window.bodyCard=lang=>bodyCard(document,window,lang);
