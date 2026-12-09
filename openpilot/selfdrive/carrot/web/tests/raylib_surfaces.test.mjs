import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {existsSync} from 'node:fs';
import {mkdtemp, readFile, rm} from 'node:fs/promises';
import http from 'node:http';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import test from 'node:test';

const chrome = [process.env.CHROME_BIN, '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  join(process.env.ProgramFiles || '', 'Google/Chrome/Application/chrome.exe'),
  join(process.env['ProgramFiles(x86)'] || '', 'Microsoft/Edge/Application/msedge.exe')].find(p => p && existsSync(p));
const web = new URL('../', import.meta.url);
const entries = ['index','cockpit','navigation','task-manager','driver-preference','lane-mapping','intersection','remote-screen'];

test('application entry points load raylib surfaces once', async () => {
  for (const entry of entries) {
    const html = await readFile(new URL(entry+'.html', web), 'utf8');
    assert.equal(html.split('src="/js/shared/raylib_surfaces.mjs"').length, 2, entry);
  }
});

async function probe(blocked) {
  const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
  const wait = async fn => {
    for (let i=0;i<200;i++) {if (fn()) return; await delay(25);}
    throw Error('Timed out waiting for rendered surface');
  };
  const button = document.querySelector('button'), status = document.querySelector('output');
  const image = () => getComputedStyle(button).borderImageSource;
  const center = async () => {
    const img = new Image();
    img.src = image().slice(5,-2);
    await img.decode();
    const ctx = document.createElement('canvas').getContext('2d');
    ctx.drawImage(img, 0, 0);
    return [...ctx.getImageData(48,48,1,1).data];
  };
  if (blocked) {
    await wait(() => performance.getEntriesByType('resource').some(r => r.name.endsWith('tiles.wasm')));
    await delay(100);
    button.click();
    return {paint:image(), clicks:status.value};
  }
  await wait(() => image().startsWith('url('));
  const normal = await center();
  button.classList.add('danger');
  await wait(() => image().startsWith('url(') && !button.matches(':focus-visible') && button.dataset.raylibTile != null);
  // The old tile may still be bound until MutationObserver runs.
  await new Promise(requestAnimationFrame);
  await wait(() => image().startsWith('url('));
  const danger = await center();
  button.disabled = true;
  const disabled = image();
  button.disabled = false;
  button.click();
  window.dispatchEvent(new PageTransitionEvent('pagehide'));
  const hidden = image();
  window.dispatchEvent(new PageTransitionEvent('pageshow'));
  await wait(() => image().startsWith('url('));
  return {normal,danger,disabled,hidden,clicks:status.value, wasm:performance.getEntriesByType('resource').filter(r => r.name.endsWith('tiles.wasm')).length};
}

for (const blocked of [false,true]) {
  test(blocked ? 'native controls survive an unavailable WASM file' : 'real browser paints the raylib tile and preserves state, clicks and re-entry', {skip:!chrome}, async () => {
    const dir = await mkdtemp(join(tmpdir(), 'carrot-raylib-web-'));
    let resolve, reject;
    const observed = new Promise((ok,failed) => {resolve=ok;reject=failed;});
    const server = http.createServer(async (req,res) => {
      if (req.url==='/result') {
        let body='';for await (const part of req) body+=part;
        res.end();resolve(JSON.parse(body));return;
      }
      if (req.url==='/') {
        res.setHeader('Content-Type','text/html');
        res.end('<!doctype html><style>button{background:#23673a;border-radius:99px;min-height:40px;min-width:90px}.danger{background:#b53222}'+
          '.carrot-manager #pageTools .directory-grid > .btn{border:1px solid #345!important}</style>'+
          '<body class="carrot-manager"><section id="pageTools"><div class="directory-grid"><button class="btn" onclick="document.querySelector(\'output\').value=\'pressed\'">Apply</button></div></section><output></output>'+
          '<script type="module" src="/js/shared/raylib_surfaces.mjs"></script><script type="module">try{const data=await ('+probe.toString()+')('+blocked+
          ');await fetch("/result",{method:"POST",body:JSON.stringify(data)});}catch(e){await fetch("/result",{method:"POST",body:JSON.stringify({error:e.message})})}</script>');
        return;
      }
      const assets=['/js/shared/raylib_surfaces.mjs','/js/shared/raylib_web.mjs','/vendor/raylib/tiles.wasm'];
      if (!assets.includes(req.url) || (blocked && req.url.endsWith('.wasm'))) {res.writeHead(404).end();return;}
      res.setHeader('Content-Type',req.url.endsWith('.wasm')?'application/wasm':'text/javascript');
      res.end(await readFile(new URL(req.url.slice(1), web)));
    });
    let child,timer,closed;
    try {
      server.listen(0,'127.0.0.1');await once(server,'listening');
      child=spawn(chrome,['--headless','--disable-extensions','--disable-gpu','--disable-dev-shm-usage','--no-first-run','--no-sandbox',
        '--user-data-dir='+dir,'http://127.0.0.1:'+server.address().port+'/'],{stdio:'ignore',windowsHide:true});
      closed=once(child,'close');child.once('error',reject);
      timer=setTimeout(()=>reject(Error('Chromium did not finish')),20000);
      const result=await observed;
      if (blocked) assert.deepEqual(result,{paint:'none',clicks:'pressed'});
      else assert.deepEqual(result,{normal:[35,103,58,255],danger:[181,50,34,255],disabled:'none',hidden:'none',clicks:'pressed',wasm:1});
    } finally {
      clearTimeout(timer);
      if (child) {child.kill();await closed;}
      server.closeAllConnections();await new Promise(done=>server.close(done));
      await rm(dir,{recursive:true,force:true,maxRetries:4,retryDelay:150});
    }
  });
}
