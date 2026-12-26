import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createLiveYolo, validRoadSample, matchRoadSample } from '../src/features/drive/contents/vision/live_yolo.js';
import { createRoadOverlayGeometryRenderer } from '../src/features/drive/contents/vision/road_overlay_geometry_renderer.js';
import { createRoadOverlayLeadModel } from '../src/features/drive/contents/vision/road_overlay_lead_model.js';
import { createRoadOverlayLeadRenderer } from '../src/features/drive/contents/vision/road_overlay_lead_renderer.js';

test('only fresh, matching road images receive bounded device boxes', () => {
  const row = {lens:'road',frame:10,eof:1e9,size:[640,400],boxes:[['car',100,200,800,900]],ttl:450,until:550};
  const frame = {frameId:10,source:'live',imageMapping:'rtp',at:100,cameraTimestampEof:1e9,clockMappingConfidence:'exact-frame'};
  assert.ok(validRoadSample(row));
  for (const change of [{lens:'wide'}, {frame:-1}, {ttl:0}, {boxes:[['car',0,9,10000,8]]}, {boxes:[['car',1,1,2,10001]]}]) {
    assert.equal(validRoadSample({...row,...change}),false);
  }
  const match = (delta, rows=[row]) => matchRoadSample(rows,{...frame,...delta},110,1280,800);
  assert.equal(match({}),row);
  assert.equal(match({frameId:12,cameraTimestampEof:1.1e9}),row);
  for (const delta of [{frameId:9},{frameId:13,cameraTimestampEof:1.15e9},{source:'replay'},{imageMapping:'approximate'},
    {cameraTimestampEof:1.2e9},{frameId:11,clockMappingConfidence:'estimated-frame'},{at:-100}]) assert.equal(match(delta),null);
  assert.equal(match({},[{...row,until:109}]),null);
  assert.equal(matchRoadSample([row],frame,110,1280,720),null);
  assert.equal(match({},[row,{...row,frame:11}]),row);
  assert.deepEqual(match({frameId:11,cameraTimestampEof:1.05e9},[row,{...row,frame:11,eof:1.05e9,boxes:[]}]).boxes,[]);
});

const noop = () => {};
test('cockpit road style overrides ordinary rainbow only during Live View', t => {
  t.after(()=>{delete globalThis.CarrotCockpitLiveOptions;delete globalThis.CarrotWebSettingsState;});
  const left=[{x:0,y:0},{x:0,y:100}], right=[{x:150,y:0},{x:150,y:100}];
  const polygon=[...left,...right.slice().reverse()];
  const fills=[];
  const renderer = createRoadOverlayGeometryRenderer({context:{},rgba:noop,paletteColor:noop,getCachedGradient:noop,
    geometry:{drawPolygon:p=>fills.push(p),drawPolyline:noop,buildRibbon:noop,smoothRibbon:()=>({left,right,polygon}),
      buildBandPolygon:()=>polygon,getSceneMaxDistance:noop,getPathMaxDistance:()=>50,getPathLengthIndex:noop,samplePathY:()=>0,samplePathZ:()=>0,projectPoint:(_t,x)=>({x:75,y:300/x})}});
  function draw(path) {
    globalThis.CarrotCockpitLiveOptions = path ? {path} : undefined;
    renderer.drawPath({x:[1,50]}, {}, {}, [], 100, {mode:0});
    return fills.splice(0);
  }
  assert.ok(draw('rainbow').length>1);
  const gravel=draw('gravel');
  assert.equal(gravel.length,289);
  assert.deepEqual(draw('gravel'),gravel);
  assert.ok(gravel.flat().every(({x,y})=>x>=0&&x<=150&&y>=0&&y<=100));
  globalThis.CarrotWebSettingsState={vision_rainbow_lane:true};
  assert.equal(draw('default').length,1);
  assert.ok(draw().length>1);
});

test('live box uses the matched camera center and falls back to radar for uncertain or unrelated detections', () => {
  const {alignedLateral} = createRoadOverlayLeadModel();
  const radarY = .24;
  const center = lead => alignedLateral(lead, 43, radarY);
  assert.equal(center({prob:.99, x:[44.52], y:[.05]}), .05);
  assert.equal(center({prob:.99, x:44.52, y:0}), 0);
  assert.equal(alignedLateral({prob:.99, x:[44.16], y:[-.05]}, 45.69, 1.21), -.05);
  assert.equal(alignedLateral({prob:.99, x:[12], y:[1.1]}, 10, 0), 0);
  for (const lead of [null, {prob:.99, x:44.52, y:null}, {prob:.99, x:44.52, y:-2.8},
                      {prob:.99, x:21, y:0}, {prob:.5, x:44.52, y:0}]) {
    assert.equal(center(lead), radarY);
  }
});

test('hiding lead boxes also skips path cutouts and retains the status anchor', t => {
  t.after(()=>{delete globalThis.CarrotCockpitLiveOptions;});
  let boxes=0, cutouts=0, labels=0;
  const project=()=>({rect:{x:10,y:20,width:40,height:30},centerX:30,centerY:35});
  const renderer=createRoadOverlayLeadRenderer({
    context:{save:()=>cutouts++,restore:noop},
    model:{resolveLeadState:()=>({showDistanceBadge:false}),resolveLeadTwo:()=>({valid:true}),getPathStatusText:()=>'status'},
    projection:{projectLeadBox:project,projectLeadTwoBox:project,projectPathEndAnchorBox:noop,samplePathZ:noop,projectPointPrecise:noop},
    geometry:{drawPolyline:noop,drawPolygon:noop,circlePolygon:noop},
    ui:{getScale:()=>1,getBadgeOffsets:noop,getVisibleRect:noop,fillRoundedRect:noop,strokeRoundedRect:()=>boxes++,drawText:()=>labels++},
    temporal:{now:()=>100,resetLeadSlot:noop,resetLeadTwo:noop}});
  renderer.draw({}, {}, {}, null, 640, 400);
  assert.deepEqual([boxes,cutouts,labels],[2,2,1]);
  globalThis.CarrotCockpitLiveOptions={lead:false};
  renderer.draw({}, {}, {}, null, 640, 400);
  assert.deepEqual([boxes,cutouts,labels],[2,2,2]);
});

test('YOLO follows late RTP mappings, canvas crop, stalled frames and session teardown', async () => {
  let source, layer, present, align, closed=false;
  const canvas = {style:{width:'1280px',height:'800px',transform:'scale(.4)'},after:node=>layer=node};
  const doc = {
    body:{dataset:{cockpitLive:'true'}},
    getElementById:id=>id==='carrotOverlayCanvas'?canvas:{videoWidth:1280,videoHeight:800},
    createElement:()=>({style:{},setAttribute:noop,replaceChildren(...nodes){this.boxes=nodes;},remove(){layer=null;}}),
  };
  const target = {
    performance:{now:()=>100},CarrotVisionState:{controlState:'live'},
    EventSource:class {constructor(){source=this;} close(){closed=true;}},
    MutationObserver:class {constructor(fn){align=fn;} observe(){} disconnect(){align=null;}},
    DriveVisionPresentedFrames:{subscribe(fn){present=fn;return ()=>{present=null;};}},
  };
  const stream=createLiveYolo(doc,target,noop);
  stream.update(false);
  assert.equal(source,undefined);
  stream.update(true);
  const sample={lens:'road',frame:10,eof:1e9,size:[640,400],boxes:[['person',1000,2000,3500,6500]],ttl:450};
  source.onmessage({data:JSON.stringify(sample)});
  present({source:'live',imageMapping:'approximate',frameId:10});
  assert.equal(layer.style.display,'none');
  present({source:'live',reason:'late-rtp-mapping',imageMapping:'rtp',frameId:10});
  assert.equal(layer.style.display,'block');
  assert.deepEqual(layer.boxes[0].style,{left:'10%',top:'20%',width:'25%',height:'45%'});
  canvas.style.transform='matrix(.5,0,0,.5,-100,0)';
  align();
  assert.deepEqual(layer.style,{...canvas.style,display:'block'});
  await new Promise(resolve=>setTimeout(resolve,180));
  assert.equal(layer.style.display,'none');
  present({source:'replay'});
  assert.ok(closed && !layer && !align && !present);
  source.onmessage({data:JSON.stringify(sample)});
  assert.equal(layer,null);
});

test('Live View only uses local inference with consent and fresh presented frames, then yields to the device', async () => {
  let layer,present,source,worker,time=0,stopped=0,started=0;
  const video={readyState:4,currentTime:0,srcObject:{},videoWidth:1280,videoHeight:800};
  const canvas={style:{},after(node){layer=node;}};
  const doc={body:{dataset:{cockpitLive:'true'}},getElementById:id=>id==='carrotOverlayCanvas'?canvas:video,
    createElement:()=>({style:{},setAttribute:noop,replaceChildren(...nodes){this.boxes=nodes;},remove(){layer=null;}})};
  const target={
    performance:{now:()=>time},CarrotVisionState:{controlState:'live'},CarrotWebSettingsState:{vision_object_detection:false},
    EventSource:class{constructor(){source=this;} close(){}},
    MutationObserver:class{observe(){} disconnect(){}},
    DriveVisionPresentedFrames:{subscribe(fn){present=fn;return ()=>{present=null;};}},
    WebAssembly,OffscreenCanvas:class{},CarrotAssetUrl:{resolve:()=>'/worker.js'},
    setTimeout:()=>1,clearTimeout:noop,
    createImageBitmap:async(video,...args)=>({width:args.at(-1).resizeWidth,height:args.at(-1).resizeHeight}),
    Worker:class{
      constructor(){started++;worker=this;}
      postMessage(msg){this.message=msg;}
      terminate(){stopped++;}
    },
  };
  const stream=createLiveYolo(doc,target,noop);
  const frame=t=>{
    time=t;video.currentTime=t/1000;
    present({source:'live',imageMapping:'rtp',frameId:t/50,metadata:{mediaTime:video.currentTime}});
  };
  const result=id=>({data:{type:'result',id,detections:[{categories:[{categoryName:'car',score:.9}],
    boundingBox:{originX:64,originY:40,width:320,height:200}}]}});
  stream.update(true);
  frame(2000);
  assert.equal(started,0);
  target.CarrotWebSettingsState.vision_object_detection=true;
  frame(2050);
  assert.equal(worker.message.type,'init');
  worker.onmessage({data:{type:'ready'}});
  frame(2100);await Promise.resolve();
  assert.equal(worker.message.type,'frame');
  time+=30;
  worker.onmessage(result(worker.message.id));
  assert.equal(layer.style.display,'block');
  assert.deepEqual(layer.boxes[0].style,{left:'10%',top:'10%',width:'50%',height:'50%'});
  frame(2250);
  assert.equal(layer.style.display,'none');
  for(const [t,left,width] of [[2400,'5.6%','28.01%'],[2700,'49.59%','28%']]){
    frame(t);await Promise.resolve();
    const message=result(worker.message.id);
    message.data.detections[0].boundingBox={originX:64,originY:57,width:320,height:285};
    // Ignore cut-off objects at the inner crop boundary.
    message.data.detections.push({...message.data.detections[0],
      boundingBox:{originX:t===2400?576:0,originY:10,width:64,height:76}},
      {...message.data.detections[0],boundingBox:{originX:100,originY:450,width:400,height:115}});
    worker.onmessage(message);
    assert.equal(layer.boxes.length,1);
    assert.deepEqual(layer.boxes[0].style,{left,top:'7.99%',width,height:'39.93%'});
  }
  frame(3000);await Promise.resolve();
  time+=200;
  worker.onmessage(result(worker.message.id));
  assert.equal(layer.style.display,'none');
  frame(3300);await Promise.resolve();
  source.onmessage({data:JSON.stringify({lens:'road',frame:66,eof:1e9,size:[640,400],boxes:[],ttl:450})});
  assert.equal(stopped,1);
  worker.onmessage(result(worker.message.id));
  assert.equal(layer.style.display,'none');
  frame(5500);
  assert.equal(started,2);
  target.CarrotWebSettingsState.vision_object_detection=false;
  stream.update(true);
  assert.equal(stopped,2);
  stream.stop();
  assert.equal(layer,null);
  assert.equal(present,null);
});

test('the cockpit camera draws a mint path while we drive, red edges under braking and a faint one when we do not',t=>{
  t.after(()=>{delete globalThis.CarrotCockpitLiveOptions;});
  const left=[{x:0,y:0},{x:0,y:100}],right=[{x:150,y:0},{x:150,y:100}],polygon=[...left,...right.slice().reverse()];
  let fills=[],lines=[];
  const renderer=createRoadOverlayGeometryRenderer({context:{},rgba:()=>'old',paletteColor:noop,getCachedGradient:noop,
    geometry:{drawPolygon:(p,fill)=>fills.push(fill),drawPolyline:(p,color)=>lines.push(color),buildRibbon:noop,smoothRibbon:()=>({left,right,polygon}),buildBandPolygon:()=>polygon,getSceneMaxDistance:noop,getPathMaxDistance:()=>50,getPathLengthIndex:noop,samplePathY:()=>0,samplePathZ:()=>0,projectPoint:(_t,x)=>({x:75,y:300/x})}});
  const draw=(options,latActive,style={})=>{
    globalThis.CarrotCockpitLiveOptions=options;fills=[];lines=[];
    renderer.drawPath({x:[1,50]},{},{carControl:{latActive}},[],100,{mode:0,isCruiseOff:true,colorIndex:19,paletteIndex:9,...style});return [fills,lines];
  };
  const clean={path:'default',clean:true};
  assert.match(draw(clean,true)[0][0],/^rgba\(63,224,192/);assert.equal(lines.length,2);
  assert.match(draw(clean,false,{isCruiseOff:false})[0][0],/^rgba\(63/);
  draw(clean,true,{strokeColor:'rgba(255, 76, 76, 0.96)'});assert.ok(lines.every(c=>c.startsWith('rgba(255, 76')));
  assert.deepEqual(draw(clean,false),[['old'],[]]);
  assert.deepEqual(draw({path:'default'},true),[['old'],[]]);
  const rainbow=draw({...clean,path:'rainbow'},true)[0];assert.ok(rainbow.length>1&&rainbow.every(c=>c.startsWith('rgba(')));
});

test('the cockpit camera marks the lead with corners and one label that the instrument cannot cover',t=>{
  t.after(()=>{delete globalThis.CarrotCockpitLiveOptions;});
  const texts=[],pills=[];let corners=0,cards=0,y=100;
  const context=new Proxy({},{get:(o,k)=>k==='fillText'?(...a)=>texts.push(a):k==='stroke'?()=>corners++:o[k]??noop,set:(o,k,v)=>(o[k]=v,true)});
  const renderer=createRoadOverlayLeadRenderer({context,isMetricDisplay:()=>true,
    model:{resolveLeadState:()=>({}),resolveLeadTwo:()=>({valid:false}),getPathStatusText:()=>'',getPrimaryVisionDistance:()=>19,getDistanceBadgeTextColor:()=>'#0f0'},
    projection:{projectLeadBox:()=>({rect:{x:290,y,width:60,height:50},centerX:320,centerY:y+25,radarTrackId:5,radarDetected:true}),projectLeadTwoBox:noop,projectPathEndAnchorBox:noop,samplePathZ:noop,projectPointPrecise:noop},
    geometry:{drawPolyline:noop,drawPolygon:noop,circlePolygon:noop},
    ui:{getScale:()=>1,getBadgeOffsets:()=>({badgeHeight:20,fontSize:20,rectTopOffset:35,radius:4,dx:40,strokeWidth:1}),getVisibleRect:()=>({left:0,right:640,top:0,bottom:400}),
      fillRoundedRect:(c,x,top)=>pills.push(top),strokeRoundedRect:()=>cards++,drawText:noop},
    temporal:{now:()=>100,resetLeadSlot:noop,resetLeadTwo:noop}});
  const draw=(vEgo,clean=true)=>{globalThis.CarrotCockpitLiveOptions={lead:true,clean};texts.length=pills.length=corners=cards=0;
    renderer.draw({},{radarState:{leadOne:{radar:true,dRel:18}}},{carState:{vEgo}},null,640,400,640,400,{});return texts.map(a=>a[0]);};
  assert.deepEqual(draw(9),['18 m · 2.0 秒']);assert.deepEqual([corners,cards],[1,0]);
  assert.ok(pills.at(-1)>y+50,'under the box');
  assert.deepEqual(draw(1),['18 m'],'no time while standing');
  y=220;draw(9);assert.ok(pills.at(-1)<y,'above the box when it is low');
  assert.equal(draw(9,false).length,2);assert.equal(cards,1);
});
