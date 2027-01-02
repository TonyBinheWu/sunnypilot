// One layout for phones, tablets and the many sizes an Android box gets from a car's screen.
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
/** mode: wide = everything in one row at the bottom, tall = stacked. unit: CSS pixels of one design pixel. */
export function cabLayout(width,height,{edge=0,text=100}={}){
  const inset=clamp(edge,0,10)/100,w=width*(1-2*inset),h=height*(1-2*inset),ratio=w/h;
  const mode=ratio>=1.62?'wide':'tall',scale=clamp(text,80,150)/100;
  const unit=mode==='wide'?clamp(Math.min(h/720,w/1240),.5,1.7):ratio>=1?clamp(Math.min(h/760,w/1000),.55,1.5):clamp(w/540,.58,1.5);
  // Larger text only as far as the bottom row still fits
  const fits=mode==='wide'?w/(1240*unit):w/((ratio>=1?1000:540)*unit);
  // A screen like a strip: everything to press is at the right, our car and the road ahead have the middle of what is left
  const ultra=mode==='wide'&&ratio>=2.1;
  const u=unit*clamp(scale,.8,Math.max(1,fits));
  return {mode,ultra,carX:ultra?.4:mode==='wide'?.56:.5,portrait:ratio<1,unit:Math.round(u*1000)/1000,insetX:Math.round(width*inset),insetY:Math.round(height*inset)};
}
