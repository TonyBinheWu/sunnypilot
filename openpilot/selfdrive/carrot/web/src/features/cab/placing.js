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
  const out={},used=[...taken];
  const put=(card,x,y)=>{const at=nearestFree(x,y,card.w,card.h,bounds,used);if(at){out[card.id]=at;used.push({x:at[0],y:at[1],w:card.w,h:card.h});}};
  for(const c of cards)if(c.place)put(c,bounds.x+c.place[0]*Math.max(0,bounds.w-c.w),bounds.y+c.place[1]*Math.max(0,bounds.h-c.h));
  for(const c of cards)if(!c.place)put(c,corner==='left'?bounds.x:bounds.x+bounds.w-c.w,bounds.y+bounds.h-c.h);
  return out;
}
/** The place to remember for a card at x, y: a share of the room, so that it fits other screens too. */
export function placeOf(x,y,w,h,bounds){
  const share=(v,from,room)=>room>0?Math.max(0,Math.min(1,(v-from)/room)):0;
  return [share(x,bounds.x,bounds.w-w),share(y,bounds.y,bounds.h-h)];
}
