import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {clipRow,markText} from '../src/features/cab/clips.js';
import {createAutoLive} from '../src/features/cab/auto_live.js';
import {createCabPreferences} from '../src/features/cab/preferences.js';

const read=name=>readFileSync(new URL('../'+name,import.meta.url),'utf8');
test('the live picture opens once per drive and only from the map',()=>{
  const auto=createAutoLive(),go=(at,o={})=>auto(at,{on:true,started:true,home:true,...o});
  assert.equal(go(0,{started:undefined}),false);
  assert.equal(go(100),true);assert.equal(go(200),false);
  // back on the map, and a short gap in the reports: not again
  assert.equal(go(1000,{started:false}),false);assert.equal(go(2000),false);
  go(3000,{started:false});go(9000,{started:false});
  assert.equal(go(9100),true);
  const other=createAutoLive();
  assert.equal(other(0,{on:true,started:true,home:false}),false);assert.equal(other(1,{on:true,started:true,home:true}),false);
  assert.equal(createAutoLive()(0,{on:false,started:true,home:true}),false);
});
test('a clip tells its time, length and state',()=>{
  const clip={id:'1',time:new Date(2026,11,26,8,5).getTime()/1000,state:'ready',seconds:240,parts:[{size:3e6},{size:4e6}]};
  assert.deepEqual(clipRow(clip),{title:'12/26 08:05',note:'4 分 00 秒　7 MB',ready:true});
  assert.equal(clipRow({...clip,state:'saving',parts:[]}).ready,false);
  assert.match(clipRow({...clip,state:'failed',parts:[]}).note,/沒有/);
  assert.match(markText(),/前 3 分鐘/);assert.match(markText('not recording'),/沒有在錄影/);assert.match(markText('500'),/連線/);
});
test('the new choices have safe defaults and the page has their controls',()=>{
  const prefs=createCabPreferences({localStorage:{getItem:()=>null,setItem(){}}});
  assert.equal(prefs.get('autolive'),'off');assert.equal(prefs.get('corner'),'on');
  const html=read('cab.html');for(const id of ['cameraSave','cameraToast','autoLive','cornerMap'])assert.ok(html.includes(`id="${id}"`),id);
  assert.match(html,/data-trip="clips"/);assert.match(html,/data-trip-page="clips"/);
  // Warnings lie over the corner map
  assert.match(read('css/cab.css'),/\[data-panel=camera\] \.cab-stage\{z-index:4\}/);
  assert.match(read('css/cab.css'),/\[data-panel=camera\] #mapPane\{z-index:1/);
});
