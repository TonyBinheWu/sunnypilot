// The cockpit app from 0.9.0 has Android screens for all settings. This page tells them which choices it keeps for itself.
/** true inside such an app, on the phone or box as well as on the screen of Android Auto. */
export const hasAppSettings=agent=>/ CarrotCockpitSettings\/\d/.test(agent||'');
export const settingsLink=night=>'carrotassist://app/settings?night='+(night?1:0);
const HEADS={preset:'版面',appearance:'顯示',blind:'行車提示',autoLive:'實況',language:'語言與單位',edge:'這台螢幕'};
const MANY=new Set(['cardChoice','dockChoice','liveChoice']),SKIP=new Set(['drivers']);
const words=node=>(node?.textContent||'').trim();
/** The rows of the page as data: what is shown there can be chosen in the app, in the same words. */
export function readChoices(page,tr=x=>x){
  const rows=[];
  for(const row of page.querySelectorAll('.cab-row')){
    const group=[...row.querySelectorAll('.cab-segments[id]')].at(-1),name=row.querySelector(':scope > span');
    if(!group||!name||SKIP.has(group.id))continue;
    rows.push({id:group.id,head:HEADS[group.id]?tr(HEADS[group.id]):'',title:words(name.firstChild),note:words(name.querySelector('small')),many:MANY.has(group.id),
      options:[...group.querySelectorAll('button[data-value]')].map(b=>({value:b.dataset.value,label:words(b),on:b.getAttribute('aria-pressed')==='true',disabled:b.disabled}))});
  }
  return rows;
}
/** Presses the button of the page, so that a choice has one way only. */
export function pressChoice(page,id,value){
  const button=[...page.querySelectorAll('.cab-row .cab-segments[id] button[data-value]')].find(b=>b.dataset.value===value&&b.closest('.cab-segments').id===id);
  if(!button||button.disabled)return false;
  button.click();return true;
}
/** On and off as one switch. It presses the two buttons of the row, which stay the only place that knows the state. */
export function addSwitches(document,root){
  const shown=[];
  for(const group of root.querySelectorAll('.cab-segments[id]')){
    const keys=[...group.querySelectorAll('button[data-value]')];
    if(keys.length!==2||keys[0].dataset.value!=='on'||keys[1].dataset.value!=='off')continue;
    const mark=document.createElement('button');mark.type='button';mark.className='cab-switch';mark.setAttribute('role','switch');mark.setAttribute('aria-label',group.getAttribute('aria-label')||'');
    const show=()=>mark.setAttribute('aria-checked',keys[0].getAttribute('aria-pressed')||'false');
    mark.onclick=()=>keys[keys[0].getAttribute('aria-pressed')==='true'?1:0].click();
    group.classList.add('cab-onoff');group.append(mark);show();shown.push(show);
  }
  return ()=>{for(const show of shown)show();};
}
