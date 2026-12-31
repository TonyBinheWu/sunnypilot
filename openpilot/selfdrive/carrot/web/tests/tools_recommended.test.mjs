import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.addEventListener=()=>{};
globalThis.CarrotWebSettingsState={web_language:'zh-tw'};
const {STEERING,openRecommended}=await import('../src/features/tools/recommended.js');

test('review includes only changes, requires confirmation and preserves the preview revision',async()=>{
  const posted=[],alerts=[],reviews=[];
  let accept=false;
  globalThis.appConfirm=async message=>{reviews.push(message);return accept;};
  globalThis.appAlert=async message=>alerts.push(message);
  globalThis.fetch=async (url,opts)=>{
    assert.equal(url,'/api/intro/recommended');
    if(opts.body)posted.push(JSON.parse(opts.body));
    return {ok:true,json:async()=>({ok:true,revision:'abc',values:{ShowLaneInfo:0,ShowRadarInfo:3,NNFF:1},targets:{ShowLaneInfo:2,ShowRadarInfo:3}})};
  };
  await openRecommended();
  assert.match(reviews[0],/只套用畫面設定/);
  assert.match(reviews[0],/車道和路緣 +0 → 2/);
  assert.doesNotMatch(reviews[0],/NNFF|雷達/);
  assert.equal(posted.length,0);
  accept=true;
  await openRecommended();
  assert.deepEqual(posted,[{revision:'abc',changes:{ShowLaneInfo:2}}]);
  assert.match(alerts[0],/已回讀確認/);
});

test('the steering section changes nothing but steering',async()=>{
  const posted=[],reviews=[];
  globalThis.appConfirm=async message=>{reviews.push(message);return true;};
  globalThis.appAlert=async()=>{};
  globalThis.fetch=async (url,opts)=>{
    if(opts.body)posted.push(JSON.parse(opts.body));
    return {ok:true,json:async()=>({ok:true,revision:'abc',values:{ShowLaneInfo:0,SunnyCruisePlanner:3,Ev6AngleServo:0,SteerSpeedBands:true},
      targets:{ShowLaneInfo:2,SunnyCruisePlanner:2,Ev6AngleServo:1,SteerSpeedBands:true}})};
  };
  await openRecommended(STEERING);
  assert.deepEqual(posted,[{revision:'abc',changes:{Ev6AngleServo:1}}]);
  assert.match(reviews[0],/角度伺服/);
  assert.doesNotMatch(reviews[0],/車道|巡航|分段|只套用畫面/);
});

test('conflicts are never reported as applied',async()=>{
  globalThis.fetch=async()=>({ok:false,json:async()=>({error:'settings_changed'})});
  let alert;
  globalThis.appAlert=async message=>{alert=message;};
  await openRecommended();
  assert.match(alert,/重新預覽/);
});
