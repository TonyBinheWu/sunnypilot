// Wraps single HEVC frames as they come from the device's encoder (Annex B, no B-frames) into fragmented MP4.
// The time of a frame is its number / 20 s, so the presented picture tells which road frame it is.
export const FRAME_RATE=20;

/** NAL units without their start codes. */
export function splitNals(bytes){
  const found=[];let start=-1,i=0;const n=bytes.length;
  while(i+2<n){
    if(bytes[i+2]>1){i+=3;continue;}
    if(bytes[i]===0&&bytes[i+1]===0&&bytes[i+2]===1){if(start>=0)found.push([start,i]);start=i+=3;}else i++;
  }
  if(start>=0)found.push([start,n]);
  return found.map(([a,b],k)=>{if(k<found.length-1)while(b>a&&bytes[b-1]===0)b--;return bytes.subarray(a,b);}).filter(u=>u.length>2);
}
const typeOf=nal=>nal[0]>>1&63;
function unescape(nal){const out=[];let zeros=0;for(const b of nal){if(zeros>=2&&b===3){zeros=0;continue;}out.push(b);zeros=b?0:zeros+1;}return out;}

/** Parameter sets of a keyframe: {vps, sps, pps, profile, codec} or null. */
export function parameterSets(bytes){
  const nals=splitNals(bytes),pick=t=>nals.find(n=>typeOf(n)===t),vps=pick(32),sps=pick(33),pps=pick(34);
  if(!vps||!sps||!pps)return null;
  const p=unescape(sps.subarray(0,40)).slice(3,15); // after the NAL header and one byte: the twelve bytes of the profile
  if(p.length!==12)return null;
  let flags=0;for(let i=0;i<32;i++)if(p[1+(i>>3)]&128>>(i&7))flags|=2**i;
  const limits=p.slice(5,11);while(limits.length&&!limits.at(-1))limits.pop();
  const codec=['hvc1',['','A','B','C'][p[0]>>6]+(p[0]&31),(flags>>>0).toString(16).toUpperCase(),(p[0]&32?'H':'L')+p[11],...limits.map(b=>b.toString(16).toUpperCase())].join('.');
  return {vps,sps,pps,profile:p,codec};
}

const text=s=>[...s].map(c=>c.charCodeAt(0)),u16=n=>[n>>8&255,n&255],u32=n=>[n>>>24&255,n>>>16&255,n>>>8&255,n&255],zero=n=>new Array(n).fill(0);
function join(parts){let n=0;for(const p of parts)n+=p.length;const out=new Uint8Array(n);let at=0;for(const p of parts){out.set(p,at);at+=p.length;}return out;}
const box=(name,...parts)=>{const body=join(parts);return join([u32(body.length+8),text(name),body]);};
const full=(name,version,flags,...parts)=>box(name,[version,flags>>16&255,flags>>8&255,flags&255],...parts);
const MATRIX=[...u32(65536),...zero(12),...u32(65536),...zero(12),...u32(0x40000000)];

export function initSegment({vps,sps,pps,profile},width,height){
  const list=(type,nal)=>[128|type,...u16(1),...u16(nal.length),...nal];
  // 4:2:0 with 8 bits, one temporal layer, four bytes before each NAL unit
  const hvcC=box('hvcC',[1,...profile,0xf0,0,0xfc,0xfd,0xf8,0xf8,0,0,0x0f,3],list(32,vps),list(33,sps),list(34,pps));
  const entry=box('hvc1',[...zero(6),0,1,...zero(16),...u16(width),...u16(height),...u32(0x480000),...u32(0x480000),...zero(4),0,1,...zero(32),0,24,255,255],hvcC);
  const table=box('stbl',full('stsd',0,0,u32(1),entry),full('stts',0,0,u32(0)),full('stsc',0,0,u32(0)),full('stsz',0,0,zero(8)),full('stco',0,0,u32(0)));
  const media=box('mdia',full('mdhd',0,0,zero(8),u32(FRAME_RATE),u32(0),[0x55,0xc4,0,0]),full('hdlr',0,0,zero(4),text('vide'),zero(12),text('road'),[0]),
    box('minf',full('vmhd',0,1,zero(8)),box('dinf',full('dref',0,0,u32(1),full('url ',0,1))),table));
  return join([box('ftyp',text('iso6'),u32(1),text('iso6hvc1mp41')),
    box('moov',full('mvhd',0,0,zero(8),u32(FRAME_RATE),u32(0),u32(65536),[1,0],zero(10),MATRIX,zero(24),u32(2)),
      box('trak',full('tkhd',0,3,zero(8),u32(1),zero(4),u32(0),zero(16),MATRIX,u32(width*65536),u32(height*65536)),media),
      box('mvex',full('trex',0,0,u32(1),u32(1),u32(1),u32(0),u32(0))))]);
}

/** One frame as a fragment of its own. */
export function mediaSegment(frame,key,data){
  const nals=splitNals(data).filter(n=>![32,33,34,35].includes(typeOf(n)));
  if(!nals.length)return null;
  const payload=join(nals.flatMap(n=>[u32(n.length),n])),flags=key?0x02000000:0x01010000;
  const moof=offset=>box('moof',full('mfhd',0,0,u32(frame>>>0)),box('traf',full('tfhd',0,0x020000,u32(1)),full('tfdt',1,0,u32(0),u32(frame>>>0)),
    full('trun',0,0x701,u32(1),u32(offset),u32(1),u32(payload.length),u32(flags))));
  return join([moof(moof(0).length+8),u32(payload.length+8),text('mdat'),payload]);
}

/** A message of /ws/road_video. */
export function readMessage(buffer){
  if(buffer.byteLength<25)return null;
  const view=new DataView(buffer),sets=view.getUint16(10,true);
  if(view.getUint32(0,true)!==0x31485643||24+sets>=buffer.byteLength)return null; // "CVH1"
  return {key:view.getUint8(4)===1,width:view.getUint16(6,true),height:view.getUint16(8,true),frame:view.getUint32(12,true),
    sets:new Uint8Array(buffer,24,sets),data:new Uint8Array(buffer,24+sets)};
}
