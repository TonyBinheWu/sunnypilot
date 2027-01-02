// Free places for the cards: where the driver put them, moved aside when something else is there.
const GAP=10;
const hits=(x,y,w,h,r)=>x<r.x+r.w+GAP&&x+w+GAP>r.x&&y<r.y+r.h+GAP&&y+h+GAP>r.y;
/** The free place nearest to x, y, or null. bounds and taken: {x,y,w,h} in CSS pixels. */
export function nearestFree(x,y,w,h,bounds,taken,step=14){
  const right=bounds.x+bounds.w-w,bottom=bounds.y+bounds.h-h;
  if(right<bounds.x||bottom<bounds.y)return null;
  const inside=(a,b)=>[Math.max(bounds.x,Math.min(right,a)),Math.max(bounds.y,Math.min(bottom,b))],free=(a,b)=>!taken.some(r=>hits(a,b,w,h,r));
  const [wx,wy]=inside(x,y);if(free(wx,wy))return [wx,wy];
  let best=null,away=Infinity;
  const look=(a,b)=>{const d=(a-wx)**2+(b-wy)**2;if(d<away&&free(a,b)){best=[a,b];away=d;}};
  for(let b=bounds.y;;b=Math.min(bottom,b+step)){
    for(let a=bounds.x;;a=Math.min(right,a+step)){look(a,b);if(a>=right)break;}
    look(wx,b);if(b>=bottom)break;
  }
  return best;
}
/** cards: [{id,w,h,place:[0..1,0..1]|null}]. Those with a place of their own come first, the others line up from the corner. Without room a card is left out. */
export function placeCards(cards,bounds,taken,corner='right'){
  const out={},used=[...taken],row=createRow();
  const put=(card,x,y)=>{const at=nearestFree(x,y,card.w,card.h,bounds,used);if(at){out[card.id]=at;used.push({x:at[0],y:at[1],w:card.w,h:card.h});}};
  for(const c of cards)if(c.place)put(c,bounds.x+c.place[0]*Math.max(0,bounds.w-c.w),bounds.y+c.place[1]*Math.max(0,bounds.h-c.h));
  const rest=cards.filter(c=>!c.place);
  for(const c of rest)if(!out[c.id]){
    // In rows from the corner, all of a row on one line. Something in the way is passed once at the start of a row
    const at=row.next(c,bounds,used,corner);
    if(at){out[c.id]=at;used.push({x:at[0],y:at[1],w:c.w,h:c.h});}else put(c,corner==='left'?bounds.x:bounds.x+bounds.w-c.w,bounds.y+bounds.h-c.h);
  }
  return out;
}
/** Lines up cards: {next(card, bounds, used, corner)} gives [x, y] or null without room. */
function createRow(step=6,skip=40,begin=260){
  let line=null; // {bottom, x: where the next one ends, top}
  const free=(x,y,c,bounds,used)=>x>=bounds.x-.5&&x+c.w<=bounds.x+bounds.w+.5&&y>=bounds.y-.5&&!used.some(r=>hits(x,y,c.w,c.h,r));
  const along=(c,bounds,used,corner,from,bottom,reach)=>{
    for(let d=0;d<=reach;d+=step){const x=corner==='left'?from+d:from-d-c.w;if(free(x,bottom-c.h,c,bounds,used))return [x,bottom-c.h];}
    return null;
  };
  return {next(c,bounds,used,corner){
    const keep=at=>{line={...line,top:Math.min(line.top,at[1]),x:corner==='left'?at[0]+c.w+GAP+1:at[0]-GAP-1};return at;};
    if(line){const at=along(c,bounds,used,corner,line.x,line.bottom,skip);if(at)return keep(at);}
    const edge=corner==='left'?bounds.x:bounds.x+bounds.w;
    for(let bottom=line?line.top-GAP-1:bounds.y+bounds.h;bottom-c.h>=bounds.y;bottom-=step){
      const at=along(c,bounds,used,corner,edge,bottom,begin);
      if(at){line={bottom,top:bottom,x:edge};return keep(at);}
    }
    return null;
  }};
}
/** The place to remember for a card at x, y: a share of the room, so that it fits other screens too. */
export function placeOf(x,y,w,h,bounds){
  const share=(v,from,room)=>room>0?Math.max(0,Math.min(1,(v-from)/room)):0;
  return [share(x,bounds.x,bounds.w-w),share(y,bounds.y,bounds.h-h)];
}
