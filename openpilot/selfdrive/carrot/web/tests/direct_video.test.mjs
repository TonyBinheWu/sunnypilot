import test from 'node:test';
import assert from 'node:assert/strict';
import {initSegment,mediaSegment,parameterSets,readMessage,splitNals} from '../src/features/drive/contents/vision/direct/hevc_mp4.js';
import {createDirectVision,openDirect} from '../src/features/drive/contents/vision/direct/direct_video.js';

const SETS=Uint8Array.from(Buffer.from('0000000140010c01ffff016000000300900000030000030078ba024000000001420101016000000300900000030000030078a002a080301f2e5ba4a4c2e68080000003008000000a04000000014401c073c189','hex')); // of a 1344 x 760 Main profile stream
const NAL=(type,...rest)=>[0,0,0,1,type<<1,1,...rest];
const message=(frame,key,sets=key?SETS:[],data=NAL(key?19:1,7,8,9))=>{
  const out=new Uint8Array(24+sets.length+data.length),v=new DataView(out.buffer);
  v.setUint32(0,0x31485643,true);v.setUint8(4,+key);v.setUint16(6,1344,true);v.setUint16(8,760,true);v.setUint16(10,sets.length,true);v.setUint32(12,frame,true);
  out.set(sets,24);out.set(data,24+sets.length);return out.buffer;
};
/** {name: [content]} of the boxes, nested ones by path */
function boxes(bytes,path='',out={}){
  for(let at=0;at+8<=bytes.length;){
    const size=new DataView(bytes.buffer,bytes.byteOffset+at).getUint32(0),name=String.fromCharCode(...bytes.subarray(at+4,at+8)),body=bytes.subarray(at+8,at+size),key=path+name;
    assert.ok(size>=8&&at+size<=bytes.length,key);(out[key]??=[]).push(body);
    if(['moov','trak','mdia','minf','stbl','moof','traf','mvex','dinf'].includes(name))boxes(body,key+'/',out);
    at+=size;
  }
  return out;
}

test('NAL units are found behind short and long start codes',()=>{
  const units=splitNals(Uint8Array.from([0,0,1,2,1,5,0,0,0,1,38,1,0,0,3,1,9,0,0,1,1,1,1]));
  assert.deepEqual(units.map(u=>[...u]),[[2,1,5],[38,1,0,0,3,1,9],[1,1,1]]);
  assert.deepEqual(splitNals(new Uint8Array(5)),[]);
});
test('the codec is read from the stream itself',()=>{
  const p=parameterSets(SETS);assert.equal(p.codec,'hvc1.1.6.L120.90');assert.equal(p.profile.length,12);
  assert.equal(parameterSets(Uint8Array.from(NAL(32,1,2,3))),null);
});
test('every frame is a fragment whose time is its number',()=>{
  const init=boxes(initSegment(parameterSets(SETS),1344,760));
  assert.ok(init.ftyp&&init['moov/mvex/trex']&&init['moov/trak/mdia/minf/stbl/stsd']);
  const m=readMessage(message(123456,true)),bytes=mediaSegment(m.frame,m.key,m.data),b=boxes(bytes);
  const time=b['moof/traf/tfdt'][0],run=new DataView(b['moof/traf/trun'][0].slice().buffer);
  assert.equal(new DataView(time.buffer,time.byteOffset).getUint32(8),123456);
  assert.equal(run.getUint32(8),bytes.length-b.mdat[0].length,'the data begins where the fragment says');
  assert.deepEqual([...b.mdat[0]],[0,0,0,5,38,1,7,8,9]);assert.equal(run.getUint32(20),0x02000000);
  assert.equal(new DataView(boxes(mediaSegment(5,false,Uint8Array.from(NAL(1,3))))['moof/traf/trun'][0].slice().buffer).getUint32(20),0x01010000);
});
test('messages are checked',()=>{
  const m=readMessage(message(9,true));assert.deepEqual([m.key,m.width,m.height,m.frame,m.sets.length],[true,1344,760,9,SETS.length]);
  assert.equal(readMessage(new ArrayBuffer(30)),null);assert.equal(readMessage(new ArrayBuffer(3)),null);
  const cut=message(9,true).slice(0,40);assert.equal(readMessage(cut),null);
});

function browser({hevc=true}={}){
  const sockets=[],timers=[],appended=[];let clock=0;
  class Buffer_{constructor(){this.on={};this.buffered={length:0,start:()=>0,end:()=>0};}addEventListener(k,f){this.on[k]=f;}
    appendBuffer(b){this.updating=true;appended.push(b);queueMicrotask(()=>{this.updating=false;this.on.updateend();});}}
  class Source{static isTypeSupported(){return hevc;}constructor(){this.readyState='open';this.on={};Source.last=this;}addEventListener(k,f){this.on[k]=f;}addSourceBuffer(){return new Buffer_();}}
  const target={MediaSource:Source,URLSearchParams,URL:{createObjectURL:()=>'blob:1',revokeObjectURL(){}},location:{protocol:'http:',host:'car:7000'},performance:{now:()=>clock},
    setTimeout:(f,ms)=>timers.push([f,ms]),clearTimeout(){},CarrotWebSettingsState:{vision_stream_resolution:'source'},
    WebSocket:class{constructor(url){this.url=url;sockets.push(this);}close(){this.closed=true;}}};
  const video={events:{},addEventListener(k,f){this.events[k]=f;},removeEventListener(){},play:async()=>{},currentTime:0,playbackRate:1,removeAttribute(){this.src='';},load(){},
    get buffered(){const n=appended.length-1;return {length:n>0?1:0,start:()=>5,end:()=>5+n*.05};}};
  return {target,video,sockets,timers,appended,Source,tick:ms=>{clock+=ms;},settle:()=>new Promise(r=>setImmediate(r))};
}

test('the picture runs after two frames, a gap waits for the next keyframe and closing leaves nothing behind',async()=>{
  const b=browser(),ended=[],opening=openDirect({target:b.target,video:b.video,device:'me',ended:r=>ended.push(r)}),s=b.sockets[0];
  assert.equal(s.url,'ws://car:7000/ws/road_video?device=me');
  s.onmessage({data:'{"mode":"road-hevc-v1"}'});s.onmessage({data:message(100,false)});assert.equal(b.video.src,undefined);
  s.onmessage({data:message(101,true)});assert.equal(b.video.src,'blob:1');b.Source.last.on.sourceopen();
  s.onmessage({data:message(102,false)});s.onmessage({data:message(103,false)});await b.settle();s.onmessage({data:message(104,false)});
  const peer=await opening;assert.equal(peer.connectionState,'connected');
  const n=b.appended.length;s.onmessage({data:message(106,false)});s.onmessage({data:message(107,false)});await b.settle();assert.equal(b.appended.length,n);
  s.onmessage({data:message(108,true)});await b.settle();assert.ok(b.appended.length>n);
  peer.close();assert.ok(s.closed);assert.equal(b.video.src,'');assert.deepEqual(ended,[]);
});
test('without HEVC, video or after an error the other stream is taken for a while',async()=>{
  assert.equal(createDirectVision(browser({hevc:false}).target).wanted(),false);
  const b=browser(),d=createDirectVision(b.target);assert.equal(d.wanted(),true);
  let opening=d.open({video:b.video});b.sockets[0].onclose({code:4404});await assert.rejects(opening,/no video/);
  assert.equal(d.wanted(),false);assert.equal(d.streamOf(b.video),null);b.tick(16000);assert.equal(d.wanted(),true);
  opening=d.open({video:b.video});b.timers.at(-1)[0]();await assert.rejects(opening);
  b.tick(16000);opening=d.open({video:b.video});b.sockets.at(-1).onclose({code:4409});await assert.rejects(opening,e=>e.busy===true);
  assert.equal(d.wanted(),true,'another viewer is no fault of this screen');
  b.target.CarrotWebSettingsState.vision_stream_resolution='720';assert.equal(d.wanted(),false);
});
