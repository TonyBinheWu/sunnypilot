import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,readdirSync} from 'node:fs';
import {createCabPreferences,dockOf,PRESETS} from '../src/features/cab/preferences.js';
import {nearestFree,placeCards,placeOf} from '../src/features/cab/placing.js';
import {cardView,CARD_NAMES} from '../src/features/cab/cards.js';
import {isMetric,speedIn,tyre} from '../src/features/cab/units.js';
import {appListens,appSpeaks,createAppLink,createVoice,listenLink,sentence,stage} from '../src/features/cab/voice.js';
import {appTellsMusic,clock,musicLink,placeNow,readMusic} from '../src/features/cab/now_playing.js';
import {createSignalKeys,sideView} from '../src/features/cab/signals.js';
import {createDrivers} from '../src/features/cab/drivers.js';
import {mapsLink,parkedText,weekView} from '../src/features/cab/trips.js';
import {KNOWN,LANGUAGES,pickLanguage,translate} from '../src/features/cab/i18n.js';

const storage=(start={})=>{const m=new Map(Object.entries(start));return {m,localStorage:{getItem:k=>m.get(k)??null,setItem:(k,v)=>m.set(k,v)}};};

test('settings can always be reached and a damaged layout becomes a normal one',()=>{
  assert.deepEqual(dockOf(['music','settings','music','nonsense']),['music','settings']);
  assert.equal(dockOf(['map','scene','camera','music','trips','car','signal']).length,6);
  assert.equal(dockOf([]).at(-1),'settings');
  const prefs=createCabPreferences(storage({carrot_cab:JSON.stringify({dock:7,cards:['tyres','x'],places:{wide:{tyres:[2,0],trip:[.5,.25]},odd:{}},sizes:{trip:'xl',level:'l'},accent:'pink',driver:'../x'})}));
  assert.deepEqual(prefs.get('dock'),PRESETS.standard.dock);assert.deepEqual(prefs.get('cards'),['tyres']);
  assert.deepEqual(prefs.get('places'),{wide:{trip:[.5,.25]}});assert.deepEqual(prefs.get('sizes'),{level:'l'});
  assert.equal(prefs.get('accent'),'blue');assert.equal(prefs.get('driver'),'');
  assert.equal(prefs.set('nothing',1),false);
});

test('the layout goes to the driver, margin and first question stay on the screen',()=>{
  const told=[],prefs=createCabPreferences(storage(),l=>told.push(l));
  prefs.set('edge','4');prefs.set('welcomed','yes');assert.equal(told.length,0);
  prefs.preset('simple');assert.equal(prefs.shape,'simple');assert.equal(told[0].text,'120');assert.ok(!('edge' in told[0])&&!('driver' in told[0]));
  prefs.set('cards',['trip','clock']);assert.equal(prefs.shape,'');
  assert.deepEqual(PRESETS.simple.cards,['trip'],'a preset is not changed by using it');
  prefs.use({accent:'teal',edge:'7',cards:['week']});
  assert.deepEqual([prefs.get('accent'),prefs.get('edge'),prefs.get('text'),prefs.get('cards')],['teal','4','100',['week']]);
});

test('cards keep free of everything else and never leave the screen',()=>{
  const bounds={x:10,y:10,w:780,h:460},taken=[{x:0,y:380,w:200,h:100},{x:200,y:400,w:420,h:80}];
  const cards=['a','b','c','d'].map(id=>({id,w:120,h:80,place:id==='a'?[0,1]:null})),at=placeCards(cards,bounds,taken);
  const boxes=[...taken,...cards.filter(c=>at[c.id]).map(c=>({x:at[c.id][0],y:at[c.id][1],w:c.w,h:c.h}))];
  assert.equal(Object.keys(at).length,4);
  boxes.forEach((p,i)=>boxes.forEach((q,j)=>{if(i<j&&j>=taken.length)assert.ok(p.x>=q.x+q.w||q.x>=p.x+p.w||p.y>=q.y+q.h||q.y>=p.y+p.h,`${i} ${j}`);}));
  for(const b of boxes.slice(2))assert.ok(b.x>=10&&b.y>=10&&b.x+b.w<=790&&b.y+b.h<=470);
  assert.equal(nearestFree(0,0,900,50,bounds,[]),null);
  assert.deepEqual(placeCards([{id:'a',w:100,h:100,place:null}],bounds,[bounds]),{},'no room: left out instead of covering something');
  const share=placeOf(...nearestFree(400,200,100,60,bounds,[]),100,60,bounds);
  assert.ok(share.every(n=>n>=0&&n<=1));
});

test('a card only exists when the car reports its value',()=>{
  const data={info:{powertrain:'electric',level:72,level_at_start:true,voltage:14.12,distance:{last:{driven:20,assisted:15},driving:true,week:[{driven:150,assisted:90,minutes:200,trips:4}]}},car:{tpms:{fl:36,fr:36,rl:29,rr:36}},now:new Date(2026,0,1,7,5)};
  assert.deepEqual([cardView('level',data).value,cardView('level',data).note,cardView('level',data).title],['72','發動時','電量']);
  assert.equal(cardView('tyres',data).warn,true);assert.deepEqual(cardView('tyres',data).cells.map(c=>c.low),[false,false,true,false]);
  assert.equal(cardView('distance',{...data,metric:false}).value,'12.4');assert.equal(cardView('week',data).note,'輔助 60%');assert.equal(cardView('clock',data).value,'07:05');
  const toyota={info:{powertrain:'fuel',level:null,voltage:14.1,distance:{last:{driven:0,assisted:0},week:[]}},car:{tpms:{fl:0,fr:0,rl:0,rr:0}}};
  for(const id of ['level','tyres','distance','week','trip'])assert.ok(!cardView(id,toyota),id);
  assert.ok(cardView('battery',toyota));
  for(const id of Object.keys(CARD_NAMES))assert.doesNotThrow(()=>cardView(id,{}));
});

test('units',()=>{
  assert.equal(isMetric('device',false),false);assert.equal(isMetric('device',undefined),true);assert.equal(isMetric('km',false),true);assert.equal(isMetric('mi',true),false);
  assert.equal(Math.round(speedIn(100,false)),62);assert.equal(speedIn(null,true),null);
  assert.deepEqual([tyre(36,'bar').text,tyre(36,'kpa').text,tyre(0),tyre(NaN)],['2.5','248',null,null]);
});

test('each part of a turn is spoken once, early enough at speed, and never over a warning',()=>{
  assert.deepEqual([stage(1000,14),stage(290,14),stage(120,14),stage(20,14),stage(900,30)],[0,1,2,3,1]);
  const step={distance:210,modifier:'right',type:'turn',text:'忠孝東路四段;5'};
  assert.equal(sentence(step,1),'前方200公尺，右轉，進入忠孝東路四段');assert.equal(sentence(step,3),'右轉，進入忠孝東路四段');
  assert.equal(sentence({...step,distance:1240},1,'en'),'In 1.2 kilometres, turn right onto 忠孝東路四段');
  assert.equal(sentence({...step,distance:120},2,'en',false),'In 400 feet, turn right onto 忠孝東路四段');
  assert.equal(sentence({distance:50,type:'continue'},2),'');
  const spoken=[],target={SpeechSynthesisUtterance:class{constructor(t){this.text=t;}},speechSynthesis:{getVoices:()=>[],cancel(){},speak:u=>spoken.push(u.text)}},voice=createVoice(target);
  const at=(distance,quiet)=>voice.update({...step,distance},{speed:14,lang:'zh-tw',metric:true,route:1,quiet});
  at(280);at(270);at(140,true);at(130);at(120);at(30);at(10);
  assert.equal(spoken.length,3);
  voice.update({...step,distance:290,text:'市民大道'},{speed:14,lang:'zh-tw',metric:true,route:1});assert.equal(spoken.length,4);
  const none=createVoice({});assert.equal(none.available,false);assert.equal(none.speak('x','en'),false);assert.doesNotThrow(()=>none.stop());
});

test('inside the Android app the app speaks and listens',()=>{
  let now=0;const agent='x CarrotCockpit/1 CarrotCockpitVoice/1',target={navigator:{userAgent:agent},location:{href:''},performance:{now:()=>now}},voice=createVoice(target);
  assert.ok(appSpeaks(agent)&&!appListens(agent)&&!appSpeaks('Chrome')&&appListens(agent+' CarrotCockpitListen/1'));
  assert.equal(voice.available,true);assert.equal(voice.speaking,false);
  assert.equal(voice.speak('300 公尺後左轉','zh-tw'),true);
  const said=new URL(target.location.href);assert.equal(said.protocol+said.host+said.pathname,'carrotassist:app/say');
  assert.equal(said.searchParams.get('text'),'300 公尺後左轉');assert.equal(said.searchParams.get('lang'),'zh-TW');
  assert.equal(voice.speaking,true);voice.stop();assert.equal(new URL(target.location.href).searchParams.get('text'),'');assert.equal(voice.speaking,false);
  target.location.href='';voice.stop();assert.equal(target.location.href,''); // nothing to silence, nothing asked
  assert.equal(new URL(listenLink('zh-tw')).searchParams.get('lang'),'zh-TW');
});

test('music of other apps: only complete values, the place runs on while it plays',()=>{
  assert.ok(appTellsMusic('x CarrotCockpitMusic/1')&&!appTellsMusic('Chrome'));
  for(const bad of [null,{},[],'x',{access:'yes'}])assert.equal(readMusic(bad),null);
  const m=readMusic({access:true,here:true,title:'A'.repeat(500),artist:7,playing:true,length:200000,at:10000,seek:true,picture:'javascript:1'},1000);
  assert.equal(m.title.length,160);assert.equal(m.artist,'');assert.equal(m.picture,'');assert.equal(m.next,false);
  assert.equal(placeNow(m,6000),15000);assert.equal(placeNow(m,9e9),200000);assert.equal(placeNow({...m,playing:false},6000),10000);
  assert.equal(readMusic({access:true,picture:'data:image/jpeg;base64,AAA='}).picture,'data:image/jpeg;base64,AAA=');
  assert.equal(clock(61000),'1:01');assert.equal(musicLink('seek',61000.4),'carrotassist://app/music?do=seek&to=61000');
});
test('questions to the app do not cancel each other',async()=>{
  const sent=[],ask=createAppLink({location:{set href(v){sent.push(v);}}},5);ask('a');ask('b');ask('c');
  assert.deepEqual(sent,['a']);await new Promise(r=>setTimeout(r,60));assert.deepEqual(sent,['a','b','c']);ask('d');assert.equal(sent.at(-1),'d');
});

test('beside us: only fresh data, both lamps are the hazard lights',()=>{
  assert.deepEqual(sideView({leftBlinker:true,leftBlindspot:true}),{left:{lamp:true,near:true},right:{lamp:false,near:false},text:'左側有車'});
  assert.equal(sideView({leftBlindspot:true}).text,'');
  assert.equal(sideView({leftBlinker:true,rightBlinker:true,leftBlindspot:true}).text,'');
  assert.deepEqual(sideView(null),{left:{lamp:false,near:false},right:{lamp:false,near:false},text:''});
  assert.equal(sideView({rightBlinker:true,rightBlindspot:true},false).right.near,false);
});

test('an indicator key sends one press and tells when it was refused',async()=>{
  const calls=[],said=[],key=side=>({dataset:{side},setAttribute(k,v){this[k]=v;}}),keys=[key('left'),key('right')];let refuse=false;
  const k=createSignalKeys({},{keys,say:t=>said.push(t),json:async()=>({active:true,side:'left'}),post:async url=>{calls.push(url);if(refuse)throw Error('409');return {mode:'drive'};}});
  k.open();const press=keys[0].onclick();void keys[0].onclick();await press;
  assert.deepEqual(calls,['/api/hyundai/parked-indicator/left']);assert.equal(said.at(-1),'已送出');
  k.tick(1000);await new Promise(r=>setImmediate(r));assert.equal(keys[0]['aria-pressed'],'true');assert.equal(keys[1]['aria-pressed'],'false');
  refuse=true;await keys[1].onclick();assert.match(said.at(-1),/未能開啟/);
});

test('a driver brings the layout to another screen and changes are saved after a moment',async()=>{
  const server=[];let timer=null;
  const post=async(_url,b)=>{let row=server.find(r=>r.id===b.id);if(b.action==='add'){row={id:'0'.repeat(11)+server.length,name:b.name,layout:b.layout};server.push(row);}if(b.action==='layout')row.layout=b.layout;if(b.action==='remove')server.splice(server.indexOf(row),1);return {driver:row,drivers:[...server]};};
  const screen=()=>{let d;const prefs=createCabPreferences(storage(),l=>d.save(l));d=createDrivers({setTimeout:f=>(timer=f,1),clearTimeout(){}},{prefs,json:async()=>({drivers:structuredClone(server)}),post,changed(){}});return {prefs,d};};
  const a=screen();a.prefs.set('accent','teal');await a.d.add('Tony');
  a.prefs.set('accent','purple');assert.equal(server[0].layout.accent,'teal');await timer();assert.equal(server[0].layout.accent,'purple');
  const b=screen();await b.d.refresh();b.d.choose(server[0].id);assert.equal(b.prefs.get('accent'),'purple');
  await b.d.remove(server[0].id);assert.equal(b.prefs.get('driver'),'');assert.equal(b.prefs.get('accent'),'purple');
  await a.d.refresh();assert.equal(a.d.current,undefined);
});

test('the week and the parked place',()=>{
  const day=(date,driven)=>({date,driven,assisted:driven/2,minutes:30,trips:1}),v=weekView([day('2026-12-21',40),day('2026-12-22',0),day('2026-12-23',80)],[],true,new Date(2026,11,23));
  assert.deepEqual(v.bars.map(b=>[b.height,b.assisted,b.today]),[[50,50,false],[0,0,false],[100,50,true]]);assert.equal(v.facts[0][1],'120 公里');assert.equal(v.facts[1][1],'1 時 30 分');
  assert.doesNotThrow(()=>weekView(undefined,undefined));
  assert.match(mapsLink({latitude:25.1,longitude:121.5}),/^https:\/\/www\.google\.com\/maps\/dir\/.*destination=25\.1,121\.5$/);
  const at=new Date(2026,11,26,8,5).getTime();assert.equal(parkedText({time:at/1000},at),'今天 08:05');assert.equal(parkedText({time:0}),'時間不明');
});

test('every word of the page is known in all languages',()=>{
  assert.equal(pickLanguage('auto',['zh-HK','en']),'zh-tw');assert.equal(pickLanguage('auto',['zh-CN']),'zh');assert.equal(pickLanguage('auto',['fr','en-GB']),'en');assert.equal(pickLanguage('ko',['en']),'ko');
  const han=/[㐀-鿿]/,html=['cab','navigator'].map(n=>readFileSync(new URL(`../${n}.html`,import.meta.url),'utf8')).join('').replaceAll(/<title>.*?<\/title>/g,''),missing=new Set();
  for(const [,text] of html.matchAll(/>([^<]+)</g))if(han.test(text)&&!KNOWN.has(text.trim())&&!['繁體中文','简体中文'].includes(text.trim()))missing.add(text.trim());
  // Texts written by the scripts
  const own=/(?:write\(\$\('\w+'\),|say\(|el\('\w+',|button\(|key\(|toggle\(tr\(|tr\()'([^']+)'/g;
  for(const url of ['../src/entries/cab.js','../src/entries/navigator.js',...readdirSync(new URL('../src/features/cab/',import.meta.url)).filter(n=>n!=='i18n.js').map(n=>'../src/features/cab/'+n)])
    for(const [,text] of readFileSync(new URL(url,import.meta.url),'utf8').matchAll(own))if(han.test(text)&&!KNOWN.has(text)&&translate(text,'en')===text)missing.add(text);
  for(const name of Object.values(CARD_NAMES))if(!KNOWN.has(name))missing.add(name);
  assert.deepEqual([...missing],[]);
  for(const lang of LANGUAGES)for(const text of KNOWN)assert.ok(translate(text,lang),lang+' '+text);
  assert.equal(translate('右轉　忠孝東路','en'),'Turn right　忠孝東路');assert.equal(translate('18 分','en'),'18 min');assert.equal(translate('系統無法繼續控制','en'),'系統無法繼續控制');
});
