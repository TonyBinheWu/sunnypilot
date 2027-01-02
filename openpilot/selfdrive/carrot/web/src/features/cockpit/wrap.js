// The wrap of our own car: a pattern, a film, two more colors, the roof, the rims and the tint of the windows. The color of the car itself is the
// setting vision_vehicle_color. Stored on the device as text, so that the cockpit, the device and FormosaLink show the same car.
import data from './wrap_patterns.json' with {type:'json'};

export const PATTERNS=data.patterns,FILMS=data.films,SETS=data.sets,wrapGlsl=data.glsl.join('\n');
export const SETTING='vision_vehicle_wrap',SAVED='vision_vehicle_wraps',MOST=12;
const ids=rows=>rows.map(row=>row.id).join('|'),HEX='#[0-9a-f]{6}';
const WRAP=new RegExp(`^(${ids(PATTERNS)})/(${ids(FILMS)})/(${HEX})/(${HEX})/(${HEX}|-)/(${HEX}|-)/(\\d{1,2}|100)$`);
const DESIGN=new RegExp(`^(${HEX})/(.+)$`);

/** {pattern,film,second,accent,roof,rims,glass}, or null without a valid one. '-': roof like the body, rims as they are. */
export function readWrap(text){
  const row=WRAP.exec(typeof text==='string'?text.trim().toLowerCase():'');
  return row?{pattern:row[1],film:row[2],second:row[3],accent:row[4],roof:row[5],rims:row[6],glass:Number(row[7])}:null;
}
export const wrapText=w=>[w.pattern,w.film,w.second,w.accent,w.roof,w.rims,w.glass].join('/');
/** With the color of the car, as it is saved and shared. */
export function readDesign(text){
  const row=DESIGN.exec(typeof text==='string'?text.trim().toLowerCase():''),wrap=row&&readWrap(row[2]);
  return wrap?{color:row[1],...wrap}:null;
}
export const designText=d=>d.color+'/'+wrapText(d);
export const savedDesigns=text=>String(text||'').split(',').map(readDesign).filter(Boolean).slice(0,MOST);
export const savedText=rows=>[...new Set(rows.map(designText))].slice(0,MOST).join(',');
/** A car as it came, for the first visit. */
export const plainDesign=color=>({color,pattern:'plain',film:'gloss',second:'#14181e',accent:'#ff5a1f',roof:'-',rims:'-',glass:30});

const rgb=hex=>[1,3,5].map(i=>parseInt(hex.slice(i,i+2),16)/255);
/** What the shader needs. wrapOn tells parts that differ from the car as it came: 1 wrap, 2 roof, 4 rims. */
export function wrapValues(wrap){
  const w=wrap||plainDesign('#ffffff');
  return {wrapOn:wrap?1+(w.roof==='-'?0:2)+(w.rims==='-'?0:4):0,wrapPattern:PATTERNS.findIndex(r=>r.id===w.pattern),wrapFilm_:FILMS.findIndex(r=>r.id===w.film),
    wrapSecond:rgb(w.second),wrapAccent:rgb(w.accent),wrapRoof:rgb(w.roof==='-'?'#000000':w.roof),wrapRims:rgb(w.rims==='-'?'#000000':w.rims),wrapGlass:w.glass/100};
}
/** Half the length, half the width without the mirrors and the height of a model, for patterns that lie alike on every car. */
export function bodySize(data){
  const view=new DataView(data),box=[0,0,0];let top=0;
  for(let i=4;i<data.byteLength;i+=10)top=Math.max(top,view.getInt16(i,true));
  for(let i=0;i<data.byteLength;i+=10){
    const z=view.getInt16(i+4,true);
    box[0]=Math.max(box[0],Math.abs(view.getInt16(i,true)));
    if(z>3000&&z<.5*top)box[1]=Math.max(box[1],Math.abs(view.getInt16(i+2,true)));
  }
  return [box[0]*.0001,box[1]*.0001,top*.0001];
}
