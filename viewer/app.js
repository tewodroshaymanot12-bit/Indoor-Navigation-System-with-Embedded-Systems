/* app.js - the viewer: camera, floors, live navigation, controls.
 * Reads the building from /building and the person from /state, route from /navigation, sends commands to the
 * same endpoints as the phone app (/walk, /pause, /resume, /reset, /obstacle ...).
 */
"use strict";
(function () {
  const { V, MeshBuilder, Renderer } = GL3;
  const $ = (id) => document.getElementById(id);
  const qs = new URLSearchParams(location.search);
  // ?embed=1 : used inside the Android app. The app has its own controls and speaks with Android TTS, so the viewer
  // shows only the 3D scene (no side panel, no browser speech).
  if (qs.get("embed") === "1") document.body.classList.add("embed");
  const BASE = qs.get("server") || (location.protocol === "file:" ? "http://127.0.0.1:5000" : "");
  const STATE_LABEL = {
    idle: "Ready", walking: "Walking", waiting_elevator: "Waiting for the elevator", riding_elevator: "In the elevator",
    on_stairs: "On the stairs", paused: "Paused", obstacle_stop: "Obstacle: stopped", blocked_waiting: "Path blocked: waiting",
    arrived: "Arrived", sensor_stop: "Stopped: sensor not responding",
  };
  const ROUTE_ACTIVE = [0.10, 0.58, 1.0], ROUTE_DONE = [0.60, 0.68, 0.78], ROUTE_PREVIEW = [1.0, 0.72, 0.12];
  const INTO = { N: [0, -1], S: [0, 1], W: [1, 0], E: [-1, 0] };

  const S = {
    model: null, r: null, layers: {}, places: [], placeById: {}, placeByNode: {},
    vis: [], focus: "auto", solo: false, spread: 0, labels: true, roof: false, follow: true, voice: false,
    cam: { yaw: -1.0, pitch: 0.62, dist: 74, t: [24, 10, 4] }, camT: { yaw: -1.0, pitch: 0.62, dist: 74, t: [24, 10, 4] },
    st: null, samples: [], connected: false, route: null, routeId: -1, routePath: null, preview: null, mode: "auto",
    blockedKey: "", cabin: {}, doorOpen: {}, lastMsgId: -1, vp: null, personVis: null, lastFloorAuto: null, userMovedCam: false,
    nowSpeed: 1, optionsFor: "", planFloor: 0, lastPlanDraw: 0,
  };
  let H = 3.6;

  // ============================================================ network
  async function api(path, timeout) {
    const c = new AbortController(), t = setTimeout(() => c.abort(), timeout || 2500);
    try {
      const r = await fetch(BASE + path, { signal: c.signal });
      const j = await r.json();
      setConn(true);
      return j;
    } catch (e) { setConn(false); return null; } finally { clearTimeout(t); }
  }
  function setConn(ok) {
    if (S.connected === ok && $("conn").dataset.set) return;
    S.connected = ok; $("conn").dataset.set = "1";
    $("conn").textContent = ok ? "Connected" : "Offline: check navigation.py";
    $("conn").className = "pill " + (ok ? "on" : "off");
  }
  function toast(msg) {
    const t = $("toast"); t.textContent = msg; t.classList.add("show");
    clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.remove("show"), 2600);
  }
  const visZ = (z) => z + (z / H) * S.spread;                    // exploded view: height as drawn

  // ============================================================ start-up
  async function boot() {
    let b = null;
    for (let i = 0; i < 40 && !b; i++) {
      const j = await api("/building", 4000);
      if (j && j.ok) b = j.building; else await new Promise((r) => setTimeout(r, 1000));
    }
    if (!b) { showErr("Cannot reach navigation.py. Start it, then reload this page."); return; }
    initScene(b);
    const pl = await api("/places");
    if (pl && pl.items) { S.places = pl.items; for (const p of pl.items) { S.placeById[p.id] = p; S.placeByNode[p.node] = p; } fillSelects(); }
    pollLoop();
    requestAnimationFrame(frame);
  }
  function showErr(m) { const e = $("err"); e.hidden = false; e.textContent = m; }

  function initScene(b) {
    const model = S.model = new BuildingModel(b);
    H = model.H;
    $("bname").textContent = model.name;
    document.title = model.name + " (3D)";
    let r;
    try { r = S.r = new Renderer($("gl"), { shadowSize: window.innerWidth < 820 ? 1024 : 2048 }); }
    catch (e) { showErr("3D view is not available on this device: " + e.message); return; }
    r.center = [model.W / 2, model.D / 2, model.H * 1.2]; r.radius = Math.hypot(model.W, model.D) * 0.62 + model.H * 2;
    const L = S.layers;
    L.site = r.layer(model.site);
    L.floors = model.floors.map((f) => ({ op: r.layer(f.opaque), gl: r.layer(f.glass, { pass: "glass", alpha: 0.30, shadow: false }) }));
    L.roof = r.layer(model.roof); L.roof.visible = false;
    L.lifts = model.lifts.map((lf) => ({
      def: lf, cabin: r.layer(lf.cabin),
      doors: lf.doors.map((d) => ({ def: d, a: r.layer(d.a), b: r.layer(d.b) })),
    }));
    for (const lf of L.lifts) S.cabin[lf.def.name] = 0;
    L.routeDone = r.layer(null, { shadow: false, xray: true }); L.route = r.layer(null, { shadow: false, xray: true });
    L.preview = r.layer(null, { shadow: false }); L.dots = r.layer(null, { shadow: false });
    L.barriers = r.layer(null, { shadow: false }); L.barGlass = r.layer(null, { pass: "glass", alpha: 0.28, shadow: false });
    // the person
    const mb = new MeshBuilder();
    mb.prism(0, 0, 0.0, 0.46, 0.04, 20, [1, 0.62, 0.1], 0.46, 1);
    mb.prism(0, 0, 0.04, 0.20, 0.86, 14, [0.98, 0.52, 0.08], 0.17);
    mb.sphere(0, 0, 1.12, 0.17, [0.98, 0.78, 0.60], 0, 10, 7);
    mb.tri([0.95, 0, 0.05], [0.48, 0.24, 0.05], [0.48, -0.24, 0.05], [0, 0, 1], [1, 1, 1], 1);
    mb.prism(0, 0, 1.3, 0.025, 7.0, 6, [0.2, 0.7, 1.0], 0.025, 1);
    L.person = r.layer(mb, { shadow: true, xray: true });
    L.person.visible = false;
    S.vis = model.floors.map(() => true);
    buildFloorChips();
    resetView("iso", true);
    bindUI();
    $("planName").textContent = "";
  }

  function fillSelects() {
    const items = S.places.slice().sort((a, b) => (a.floor_number - b.floor_number) || a.name.localeCompare(b.name, undefined, { numeric: true }));
    const mk = (sel, first) => {
      const cur = sel.value; sel.innerHTML = first ? '<option value="">' + first + "</option>" : "";
      let fl = null, grp = null;
      for (const p of items) {
        if (p.floor_number !== fl) { fl = p.floor_number; grp = document.createElement("optgroup"); grp.label = "Floor " + fl; sel.appendChild(grp); }
        const o = document.createElement("option"); o.value = p.id; o.textContent = p.name; grp.appendChild(o);
      }
      if (cur) sel.value = cur;
    };
    mk($("selFrom")); mk($("selTo"), "Choose destination…");
  }

  // ============================================================ polling and interpolation
  async function pollLoop() {
    for (;;) {
      const s = await api("/state");
      if (s && s.ok) onState(s);
      await new Promise((r) => setTimeout(r, 200));
    }
  }
  function onState(s) {
    const prev = S.st; S.st = s; S.nowSpeed = s.speed || 1;
    // interpolation buffer
    const p = s.position, now = performance.now();
    const last = S.samples[S.samples.length - 1];
    if (last) {
      const jump = Math.hypot(p.x - last.p.x, p.y - last.p.y), df = Math.abs(p.floor_float - last.p.floor_float);
      if (jump > 4.5 || df > 1.6) S.samples.length = 0;
    }
    S.samples.push({ t: now, p: { x: p.x, y: p.y, z: p.z, ff: p.floor_float, h: p.heading, state: p.state, floor: p.floor } });
    while (S.samples.length > 12) S.samples.shift();
    // route changes
    if (s.route_id !== S.routeId) { S.routeId = s.route_id; loadRoute(); }
    if (prev && prev.nav_state !== s.nav_state && (s.nav_state === "arrived" || (prev.nav_state === "arrived"))) loadRoute();
    // blocked corridors
    const key = JSON.stringify((s.blocked || []).map((b) => b.edge + b.reason));
    if (key !== S.blockedKey) { S.blockedKey = key; buildBarriers(s.blocked || []); }
    // messages and voice
    if (s.msg_id !== S.lastMsgId) {
      if (S.lastMsgId !== -1 && S.voice && s.message && "speechSynthesis" in window) {
        try { speechSynthesis.cancel(); speechSynthesis.speak(new SpeechSynthesisUtterance(s.message)); } catch (e) { /* ignore */ }
      }
      S.lastMsgId = s.msg_id;
    }
    updatePanel(s, prev);
  }
  const lerp = (a, b, k) => a + (b - a) * k;
  function sampleAt(rt) {
    const A = S.samples; if (!A.length) return null;
    if (rt <= A[0].t) return Object.assign({}, A[0].p);
    for (let i = 0; i < A.length - 1; i++) {
      if (rt >= A[i].t && rt <= A[i + 1].t) {
        const k = (rt - A[i].t) / Math.max(1, A[i + 1].t - A[i].t), a = A[i].p, b = A[i + 1].p;
        let dh = ((b.h - a.h + 540) % 360) - 180;
        return { x: lerp(a.x, b.x, k), y: lerp(a.y, b.y, k), z: lerp(a.z, b.z, k), ff: lerp(a.ff, b.ff, k), h: a.h + dh * k, state: k < 0.5 ? a.state : b.state, floor: k < 0.5 ? a.floor : b.floor };
      }
    }
    return Object.assign({}, A[A.length - 1].p);
  }
  function liftRoomAt(f, x, y) {
    const r = S.model.roomAt(f, x, y); return r && r.type === "elevator" ? r : null;
  }

  // ---- where the person is drawn
  function personPose(dt) {
    const m = S.model, P = sampleAt(performance.now() - 300);
    if (!P) return null;
    let x = P.x, y = P.y, z = P.z, fb = Math.floor(P.ff + 1e-6);
    if (P.state === "on_stairs") {
      const room = m.roomAt(fb, P.x, P.y);
      if (room && room.type === "stairwell") { const g = Math.min(1, Math.max(0, P.ff - fb)), q = m.stairPoint(room, g); x = q[0]; y = q[1]; z = fb * H + q[2] - 0.02; }
    }
    // lift: stay outside the door until the cabin is at this floor
    const f = Math.round(P.ff), room = liftRoomAt(P.state === "riding_elevator" ? f : P.floor, x, y);
    if (room && P.state !== "riding_elevator" && P.state !== "on_stairs") {
      const lf = S.layers.lifts.find((l) => l.def.rooms.indexOf(room.id) >= 0);
      const cz = S.cabin[lf.def.name], here = Math.abs(cz - m.z0(room.floor)) < 0.12;
      if (!here) {
        const d = room.door, into = INTO[d.wall], depth = (x - d.x) * into[0] + (y - d.y) * into[1];
        if (depth > -0.5) { x -= into[0] * (depth + 0.55); y -= into[1] * (depth + 0.55); }
      }
    }
    // keep the drawn marker within walking speed of its previous position (smooths any remaining steps)
    const pv = S.personVis;
    if (pv && dt > 0) {
      const dx = x - pv.x, dy = y - pv.y, d = Math.hypot(dx, dy), lim = 1.6 * dt * Math.max(1, S.nowSpeed);
      if (d > lim && d < 12) { x = pv.x + dx / d * lim; y = pv.y + dy / d * lim; }
    }
    const walking = P.state === "walking" || P.state === "on_stairs";
    const bob = walking && S.st && S.st.nav_state !== "paused" ? Math.abs(Math.sin(performance.now() / 150)) * 0.035 : 0;
    return { x, y, z: z + 0.03, bob, h: P.h, state: P.state, ff: P.ff, floor: P.floor };
  }

  // ============================================================ route
  async function loadRoute() {
    const n = await api("/navigation");
    if (!n || !n.ok || !n.polyline || !n.active && !n.arrived) { S.route = null; S.routePath = null; rebuildRoute(); renderDirections(); return; }
    S.route = n; S.routePath = buildPath(n.polyline); rebuildRoute(); renderDirections();
    if (n.mode) S.mode = n.mode;
  }
  // polyline [x,y,floor] -> 3D points; stairs are expanded along the real flights
  function buildPath(poly) {
    const m = S.model, pts = [];
    const push = (x, y, z) => pts.push([x, y, z]);
    for (let i = 0; i < poly.length; i++) {
      const [x, y, f] = poly[i];
      if (i > 0) {
        const [px, py, pf] = poly[i - 1];
        if (pf !== f && Math.abs(px - x) < 1e-6 && Math.abs(py - y) < 1e-6) {
          const lo = Math.min(pf, f), room = m.roomAt(lo, x, y);
          if (room && room.type === "stairwell") {
            const n = 24;
            for (let k = 1; k < n; k++) {
              const g = f > pf ? k / n : 1 - k / n, q = m.stairPoint(room, g);
              push(q[0], q[1], lo * H + q[2] + 0.04);
            }
          }
        }
      }
      push(x, y, f * H + 0.08);
    }
    // cumulative length (in drawn space)
    const cum = [0];
    for (let i = 1; i < pts.length; i++) cum.push(cum[i - 1] + V.len(V.sub(pts[i], pts[i - 1])));
    return { pts, cum, total: cum[cum.length - 1] };
  }
  function projectOnPath(path, p) {                               // distance along the path of the point nearest to p
    let best = 1e9, bs = 0;
    for (let i = 1; i < path.pts.length; i++) {
      const a = path.pts[i - 1], b = path.pts[i], ab = V.sub(b, a), l2 = V.dot(ab, ab) || 1e-9;
      const k = Math.max(0, Math.min(1, V.dot(V.sub(p, a), ab) / l2)), q = V.add(a, V.mul(ab, k)), d = V.len(V.sub(p, q));
      if (d < best) { best = d; bs = path.cum[i - 1] + Math.sqrt(l2) * k; }
    }
    return bs;
  }
  function pathAt(path, s) {
    s = Math.max(0, Math.min(path.total, s));
    let i = 1; while (i < path.cum.length - 1 && path.cum[i] < s) i++;
    const a = path.pts[i - 1], b = path.pts[i], l = path.cum[i] - path.cum[i - 1] || 1e-9, k = (s - path.cum[i - 1]) / l;
    return V.add(a, V.mul(V.sub(b, a), k));
  }
  function ribbons(mb, path, s0, s1, w, col) {
    // piece of the path between distances s0..s1
    let prev = null;
    const emit = (p) => { if (prev) mb.ribbon(prev, p, w, col, 1); prev = p; };
    emit(pathAt(path, s0));
    for (let i = 0; i < path.pts.length; i++) if (path.cum[i] > s0 && path.cum[i] < s1) emit(path.pts[i]);
    emit(pathAt(path, s1));
  }
  function mapPts(path) { return { pts: path.pts.map((p) => [p[0], p[1], visZ(p[2])]), cum: path.cum, total: path.total }; }
  let lastRouteS = -1;
  function rebuildRoute() {
    const L = S.layers; if (!L.route) return;
    const mbA = new MeshBuilder(), mbD = new MeshBuilder();
    if (S.routePath && (S.route && (S.route.active || S.route.arrived))) {
      const path = mapPts(S.routePath);
      let s = 0;
      if (S.personVis) s = projectOnPath(path, [S.personVis.x, S.personVis.y, visZ(S.personVis.z)]);
      if (S.route.arrived) s = path.total;
      lastRouteS = s;
      if (s > 0.05) ribbons(mbD, path, 0, s, 0.26, ROUTE_DONE);
      if (s < path.total) ribbons(mbA, path, s, path.total, 0.34, ROUTE_ACTIVE);
    }
    L.route.set(mbA); L.routeDone.set(mbD);
    L.preview.set(buildPreview());
  }
  function buildPreview() {
    const mb = new MeshBuilder();
    if (S.preview && !(S.route && S.route.active)) {
      const path = mapPts(S.preview);
      for (let s = 0; s < path.total; s += 0.9) ribbons(mb, path, s, Math.min(path.total, s + 0.55), 0.28, ROUTE_PREVIEW);
    }
    return mb;
  }
  function updateDots(t) {
    const L = S.layers, mb = new MeshBuilder();
    if (S.routePath && S.route && S.route.active && S.st && S.st.nav_state !== "paused") {
      const path = mapPts(S.routePath), s0 = Math.max(0, lastRouteS), ph = (t * 1.6) % 1.4;
      for (let s = s0 + ph; s < path.total; s += 1.4) { const p = pathAt(path, s); mb.sphere(p[0], p[1], p[2] + 0.12, 0.12, [1, 1, 1], 1, 6, 4); }
    }
    L.dots.set(mb);
  }

  // blocked corridors: translucent red volume + striped end posts
  function buildBarriers(list) {
    const L = S.layers; if (!L.barriers) return;
    const mb = new MeshBuilder(), gb = new MeshBuilder(), m = S.model;
    for (const b of list) {
      const f = b.floor, z0 = f * H, cor = m.data.corridors.find((c) => c.floor === f && b.x0 >= c.rect[0] - 0.01 && b.x1 <= c.rect[0] + c.rect[2] + 0.01);
      const y0 = cor ? cor.rect[1] + 0.1 : b.y0 - 1.4, y1 = cor ? cor.rect[1] + cor.rect[3] - 0.1 : b.y0 + 1.4;
      const col = b.reason === "obstacle" ? [1, 0.2, 0.2] : [1, 0.55, 0.1];
      gb.box(b.x0, y0, z0 + 0.02, b.x1, y1, z0 + 1.5, col);
      for (const x of [b.x0, b.x1]) {
        for (let i = 0; i < 6; i++) {
          mb.box(x - 0.05, y0 + i * (y1 - y0) / 6, z0, x + 0.05, y0 + (i + 1) * (y1 - y0) / 6, z0 + 0.12, i % 2 ? [1, 1, 1] : [0.9, 0.1, 0.1], 1);
          mb.box(x - 0.05, y0 + i * (y1 - y0) / 6, z0 + 1.0, x + 0.05, y0 + (i + 1) * (y1 - y0) / 6, z0 + 1.12, i % 2 ? [1, 1, 1] : [0.9, 0.1, 0.1], 1);
        }
        mb.box(x - 0.05, y0 - 0.03, z0, x + 0.05, y0 + 0.05, z0 + 1.15, [0.9, 0.1, 0.1], 1);
        mb.box(x - 0.05, y1 - 0.05, z0, x + 0.05, y1 + 0.03, z0 + 1.15, [0.9, 0.1, 0.1], 1);
      }
    }
    L.barriers.set(mb); L.barGlass.set(gb);
    L.barriers.userBlocks = list;
  }

  // ============================================================ floors / visibility
  function personFloorCeil() {
    const p = S.samples.length ? S.samples[S.samples.length - 1].p : null;
    return p ? Math.max(0, Math.min(S.model.nFloors - 1, Math.ceil(p.ff - 0.02))) : 0;
  }
  function focusFloor() {
    if (S.focus === "all") return null;
    if (S.focus === "auto") return S.st && S.st.walking !== false && S.route && S.route.active ? personFloorCeil() : (S.st && S.st.nav_state === "paused" ? personFloorCeil() : null);
    return S.focus;
  }
  function floorVisible(i) {
    if (!S.vis[i]) return false;
    const f = focusFloor();
    if (f === null) return true;
    return S.solo ? i === f : i <= f;
  }
  function topVisible() { for (let i = S.model.nFloors - 1; i >= 0; i--) if (floorVisible(i)) return i; return 0; }

  function buildFloorChips() {
    const box = $("floors"); box.innerHTML = "";
    const eye = '<svg viewBox="0 0 24 24"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>';
    for (let i = S.model.nFloors - 1; i >= 0; i--) {
      const d = document.createElement("div"); d.className = "fl";
      d.innerHTML = '<button class="fb" data-i="' + i + '">F' + (i + 1) + "<small>" + (S.model.floors[i].name || "") + '</small></button><button class="ey" data-i="' + i + '" title="Show or hide this floor">' + eye + "</button>";
      box.appendChild(d);
    }
    box.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return; const i = +b.dataset.i;
      if (b.classList.contains("fb")) { setFocus(i); } else { S.vis[i] = !S.vis[i]; }
      syncChips();
    });
  }
  function setFocus(f) {
    S.focus = f;
    document.querySelectorAll("#focusSeg button").forEach((b) => b.classList.toggle("on", b.dataset.f === String(f)));
    if (typeof f === "number") { S.vis = S.vis.map(() => true); S.camT.t[2] = visZ(f * H) + 0.5; }
    syncChips();
  }
  function syncChips() {
    const foc = focusFloor();
    document.querySelectorAll("#floors .fb").forEach((b) => b.classList.toggle("on", foc !== null && +b.dataset.i === foc));
    document.querySelectorAll("#floors .ey").forEach((b) => b.classList.toggle("off", !floorVisible(+b.dataset.i)));
  }

  // ============================================================ camera
  function resetView(kind, instant) {
    const m = S.model, c = [m.W / 2, m.D / 2, 3.6 + S.spread];
    let v;
    if (kind === "top") v = { yaw: -Math.PI / 2, pitch: 1.5, dist: 64, t: c };
    else if (kind === "front") v = { yaw: -Math.PI / 2, pitch: 0.16, dist: 78, t: c };
    else v = { yaw: -1.0, pitch: 0.62, dist: window.innerWidth < 820 ? 135 : 72, t: window.innerWidth < 820 ? [c[0], c[1] - 6, c[2]] : c };
    Object.assign(S.camT, v, { t: v.t.slice() });
    if (instant) { Object.assign(S.cam, v, { t: v.t.slice() }); }
  }
  function updateCamera(dt) {
    const c = S.cam, T = S.camT, k = 1 - Math.exp(-dt * 7);
    if (S.follow && S.personVis && S.st && S.st.nav_state !== "idle" && !S.dragging) {
      T.t[0] = S.personVis.x; T.t[1] = S.personVis.y; T.t[2] = visZ(S.personVis.z) + 0.6;
    }
    c.yaw = lerp(c.yaw, T.yaw, k); c.pitch = lerp(c.pitch, T.pitch, k); c.dist = lerp(c.dist, T.dist, k);
    for (let i = 0; i < 3; i++) c.t[i] = lerp(c.t[i], T.t[i], k);
    const cp = Math.cos(c.pitch);
    return { eye: [c.t[0] + c.dist * cp * Math.cos(c.yaw), c.t[1] + c.dist * cp * Math.sin(c.yaw), c.t[2] + c.dist * Math.sin(c.pitch)], target: c.t.slice(), fov: 0.62, near: 0.5, far: 600 };
  }
  function bindCamera() {
    const cv = $("gl"), ptr = new Map();
    let down = null;
    cv.addEventListener("contextmenu", (e) => e.preventDefault());
    cv.addEventListener("pointerdown", (e) => {
      cv.setPointerCapture(e.pointerId); ptr.set(e.pointerId, { x: e.clientX, y: e.clientY, b: e.button });
      down = { x: e.clientX, y: e.clientY, t: performance.now(), moved: 0 }; S.dragging = true;
    });
    cv.addEventListener("pointermove", (e) => {
      const p = ptr.get(e.pointerId); if (!p) return;
      const dx = e.clientX - p.x, dy = e.clientY - p.y; p.x = e.clientX; p.y = e.clientY;
      if (down) down.moved += Math.abs(dx) + Math.abs(dy);
      const T = S.camT;
      if (ptr.size >= 2) {
        const pts = Array.from(ptr.values()), d = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
        if (S.pinch) T.dist = clamp(T.dist * S.pinch / Math.max(20, d), 5, 160);
        S.pinch = d; panBy(dx / 2, dy / 2);
      } else if (p.b === 2 || e.shiftKey || p.b === 1) { panBy(dx, dy); }
      else { T.yaw -= dx * 0.0065; T.pitch = clamp(T.pitch + dy * 0.0055, 0.06, 1.53); S.cam.yaw = T.yaw; S.cam.pitch = T.pitch; }
      S.userMovedCam = true;
    });
    const up = (e) => {
      const was = ptr.get(e.pointerId); ptr.delete(e.pointerId); S.pinch = 0;
      if (!ptr.size) { S.dragging = false; if (down && down.moved < 6 && performance.now() - down.t < 400 && was) pick(e.clientX, e.clientY); down = null; }
    };
    cv.addEventListener("pointerup", up); cv.addEventListener("pointercancel", up);
    cv.addEventListener("wheel", (e) => { e.preventDefault(); S.camT.dist = clamp(S.camT.dist * Math.exp(e.deltaY * 0.0012), 5, 160); }, { passive: false });
    window.addEventListener("keydown", (e) => {
      if (/SELECT|INPUT|TEXTAREA/.test(e.target.tagName)) return;
      const T = S.camT;
      if (e.key === "ArrowLeft") T.yaw += 0.1; else if (e.key === "ArrowRight") T.yaw -= 0.1;
      else if (e.key === "ArrowUp") T.pitch = clamp(T.pitch + 0.06, 0.06, 1.53); else if (e.key === "ArrowDown") T.pitch = clamp(T.pitch - 0.06, 0.06, 1.53);
      else if (e.key === "+" || e.key === "=") T.dist = clamp(T.dist * 0.88, 5, 160); else if (e.key === "-") T.dist = clamp(T.dist / 0.88, 5, 160);
      else if (e.key === "1" || e.key === "2" || e.key === "3") setFocus(+e.key - 1); else if (e.key === "0") setFocus("all");
    });
  }
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  function panBy(dx, dy) {
    const T = S.camT, k = T.dist * 0.0014, y = T.yaw;
    T.t[0] += (dx * Math.sin(y) * k) + (dy * Math.cos(y) * k * -1) * -1;
    T.t[1] += (-dx * Math.cos(y) * k) + (dy * Math.sin(y) * k);
    S.follow = false; $("cFollow").checked = false;
  }
  function pick(cx, cy) {                                          // tap a room: use it as destination
    const r = S.r; if (!r) return;
    const rect = $("gl").getBoundingClientRect(), ray = r.ray(cx - rect.left, cy - rect.top); if (!ray) return;
    for (let f = S.model.nFloors - 1; f >= 0; f--) {
      if (!floorVisible(f)) continue;
      const zp = visZ(f * H) + 0.02, tt = (zp - ray.o[2]) / ray.d[2];
      if (!(tt > 0)) continue;
      const x = ray.o[0] + ray.d[0] * tt, y = ray.o[1] + ray.d[1] * tt;
      if (x < 0 || y < 0 || x > S.model.W || y > S.model.D) continue;
      const room = S.model.roomAt(f, x, y);
      if (room && S.placeById[room.id]) { chooseDest(room.id); return; }
      if (room || true) return;
    }
  }
  function chooseDest(id) {
    $("selTo").value = id; toast("Destination: " + (S.placeById[id] ? S.placeById[id].name : id)); onDestChange();
  }

  // ============================================================ panel
  function personRoomName(s) { return s.location || ""; }
  function updatePanel(s, prev) {
    const ns = s.nav_state, active = s.walking || ns === "paused" || ns === "obstacle_stop" || ns === "blocked_waiting" ||
      ns === "waiting_elevator" || ns === "riding_elevator" || ns === "on_stairs" || ns === "sensor_stop";
    $("stateTxt").textContent = STATE_LABEL[ns] || ns;
    $("floorTxt").textContent = s.floor_label || ("Floor " + (s.floor_number || 1));
    const pr = s.progress;
    let main = s.message || "Choose a destination to start.", next = "";
    if (pr && active) {
      main = s.message || textOf(pr.current_step); next = pr.next_step ? "Next: " + textOf(pr.next_step) : "";
      $("barFill").style.width = pr.percent + "%"; $("pct").textContent = Math.round(pr.percent) + "%";
      $("eta").textContent = pr.eta_s != null ? "about " + fmtT(pr.eta_s) + " left" : "";
      $("dist").textContent = Math.round(pr.done_m) + " / " + Math.round(pr.total_m) + " m";
    } else if (ns === "arrived") {
      $("barFill").style.width = "100%"; $("pct").textContent = "100%"; $("eta").textContent = ""; $("dist").textContent = "";
    } else { $("barFill").style.width = "0%"; $("pct").textContent = ""; $("eta").textContent = ""; $("dist").textContent = ""; }
    $("instr").textContent = main; $("next").textContent = next;
    $("bPause").hidden = ns === "paused"; $("bResume").hidden = ns !== "paused";
    $("bPause").disabled = !active; $("bStart").textContent = ns === "arrived" ? "Go again" : "Start";
    $("bStart").disabled = !$("selTo").value || (active && ns !== "paused");
    $("selFrom").disabled = active; $("modeSeg").classList.toggle("dis", active);
    if (!active && !S.fromTouched && s.location_id && $("selFrom").value !== s.location_id) $("selFrom").value = s.location_id;
    const did = destId(s); if (active && did && $("selTo").value !== did) $("selTo").value = did;
    if (active && s.mode) markMode(s.mode);
    // Sensor safety: an old reading must never look like "clear". Show what the backend really knows.
    const sensorDown = s.sensor_status === "stale" || s.sensor_status === "no_sensor";
    const banner = $("sensorBanner");
    if (ns === "sensor_stop") {
      banner.textContent = s.sensor_status === "no_sensor" ? "STOPPED: obstacle sensor not connected. Wait." : "STOPPED: obstacle sensor not responding. Wait.";
      banner.className = "sensor-banner"; banner.hidden = false;
    } else if (sensorDown) {
      banner.textContent = s.sensor_status === "no_sensor" ? "Obstacle sensor not connected: path unknown." : "Obstacle sensor not responding: path unknown.";
      banner.className = "sensor-banner warn"; banner.hidden = false;
    } else { banner.hidden = true; }
    $("obsTxt").textContent = sensorDown ? "Obstacle sensor: no fresh reading (path unknown)"
      : "Obstacle sensor: " + s.obstacle_cm + " cm" + (s.alert ? "  -  " + s.alert : "");
    const bl = s.blocked || [];
    $("blockTxt").textContent = bl.length ? "Blocked: " + bl.map((b) => "Floor " + (b.floor + 1) + " (" + b.reason + ")").filter((v, i, a) => a.indexOf(v) === i).join(", ") : "No blocked corridors.";
    if (prev && prev.walking && !s.walking && ns === "arrived") toast("Arrived");
    highlightDirections(pr);
  }
  const destId = (s) => { const p = s && s.destination_id ? S.placeByNode[s.destination_id] : null; return p ? p.id : null; };
  const textOf = (x) => (x && typeof x === "object" ? x.text : x) || "";
  const fmtT = (sec) => (sec >= 60 ? Math.floor(sec / 60) + " min " + Math.round(sec % 60) + " s" : Math.round(sec) + " s");
  function markMode(m) { S.mode = m; document.querySelectorAll("#modeSeg button").forEach((b) => b.classList.toggle("on", b.dataset.m === m)); }
  function renderDirections() {
    const ol = $("dirList"); ol.innerHTML = "";
    const steps = (S.route && S.route.steps) || (S.preview && S.previewSteps) || [];
    for (const t of steps) { const li = document.createElement("li"); li.textContent = textOf(t); ol.appendChild(li); }
  }
  function highlightDirections(pr) {
    if (!pr) return; const li = $("dirList").children;
    for (let i = 0; i < li.length; i++) li[i].classList.toggle("cur", i === pr.step_index);
  }

  async function onDestChange() {
    const dest = $("selTo").value; S.preview = null; S.previewSteps = null;
    $("opts").innerHTML = "";
    if (!dest) { rebuildRoute(); return; }
    if (S.st && S.route && S.route.active) return;
    const from = $("selFrom").value;
    if (from && S.st && from !== S.st.location_id && !S.st.walking) { await api("/move/" + encodeURIComponent(from)); }
    const o = await api("/options/" + encodeURIComponent(dest));
    if (o && o.ok) {
      const box = $("opts"); box.innerHTML = "";
      for (const [k, label] of [["auto", "Fastest"], ["stairs", "Stairs"], ["elevator", "Elevator"]]) {
        const v = o.options[k], d = document.createElement("div");
        d.className = "opt" + (v ? "" : " na") + (S.mode === k ? " on" : "");
        d.innerHTML = label + "<b>" + (v ? fmtT(v.time_s) : "n/a") + "</b>" + (v ? Math.round(v.length_m) + " m" : "no route");
        box.appendChild(d);
      }
    }
    await loadPreview();
  }
  async function loadPreview() {
    const dest = $("selTo").value; if (!dest) return;
    const r = await api("/route/" + encodeURIComponent(dest) + "?via=" + S.mode);
    if (r && r.ok && r.route && r.route.polyline) { S.preview = buildPath(r.route.polyline); S.previewSteps = r.steps; }
    else { S.preview = null; S.previewSteps = null; if (r && r.error) toast(r.error); }
    rebuildRoute(); renderDirections();
  }
  async function startNav() {
    const dest = $("selTo").value; if (!dest) { toast("Choose a destination first"); return; }
    const from = $("selFrom").value;
    if (from && S.st && from !== S.st.location_id) await api("/move/" + encodeURIComponent(from));
    S.preview = null; if (window.innerWidth < 820) $("panel").classList.add("collapsed");
    const r = await api("/walk/" + encodeURIComponent(dest) + "?via=" + S.mode);
    if (!r || !r.ok) toast((r && (r.error || r.message)) || "Cannot start");
    S.fromTouched = false; S.follow = true; $("cFollow").checked = true; S.camT.dist = Math.min(S.camT.dist, 40); S.camT.pitch = Math.max(S.camT.pitch, 0.75);
    const s = await api("/state"); if (s) onState(s);
  }
  function bindUI() {
    bindCamera();
    $("bStart").onclick = startNav;
    $("bPause").onclick = async () => { await api("/pause"); };
    $("bResume").onclick = async () => { await api("/resume"); };
    $("bReset").onclick = async () => {
      await api("/reset"); S.preview = null; S.fromTouched = false; $("selTo").value = ""; $("opts").innerHTML = ""; S.samples.length = 0;
      S.cabin = {}; for (const lf of S.layers.lifts) S.cabin[lf.def.name] = 0; S.route = null; S.routePath = null; rebuildRoute(); renderDirections();
      const s = await api("/state"); if (s) onState(s);
    };
    $("selFrom").onchange = () => { S.fromTouched = true; onDestChange(); };
    $("selTo").onchange = onDestChange;
    document.querySelectorAll("#modeSeg button").forEach((b) => b.onclick = async () => {
      if (S.st && S.route && S.route.active) { markMode(b.dataset.m); const r = await api("/recalculate?via=" + b.dataset.m); if (r && !r.ok) toast(r.error || "No route with that option"); return; }
      markMode(b.dataset.m); onDestChange();
    });
    document.querySelectorAll("#focusSeg button").forEach((b) => b.onclick = () => setFocus(b.dataset.f === "auto" || b.dataset.f === "all" ? b.dataset.f : +b.dataset.f));
    $("cSolo").onchange = (e) => { S.solo = e.target.checked; syncChips(); };
    $("cLabels").onchange = (e) => { S.labels = e.target.checked; };
    $("cFollow").onchange = (e) => { S.follow = e.target.checked; };
    $("cRoof").onchange = (e) => { S.roof = e.target.checked; };
    $("cVoice").onchange = (e) => { S.voice = e.target.checked; if (S.voice) toast("Voice guidance on"); };
    $("rSpread").oninput = (e) => { S.spread = +e.target.value; };
    document.querySelectorAll("[data-view]").forEach((b) => b.onclick = () => {
      const v = b.dataset.view;
      if (v === "person") { S.follow = true; $("cFollow").checked = true; if (S.personVis) { S.camT.t = [S.personVis.x, S.personVis.y, visZ(S.personVis.z)]; S.camT.dist = 22; S.camT.pitch = 0.8; } }
      else { S.follow = false; $("cFollow").checked = false; resetView(v); }
    });
    document.querySelectorAll("[data-obs]").forEach((b) => b.onclick = async () => { await api("/obstacle/" + b.dataset.obs); toast("Obstacle sensor: " + b.dataset.obs + " cm"); });
    document.querySelectorAll("#speedSeg button").forEach((b) => b.onclick = async () => {
      await api("/speed/" + b.dataset.sp); document.querySelectorAll("#speedSeg button").forEach((x) => x.classList.toggle("on", x === b));
    });
    $("bUnblock").onclick = async () => { await api("/unblock?all=1"); toast("Corridors cleared"); };
    $("sheetHandle").onclick = () => $("panel").classList.toggle("collapsed");
    $("plan").addEventListener("click", planClick);
    window.addEventListener("resize", () => { if (window.innerWidth >= 820) $("panel").classList.remove("collapsed"); });
  }

  // ============================================================ 2D plan (same wall lines and rooms as the 3D model)
  const planCols = () => S.model.floors ? null : null;
  function planGeom(cv, f) {
    const m = S.model, pad = 14, sc = Math.min((cv.width - pad * 2) / m.W, (cv.height - pad * 2) / m.D);
    const ox = (cv.width - m.W * sc) / 2, oy = (cv.height - m.D * sc) / 2;
    return { sc, X: (x) => ox + x * sc, Y: (y) => cv.height - (oy + y * sc), ox, oy };
  }
  function css(c, k) { k = k || 1; return "rgb(" + Math.round(c[0] * 255 * k) + "," + Math.round(c[1] * 255 * k) + "," + Math.round(c[2] * 255 * k) + ")"; }
  function drawPlan() {
    const cv = $("plan"), g = cv.getContext("2d"), m = S.model; if (!m) return;
    const foc = focusFloor(), pf = foc !== null ? foc : (S.personVis ? Math.min(m.nFloors - 1, Math.round(S.personVis.ff)) : 0);
    S.planFloor = pf; $("planName").textContent = m.floors[pf].name || ("Floor " + (pf + 1));
    const G = planGeom(cv, pf), fl = m.floors[pf];
    g.clearRect(0, 0, cv.width, cv.height); g.fillStyle = "#0f1822"; g.fillRect(0, 0, cv.width, cv.height);
    g.fillStyle = "#26323f"; g.fillRect(G.X(0), G.Y(m.D), m.W * G.sc, m.D * G.sc);
    for (const c of m.data.corridors) if (c.floor === pf) { g.fillStyle = "#4b5663"; g.fillRect(G.X(c.rect[0]), G.Y(c.rect[1] + c.rect[3]), c.rect[2] * G.sc, c.rect[3] * G.sc); }
    const dest = destId(S.st);
    for (const r of fl.rooms) {
      const [x, y, w, h] = r.rect;
      g.fillStyle = css(require_floor(r.type), 0.82); g.fillRect(G.X(x), G.Y(y + h), w * G.sc, h * G.sc);
      if (r.id === dest || r.id === $("selTo").value) { g.fillStyle = "rgba(255,155,47,.55)"; g.fillRect(G.X(x), G.Y(y + h), w * G.sc, h * G.sc); }
    }
    // walls (with gaps for doors/openings, blue ticks for windows)
    g.lineCap = "butt";
    for (const l of fl.lines) {
      g.strokeStyle = l.ext ? "#e9e2d2" : "#c9d2dc"; g.lineWidth = l.ext ? 3.2 : 2;
      const seg = (a, b) => { g.beginPath(); if (l.orient === "H") { g.moveTo(G.X(a), G.Y(l.c)); g.lineTo(G.X(b), G.Y(l.c)); } else { g.moveTo(G.X(l.c), G.Y(a)); g.lineTo(G.X(l.c), G.Y(b)); } g.stroke(); };
      for (const [sa, sb] of l.ints) {
        let cur = sa;
        for (const o of l.openings) if (o.a >= sa - 1e-6 && o.b <= sb + 1e-6 && o.type !== "window") { seg(cur, o.a); cur = o.b; }
        seg(cur, sb);
      }
      for (const o of l.openings) {
        if (o.type === "window") { g.strokeStyle = "#7fc4ff"; g.lineWidth = 2; g.beginPath(); if (l.orient === "H") { g.moveTo(G.X(o.a), G.Y(l.c)); g.lineTo(G.X(o.b), G.Y(l.c)); } else { g.moveTo(G.X(l.c), G.Y(o.a)); g.lineTo(G.X(l.c), G.Y(o.b)); } g.stroke(); }
        else if (o.type === "exit" || o.type === "entrance") { g.strokeStyle = o.type === "exit" ? "#27c07d" : "#2f9bff"; g.lineWidth = 3; g.beginPath(); if (l.orient === "H") { g.moveTo(G.X(o.a), G.Y(l.c)); g.lineTo(G.X(o.b), G.Y(l.c)); } else { g.moveTo(G.X(l.c), G.Y(o.a)); g.lineTo(G.X(l.c), G.Y(o.b)); } g.stroke(); }
      }
    }
    // labels
    g.fillStyle = "#e8eef5"; g.textAlign = "center"; g.textBaseline = "middle"; g.font = "bold 11px system-ui,sans-serif";
    for (const r of fl.rooms) {
      const c = m.centre(r), lab = r.number || (r.type === "stairwell" ? "Stairs" : r.type === "elevator" ? r.name.replace("Elevator ", "E") : r.type === "restroom" ? "WC" : r.type === "service" ? "" : r.name);
      if (r.rect[2] * G.sc < 18 && r.type !== "elevator") continue; g.fillText(lab, G.X(c[0]), G.Y(c[1]));
    }
    // blocked
    for (const b of (S.st && S.st.blocked) || []) if (b.floor === pf) { g.strokeStyle = b.reason === "obstacle" ? "#ff4040" : "#ff9b2f"; g.lineWidth = 6; g.beginPath(); g.moveTo(G.X(b.x0), G.Y(b.y0)); g.lineTo(G.X(b.x1), G.Y(b.y1)); g.stroke(); }
    // route on this floor
    const poly = S.route && S.route.active ? S.route.polyline : (S.preview ? S.previewPoly : null);
    const rp = S.route && (S.route.active || S.route.arrived) ? S.route.polyline : (S.previewPoly || null);
    if (rp) {
      g.lineWidth = 3.5; g.lineJoin = "round"; g.strokeStyle = S.route && S.route.active ? "#2f9bff" : "#ffb81f"; g.setLineDash(S.route && S.route.active ? [] : [6, 5]);
      g.beginPath(); let pen = false;
      for (let i = 0; i < rp.length; i++) {
        const [x, y, f] = rp[i];
        if (f === pf) { if (!pen) { g.moveTo(G.X(x), G.Y(y)); pen = true; } else g.lineTo(G.X(x), G.Y(y)); } else pen = false;
        if (i > 0 && rp[i - 1][2] !== f && (rp[i - 1][2] === pf || f === pf)) {      // floor change marker
          g.stroke(); g.setLineDash([]); g.fillStyle = "#ffffff"; g.beginPath(); g.arc(G.X(x), G.Y(y), 5, 0, 7); g.fill();
          g.fillStyle = "#0f1822"; g.font = "bold 9px system-ui"; g.fillText(rp[i - 1][2] < f ? (f === pf ? "▼" : "▲") : (f === pf ? "▲" : "▼"), G.X(x), G.Y(y) + 0.5);
          g.beginPath(); pen = false; g.strokeStyle = S.route && S.route.active ? "#2f9bff" : "#ffb81f"; g.lineWidth = 3.5; g.setLineDash(S.route && S.route.active ? [] : [6, 5]);
        }
      }
      g.stroke(); g.setLineDash([]);
    }
    // person
    const p = S.personVis;
    if (p && Math.round(p.ff) === pf) {
      g.fillStyle = "#ff9b2f"; g.strokeStyle = "#fff"; g.lineWidth = 2; g.beginPath(); g.arc(G.X(p.x), G.Y(p.y), 6, 0, 7); g.fill(); g.stroke();
      const a = p.h * Math.PI / 180; g.beginPath(); g.moveTo(G.X(p.x), G.Y(p.y)); g.lineTo(G.X(p.x) + Math.cos(a) * 13, G.Y(p.y) - Math.sin(a) * 13); g.stroke();
    }
  }
  function require_floor(t) { return window.__floorCols[t] || window.__floorCols.office; }
  function planClick(e) {
    const cv = $("plan"), rect = cv.getBoundingClientRect(), k = cv.width / rect.width;
    const G = planGeom(cv, S.planFloor), px = (e.clientX - rect.left) * k, py = (e.clientY - rect.top) * k;
    const x = (px - G.ox) / G.sc, y = (cv.height - py - G.oy) / G.sc, room = S.model.roomAt(S.planFloor, x, y);
    if (room && S.placeById[room.id]) chooseDest(room.id);
  }

  // ============================================================ labels
  function drawLabels() {
    const cv = $("ov"), g = cv.getContext("2d"), r = S.r, dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = cv.clientWidth, h = cv.clientHeight;
    if (cv.width !== Math.floor(w * dpr) || cv.height !== Math.floor(h * dpr)) { cv.width = Math.floor(w * dpr); cv.height = Math.floor(h * dpr); }
    g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
    if (!S.labels || !r.vp) return;
    const m = S.model, top = topVisible(), used = [], dest = destId(S.st), here = S.st && S.st.location_id;
    const small = w < 700;
    const place = (txt, sub, x, y, hl, depth) => {
      const fs = clamp(14 - depth / 18, 8.5, small ? 11 : 13);
      g.font = "600 " + fs + "px system-ui,sans-serif";
      const tw = Math.max(g.measureText(txt).width, sub ? g.measureText(sub).width * 0.86 : 0) + 10, th = sub ? fs * 2 + 6 : fs + 7;
      const rc = [x - tw / 2, y - th / 2, tw, th];
      if (!hl && used.some((u) => rc[0] < u[0] + u[2] && rc[0] + rc[2] > u[0] && rc[1] < u[1] + u[3] && rc[1] + rc[3] > u[1])) return;
      used.push(rc);
      g.fillStyle = hl ? "rgba(255,150,40,.95)" : "rgba(14,22,30,.74)"; roundRect(g, rc[0], rc[1], rc[2], rc[3], 6); g.fill();
      g.fillStyle = hl ? "#1a1004" : "#f2f6fa"; g.textAlign = "center"; g.textBaseline = "middle";
      g.fillText(txt, x, rc[1] + (sub ? fs * 0.95 + 2 : th / 2 + 0.5));
      if (sub) { g.font = "400 " + (fs * 0.82) + "px system-ui,sans-serif"; g.fillStyle = hl ? "#3a2406" : "#b8c6d6"; g.fillText(sub, x, rc[1] + fs * 1.95 + 3); }
    };
    const rooms = m.floors[top].rooms.slice().sort((a, b) => (b.id === dest) - (a.id === dest) || b.rect[2] * b.rect[3] - a.rect[2] * a.rect[3]);
    for (const room of rooms) {
      if (room.type === "service") continue;
      const c = m.centre(room), p = r.project([c[0], c[1], visZ(top * H) + 1.2]); if (!p.visible || p.x < -40 || p.x > w + 40 || p.y < -20 || p.y > h + 20) continue;
      const lab = m.label(room);
      place(lab.title, lab.sub, p.x, p.y, room.id === dest || room.id === here && S.route && S.route.active && false, p.depth);
    }
    for (const o of m.data.openings) {
      if (o.floor !== top) continue;
      const into = INTO[o.wall], p = r.project([o.x - into[0] * 0.6, o.y - into[1] * 0.6, visZ(top * H) + (o.type === "entrance" ? 3.9 : 2.7)]);
      if (p.visible) place(o.type === "exit" ? "EXIT" : o.name, "", p.x, p.y, false, p.depth);
    }
  }
  function roundRect(g, x, y, w, h, r) { g.beginPath(); g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r); g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath(); }

  // ============================================================ frame loop
  let lastT = performance.now(), planT = 0, chipT = 0, routeT = 0;
  function frame(now) {
    const dt = Math.min(0.1, (now - lastT) / 1000); lastT = now;
    const m = S.model, L = S.layers, r = S.r; if (!r) return;
    try {
      // person
      const pose = personPose(Math.min(0.5, (now - (frame.prev || now)) / 1000)); frame.prev = now;
      if (pose) { S.personVis = { x: pose.x, y: pose.y, z: pose.z, ff: pose.ff, h: pose.h, state: pose.state }; }
      // visibility + offsets
      for (let i = 0; i < m.nFloors; i++) {
        const vis = floorVisible(i), off = [0, 0, i * S.spread];
        L.floors[i].op.visible = vis; L.floors[i].gl.visible = vis; L.floors[i].op.off = off; L.floors[i].gl.off = off;
      }
      L.roof.visible = S.roof && m.floors.every((f, i) => floorVisible(i)); L.roof.off = [0, 0, m.nFloors * S.spread];
      // lifts
      updateLifts(dt);
      // person layer
      if (S.personVis) {
        const p = S.personVis, pl = L.person;
        pl.visible = true; pl.off = [p.x, p.y, visZ(p.z) + (pose ? pose.bob : 0)]; pl.rot = (p.h || 0) * Math.PI / 180;
      }
      // route (re)build when progress moved
      routeT += dt;
      if (S.route && S.route.active && S.routePath && routeT > 0.12 && S.personVis) {
        routeT = 0; const path = mapPts(S.routePath), s = projectOnPath(path, [S.personVis.x, S.personVis.y, visZ(S.personVis.z)]);
        if (Math.abs(s - lastRouteS) > 0.15) rebuildRoute();
      }
      updateDots(now / 1000);
      const cam = updateCamera(dt);
      // depth of field of the shadow volume follows the exploded building
      r.center[2] = m.H * 1.2 + S.spread * 1.2; r.radius = Math.hypot(m.W, m.D) * 0.62 + m.H * 2 + S.spread * 2.2;
      r.render(cam);
      drawLabels();
      planT += dt; chipT += dt;
      if (planT > 0.2) { planT = 0; drawPlan(); }
      if (chipT > 0.3) { chipT = 0; syncChips(); }
    } catch (e) { showErr("Viewer error: " + e.message); console.error(e); return; }
    requestAnimationFrame(frame);
  }
  function updateLifts(dt) {
    const m = S.model, L = S.layers, P = S.samples.length ? S.samples[S.samples.length - 1].p : null, v = S.personVis;
    for (const lf of L.lifts) {
      const name = lf.def.name; let z = S.cabin[name];
      const pp = v;
      if (pp && (pp.state === "riding_elevator" || pp.state === "waiting_elevator")) {
        const room = liftRoomAt(Math.round(pp.ff), P ? P.x : pp.x, P ? P.y : pp.y);
        if (room && lf.def.rooms.indexOf(room.id) >= 0) {
          if (pp.state === "riding_elevator") z = pp.z - 0.03;
          else { const tz = m.z0(room.floor), sp = 1.5 * Math.max(1, S.nowSpeed); z += clamp(tz - z, -sp * dt, sp * dt); }
        }
      }
      S.cabin[name] = z;
      lf.cabin.visible = S.floorsAny(lf) ; lf.cabin.off = [lf.def.cx, lf.def.cy, visZ(z) + 0.02]; lf.cabin.rot = lf.def.rot;
      for (const d of lf.doors) {
        const key = name + d.def.floor, want = Math.abs(z - m.z0(d.def.floor)) < 0.1 ? 1 : 0, cur = S.doorOpen[key] || 0;
        const nv = cur + clamp(want - cur, -dt * 1.4, dt * 1.4); S.doorOpen[key] = nv;
        const sl = nv * d.def.slide, off = d.def.axis === "x" ? [sl, 0, d.def.floor * S.spread] : [0, sl, d.def.floor * S.spread];
        const vis = floorVisible(d.def.floor);
        d.a.visible = vis; d.b.visible = vis;
        d.a.off = d.def.axis === "x" ? [-sl, 0, off[2]] : [0, -sl, off[2]]; d.b.off = off;
      }
    }
  }
  S.floorsAny = (lf) => lf.doors.some((d) => floorVisible(d.def.floor)) || floorVisible(S.model.nFloors - 1);

  window.__floorCols = null;
  window.addEventListener("load", () => {
    // floor colours for the 2D plan come from the same palette the 3D model uses
    window.__floorCols = { corridor: [0.80, 0.78, 0.74], classroom: [0.74, 0.70, 0.62], computer_lab: [0.58, 0.64, 0.72], office: [0.60, 0.64, 0.68], library: [0.72, 0.58, 0.40], reception: [0.84, 0.82, 0.78], restroom: [0.78, 0.86, 0.90], stairwell: [0.66, 0.66, 0.65], elevator: [0.60, 0.62, 0.65], service: [0.45, 0.46, 0.47] };
    boot();
  });
  window.__viewer = S;                                              // for tests
})();
