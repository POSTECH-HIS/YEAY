"""'My Interest Universe': a 3D map of a participant's interests.

Each of the five top categories is a spiral galaxy with a sun at its core; each
interest is a planet orbiting that sun, stronger interests (more viewing days)
on inner orbits and drawn larger. Cultural Affinities roll-ups ('K-pop') wear a
ring and send light links to the interests they group in other galaxies.
On first view, galaxies ignite one by one, planets are born from their sun
(strongest first), then the links light up. The camera slowly circles; drag to
turn it, click a planet for its description and evidence, or a galaxy to fly to it.

Self-contained HTML (vanilla JS + canvas 2D with a hand-rolled perspective
projection, no CDN) for st.components.v1.html, so it works offline on the lab
laptop. Text from the watch history reaches the page only as canvas text or
textContent, never innerHTML.
"""
from __future__ import annotations

import json

from yeay_profiler.inference.schema import TOP_CATEGORIES, TOP_CATEGORY_KO, Interest

COLORS = {
    "Hobbies & Activities": "#ffb35c",
    "Entertainment & Media": "#6f9bff",
    "Learning Interests": "#5fe0a0",
    "Cultural Affinities": "#c58bff",
    "Lifestyle": "#ff8fb8",
}


def universe_data(interests: list[Interest], decisions: dict[str, str] | None = None) -> dict:
    decisions = decisions or {}
    return {
        "categories": [{"key": c, "ko": TOP_CATEGORY_KO[c], "color": COLORS[c]} for c in TOP_CATEGORIES],
        "nodes": [
            {
                "id": i.id, "name": i.name, "cat": i.category, "sub": i.sub_category,
                "culture": i.culture, "members": i.member_ids, "aliases": i.aliases,
                "support": i.support_days, "confidence": i.confidence, "description": i.description,
                "evidence": [e.label for e in i.evidence[:3]],
                "decision": decisions.get(i.id),
            }
            for i in sorted(interests, key=lambda x: (-x.support_days, x.name))
        ],
    }


def universe_html(interests: list[Interest], decisions: dict[str, str] | None = None,
                  height: int = 640, animate: bool = True) -> str:
    data = json.dumps(universe_data(interests, decisions), ensure_ascii=False)
    data = data.replace("</", "<\\/")  # can't close the <script> early
    return (_TEMPLATE.replace("__DATA__", data)
            .replace("__HEIGHT__", str(height))
            .replace("__ANIMATE__", "true" if animate else "false"))


_TEMPLATE = r"""<!doctype html>
<html><head><meta charset="utf-8">
<style>
  :root { --ink:#eef1ff; --muted:#9aa3c7; --panel:rgba(14,18,42,.86); --line:rgba(255,255,255,.14); }
  html,body { margin:0; background:#03050f; color:var(--ink); overflow:hidden;
    font-family:-apple-system,"Apple SD Gothic Neo","Noto Sans KR",sans-serif; }
  #wrap { position:relative; width:100%; height:__HEIGHT__px; border-radius:16px; overflow:hidden;
    background:radial-gradient(ellipse 120% 90% at 50% 40%, #141a46 0%, #0a0d2a 42%, #03050f 100%); }
  #cv { width:100%; height:100%; display:block; cursor:grab; touch-action:none; }
  #cv.drag { cursor:grabbing; } #cv.hot { cursor:pointer; }
  .ui { position:absolute; }
  #title { left:20px; top:16px; pointer-events:none; }
  #title h1 { margin:0; font-size:19px; font-weight:700; letter-spacing:.06em;
    background:linear-gradient(90deg,#fff,#c8d2ff 60%,#e3c4ff); -webkit-background-clip:text; color:transparent; }
  #title p { margin:3px 0 0; font-size:12px; color:var(--muted); }
  #tools { right:14px; top:14px; display:flex; gap:6px; }
  .btn { background:rgba(255,255,255,.07); color:var(--ink); border:1px solid var(--line); border-radius:999px;
    padding:6px 11px; font-size:12px; cursor:pointer; backdrop-filter:blur(6px); font-family:inherit; }
  .btn:hover { background:rgba(255,255,255,.16); }
  #legend { left:14px; bottom:14px; display:flex; flex-wrap:wrap; gap:6px; max-width:calc(100% - 28px); }
  #legend .btn { display:flex; align-items:center; gap:6px; }
  #legend .dot { width:8px; height:8px; border-radius:50%; box-shadow:0 0 8px currentColor; }
  #legend .empty { opacity:.45; }
  #panel { right:14px; top:54px; width:min(300px, calc(100% - 28px)); background:var(--panel);
    border:1px solid var(--line); border-radius:14px; padding:13px 15px; font-size:13px; line-height:1.55;
    display:none; backdrop-filter:blur(10px); box-shadow:0 10px 40px rgba(0,0,0,.45); overflow:hidden; }
  #panel h2 { margin:0 0 2px; font-size:16px; padding-right:18px; }
  #panel .aka { color:var(--muted); font-size:12px; }
  #panel .tags { color:var(--muted); font-size:12px; margin:4px 0 8px; }
  #panel .ev { color:var(--muted); font-size:12px; margin-top:8px; border-top:1px solid var(--line); padding-top:7px; }
  #panel .x { position:absolute; right:12px; top:9px; cursor:pointer; color:var(--muted); }
  #panel .bar { height:3px; margin:-13px -15px 10px; }
  #hint { right:16px; bottom:56px; font-size:11px; color:var(--muted); pointer-events:none; text-align:right; }
</style></head>
<body><div id="wrap">
  <canvas id="cv"></canvas>
  <div class="ui" id="title"><h1>My Interest Universe</h1><p id="count"></p></div>
  <div class="ui" id="tools">
    <button class="btn" id="zin" title="가까이">＋</button><button class="btn" id="zout" title="멀리">－</button>
    <button class="btn" id="spin">▶ 회전</button><button class="btn" id="replay">다시 보기</button>
  </div>
  <div class="ui" id="panel"><div class="bar" id="p-bar"></div><span class="x" id="close">✕</span>
    <h2 id="p-name"></h2><div class="aka" id="p-aka"></div><div class="tags" id="p-tags"></div>
    <div id="p-desc"></div><div class="ev" id="p-ev"></div></div>
  <div class="ui" id="legend"></div>
  <div class="ui" id="hint">드래그해서 돌려 보고, 행성이나 은하를 눌러 보세요</div>
</div>
<script>
const DATA = __DATA__;
const ANIMATE = __ANIMATE__;
const REDUCED = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
const cv = document.getElementById("cv"), ctx = cv.getContext("2d");
let VW = 0, VH = 0;
function resize() { const dpr = Math.min(2, window.devicePixelRatio || 1);
  VW = cv.clientWidth; VH = cv.clientHeight; cv.width = VW*dpr; cv.height = VH*dpr; ctx.setTransform(dpr,0,0,dpr,0,0); }
resize();

// deterministic pseudo-random: the same universe every time
let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const easeOut = p => 1 - Math.pow(1 - p, 3);
const easeBack = p => { const c = 1.9; return 1 + (c+1)*Math.pow(p-1, 3) + c*Math.pow(p-1, 2); };
const rgb = hex => [1,3,5].map(i => parseInt(hex.slice(i, i+2), 16));
const rgba = (c, a) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
const mix = (c, d, t) => c.map((v, i) => Math.round(v + (d[i]-v)*t));
const WHITE = [255,255,255], BLACK = [4,6,20], GRAY = [130,136,160];

// ---------- scene ----------
const cats = DATA.categories, nodes = DATA.nodes, byId = {}, catByKey = {};
cats.forEach(c => { catByKey[c.key] = c; c.nodes = []; c.rgb = rgb(c.color); });
nodes.forEach((n, i) => { byId[n.id] = n; n.rank = i; n.rollup = (n.members || []).length > 0;
  catByKey[n.cat].nodes.push(n); n.rgb = catByKey[n.cat].rgb; });  // nodes come strongest first

const planetR = s => Math.min(22, 5 + 1.9*Math.sqrt(Math.max(s, 1)));
cats.forEach(c => {  // strongest on the inner orbits; each orbit holds as many as fit around it
  c.rings = []; let i = 0, j = 0;
  while (i < c.nodes.length) {
    const r = 80 + 64*j, cap = Math.max(4, Math.floor(2*Math.PI*r / 96)), ring = c.nodes.slice(i, i + cap);
    ring.forEach((n, k) => { n.orbitR = r; n.phase = k*2*Math.PI/ring.length + j*0.9; n.size = planetR(n.support);
      n.speed = REDUCED ? 0 : 0.05 / Math.sqrt(r/80); });
    c.rings.push(r); i += cap; j++;
  }
  c.outer = c.rings.length ? c.rings[c.rings.length-1] : 46;
});
const big = cats.reduce((a, c) => c.nodes.length > a.nodes.length ? c : a, cats[0]);
const others = cats.filter(c => c !== big);
const maxOuter = Math.max(...others.map(c => c.outer));
const RR = big.outer + maxOuter + 150;
big.pos = [0, 0, 0];
others.forEach((c, i) => { const a = Math.PI/4 + i*2*Math.PI/others.length;
  c.pos = [RR*Math.cos(a), i % 2 ? 46 : -46, RR*Math.sin(a)]; });
cats.forEach(c => { c.tx = (rnd()-.5)*.55; c.tz = (rnd()-.5)*.55; c.dspin = rnd()*6;
  c.dust = []; const N = c.nodes.length ? 260 : 110, R = c.outer + 70;
  for (let k = 0; k < N; k++) { const t = Math.pow(rnd(), .75), arm = k % 3;
    c.dust.push({r: 16 + t*R, a: arm*2.094 + t*3.6 + (rnd()-.5)*.8, y: (rnd()-.5)*14*(1-t),
                 s: rnd()*1.3 + .35, al: (1-t)*.55 + .08, w: rnd() < .12}); } });

function inGalaxy(c, x, y, z) {  // galaxy-plane coords -> world (each galaxy tilted a little)
  const cx = Math.cos(c.tx), sx = Math.sin(c.tx), y1 = y*cx - z*sx, z1 = y*sx + z*cx;
  const cz = Math.cos(c.tz), sz = Math.sin(c.tz), x2 = x*cz - y1*sz, y2 = x*sz + y1*cz;
  return [x2 + c.pos[0], y2 + c.pos[1], z1 + c.pos[2]];
}
const stars = [];
for (let i = 0; i < 520; i++) { const u = rnd()*2 - 1, th = rnd()*2*Math.PI, s = Math.sqrt(1 - u*u);
  stars.push({d: [s*Math.cos(th), u, s*Math.sin(th)], b: rnd(), tw: rnd()*6.28,
              c: rnd() < .15 ? [190,205,255] : rnd() < .1 ? [255,220,190] : WHITE}); }
const links = [];
nodes.forEach(n => (n.members || []).forEach(m => byId[m] && links.push({a: n, b: byId[m], ph: rnd()})));

// ---------- camera ----------
const cam = {yaw: .7, pitch: .52, dist: 1600, target: [0,0,0]}, goal = {dist: 1600, target: [0,0,0]};
const focal = () => Math.min(VW, VH*1.6) * 1.05;
function fitDist() {  // camera distance that fits every galaxy (the iframe may still be 0 px wide on load)
  if (!(VW > 0 && VH > 0)) return 1600; const ext = RR + maxOuter + 40;
  return Math.max(focal()*ext/(VW*.44), focal()*ext*Math.sin(cam.pitch)*1.2/(VH*.36), 600); }
let home = fitDist(); goal.dist = cam.dist = home;
function project(p) {
  const x = p[0]-cam.target[0], y = p[1]-cam.target[1], z = p[2]-cam.target[2];
  const cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw), x1 = x*cy - z*sy, z1 = x*sy + z*cy;
  const cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch), y2 = y*cp - z1*sp, z2 = y*sp + z1*cp;
  const d = z2 + cam.dist; if (d < 60) return null;
  const s = focal()/d; return {x: VW/2 + x1*s, y: VH/2 + 18 + y2*s, s, d};
}
function projectDir(v) {  // stars: direction only (infinitely far), so they turn but don't shift
  const cy = Math.cos(cam.yaw), sy = Math.sin(cam.yaw), x1 = v[0]*cy - v[2]*sy, z1 = v[0]*sy + v[2]*cy;
  const cp = Math.cos(cam.pitch), sp = Math.sin(cam.pitch), y2 = v[1]*cp - z1*sp, z2 = v[1]*sp + z1*cp;
  if (z2 < -.2) return null; const s = focal()*.9/(1.2 + z2);
  return {x: VW/2 + x1*s*1.6, y: VH/2 + y2*s*1.6, f: (z2 + .2)/1.2};
}

// ---------- reveal timeline (ms since start) ----------
// still by default; the 회전 button starts camera rotation and orbits (mclock only runs while on)
let start = performance.now(), spinning = false, lastInput = -1e9, revealEnd = 0, mclock = 0, lastNow = null;
function schedule(animate) {
  start = performance.now();
  if (!animate || REDUCED) { cats.forEach(c => c.at = -1e6); nodes.forEach(n => n.at = -1e6);
    links.forEach(l => l.at = -1e6); revealEnd = -1; return; }
  [big, ...others].forEach((c, i) => c.at = 500 + i*380);
  const order = [...nodes.filter(n => !n.rollup), ...nodes.filter(n => n.rollup)];
  const t0 = 500 + cats.length*380 + 300, step = clamp(7000/Math.max(order.length, 1), 90, 300);
  order.forEach((n, i) => n.at = t0 + i*step + (n.rollup ? 500 : 0));
  const t1 = t0 + order.length*step + 900;
  links.forEach((l, i) => l.at = t1 + i*70);
  revealEnd = t1 + links.length*70 + 900;
  cam.dist = home*2.3; goal.dist = home; cam.target = [0,0,0]; goal.target = [0,0,0];
}
const prog = (T, at, dur) => clamp((T - at)/dur, 0, 1);

// ---------- drawing ----------
let hover = null, selected = null, hit = [];
function planetPos(n, tsec) { const c = catByKey[n.cat], a = n.phase + tsec*n.speed;
  return inGalaxy(c, n.orbitR*Math.cos(a), 0, n.orbitR*Math.sin(a)); }
function related(n) { if (!selected) return false;
  return n === selected || (selected.members || []).includes(n.id) || (n.members || []).includes(selected.id); }

function drawSphere(P, rad, col, light, alpha, glow) {
  if (glow > 0) { const R = rad*(2.2 + glow), g = ctx.createRadialGradient(P.x, P.y, rad*.5, P.x, P.y, R);
    g.addColorStop(0, rgba(col, .38*alpha*Math.min(1, glow))); g.addColorStop(1, rgba(col, 0));
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(P.x, P.y, R, 0, 7); ctx.fill(); }
  const hx = P.x + light[0]*rad*.42, hy = P.y + light[1]*rad*.42;
  const b = ctx.createRadialGradient(hx, hy, rad*.08, P.x, P.y, rad*1.05);
  b.addColorStop(0, rgba(mix(col, WHITE, .75), alpha)); b.addColorStop(.45, rgba(col, alpha));
  b.addColorStop(1, rgba(mix(col, BLACK, .7), alpha));
  ctx.fillStyle = b; ctx.beginPath(); ctx.arc(P.x, P.y, rad, 0, 7); ctx.fill();
}

function frame(now) {
  const T = now - start, tsec = now/1000;
  if (spinning && lastNow !== null) mclock += Math.min(50, now - lastNow)/1000;
  lastNow = now;
  if (spinning && now - lastInput > 2500) cam.yaw += selected ? .0009 : .0016;
  cam.dist += (goal.dist - cam.dist)*.045;
  for (let i = 0; i < 3; i++) cam.target[i] += (goal.target[i] - cam.target[i])*.06;
  ctx.clearRect(0, 0, VW, VH);

  // stars
  stars.forEach(s => { const P = projectDir(s.d); if (!P) return;
    const a = (.25 + .75*s.b)*P.f*(.65 + .35*Math.sin(tsec*1.3 + s.tw)), z = s.b > .93 ? 1.8 : 1.1;
    ctx.fillStyle = rgba(s.c, a); ctx.fillRect(P.x, P.y, z, z); });

  // galaxies, far first: nebula, dust, orbits
  cats.forEach(c => { c.P = project(c.pos); });
  [...cats].sort((a, b) => (b.P ? b.P.d : 0) - (a.P ? a.P.d : 0)).forEach(c => {
    const P = c.P; if (!P) return; const p = prog(T, c.at, 1400), e = easeOut(p); if (p <= 0) return;
    const empty = !c.nodes.length, dim = selected && selected.cat !== c.key ? .55 : 1;
    const neb = (c.outer + 110)*P.s*e;
    if (neb > 1) { const g = ctx.createRadialGradient(P.x, P.y, 0, P.x, P.y, neb);
      g.addColorStop(0, rgba(c.rgb, (empty ? .08 : .2)*dim)); g.addColorStop(.5, rgba(c.rgb, (empty ? .03 : .07)*dim));
      g.addColorStop(1, rgba(c.rgb, 0)); ctx.fillStyle = g;
      ctx.beginPath(); ctx.ellipse(P.x, P.y, neb, neb*.75, 0, 0, 7); ctx.fill(); }
    const spin = c.dspin + mclock*.02;
    c.dust.forEach(d => { const a = d.a + spin, r = d.r*e;
      const Q = project(inGalaxy(c, r*Math.cos(a), d.y, r*Math.sin(a))); if (!Q) return;
      ctx.fillStyle = rgba(d.w ? WHITE : mix(c.rgb, WHITE, .3), d.al*dim*(empty ? .55 : 1)*e);
      const z = d.s*Q.s*1.6; ctx.fillRect(Q.x, Q.y, z, z); });
    ctx.lineWidth = 1;
    c.rings.forEach(r => { ctx.strokeStyle = rgba(c.rgb, .16*dim*e); ctx.beginPath();
      for (let k = 0; k <= 72; k++) { const a = k/72*2*Math.PI, Q = project(inGalaxy(c, r*Math.cos(a), 0, r*Math.sin(a)));
        if (Q) k ? ctx.lineTo(Q.x, Q.y) : ctx.moveTo(Q.x, Q.y); }
      ctx.stroke(); });
  });

  // planets: positions (born from their sun), then links, then bodies by depth
  const bodies = [];
  nodes.forEach(n => { const p = prog(T, n.at, 1000); n.vis = p; if (p <= 0) { n.P = null; return; }
    const c = catByKey[n.cat], target = planetPos(n, mclock), e = easeOut(p);
    n.P = project([0,1,2].map(i => c.pos[i] + (target[i] - c.pos[i])*e));
    n.trail = p < 1 ? c.P : null; if (n.P) bodies.push({d: n.P.d, n}); });
  cats.forEach(c => { if (c.P && prog(T, c.at, 1) > 0) bodies.push({d: c.P.d, c}); });

  links.forEach(l => { const p = prog(T, l.at, 900); if (p <= 0 || !l.a.P || !l.b.P) return;
    const A = l.a.P, B = l.b.P, mx = (A.x + B.x)/2, my = (A.y + B.y)/2 - Math.hypot(B.x - A.x, B.y - A.y)*.22;
    const on = selected ? (selected === l.a || selected === l.b) : true, hot = !!selected && on;
    const g = ctx.createLinearGradient(A.x, A.y, B.x, B.y);
    g.addColorStop(0, rgba(l.a.rgb, (hot ? .85 : on ? .32 : .07)*p)); g.addColorStop(1, rgba(l.b.rgb, (hot ? .7 : on ? .22 : .05)*p));
    ctx.strokeStyle = g; ctx.lineWidth = hot ? 1.8 : 1; ctx.beginPath(); ctx.moveTo(A.x, A.y);
    const steps = 24, end = Math.round(steps*easeOut(p));
    for (let k = 1; k <= end; k++) { const t = k/steps, u = 1 - t;
      ctx.lineTo(u*u*A.x + 2*u*t*mx + t*t*B.x, u*u*A.y + 2*u*t*my + t*t*B.y); }
    ctx.stroke();
    if (p >= 1 && on && !REDUCED) { const t = (tsec*.35 + l.ph) % 1, u = 1 - t;  // light pulse travelling to the member
      const x = u*u*A.x + 2*u*t*mx + t*t*B.x, y = u*u*A.y + 2*u*t*my + t*t*B.y, R = hot ? 6 : 4;
      const pg = ctx.createRadialGradient(x, y, 0, x, y, R);
      pg.addColorStop(0, rgba(WHITE, hot ? .95 : .6)); pg.addColorStop(1, rgba(l.a.rgb, 0));
      ctx.fillStyle = pg; ctx.beginPath(); ctx.arc(x, y, R, 0, 7); ctx.fill(); } });

  hit = [];
  bodies.sort((a, b) => b.d - a.d).forEach(o => {
    if (o.c) { const c = o.c, P = c.P, p = prog(T, c.at, 1400), empty = !c.nodes.length;
      const r = Math.max(1, (empty ? 7 : 13)*P.s*1.4*easeBack(Math.min(1, p*1.3))), fl = .9 + .1*Math.sin(tsec*2.1 + c.dspin);
      const g = ctx.createRadialGradient(P.x, P.y, 0, P.x, P.y, r*5*fl);
      g.addColorStop(0, rgba(mix(c.rgb, WHITE, .6), empty ? .35 : .75)); g.addColorStop(.25, rgba(c.rgb, empty ? .14 : .3));
      g.addColorStop(1, rgba(c.rgb, 0)); ctx.fillStyle = g; ctx.beginPath(); ctx.arc(P.x, P.y, r*5*fl, 0, 7); ctx.fill();
      drawSphere(P, r, mix(c.rgb, WHITE, empty ? .1 : .55), [0, 0], empty ? .45 : 1, 0);
      if (p < 1) { ctx.strokeStyle = rgba(WHITE, (1 - p)*.7); ctx.lineWidth = 2;  // ignition flash
        ctx.beginPath(); ctx.arc(P.x, P.y, r*(1 + p*7), 0, 7); ctx.stroke(); }
      hit.push({c, x: P.x, y: P.y, r: Math.max(r*1.6, 12), d: P.d});
      return; }
    const n = o.n, P = n.P, c = catByKey[n.cat];
    const off = n.decision === "hide" || n.decision === "not_me";
    const fade = n.decision === "not_me" ? .3 : n.decision === "hide" ? .5 : 1;
    const dim = selected && !related(n) ? .45 : 1;
    const col = off ? mix(n.rgb, GRAY, .7) : n.rgb, rad = Math.max(1.5, n.size*P.s*easeBack(n.vis));
    if (n.trail) { ctx.strokeStyle = rgba(n.rgb, .5*(1 - n.vis)); ctx.lineWidth = Math.max(1, rad*.6);
      ctx.beginPath(); ctx.moveTo(n.trail.x, n.trail.y); ctx.lineTo(P.x, P.y); ctx.stroke(); }
    let lx = (c.P ? c.P.x : VW/2) - P.x, ly = (c.P ? c.P.y : VH/2) - P.y; const ll = Math.hypot(lx, ly) || 1;
    const light = n.rollup ? [-.5, -.6] : [lx/ll, ly/ll];  // lit from the side facing its sun
    if (n.rollup) { ctx.strokeStyle = rgba(mix(col, WHITE, .4), .55*fade*dim); ctx.lineWidth = Math.max(1, rad*.12);
      ctx.beginPath(); ctx.ellipse(P.x, P.y, rad*1.9, rad*.55, -.32, Math.PI, 2*Math.PI); ctx.stroke(); }
    drawSphere(P, rad, col, light, fade*dim, (n === hover || n === selected) ? 1.2 : off ? .15 : .4);
    if (n.rollup) { ctx.beginPath(); ctx.ellipse(P.x, P.y, rad*1.9, rad*.55, -.32, 0, Math.PI); ctx.stroke(); }
    if (n === selected || n === hover) { ctx.strokeStyle = rgba(WHITE, n === selected ? .5 + .3*Math.sin(tsec*4) : .45);
      ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(P.x, P.y, rad + 5, 0, 7); ctx.stroke(); }
    hit.push({n, x: P.x, y: P.y, r: Math.max(rad + 4, 9), d: P.d});
  });

  // labels: suns always; planets by priority, skipping ones that would overlap
  const boxes = [];
  const place = (txt, x, y, font, color, alpha, force) => {
    ctx.font = font; const w = ctx.measureText(txt).width, b = [x - w/2 - 3, y - 12, x + w/2 + 3, y + 4];
    if (!force && boxes.some(o => b[0] < o[2] && b[2] > o[0] && b[1] < o[3] && b[3] > o[1])) return;
    boxes.push(b); ctx.textAlign = "center"; ctx.lineJoin = "round"; ctx.lineWidth = 3.5;
    ctx.strokeStyle = `rgba(3,5,15,${.85*alpha})`; ctx.strokeText(txt, x, y);
    ctx.fillStyle = rgba(color, alpha); ctx.fillText(txt, x, y); };
  cats.forEach(c => { const P = c.P; if (!P || prog(T, c.at, 1) <= 0) return; const n = c.nodes.length;
    place(c.ko + (n ? ` · ${n}` : " · 아직 없음"), P.x, P.y - 22*Math.max(.7, P.s*1.3), "700 13px sans-serif",
          mix(c.rgb, WHITE, .35), n ? 1 : .55, true); });
  const zoomed = cam.dist < home*.7;
  nodes.filter(n => n.P && n.vis > .6)
    .map(n => ({n, pri: (n === selected || n === hover) ? 0 : related(n) ? 1 : n.rollup ? 2 : n.rank < 12 || zoomed ? 3 : 9}))
    .filter(o => o.pri < 9).sort((a, b) => a.pri - b.pri || a.n.rank - b.n.rank)
    .forEach(({n, pri}) => { const P = n.P, rad = n.size*P.s;
      const a = (n.decision === "not_me" ? .4 : n.decision === "hide" ? .6 : 1)*(selected && pri > 1 ? .5 : 1)
                *clamp(1.6 - P.d/(home*1.4), .45, 1);
      place(n.name, P.x, P.y + rad + 14, (pri <= 1 ? "700 " : "600 ") + "12px sans-serif", mix(n.rgb, WHITE, .7), a, pri === 0); });

  const shown = nodes.filter(n => n.vis > 0).length;
  countEl.textContent = revealEnd > 0 && T < revealEnd ? `관심사 ${shown}개 발견 중…`
    : `관심사 ${nodes.length}개 · 은하 ${cats.filter(c => c.nodes.length).length}개`;
  requestAnimationFrame(frame);
}

// ---------- interaction ----------
const countEl = document.getElementById("count"), panel = document.getElementById("panel");
const DEC = {keep: "Keep", hide: "Hide", not_me: "Not me"}, CONF = {high: "확신 높음", medium: "확신 보통", low: "확신 낮음"};
const setText = (id, t) => { document.getElementById(id).textContent = t || ""; };
function focusGalaxy(c, near) { goal.target = c.pos.slice(); goal.dist = home*(near ? .42 : .55); }
function goHome() { selected = null; panel.style.display = "none"; goal.target = [0,0,0]; goal.dist = home; }
function select(n) {
  selected = n; const c = catByKey[n.cat]; focusGalaxy(c, true);
  if (n.rollup) {  // frame the roll-up together with the galaxies its members live in
    const gs = [c, ...new Set((n.members || []).map(m => byId[m] && catByKey[byId[m].cat]).filter(Boolean))];
    goal.target = [0,1,2].map(i => gs.reduce((t, g) => t + g.pos[i], 0)/gs.length);
    goal.dist = home*(gs.length > 1 ? .8 : .42); }
  document.getElementById("p-bar").style.background = c.color;
  setText("p-name", n.name);
  setText("p-aka", (n.aliases || []).length ? "다른 표기: " + n.aliases.join(", ") : "");
  setText("p-tags", [c.ko, n.sub, n.culture && n.culture !== n.sub ? n.culture : null, `${n.support}일`,
    CONF[n.confidence], n.decision ? "판정: " + DEC[n.decision] : null].filter(Boolean).join(" · "));
  setText("p-desc", n.description);
  const mem = (n.members || []).map(m => byId[m] && byId[m].name).filter(Boolean);
  setText("p-ev", mem.length ? "포함된 관심사: " + mem.join(", ") : n.evidence.length ? "근거: " + n.evidence.join(" / ") : "");
  panel.style.display = "block";
}
function selectGalaxy(c) {
  selected = null; focusGalaxy(c, false);
  document.getElementById("p-bar").style.background = c.color;
  setText("p-name", c.ko); setText("p-aka", c.key);
  setText("p-tags", c.nodes.length ? `관심사 ${c.nodes.length}개` : "아직 찾은 관심사가 없어요");
  setText("p-desc", ""); setText("p-ev", c.nodes.map(n => n.name).join(", "));
  panel.style.display = "block";
}
function pick(x, y) { let best = null;
  hit.forEach(h => { if (Math.hypot(h.x - x, h.y - y) <= h.r && (!best || h.d < best.d)) best = h; }); return best; }
const pos = e => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
let drag = null;
cv.addEventListener("pointerdown", e => { drag = {x: e.clientX, y: e.clientY, moved: 0}; cv.setPointerCapture(e.pointerId); });
cv.addEventListener("pointermove", e => {
  if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.moved += Math.abs(dx) + Math.abs(dy);
    drag.x = e.clientX; drag.y = e.clientY;
    if (drag.moved > 4) { cv.classList.add("drag"); lastInput = performance.now();
      cam.yaw += dx*.006; cam.pitch = clamp(cam.pitch + dy*.004, .08, 1.35); } return; }
  const [x, y] = pos(e), h = pick(x, y); hover = h && h.n ? h.n : null; cv.classList.toggle("hot", !!h); });
cv.addEventListener("pointerup", e => { const wasClick = drag && drag.moved <= 4; drag = null; cv.classList.remove("drag");
  if (!wasClick) return; lastInput = performance.now(); const [x, y] = pos(e), h = pick(x, y);
  if (!h) goHome(); else if (h.n) select(h.n); else selectGalaxy(h.c); });
cv.addEventListener("pointerleave", () => { hover = null; });
cv.addEventListener("wheel", e => { if (!e.ctrlKey) return;  // pinch / ctrl+scroll zooms; plain scroll scrolls the page
  e.preventDefault(); goal.dist = clamp(goal.dist*Math.exp(e.deltaY*.01), home*.25, home*2); }, {passive: false});
document.getElementById("zin").onclick = () => { goal.dist = Math.max(home*.25, goal.dist*.75); };
document.getElementById("zout").onclick = () => { goal.dist = Math.min(home*2, goal.dist/.75); };
const spinBtn = document.getElementById("spin");
const spinLabel = () => { spinBtn.textContent = spinning ? "⏸ 회전 멈춤" : "▶ 회전"; };
spinBtn.onclick = () => { spinning = !spinning; lastInput = -1e9; spinLabel(); };
spinLabel();
document.getElementById("close").onclick = goHome;
document.getElementById("replay").onclick = () => { goHome(); schedule(true); };

const legend = document.getElementById("legend");
cats.forEach(c => { const b = document.createElement("button"); b.className = "btn" + (c.nodes.length ? "" : " empty");
  const dot = document.createElement("span"); dot.className = "dot"; dot.style.background = c.color; dot.style.color = c.color;
  const t = document.createElement("span"); t.textContent = `${c.ko} ${c.nodes.length}`;
  b.append(dot, t); b.onclick = () => selectGalaxy(c); legend.appendChild(b); });
const all = document.createElement("button"); all.className = "btn"; all.textContent = "전체 보기"; all.onclick = goHome;
legend.appendChild(all);

window.addEventListener("resize", () => { resize(); const old = home; home = fitDist();
  goal.dist = Number.isFinite(goal.dist/old) ? goal.dist*home/old : home; });
schedule(ANIMATE);
requestAnimationFrame(frame);
</script></body></html>
"""
