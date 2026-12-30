// What the music app of the phone or box plays. The Android app tells it from 0.9.2 on, a browser cannot know.
export const appTellsMusic=agent=>/ CarrotCockpitMusic\/\d/.test(agent||'');
export const musicLink=(what,to)=>'carrotassist://app/music?'+new URLSearchParams(to===undefined?{do:what}:{do:what,to:String(Math.max(0,Math.round(to)))});
const text=v=>typeof v==='string'?v.slice(0,160):'',ms=v=>Number.isFinite(v)&&v>=0&&v<864e5?v:0;
/** {access, here, title, artist, app, playing, length, at, next, prev, seek, picture, since} or null */
export function readMusic(value,now=0){
  if(!value||typeof value!=='object'||typeof value.access!=='boolean')return null;
  return {access:value.access,here:value.here===true,title:text(value.title),artist:text(value.artist),app:text(value.app),playing:value.playing===true,length:ms(value.length),at:ms(value.at),
    next:value.next===true,prev:value.prev===true,seek:value.seek===true,picture:/^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(value.picture)&&value.picture.length<4e5?value.picture:'',since:now};
}
export const placeNow=(m,now)=>Math.min(m.length||Infinity,m.at+(m.playing?Math.max(0,now-m.since):0));
export const clock=ms=>{const s=Math.floor(ms/1000);return Math.floor(s/60)+':'+String(s%60).padStart(2,'0');};
const SHAPES={prev:'M18 5v14L8 12zM6 5v14',next:'M6 5v14l10-7zM18 5v14',play:'M8 5v14l11-7z',pause:'M9 5v14M15 5v14'};

/** The part of the music page above the local files. ask(link) goes to the app. */
export function createNowPlaying(root,{ask,write,tr,now=()=>performance.now()}){
  const doc=root.ownerDocument,el=(tag,name)=>{const n=doc.createElement(tag);n.className=name;return n;};
  const picture=el('img','now-picture'),title=el('b','now-title'),artist=el('span','now-artist'),app=el('small','now-app'),words=el('div','now-words');picture.alt='';
  words.append(app,title,artist);
  const key=(name,label)=>{const b=el('button','now-key'),NS='http://www.w3.org/2000/svg',svg=doc.createElementNS(NS,'svg'),path=doc.createElementNS(NS,'path');b.type='button';b.dataset.now=name;
    svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');path.setAttribute('d',SHAPES[name]);svg.append(path);b.append(svg);b.setAttribute('aria-label',tr(label));return b;};
  const prev=key('prev','上一首'),play=key('play','播放'),next=key('next','下一首'),keys=el('div','now-keys');keys.append(prev,play,next);
  const bar=el('input','now-bar'),gone=el('small',''),whole=el('small',''),time=el('div','now-time');bar.type='range';bar.min='0';bar.step='1000';bar.setAttribute('aria-label',tr('播放進度'));time.append(gone,bar,whole);
  const row=el('div','now-row');row.append(picture,words,keys);
  const hint=el('p','now-hint'),allow=el('button','now-allow');allow.type='button';
  root.append(row,time,hint,allow);
  let music=null,held=false;
  const press=(what,to)=>ask(musicLink(what,to));
  prev.onclick=()=>press('prev');next.onclick=()=>press('next');play.onclick=()=>press(music?.playing?'pause':'play');allow.onclick=()=>press('access');
  bar.oninput=()=>{held=true;gone.textContent=clock(Number(bar.value));};bar.onchange=()=>{held=false;press('seek',Number(bar.value));};
  return {
    get music(){return music;},
    set(value){music=readMusic(value,now());held=false;this.draw();},
    draw(){
      const m=music,playing=!!m?.access&&!!(m.title||m.artist);
      row.hidden=!playing;time.hidden=!playing||!m.length;allow.hidden=!m||m.access||!m.here;hint.hidden=playing;
      if(!playing){write(hint,!m?'正在讀取播放資訊…':m.access?'目前沒有音樂在播放。先在音樂 APP 播放，這裡就會顯示。'
        :m.here?'要顯示 Spotify、YouTube Music、KKBOX 等 APP 正在播的歌，請允許座艙的「通知存取權」。Android 規定要有它才能讀取播放資訊，座艙不會讀取通知內容。如果開關不能按，請到 APP 資訊右上角選「允許受限制的設定」。'
        :'請先在手機的座艙 APP 音樂頁允許讀取播放資訊。');write(allow,'前往允許');return;}
      if(title.textContent!==m.title)title.textContent=m.title;if(artist.textContent!==m.artist)artist.textContent=m.artist;if(app.textContent!==m.app)app.textContent=m.app;
      picture.hidden=!m.picture;if(m.picture&&picture.src!==m.picture)picture.src=m.picture;
      prev.disabled=!m.prev;next.disabled=!m.next;bar.disabled=!m.seek;
      const shape=m.playing?'pause':'play';if(play.dataset.now!==shape){play.dataset.now=shape;play.querySelector('path').setAttribute('d',SHAPES[shape]);play.setAttribute('aria-label',tr(m.playing?'暫停':'播放'));}
      if(m.length&&!held){const at=placeNow(m,now());bar.max=String(m.length);bar.value=String(at);gone.textContent=clock(at);whole.textContent=clock(m.length);}
    },
  };
}
