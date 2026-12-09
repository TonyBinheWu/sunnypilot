const audioExtension = /\.(aac|aif|aiff|flac|m4a|mp3|oga|ogg|opus|wav|weba)$/i;

export function audioPlaylist(files) {
  return Array.from(files || []).filter(file => file.type?.startsWith('audio/') ||
    (!file.type && audioExtension.test(file.name))).slice(0,32);
}

export function createLocalMedia(root) {
  const doc=root.ownerDocument, win=doc.defaultView;
  root.innerHTML = `<div class="media-file-row"><strong class="media-title">本機音樂</strong>
    <label class="media-file"><span>選取音樂</span><input type="file" accept="audio/*" multiple id="cockpitAudioFiles" aria-label="選取本機音樂"></label></div>
    <div class="media-playback"><button type="button" data-track="prev" aria-label="上一首" disabled>❮</button>
    <button type="button" data-track="play" aria-label="播放" disabled>播放</button>
    <button type="button" data-track="next" aria-label="下一首" disabled>❯</button></div>
    <input class="media-time" type="range" min="0" max="1" step="0.1" value="0" aria-label="播放進度" disabled>
    <small class="media-message" role="status"></small><audio preload="metadata"></audio>`;
  const audio=root.querySelector('audio'), input=root.querySelector('input[type=file]');
  const title=root.querySelector('.media-title'), status=root.querySelector('.media-message');
  const scrub=root.querySelector('.media-time'), play=root.querySelector('[data-track=play]');
  const prev=root.querySelector('[data-track=prev]'), next=root.querySelector('[data-track=next]');
  let playlist=[], index=0, url=null;
  function sync() {
    prev.disabled=index===0;
    next.disabled=index>=playlist.length-1;
    play.disabled=!url;
    play.textContent=audio.paused?'播放':'暫停';
    play.setAttribute('aria-label',play.textContent);
    scrub.disabled=!Number.isFinite(audio.duration)||audio.duration<=0;
    scrub.max=scrub.disabled?'1':String(audio.duration);
    scrub.value=scrub.disabled?'0':String(audio.currentTime);
  }
  async function start() {
    const requested=url;
    try {await audio.play();}
    catch {
      if (requested===url) status.textContent='無法開始播放，請確認音訊格式或再次按播放。';
    }
  }
  function unload() {
    if (!url) return;
    audio.pause(); audio.removeAttribute('src'); audio.load();
    win.URL.revokeObjectURL(url); url=null;
  }
  function load(position,autoplay) {
    if (!playlist[position]) return;
    unload(); index=position;
    const file=playlist[position];
    url=win.URL.createObjectURL(file);
    audio.src=url;
    title.textContent=file.name;
    title.title=file.name;
    status.textContent=`${position+1} / ${playlist.length}`;
    sync();
    if (autoplay) void start();
  }
  input.addEventListener('click', e => {
    if (e.isTrusted) input.dataset.pickAt=String(win.performance.now());
  });
  input.addEventListener('change', () => {
    if (!input.files?.length) return;
    const files=audioPlaylist(input.files);
    input.value='';
    if (!files.length) {status.textContent='請選取可播放的音訊檔。';return;}
    playlist=files;
    load(0,true);
  });
  play.onclick=()=>{if (audio.paused) void start(); else audio.pause();};
  prev.onclick=()=>load(index-1,true);
  next.onclick=()=>load(index+1,true);
  scrub.oninput=()=>{if (!scrub.disabled) audio.currentTime=Number(scrub.value);};
  for (const event of ['timeupdate','durationchange','play','pause','loadedmetadata']) audio.addEventListener(event,sync);
  audio.addEventListener('error',()=>{if (url) status.textContent='此音訊無法播放。';});
  audio.addEventListener('ended',()=>{if (index+1<playlist.length) load(index+1,true); else sync();});
  return {dispose(){
    unload();playlist=[];index=0;title.textContent='本機音樂';title.removeAttribute('title');status.textContent='';sync();
  }};
}
