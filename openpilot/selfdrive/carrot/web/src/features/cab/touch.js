// A press answers at once. The key lights up while the finger is still on it, the pictures behind it stand still for a moment so that the page comes
// first, and the pages are laid out once before somebody opens them: the first time the many characters take a slow phone half a second.
const CONTROL='button,a[href],select,[role=button],label,input',SHOWN=140,STILL=260,LEAST=90;

export function createTouch(doc,win,{now=()=>win.performance.now()}={}){
  let still=-Infinity,last=-Infinity;
  const marks=new Map();
  const off=key=>{const mark=marks.get(key);if(!mark)return;marks.delete(key);win.setTimeout(()=>{if(![...marks.values()].some(m=>m.node===mark.node))delete mark.node.dataset.touched;},Math.max(0,SHOWN-(now()-mark.at)));};
  doc.addEventListener('pointerdown',e=>{
    last=now();
    const node=e.target.closest?.(CONTROL);if(!node||node.disabled)return;
    still=last+STILL;marks.set(e.pointerId,{node,at:last});node.dataset.touched='true';
  },{capture:true,passive:true});
  for(const type of ['pointerup','pointercancel'])doc.addEventListener(type,e=>{if(marks.has(e.pointerId)&&type==='pointerup')still=now()+STILL;off(e.pointerId);},{capture:true,passive:true});
  return {
    /** Whether the map and the 3D view should wait. Never longer than a few pictures, whoever keeps the finger on a key sees them move on. */
    get still(){return now()<still;},
    /** Nobody has touched anything for a while. */
    idle:ms=>now()-last>ms,
  };
}

/** Shows a choice at once. Returns what puts the old one back when the device refuses. */
export function guess(buttons,chosen){
  const before=[...buttons].map(b=>[b,b.getAttribute('aria-pressed')]);
  for(const b of buttons)b.setAttribute('aria-pressed',String(chosen(b)));
  return ()=>{for(const [b,value] of before)b.setAttribute('aria-pressed',value||'false');};
}

/** Lays out one page after the other while nothing else happens. steps: functions that show a page, unseen, and hide it again. */
export function warmUp(win,steps,free){
  const rows=[...steps],later=run=>win.requestIdleCallback?win.requestIdleCallback(run,{timeout:4000}):win.setTimeout(run,LEAST);
  const next=()=>{
    if(!rows.length)return;
    if(!free()){win.setTimeout(next,1500);return;}
    later(()=>{if(free())rows.shift()?.();win.setTimeout(next,250);});
  };
  next();
}
