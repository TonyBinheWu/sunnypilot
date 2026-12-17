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
      buildBandPolygon:()=>polygon,getSceneMaxDistance:noop,getPathMaxDistance:noop,getPathLengthIndex:noop}});
  function draw(path) {
    globalThis.CarrotCockpitLiveOptions = path ? {path} : undefined;
    renderer.drawPath({x:[1,2]}, {}, {}, [], 100, {mode:0});
    return fills.splice(0);
  }
  assert.equal(draw('rainbow').length,7);
  const gravel=draw('gravel');
  assert.equal(gravel.length,289);
  assert.deepEqual(draw('gravel'),gravel);
  assert.ok(gravel.flat().every(({x,y})=>x>=0&&x<=150&&y>=0&&y<=100));
  globalThis.CarrotWebSettingsState={vision_rainbow_lane:true};
  assert.equal(draw('default').length,1);
  assert.equal(draw().length,7);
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
