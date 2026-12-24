"""Loudness-matched (optionally blind) A/B listening packs with an instant-switch player."""
from __future__ import annotations

import base64
import json
import os
import random
import string

from . import audio_io, dsp

PLAYER = r"""<!doctype html>
<html><head><meta charset="utf-8"><title>Loudness-matched A/B</title>
<style>
body{font:16px -apple-system,system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 20px;color:#111}
button{font:inherit;padding:14px 22px;margin:4px;border:2px solid #999;border-radius:10px;background:#fff;cursor:pointer}
button.on{border-color:#0a63d8;background:#e6f0ff;font-weight:600}
input[type=range]{width:100%;margin:18px 0}
small,#key{color:#555} #key{white-space:pre;font-family:ui-monospace,monospace;margin-top:14px}
textarea{width:100%;height:90px;font:inherit;margin-top:10px}
</style></head><body>
<h2>Loudness-matched A/B</h2>
<p><small>All versions play in sync at the same loudness (__LUFS__ LUFS), so louder cannot win by being louder.
Keys: <b>1-9</b> switch, <b>space</b> play/pause, <b>left/right</b> seek 5 s.</small></p>
<div id="btns"></div>
<input id="pos" type="range" min="0" max="1000" value="0">
<button id="play">Play</button> <span id="time"></span>
<textarea id="notes" placeholder="Listening notes (which do you prefer, and why?)"></textarea>
<div><button id="reveal">Reveal which is which</button></div><div id="key"></div>
<script>
const files=__FILES__, key=__KEY__;
const els=files.map(f=>{const a=new Audio(f.file);a.preload="auto";a.muted=true;return a});
let cur=0;const btns=document.getElementById("btns"),pos=document.getElementById("pos");
files.forEach((f,i)=>{const b=document.createElement("button");b.textContent=(i+1)+" · "+f.label;b.onclick=()=>pick(i);btns.appendChild(b)});
function pick(i){const t=els[cur].currentTime;cur=i;els.forEach((a,j)=>{if(Math.abs(a.currentTime-t)>0.03)a.currentTime=t;a.muted=j!==i});
 [...btns.children].forEach((b,j)=>b.classList.toggle("on",j===i))}
function toggle(){const p=els[cur].paused;const t=els[cur].currentTime;els.forEach(a=>{a.currentTime=t;p?a.play():a.pause()});
 document.getElementById("play").textContent=p?"Pause":"Play"}
function seek(t){els.forEach(a=>a.currentTime=Math.max(0,t))}
document.getElementById("play").onclick=toggle;
pos.oninput=()=>seek(pos.value/1000*els[cur].duration);
setInterval(()=>{const a=els[cur];if(a.duration){pos.value=a.currentTime/a.duration*1000;
 document.getElementById("time").textContent=a.currentTime.toFixed(1)+" / "+a.duration.toFixed(1)+" s"}},200);
document.addEventListener("keydown",e=>{if(e.target.tagName==="TEXTAREA")return;
 if(e.code==="Space"){e.preventDefault();toggle()}
 else if(e.key>="1"&&e.key<=String(files.length))pick(+e.key-1)
 else if(e.key==="ArrowRight")seek(els[cur].currentTime+5)
 else if(e.key==="ArrowLeft")seek(els[cur].currentTime-5)});
document.getElementById("reveal").onclick=()=>{document.getElementById("key").textContent=atob(key)};
pick(0);
</script></body></html>
"""


def make_ab(paths: list[str], out_dir: str, blind: bool = False, start: float = 0.0,
            duration: float | None = None, seed: int | None = None) -> dict:
    """Write copies of every file attenuated to the quietest one's loudness."""
    os.makedirs(out_dir, exist_ok=True)
    items = []
    for p in paths:
        x, sr, _ = audio_io.load(p)
        a = int(start * sr)
        b = len(x) if duration is None else min(len(x), a + int(duration * sr))
        x = x[a:b]
        items.append({"src": p, "x": x, "sr": sr, "lufs": dsp.integrated_lufs(x, sr)})
    target = min(i["lufs"] for i in items)
    order = list(range(len(items)))
    if blind:
        random.Random(seed).shuffle(order)
    files, key = [], {}
    for n, idx in enumerate(order):
        it = items[idx]
        label = string.ascii_uppercase[n] if blind else os.path.splitext(os.path.basename(it["src"]))[0]
        fname = f"{string.ascii_uppercase[n]}.wav" if blind else f"{n + 1}_{label}.wav"
        audio_io.save(os.path.join(out_dir, fname), it["x"] * dsp.lin(target - it["lufs"]), it["sr"], 24)
        files.append({"file": fname, "label": label})
        key[label] = {"source": it["src"], "original_lufs": round(it["lufs"], 2),
                      "gain_applied_db": round(target - it["lufs"], 2)}
    key_text = "\n".join(f"{k}: {os.path.basename(v['source'])}  (was {v['original_lufs']} LUFS, {v['gain_applied_db']:+.1f} dB)"
                         for k, v in key.items())
    html = (PLAYER.replace("__FILES__", json.dumps(files))
            .replace("__KEY__", json.dumps(base64.b64encode(key_text.encode()).decode()))
            .replace("__LUFS__", f"{target:.1f}"))
    with open(os.path.join(out_dir, "index.html"), "w") as f:
        f.write(html)
    with open(os.path.join(out_dir, "key.json"), "w") as f:
        json.dump({"matched_lufs": round(target, 2), "blind": blind, "key": key}, f, indent=2)
    return {"dir": out_dir, "matched_lufs": round(target, 2), "files": files, "player": os.path.join(out_dir, "index.html")}
