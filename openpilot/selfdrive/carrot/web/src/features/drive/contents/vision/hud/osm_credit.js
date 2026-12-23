// OpenStreetMap asks for a visible credit wherever its map is shown.
export function createMapCredit(doc,target,canvas){
  let node=null,placedAt=-Infinity;
  return {
    update(shown){
      const parent=canvas.parentElement;
      if(shown&&!node&&parent){
        node=doc.createElement('a');
        node.className='osm-world-credit';node.textContent='© OpenStreetMap contributors';
        node.href='https://www.openstreetmap.org/copyright';node.target='_blank';node.rel='noopener noreferrer';
        Object.assign(node.style,{position:'absolute',zIndex:'2',padding:'2px 5px',borderRadius:'4px',font:'11px/1.3 system-ui,sans-serif',
          color:'#e6ecf2',background:'#1b2229b0',textDecoration:'none',pointerEvents:'auto'});
        parent.appendChild(node);
      }
      if(!node)return;
      node.hidden=!shown;
      const now=target.performance?.now?.()??Date.now();
      if(!shown||now-placedAt<2000)return;
      placedAt=now;
      // The upright cockpit covers the top with its own bar and announces the height of the lower one.
      const covered=parseFloat(target.getComputedStyle?.(doc.documentElement)?.getPropertyValue?.('--cockpit-bottom-obstruction'))||0;
      Object.assign(node.style,covered>0?{top:'auto',right:'auto',left:'6px',bottom:covered+6+'px'}:{top:'6px',right:'6px',left:'auto',bottom:'auto'});
    },
    remove(){node?.remove();node=null;},
  };
}
