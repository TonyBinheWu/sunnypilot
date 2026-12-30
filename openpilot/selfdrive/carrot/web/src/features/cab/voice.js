// Spoken turns with the voices of this phone or box. Display and sound only, the car is not controlled.
import {turnKind} from './route.js';
const LOCALE={'zh-tw':'zh-TW',zh:'zh-CN',en:'en-US',ko:'ko-KR'};
const WORDS={
  'zh-tw':{left:'左轉',right:'右轉','slight-left':'靠左行駛','slight-right':'靠右行駛','sharp-left':'左急轉','sharp-right':'右急轉',uturn:'迴轉',round:'進入圓環',end:'抵達目的地',m:'公尺',km:'公里',ft:'英尺',mi:'英里',say:(d,w,r)=>d+w+(r?'，進入'+r:''),far:d=>'前方'+d+'，',now:''},
  zh:{left:'左转',right:'右转','slight-left':'靠左行驶','slight-right':'靠右行驶','sharp-left':'左急转','sharp-right':'右急转',uturn:'掉头',round:'进入环岛',end:'到达目的地',m:'米',km:'公里',ft:'英尺',mi:'英里',say:(d,w,r)=>d+w+(r?'，进入'+r:''),far:d=>'前方'+d+'，',now:''},
  en:{left:'turn left',right:'turn right','slight-left':'keep left','slight-right':'keep right','sharp-left':'turn sharp left','sharp-right':'turn sharp right',uturn:'make a U-turn',round:'enter the roundabout',end:'you will arrive at your destination',m:' metres',km:' kilometres',ft:' feet',mi:' miles',say:(d,w,r)=>d+w+(r?' onto '+r:''),far:d=>'In '+d+', ',now:'Now '},
  ko:{left:'좌회전입니다',right:'우회전입니다','slight-left':'왼쪽 방향입니다','slight-right':'오른쪽 방향입니다','sharp-left':'급좌회전입니다','sharp-right':'급우회전입니다',uturn:'유턴입니다',round:'회전교차로입니다',end:'목적지에 도착합니다',m:' 미터',km:' 킬로미터',ft:' 피트',mi:' 마일',say:(d,w,r)=>d+w,far:d=>d+' 앞 ',now:'잠시 후 '}};
/** 0 nothing yet, 1 early, 2 soon, 3 now. By time, so that it is early enough on a highway too. */
export function stage(distance,speed){
  if(!Number.isFinite(distance)||distance<0)return 0;
  const v=Math.max(5,Number.isFinite(speed)?speed:0);
  return distance<=Math.max(25,v*3)?3:distance<=Math.max(90,v*11)?2:distance<=Math.max(300,v*32)?1:0;
}
function spokenDistance(metres,w,metric){
  if(!metric){const feet=metres*3.28084;return feet<1000?Math.max(50,Math.round(feet/50)*50)+w.ft:(Math.round(metres/160.9344)/10)+w.mi;}
  return metres<950?Math.max(10,Math.round(metres/(metres<200?10:50))*(metres<200?10:50))+w.m:(Math.round(metres/100)/10)+w.km;
}
export function sentence(step,level,lang='zh-tw',metric=true){
  const w=WORDS[lang]||WORDS.en,kind=turnKind(step);if(!w[kind])return '';
  return w.say(level===3?w.now:w.far(spokenDistance(step.distance,w,metric)),w[kind],kind==='end'?'':String(step.text||'').split(/[\/;,]/)[0].trim().slice(0,40)).trim();
}
/** The page inside the Android app has no voice of its own. From 0.9.2 the app speaks and listens for it. */
export const appSpeaks=agent=>/ CarrotCockpitVoice\/\d/.test(agent||''),appListens=agent=>/ CarrotCockpitListen\/\d/.test(agent||'');
export const sayLink=(text,lang)=>'carrotassist://app/say?'+new URLSearchParams({lang,text:String(text).slice(0,160)});
export const hushLink='carrotassist://app/say?text=';
export const listenLink=lang=>'carrotassist://app/listen?'+new URLSearchParams({lang:LOCALE[lang]||lang||'zh-TW'});
/** Asks the app, one after the other: a second address right behind the first would cancel it. */
export function createAppLink(target,gap=150){
  const queue=[];let busy=false;
  const step=()=>{const link=queue.shift();if(!link){busy=false;return;}busy=true;target.location.href=link;setTimeout(step,gap);};
  return link=>{queue.push(link);if(!busy)step();};
}
const STOPS={'zh-tw':[n=>'即將抵達中途點，'+n,(n,g)=>'已抵達中途點，'+n+'。接著前往'+g],zh:[n=>'即将到达途经点，'+n,(n,g)=>'已到达途经点，'+n+'。接着前往'+g],
  en:[n=>'You are close to your stop, '+n,(n,g)=>'You reached your stop, '+n+'. Next is '+g],ko:[n=>'곧 경유지에 도착합니다. '+n,(n,g)=>'경유지에 도착했습니다. '+n+'. 다음은 '+g]};
const near=(a,b)=>a&&b?Math.hypot((a.lat-b.latitude)*111195,(a.lng-b.longitude)*111195*Math.cos(a.lat*Math.PI/180)):Infinity;
const short=(name,fallback)=>String(name||'').split('，')[0].slice(0,30)||fallback;
/** What to say about the stops of a drive: once when the next one is near, once when navd has crossed it off. */
export function createStopCalls(distance=300){
  let known=null,told='';
  const key=s=>s?s.latitude.toFixed(5)+','+s.longitude.toFixed(5):'';
  return {update({stops,goal,active,position,lang='zh-tw'}){
    if(!Array.isArray(stops)){known=null;told='';return '';}
    const w=STOPS[lang]||STOPS.en,before=known,here=lang==='en'?'destination':lang==='ko'?'목적지':'目的地';known=stops;
    // Crossed off at the front, everything else unchanged, while we were there. Removed by hand far away is not reached.
    if(before?.length===stops.length+1&&stops.every((s,i)=>key(s)===key(before[i+1]))&&near(position,before[0])<800){told='';return w[1](short(before[0].place_name,''),short(stops[0]?.place_name||goal,here));}
    const next=stops[0];if(!next||!active||told===key(next)||near(position,next)>distance)return '';
    told=key(next);return w[0](short(next.place_name,''));
  }};
}
export function createVoice(target,tell=link=>{target.location.href=link;}){
  let turn='',said=0,last=Infinity,until=0;
  const byApp=()=>appSpeaks(target.navigator?.userAgent),clock=()=>target.performance?.now?.()??Date.now();
  function hush(){if(byApp()){if(until>clock())tell(hushLink);until=0;}else engine()?.cancel();}
  const engine=()=>target.speechSynthesis&&typeof target.SpeechSynthesisUtterance==='function'?target.speechSynthesis:null;
  function speak(text,lang){
    if(byApp()){if(!text)return false;until=clock()+1200+text.length*(/^(zh|ko)/.test(lang)?230:75);tell(sayLink(text,LOCALE[lang]||lang));return true;}
    const e=engine();if(!e||!text)return false;
    const u=new target.SpeechSynthesisUtterance(text);u.lang=LOCALE[lang]||lang;
    const own=(e.getVoices?.()||[]).find(v=>v.lang?.replace('_','-').toLowerCase().startsWith(u.lang.slice(0,2).toLowerCase())&&(u.lang.length<5||v.lang.replace('_','-').toLowerCase()===u.lang.toLowerCase()));
    if(own)u.voice=own;
    e.cancel();e.speak(u);return true;
  }
  return {speak,get available(){return byApp()||!!engine();},get speaking(){return byApp()?clock()<until:engine()?.speaking===true;},
    stop(){turn='';said=0;last=Infinity;hush();},
    /** Says each part of a turn once. quiet: a warning of the device is on, nothing may talk over it. */
    update(step,{speed,lang,metric,route,quiet=false}){
      if(!step||!Number.isFinite(step.distance)){turn='';said=0;last=Infinity;return '';}
      const id=[route,step.type,step.modifier,step.text].join('|');
      if(id!==turn||step.distance>last+150){turn=id;said=0;}
      last=step.distance;
      const level=stage(step.distance,speed);if(level<=said)return '';
      if(quiet){hush();return '';}
      said=level;const text=sentence(step,level,lang,metric);speak(text,lang);return text;
    }};
}
