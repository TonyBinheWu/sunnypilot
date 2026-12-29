import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {hasAppSettings,settingsLink,pressChoice,addSwitches} from '../src/features/cab/app_settings.js';

test('only an app with settings screens takes the settings away from the page',()=>{
  assert.equal(hasAppSettings('Mozilla/5.0 CarrotWebAndroid/0.1 CarrotAssistPhone/1 CarrotCockpitSettings/1'),true);
  assert.equal(hasAppSettings('Mozilla/5.0 CarrotWebAndroid/0.1 CarrotAssistPhone/1'),false);assert.equal(hasAppSettings(undefined),false);
  assert.equal(settingsLink(true),'carrotassist://app/settings?night=1');
});
test('the app and the page agree on the mark, the link and the calls',()=>{
  const java=n=>readFileSync(new URL('../../../../../tools/carrot_android/'+n,import.meta.url),'utf8'),src='src/me/shind0/carrotweb/',entry=readFileSync(new URL('../src/entries/cab.js',import.meta.url),'utf8');
  assert.ok(java(src+'CockpitLayout.java').includes('" CarrotCockpitSettings/1"'));
  for(const host of [src+'MainActivity.java','src-car/me/shind0/carrotweb/CockpitCarView.java']){assert.ok(java(host).includes('CockpitLayout.SETTINGS'));assert.ok(java(host).includes('"/settings"'));}
  const home=java(src+'SettingsHome.java');
  for(const call of ['choices','choose','show','updateAllowed']){assert.ok(home.includes('CarrotCockpit')&&home.includes('.'+call),call);assert.match(entry,new RegExp(`\\b${call}[(:]`));}
  for(const [,view] of home.matchAll(/page\("(\w+)"\)/g))assert.match(entry,new RegExp(`\\b${view}:\\(\\)=>`),view);
});
const key=(value,on)=>{const a={'aria-pressed':String(on)};return {dataset:{value},disabled:false,getAttribute:k=>a[k],setAttribute(k,v){a[k]=v;},clicks:0,click(){this.clicks++;}};};
test('a switch presses the button of the other state and follows it',()=>{
  const on=key('on',true),off=key('off',false),marks=[];
  const group={id:'alerts',getAttribute:()=>'x',classList:{add(){}},append:n=>marks.push(n),querySelectorAll:()=>[on,off]},other={id:'edge',querySelectorAll:()=>[key('0',true),key('2',false)]};
  const make=()=>{const a={};return {setAttribute(k,v){a[k]=v;},a};};
  const show=addSwitches({createElement:make},{querySelectorAll:()=>[group,other]});
  assert.equal(marks.length,1);assert.equal(marks[0].a['aria-checked'],'true');
  marks[0].onclick();assert.equal(off.clicks,1);on.setAttribute('aria-pressed','false');show();assert.equal(marks[0].a['aria-checked'],'false');marks[0].onclick();assert.equal(on.clicks,1);
});
test('a choice from the app presses the button of the page, unless it is locked',()=>{
  const a=key('2',false),b=key('4',false);for(const k of [a,b])k.closest=()=>({id:'edge'});b.disabled=true;
  const page={querySelectorAll:()=>[a,b]};
  assert.equal(pressChoice(page,'edge','2'),true);assert.equal(a.clicks,1);assert.equal(pressChoice(page,'edge','4'),false);assert.equal(pressChoice(page,'text','2'),false);
});
