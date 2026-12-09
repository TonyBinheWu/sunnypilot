import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import {createDriveWorkspaceRuntime} from '../src/features/drive/core/workspace_runtime.js';
import {createDriveContentRegistryFromCatalog} from '../src/features/drive/core/registry.js';
import {createDriveLayoutSpec} from '../src/features/drive/core/layout_spec.js';
import {cockpitPanes, tractionBatteryPercent} from '../src/features/cockpit/panorama.js';

test('map and driving panels share only wide primary views',()=>{
  assert.deepEqual(cockpitPanes('vision',true),{split:true,map:true,content:true});
  assert.deepEqual(cockpitPanes('navigation',true),{split:true,map:true,content:true});
  assert.deepEqual(cockpitPanes('vision',false),{split:false,map:false,content:true});
  assert.deepEqual(cockpitPanes('navigation',false),{split:false,map:true,content:false});
  assert.deepEqual(cockpitPanes('setting',true),{split:false,map:false,content:true});
});

test('energy comes from fresh traction gauge of an identified EV',()=>{
  const car={canValid:true,fuelGauge:0.67}, ev={id:'ev6',identitySource:'CarName'};
  assert.equal(tractionBatteryPercent(car,ev,100,600),67);
  for(const value of [0,-1,NaN,null,1.01]) assert.equal(tractionBatteryPercent({...car,fuelGauge:value},ev,100,101),null);
  for(const status of [{canValid:false},{_sourceInvalid:true},{canTimeout:true}]) assert.equal(tractionBatteryPercent({...car,...status},ev,100,101),null);
  for(const when of [99,601,NaN]) assert.equal(tractionBatteryPercent(car,ev,100,when),null);
  assert.equal(tractionBatteryPercent(car,{...ev,identitySource:'CarSelected3'},100,101),null);
  assert.equal(tractionBatteryPercent(car,{...ev,id:'sorento'},100,101),null);
});


test('embedded primary scene owns the complete workspace and restores saved layouts for advanced tools',()=>{
  const catalog=JSON.parse(readFileSync(new URL('../src/features/drive/core/content_catalog.json',import.meta.url)));
  const registry=createDriveContentRegistryFromCatalog(catalog,Object.fromEntries(catalog.contents.map(({id})=>[id,()=>{}])));
  const layoutSpec=createDriveLayoutSpec({registry});
  const target=new EventTarget();
  const classes=new Set();
  const document={body:{dataset:{page:'carrot',cockpitPanel:'vision'},classList:{contains:name=>classes.has(name)}}};
  const saved=Object.freeze({carrot_navi_horizontal_area_1:'navigation',carrot_navi_horizontal_area_2:'vision',
    carrot_navi_horizontal_mode:'split',carrot_navi_vertical_mode:'area_2'});
  const actual={};
  const runtime=createDriveWorkspaceRuntime({target,document,registry,layoutSpec,settings:saved,
    elements:{root:{dataset:{}},visionRoot:{classList:{contains:()=>false}}},
    createWorkspace:()=>({
      setActive:value=>{actual.active=value;}, setContents:value=>{actual.contents=value;},
      setLayout:value=>{actual.mode=value.mode;}, setOrientation(){},setRatio(){},
      assertDomOwnership(){}, applyGeometry(){}, snapshot:()=>actual, destroy(){},
    }),
  });
  target.innerWidth=960; target.innerHeight=533;
  const refresh=()=>target.dispatchEvent(new Event('carrot:cockpitpanelchange'));
  refresh();
  assert.equal(actual.active,true);
  assert.equal(actual.mode,'area_1');
  assert.deepEqual(actual.contents,{primaryId:'vision',secondaryId:'navigation'});
  assert.equal(runtime.readLayout('vertical').mode,'area_1');
  classes.add('cockpit-vision-tools');refresh();
  assert.equal(actual.mode,'split');
  assert.deepEqual(actual.contents,{primaryId:'navigation',secondaryId:'vision'});
  assert.equal(runtime.readLayout('vertical').mode,'area_2');
  classes.clear();refresh();
  assert.equal(actual.mode,'area_1');
  delete document.body.dataset.cockpitPanel;refresh();
  assert.equal(actual.mode,'split');
  runtime.destroy();
});
