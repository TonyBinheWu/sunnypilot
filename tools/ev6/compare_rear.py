"""Offline only. python compare_rear.py EV6_verify9.csv compare.html"""
import csv
import json
import sys
from pathlib import Path


def export(source, target):
  frames = {}
  with open(source, newline="") as stream:
    for row in csv.DictReader(stream):
      t = int(row["snapshot_ns"])
      points = frames.setdefault(t, [])
      if row["shown"] == "1" and row["check"] == "ok" and 0 <= t - int(row["can_ns"]) < 250_000_000:
        points.append([int(row["id"], 16), float(row["x_est"]), float(row["y_est"])])
  data = [[round(t / 1e9, 3), frames[t]] for t in sorted(frames)]
  if not data:
    raise ValueError("Empty capture")
  Path(target).write_text(PAGE.replace("__DATA__", json.dumps(data, allow_nan=False)), encoding="utf8")


PAGE = """<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>EV6 左右後方回放</title>
<style>
body{background:#10141b;color:#edf3fe;font:16px system-ui;margin:4vw auto;padding:0 12px;max-width:800px}
section{display:flex;gap:8px}article{flex:1;min-width:0;background:#192332;border-radius:16px;text-align:center;padding:12px 0}
svg,input{width:100%}button{background:#32455b;color:white;font:inherit;border:0;border-radius:9px;padding:9px;margin:3px}
small,p{color:#b2c3d8}b{color:#70ddcf}pre{font-size:14px;line-height:1.6}
</style>
<small>EV6　/　離線實驗　·　非原廠儀表</small><h2>左右後方距離假設比對</h2>
<section><article>目前 UI · X 縱向<div id="a"></div></article><article>替代假設 · Y 縱向<div id="b"></div></article></section>
<p>紫色為左組，紅色為右組。左右依 CAN ID 分組，橫向位置固定。每個點代表一筆候選訊號，未確認為車輛。</p>
<b id="stamp"></b><input type="range" id="bar" min="0" aria-label="時間">
<button id="play">播放</button><button id="prev">上一筆</button><button id="next">下一筆</button><button id="example">0x28D 範例</button>
<pre id="rows"></pre>
<script>
const data=__DATA__, el=id=>document.getElementById(id), slider=el('bar');
slider.max=data.length-1;
const example=data.findIndex(([,p])=>p.length===1&&p[0][0]===653&&p[0][1]===10.4&&p[0][2]===4.8);
let timer;
function render(i){
 slider.value=i;
 const [t,points]=data[+slider.value];
 el('stamp').textContent='單調時鐘 '+t.toFixed(3)+' s　/　'+points.length+' 筆';
 for(const [key,k] of [['a',1],['b',2]]){
 let svg='<svg viewBox="0 0 260 285"><rect x="119" y="10" width="22" height="35" rx="6" fill="white"/><rect x="122" y="17" width="16" height="8" rx="3" fill="#33475a"/>';
 for(let d=0;d<=60;d+=10)svg+='<text x="5" y="'+(50+3.6*d)+'" fill="#a3b5c7" font-size="11">'+d+' m</text>';
 for(const p of points){
 const left=p[0]<640;
 svg+='<circle cx="'+(left?74:186)+'" cy="'+(46+3.6*Math.abs(p[k]))+'" r="5" fill="'+(left?'#ce91ff':'#ff627e')+'"/>';
 }
 el(key).innerHTML=svg+'</svg>';
 }
 el('rows').textContent='CAN ID      X       Y'+String.fromCharCode(10)+points.map(([id,x,y])=>'0x'+id.toString(16).toUpperCase()+'   '+x.toFixed(2).padStart(6)+'  '+y.toFixed(2).padStart(6)).join(String.fromCharCode(10));
}
function stop(){clearTimeout(timer);timer=null;el('play').textContent='播放'}
function step(){const i=+slider.value;if(i>=data.length-1)return stop();timer=setTimeout(()=>{render(i+1);step()},1000*(data[i+1][0]-data[i][0]))}
el('play').onclick=()=>{if(timer)return stop();if(+slider.value===data.length-1)render(0);el('play').textContent='暫停';step()};
slider.oninput=()=>{stop();render(+slider.value)};
for(const [key,n] of [['prev',-1],['next',1]])el(key).onclick=()=>{stop();render(+slider.value+n)};
el('example').disabled=example<0;
el('example').onclick=()=>{stop();render(example)};
render(Math.max(example,0));
</script></html>"""

if __name__ == "__main__":
  export(*sys.argv[1:])
