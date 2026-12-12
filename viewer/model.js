/* model.js - turns the building data (building_sample.json via /building) into 3D geometry and plan data.
 * Nothing about a particular building is written here: rooms, doors, windows, exits and floors all come from the data,
 * so replacing building_sample.json with the real building changes the 3D model, the 2D plan and the navigation together.
 */
"use strict";
(function (global) {
  const { MeshBuilder } = global.GL3;

  const WALL_EXT = 0.30, WALL_INT = 0.16, SLAB = 0.30;
  const C = {
    wallExt: [0.89, 0.84, 0.75], wallInt: [0.94, 0.93, 0.90], wallTop: [0.80, 0.78, 0.74], slab: [0.74, 0.74, 0.72],
    plinth: [0.42, 0.40, 0.38], pilaster: [0.78, 0.72, 0.62], sill: [0.80, 0.80, 0.78],
    frame: [0.93, 0.93, 0.93], glass: [0.52, 0.74, 0.86], doorWood: [0.50, 0.33, 0.19], doorFrame: [0.34, 0.24, 0.17],
    steel: [0.70, 0.72, 0.75], steelDark: [0.38, 0.40, 0.43], wood: [0.62, 0.45, 0.28], woodDark: [0.40, 0.27, 0.17],
    white: [0.95, 0.95, 0.95], black: [0.12, 0.12, 0.13], exit: [0.10, 0.85, 0.35],
    floor: {
      corridor: [0.80, 0.78, 0.74], classroom: [0.74, 0.70, 0.62], computer_lab: [0.58, 0.64, 0.72], office: [0.60, 0.64, 0.68],
      library: [0.72, 0.58, 0.40], reception: [0.84, 0.82, 0.78], restroom: [0.78, 0.86, 0.90], stairwell: [0.66, 0.66, 0.65],
      elevator: [0.60, 0.62, 0.65], service: [0.45, 0.46, 0.47],
    },
    grass: [0.40, 0.58, 0.34], pave: [0.70, 0.70, 0.68], road: [0.30, 0.31, 0.33],
  };
  const PALETTE = [[0.80, 0.25, 0.22], [0.22, 0.45, 0.75], [0.90, 0.70, 0.20], [0.25, 0.60, 0.40], [0.60, 0.32, 0.62], [0.85, 0.50, 0.20]];

  function rng(seed) {
    let s = seed >>> 0;
    return () => { s += 0x6D2B79F5; let t = s; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  const shade = (c, k) => [Math.min(1, c[0] * k), Math.min(1, c[1] * k), Math.min(1, c[2] * k)];
  const smooth = (x) => { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x); };

  class BuildingModel {
    constructor(data) {
      this.data = data;
      const m = data.meta || {};
      this.name = m.name || "Building";
      this.H = m.floor_height_m || 3.6;
      this.Hw = this.H - SLAB;                                  // clear wall height under the next slab
      this.W = (m.footprint && m.footprint.width) || 48;
      this.D = (m.footprint && m.footprint.depth) || 20;
      this.roomsById = {};
      for (const r of data.rooms) this.roomsById[r.id] = r;
      this.nFloors = data.floors.length;
      this.floors = data.floors.map((f) => this._buildFloor(f));
      this.lifts = this._buildLifts();
      this.site = this._buildSite();
      this.roof = this._buildRoof();
    }

    // ---------------------------------------------------------------- helpers
    z0(f) { return f * this.H; }
    roomsOn(f) { return this.data.rooms.filter((r) => r.floor === f); }
    roomAt(f, x, y) {
      for (const r of this.data.rooms) {
        if (r.floor !== f) continue;
        const [rx, ry, rw, rh] = r.rect;
        if (x >= rx && x <= rx + rw && y >= ry && y <= ry + rh) return r;
      }
      return null;
    }
    centre(r) { return [r.rect[0] + r.rect[2] / 2, r.rect[1] + r.rect[3] / 2]; }
    label(r) {
      if (r.number) return { title: r.number, sub: r.name };
      return { title: r.name, sub: "" };
    }
    // local frame of a room: u runs along the door wall, v runs from the door wall into the room
    frame(r, mb, zf) {
      const [rx, ry, rw, rh] = r.rect;
      const wall = (r.door && r.door.wall) || "S";
      const ns = wall === "N" || wall === "S";
      const L = ns ? rw : rh, Dp = ns ? rh : rw;
      const toW = (u, v) => {
        switch (wall) {
          case "N": return [rx + u, ry + rh - v];
          case "S": return [rx + u, ry + v];
          case "W": return [rx + v, ry + u];
          default: return [rx + rw - v, ry + u];
        }
      };
      return {
        L, Dp, wall, toW,
        box(u0, v0, u1, v1, z0, z1, col, mat) {
          const a = toW(u0, v0), b = toW(u1, v1);
          mb.box(Math.min(a[0], b[0]), Math.min(a[1], b[1]), zf + z0, Math.max(a[0], b[0]), Math.max(a[1], b[1]), zf + z1, col, mat || 0);
        },
        prism(u, v, z0, rad, h, col, rTop) { const p = toW(u, v); mb.prism(p[0], p[1], zf + z0, rad, h, 10, col, rTop === undefined ? rad : rTop); },
        sphere(u, v, z, rad, col) { const p = toW(u, v); mb.sphere(p[0], p[1], zf + z, rad, col, 0, 8, 5); },
        // world rect of a local box
        worldRect(u0, v0, u1, v1) { const a = toW(u0, v0), b = toW(u1, v1); return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])]; },
      };
    }

    // ---------------------------------------------------------------- walls as data (also used by the 2D plan)
    _lines(f) {
      const W = this.W, D = this.D, lines = new Map();
      const key = (o, c) => o + "|" + c.toFixed(3);
      const get = (o, c) => { const k = key(o, c); let l = lines.get(k); if (!l) { l = { orient: o, c: +c.toFixed(3), ints: [], openings: [] }; lines.set(k, l); } return l; };
      const rects = this.roomsOn(f).map((r) => r.rect).concat([[0, 0, W, D]]);
      for (const [x, y, w, h] of rects) {
        get("H", y).ints.push([x, x + w]); get("H", y + h).ints.push([x, x + w]);
        get("V", x).ints.push([y, y + h]); get("V", x + w).ints.push([y, y + h]);
      }
      for (const l of lines.values()) {
        l.ints.sort((p, q) => p[0] - q[0]);
        const merged = [];
        for (const iv of l.ints) {
          const last = merged[merged.length - 1];
          if (last && iv[0] <= last[1] + 1e-6) last[1] = Math.max(last[1], iv[1]); else merged.push([iv[0], iv[1]]);
        }
        l.ints = merged;
        l.ext = (l.orient === "H" && (Math.abs(l.c) < 1e-6 || Math.abs(l.c - D) < 1e-6)) || (l.orient === "V" && (Math.abs(l.c) < 1e-6 || Math.abs(l.c - W) < 1e-6));
      }
      const add = (orient, c, a, b, type, extra) => {
        const l = lines.get(key(orient, c));
        if (!l) { console.warn("opening without wall", type, orient, c); return; }
        l.openings.push(Object.assign({ a, b, type }, extra || {}));
      };
      for (const r of this.roomsOn(f)) {
        const [rx, ry, rw, rh] = r.rect;
        if (r.door) {
          const d = r.door, ns = d.wall === "N" || d.wall === "S";
          const c = ns ? d.y : d.x, mid = ns ? d.x : d.y;
          add(ns ? "H" : "V", c, mid - d.width / 2, mid + d.width / 2, r.type === "elevator" ? "lift" : "door", { room: r.id, wall: d.wall });
        }
        for (const w of r.windows || []) {
          const ns = w.wall === "N" || w.wall === "S";
          const c = { S: ry, N: ry + rh, W: rx, E: rx + rw }[w.wall];
          add(ns ? "H" : "V", c, w.a, w.b, "window", { room: r.id, wall: w.wall });
        }
      }
      for (const o of this.data.openings) {
        if (o.floor !== f) continue;
        const ns = o.wall === "N" || o.wall === "S";
        const c = ns ? o.y : o.x, mid = ns ? o.x : o.y;
        add(ns ? "H" : "V", c, mid - o.width / 2, mid + o.width / 2, o.type, { id: o.id, wall: o.wall, name: o.name });
      }
      for (const l of lines.values()) l.openings.sort((p, q) => p.a - q.a);
      return Array.from(lines.values());
    }

    // ---------------------------------------------------------------- one floor
    _buildFloor(fl) {
      const f = fl.index, zf = this.z0(f), W = this.W, D = this.D, H = this.H, zt = zf + this.Hw;
      const op = new MeshBuilder(), gl = new MeshBuilder();
      const rooms = this.roomsOn(f);
      const lines = this._lines(f);

      // --- floor slab with openings for stairs and lifts coming from the floor below
      const holes = [];
      if (f > 0) for (const r of rooms) {
        if (r.type === "stairwell") { const fr = this.frame(r, op, zf); holes.push(fr.worldRect(0.12, 2.0, fr.L - 0.12, fr.Dp - 0.12)); }
        if (r.type === "elevator") holes.push([r.rect[0] + 0.12, r.rect[1] + 0.12, r.rect[0] + r.rect[2] - 0.12, r.rect[1] + r.rect[3] - 0.12]);
      }
      const xs = [-0.15, W + 0.15], ys = [-0.15, D + 0.15];
      for (const h of holes) { xs.push(h[0], h[2]); ys.push(h[1], h[3]); }
      xs.sort((a, b) => a - b); ys.sort((a, b) => a - b);
      for (let i = 0; i < xs.length - 1; i++) for (let j = 0; j < ys.length - 1; j++) {
        if (xs[i + 1] - xs[i] < 1e-6 || ys[j + 1] - ys[j] < 1e-6) continue;
        const cx = (xs[i] + xs[i + 1]) / 2, cy = (ys[j] + ys[j + 1]) / 2;
        if (holes.some((h) => cx > h[0] && cx < h[2] && cy > h[1] && cy < h[3])) continue;
        op.box(xs[i], ys[j], zf - SLAB, xs[i + 1], ys[j + 1], zf, C.slab, 0, true);
      }

      // --- floor finishes
      const cor = this.data.corridors.filter((c) => c.floor === f);
      for (const c of cor) {
        const [x, y, w, h] = c.rect;
        // large tiles in two tones
        const tile = 1.5;
        for (let tx = 0; tx < w; tx += tile) for (let ty = 0; ty < h; ty += tile) {
          const k = ((Math.round(tx / tile) + Math.round(ty / tile)) % 2) ? 1.0 : 0.94;
          op.box(x + tx, y + ty, zf, Math.min(x + tx + tile, x + w), Math.min(y + ty + tile, y + h), zf + 0.02, shade(C.floor.corridor, k));
        }
      }
      for (const r of rooms) {
        const [x, y, w, h] = r.rect, base = C.floor[r.type] || C.floor.office;
        if (r.type === "restroom" || r.type === "reception") {
          const tile = 1.0;
          for (let tx = 0; tx < w - 1e-6; tx += tile) for (let ty = 0; ty < h - 1e-6; ty += tile) {
            const k = ((Math.round(tx / tile) + Math.round(ty / tile)) % 2) ? 1.0 : 0.93;
            op.box(x + tx, y + ty, zf, Math.min(x + tx + tile, x + w), Math.min(y + ty + tile, y + h), zf + 0.02, shade(base, k));
          }
        } else op.box(x, y, zf, x + w, y + h, zf + 0.02, base);
      }

      // --- walls with door / window / lift / exit openings
      this._walls(op, gl, lines, zf, zt);
      // --- facade details on the ground floor + roof edge band
      if (f === 0) this._plinth(op);
      this._pilasters(op, lines, zf, zt);

      // --- room contents
      const rand = rng(1234 + f * 77);
      for (const r of rooms) this._furnish(op, gl, r, zf, rand);
      // --- stair flights (from this floor up to the next)
      this.stairRooms = this.stairRooms || {};
      for (const r of rooms) if (r.type === "stairwell") {
        this.stairRooms[r.id] = r;
        if (f < this.nFloors - 1) this._flights(op, r, zf);
      }
      // --- exit signs and entrance
      for (const o of this.data.openings) if (o.floor === f) this._opening(op, gl, o, zf, zt);

      return { index: f, number: fl.number, name: fl.name, z0: zf, rooms, lines, opaque: op, glass: gl, holes };
    }

    _plinth(op) {
      const W = this.W, D = this.D, t = 0.12;
      op.box(-0.15 - t, -0.15 - t, -0.30, W + 0.15 + t, -0.15, 0.45, C.plinth);
      op.box(-0.15 - t, D + 0.15, -0.30, W + 0.15 + t, D + 0.15 + t, 0.45, C.plinth);
      op.box(-0.15 - t, -0.15, -0.30, -0.15, D + 0.15, 0.45, C.plinth);
      op.box(W + 0.15, -0.15, -0.30, W + 0.15 + t, D + 0.15, 0.45, C.plinth);
    }

    _pilasters(op, lines, zf, zt) {
      const W = this.W, D = this.D, off = 0.30, w = 0.5;
      const blocked = (orient, c, pos) => {
        const l = lines.find((q) => q.orient === orient && Math.abs(q.c - c) < 1e-3);
        return l && l.openings.some((o) => pos + w / 2 + 0.2 > o.a && pos - w / 2 - 0.2 < o.b);
      };
      for (let x = 0; x <= W + 1e-6; x += 6) {
        const px = Math.min(Math.max(x, w / 2), W - w / 2);
        if (!blocked("H", 0, px)) op.box(px - w / 2, -0.15 - 0.08, zf, px + w / 2, 0.15, zt, C.pilaster);
        if (!blocked("H", D, px)) op.box(px - w / 2, D - 0.15, zf, px + w / 2, D + 0.15 + 0.08, zt, C.pilaster);
      }
      for (const y of [0, D / 2, D]) {
        const py = Math.min(Math.max(y, w / 2), D - w / 2);
        if (!blocked("V", 0, py)) op.box(-0.23, py - w / 2, zf, 0.15, py + w / 2, zt, C.pilaster);
        if (!blocked("V", W, py)) op.box(W - 0.15, py - w / 2, zf, W + 0.23, py + w / 2, zt, C.pilaster);
      }
    }

    _walls(op, gl, lines, zf, zt) {
      const H = this.H;
      for (const l of lines) {
        const t = l.ext ? WALL_EXT : WALL_INT, col = l.ext ? C.wallExt : C.wallInt, ph = t / 2;
        const B = (a, b, z0, z1, colr, th) => {            // a box along the wall line
          const q = th === undefined ? ph : th / 2;
          if (b - a < 1e-4 || z1 - z0 < 1e-4) return;
          if (l.orient === "H") op.box(a, l.c - q, z0, b, l.c + q, z1, colr); else op.box(l.c - q, a, z0, l.c + q, b, z1, colr);
        };
        const G = (a, b, z0, z1, colr, th) => {
          const q = th / 2;
          if (l.orient === "H") gl.box(a, l.c - q, z0, b, l.c + q, z1, colr); else gl.box(l.c - q, a, z0, l.c + q, b, z1, colr);
        };
        for (const [sa, sb] of l.ints) {
          let cur = sa - ph;
          const ops = l.openings.filter((o) => o.a >= sa - 1e-6 && o.b <= sb + 1e-6);
          for (const o of ops) {
            B(cur, o.a, zf, zt, col);
            const w = o.b - o.a;
            if (o.type === "window") {
              const sill = 0.9, top = 2.3;
              B(o.a, o.b, zf, zf + sill, col); B(o.a, o.b, zf + top, zt, col);
              const fw = 0.05;
              B(o.a, o.a + fw, zf + sill, zf + top, C.frame, t + 0.04); B(o.b - fw, o.b, zf + sill, zf + top, C.frame, t + 0.04);
              B(o.a, o.b, zf + sill, zf + sill + fw, C.frame, t + 0.04); B(o.a, o.b, zf + top - fw, zf + top, C.frame, t + 0.04);
              if (w > 1.2) B((o.a + o.b) / 2 - 0.025, (o.a + o.b) / 2 + 0.025, zf + sill, zf + top, C.frame, t + 0.04);
              G(o.a + fw, o.b - fw, zf + sill + fw, zf + top - fw, C.glass, 0.02);
              if (l.ext) B(o.a - 0.06, o.b + 0.06, zf + sill - 0.05, zf + sill, C.sill, t + 0.22);       // outside sill ledge
            } else {
              const h = o.type === "entrance" ? 2.6 : (o.type === "lift" ? 2.2 : 2.1);
              B(o.a, o.b, zf + h, zt, col);
              const fw = 0.06, fc = o.type === "lift" ? C.steel : (o.type === "door" ? C.doorFrame : C.frame);
              B(o.a, o.a + fw, zf, zf + h, fc, t + 0.04); B(o.b - fw, o.b, zf, zf + h, fc, t + 0.04); B(o.a, o.b, zf + h - fw, zf + h, fc, t + 0.04);
              if (o.type === "entrance") {                    // glass doors, side lights
                G(o.a + fw, o.b - fw, zf + h, zt, C.glass, 0.02);
                B(o.a + w / 2 - 0.03, o.a + w / 2 + 0.03, zf, zf + h, C.steelDark, 0.08);
                G(o.a + fw, o.a + w / 2 - 0.03, zf, zf + h - fw, C.glass, 0.02);
                G(o.a + w / 2 + 0.03, o.b - fw, zf, zf + h - fw, C.glass, 0.02);
                B(o.a + fw, o.b - fw, zf + 1.0, zf + 1.05, C.steel, 0.06);
              }
              if (o.type === "door") this._leaf(op, l, o);
            }
            cur = o.b;
          }
          B(cur, sb + ph, zf, zt, col);
        }
        // darker cap so the wall top reads clearly in plan-like views
        for (const [sa, sb] of l.ints) {
          if (l.orient === "H") op.box(sa - ph, l.c - ph, zt, sb + ph, l.c + ph, zt + 0.02, C.wallTop);
          else op.box(l.c - ph, sa - ph, zt, l.c + ph, sb + ph, zt + 0.02, C.wallTop);
        }
      }
    }

    // an open door leaf, swung 80 degrees into the room
    _leaf(op, l, o) {
      const r = this.roomsById[o.room]; if (!r) return;
      const zf = this._curZf;
      const into = { N: [0, -1], S: [0, 1], W: [1, 0], E: [-1, 0] }[o.wall];
      const dir = l.orient === "H" ? [1, 0] : [0, 1];
      const wd = (o.b - o.a) - 0.1, ang = 80 * Math.PI / 180;
      const hinge = l.orient === "H" ? [o.a + 0.03, l.c] : [l.c, o.a + 0.03];
      const d = [Math.cos(ang) * dir[0] + Math.sin(ang) * into[0], Math.cos(ang) * dir[1] + Math.sin(ang) * into[1]];
      const cx = hinge[0] + d[0] * wd / 2, cy = hinge[1] + d[1] * wd / 2;
      const col = r.type === "service" ? C.steelDark : C.doorWood;
      op.boxR(cx, cy, this._curZf, wd, 0.04, 2.02, Math.atan2(d[1], d[0]), col);
      // handle
      op.boxR(hinge[0] + d[0] * (wd - 0.12) + into[0] * 0, hinge[1] + d[1] * (wd - 0.12), this._curZf + 1.0, 0.1, 0.07, 0.03, Math.atan2(d[1], d[0]), C.steel);
    }

    // exit signs, canopy and steps at the entrance
    _opening(op, gl, o, zf, zt) {
      const into = { N: [0, -1], S: [0, 1], W: [1, 0], E: [-1, 0] }[o.wall];
      const ns = o.wall === "N" || o.wall === "S";
      if (o.type === "exit") {
        const px = o.x + into[0] * 0.25, py = o.y + into[1] * 0.25;
        op.boxR(px, py, zf + 2.2, ns ? 0.6 : 0.06, ns ? 0.06 : 0.6, 0.22, 0, C.exit, 1);
        op.boxR(px, py, zf + 2.2, ns ? 0.64 : 0.05, ns ? 0.05 : 0.64, 0.26, 0, C.white);
        // green running-man panel on the door itself
      }
      if (o.type === "entrance" && zf < 0.01) {
        const out = [-into[0], -into[1]], w = o.width + 2.0, dep = 2.4;
        const cx = o.x + out[0] * dep / 2, cy = o.y + out[1] * dep / 2;
        op.boxR(cx, cy, 3.0, ns ? w : dep, ns ? dep : w, 0.18, 0, C.wallTop);
        op.boxR(cx, cy, 3.18, ns ? w + 0.1 : dep + 0.1, ns ? dep + 0.1 : w + 0.1, 0.06, 0, C.steelDark);
        for (const s of [-1, 1]) {
          const px = o.x + out[0] * (dep - 0.25) + (ns ? s * (w / 2 - 0.2) : 0), py = o.y + out[1] * (dep - 0.25) + (ns ? 0 : s * (w / 2 - 0.2));
          op.boxR(px, py, 0, 0.22, 0.22, 3.0, 0, C.pilaster);
        }
        for (let i = 0; i < 3; i++) {                        // steps down to the ground
          const d = 0.35 + i * 0.35, h = 0.30 - i * 0.10;
          op.boxR(o.x + out[0] * (d / 2 + (i === 0 ? 0 : 0.35 * i)) , o.y + out[1] * (d / 2 + (i === 0 ? 0 : 0.35 * i)), -0.30, ns ? w : d, ns ? d : w, h, 0, C.pave);
        }
        // illuminated name board above the canopy
        op.boxR(cx, cy - (ns ? out[1] * 0.0 : 0), 3.24, ns ? 3.2 : 0.2, ns ? 0.2 : 3.2, 0.5, 0, [0.14, 0.32, 0.62], 1);
      }
    }

    // ---------------------------------------------------------------- stairs: two flights around a landing
    stairLayout(r) {
      const fr = this.frame(r, new MeshBuilder(), 0), L = fr.L, Dp = fr.Dp;
      const v0 = 2.0, v1 = Dp - 1.8;
      return { L, Dp, v0, v1, uA: L / 4, uB: 3 * L / 4, fr };
    }
    _flights(op, r, zf) {
      const S = this.stairLayout(r), fr = this.frame(r, op, zf), H = this.H, n = 12, rise = H / 2 / n, run = (S.v1 - S.v0) / n;
      const wA = [0.3, S.L / 2 - 0.08], wB = [S.L / 2 + 0.08, S.L - 0.3];
      for (let i = 0; i < n; i++) {                            // flight A: up and away from the door
        const top = (i + 1) * rise;
        fr.box(wA[0], S.v0 + i * run, wA[1], S.v0 + (i + 1) * run, top - 0.2, top, C.floor.stairwell);
        fr.box(wA[0], S.v0 + i * run, wA[1], S.v0 + (i + 1) * run + 0.001, top - 0.02, top + 0.0, [0.85, 0.85, 0.84]);
        // flight B: up and back towards the door
        const topB = H / 2 + (i + 1) * rise, vB = S.v1 - i * run;
        fr.box(wB[0], vB - run, wB[1], vB, topB - 0.2, topB, C.floor.stairwell);
        fr.box(wB[0], vB - run, wB[1], vB, topB - 0.02, topB, [0.85, 0.85, 0.84]);
      }
      fr.box(0.3, S.v1, S.L - 0.3, S.Dp - 0.1, H / 2 - 0.2, H / 2, C.slab);               // rear landing
      const rail = C.steelDark;
      for (let k = 0; k <= 6; k++) {                                                      // posts + handrails along the open side
        const v = S.v0 + (S.v1 - S.v0) * k / 6, zA = (k / 6) * H / 2, zB = H - (k / 6) * H / 2;
        fr.box(wA[1] - 0.03, v - 0.015, wA[1], v + 0.015, zA, zA + 0.9, rail);
        fr.box(wB[0], v - 0.015, wB[0] + 0.03, v + 0.015, zB, zB + 0.9, rail);
      }
      for (let k = 0; k < 6; k++) {
        const v0 = S.v0 + (S.v1 - S.v0) * k / 6, v1 = S.v0 + (S.v1 - S.v0) * (k + 1) / 6;
        fr.box(wA[1] - 0.03, v0, wA[1], v1, (k / 6) * H / 2 + 0.88, ((k + 1) / 6) * H / 2 + 0.92, rail);
        fr.box(wB[0], v0, wB[0] + 0.03, v1, H - ((k + 1) / 6) * H / 2 + 0.88, H - (k / 6) * H / 2 + 0.92, rail);
      }
    }
    // path of the person through the stairwell, g = 0 (this floor) .. 1 (next floor)
    stairPoint(r, g) {
      const S = this.stairLayout(r), H = this.H;
      const lenF = S.v1 - S.v0, lenL = S.uB - S.uA, tot = 2 * lenF + lenL;
      const fa = lenF / tot, fl = lenL / tot;
      let u, v, z;
      if (g <= fa) { const s = g / fa; u = S.uA; v = S.v0 + s * lenF; z = s * H / 2; }
      else if (g <= fa + fl) { const s = (g - fa) / fl; u = S.uA + s * lenL; v = S.v1; z = H / 2; }
      else { const s = (g - fa - fl) / fa; u = S.uB; v = S.v1 - s * lenF; z = H / 2 + s * H / 2; }
      const w = S.fr.toW(u, v), c = this.centre(r), e = 0.12;
      let bx = w[0], by = w[1];
      const b = g < e ? smooth(g / e) : (g > 1 - e ? smooth((1 - g) / e) : 1);
      return [c[0] + (bx - c[0]) * b, c[1] + (by - c[1]) * b, z + 0.02];
    }

    // ---------------------------------------------------------------- furniture
    _furnish(op, gl, r, zf, rand) {
      this._curZf = zf;
      const fr = this.frame(r, op, zf + 0.02), L = fr.L, Dp = fr.Dp, m = 0.14;
      const desk = (u, v, w, d, col) => {                    // table: top + two side panels
        fr.box(u - w / 2, v - d / 2, u + w / 2, v + d / 2, 0.72, 0.76, col || C.wood);
        fr.box(u - w / 2 + 0.03, v - d / 2 + 0.03, u - w / 2 + 0.07, v + d / 2 - 0.03, 0, 0.72, C.steelDark);
        fr.box(u + w / 2 - 0.07, v - d / 2 + 0.03, u + w / 2 - 0.03, v + d / 2 - 0.03, 0, 0.72, C.steelDark);
      };
      const chair = (u, v, col) => {                         // seat + back, facing the far wall
        fr.box(u - 0.2, v - 0.2, u + 0.2, v + 0.2, 0.43, 0.47, col);
        fr.box(u - 0.2, v - 0.22, u + 0.2, v - 0.18, 0.47, 0.85, col);
        fr.box(u - 0.025, v - 0.025, u + 0.025, v + 0.025, 0, 0.43, C.steelDark);
      };
      const chairF = (u, v, col) => {                        // chair turned to face the door side
        fr.box(u - 0.2, v - 0.2, u + 0.2, v + 0.2, 0.43, 0.47, col);
        fr.box(u - 0.2, v + 0.18, u + 0.2, v + 0.22, 0.47, 0.85, col);
        fr.box(u - 0.025, v - 0.025, u + 0.025, v + 0.025, 0, 0.43, C.steelDark);
      };
      const plant = (u, v) => { fr.prism(u, v, 0, 0.17, 0.35, [0.55, 0.35, 0.25]); fr.sphere(u, v, 0.75, 0.32, [0.22, 0.5, 0.25]); };
      const board = (u0, u1) => { fr.box(u0, Dp - m - 0.04, u1, Dp - m, 0.95, 2.15, C.white); fr.box(u0 - 0.03, Dp - m - 0.05, u1 + 0.03, Dp - m, 0.92, 0.95, C.steelDark); fr.box(u0 - 0.03, Dp - m - 0.05, u1 + 0.03, Dp - m, 2.15, 2.18, C.steelDark); };

      switch (r.type) {
        case "classroom": {
          if (r.name.indexOf("Seminar") >= 0) {
            board(L * 0.2, L * 0.8);
            fr.box(L / 2 - 2.2, Dp / 2 + 0.8, L / 2 + 2.2, Dp / 2 + 2.2, 0.72, 0.78, C.woodDark);
            fr.box(L / 2 - 2.0, Dp / 2 + 1.2, L / 2 + 2.0, Dp / 2 + 1.8, 0, 0.72, C.steelDark);
            for (let i = 0; i < 5; i++) for (const s of [-1, 1]) {
              const u = L / 2 - 1.8 + i * 0.9, v = Dp / 2 + 1.5 + s * 1.0;
              (s > 0 ? chairF : chair)(u, v, PALETTE[(i + (s > 0 ? 1 : 0)) % PALETTE.length]);
            }
            break;
          }
          board(L * 0.2, L * 0.8);
          desk(L / 2, Dp - 1.6, 1.8, 0.75, C.woodDark); chairF(L / 2, Dp - 2.25, C.steelDark);
          const rows = Math.max(0, Math.floor((Dp - 4.0) / 1.2));
          const side = (L - 1.5) / 2, cols = Math.max(1, Math.floor((side - 0.5) / 1.35));
          for (let i = 0; i < rows; i++) for (const sgn of [-1, 1]) for (let c = 0; c < cols; c++) {
            const u = L / 2 + sgn * (0.75 + 0.6 + c * 1.35), v = 1.9 + i * 1.2;
            desk(u, v, 1.2, 0.5, C.wood); chair(u, v - 0.55, PALETTE[(i + c) % PALETTE.length]);
          }
          break;
        }
        case "computer_lab": {
          board(L * 0.25, L * 0.75);
          const rows = Math.max(1, Math.floor((Dp - 3.0) / 2.0)), per = Math.max(1, Math.floor(((L - 1.6) / 2 - 0.4) / 1.2));
          for (let i = 0; i < rows; i++) for (const sgn of [-1, 1]) {
            const cu = L / 2 + sgn * (0.8 + per * 1.2 / 2);
            desk(cu, 2.4 + i * 2.0, per * 1.2, 0.8, C.steel);
            for (let k = 0; k < per; k++) {
              const u = cu - per * 1.2 / 2 + 0.6 + k * 1.2, v = 2.4 + i * 2.0;
              fr.box(u - 0.26, v + 0.12, u + 0.26, v + 0.17, 0.78, 1.12, C.black);
              fr.box(u - 0.24, v + 0.105, u + 0.24, v + 0.12, 0.80, 1.10, [0.30, 0.55, 0.90], 1);
              fr.box(u - 0.04, v + 0.13, u + 0.04, v + 0.2, 0.76, 0.80, C.black);
              fr.box(u - 0.2, v - 0.25, u + 0.2, v - 0.12, 0.76, 0.785, [0.2, 0.2, 0.22]);
              chair(u, v - 0.6, PALETTE[(k + i) % PALETTE.length]);
            }
          }
          break;
        }
        case "library": {
          const sh = (u0, u1, v) => {
            fr.box(u0, v - 0.2, u1, v + 0.2, 0, 2.0, C.woodDark);
            for (const side of [-1, 1]) {
              const vf = v + side * 0.2;
              for (let lv = 0; lv < 5; lv++) {
                let u = u0 + 0.05;
                while (u < u1 - 0.1) {
                  const w = Math.min(0.2 + rand() * 0.5, u1 - 0.05 - u), col = PALETTE[Math.floor(rand() * PALETTE.length)];
                  const z0 = 0.15 + lv * 0.37;
                  fr.box(u, Math.min(vf, vf + side * 0.02), u + w * 0.92, Math.max(vf, vf + side * 0.02), z0, z0 + 0.28, shade(col, 0.85 + rand() * 0.3));
                  u += w;
                }
              }
            }
          };
          const n = Math.max(1, Math.floor((Dp - 3.8) / 1.9));
          for (let i = 0; i < n; i++) { sh(0.5, L / 2 - 0.7, 1.7 + i * 1.9); sh(L / 2 + 0.7, L - 0.5, 1.7 + i * 1.9); }
          const tv = Dp - 1.6;
          for (const cu of [L * 0.27, L * 0.73]) {
            desk(cu, tv, 2.0, 1.0, C.wood);
            for (const du of [-0.5, 0.5]) { chair(cu + du, tv - 0.8, C.steelDark); chairF(cu + du, tv + 0.8, C.steelDark); }
          }
          fr.box(0.2, 0.6, 2.0, 1.2, 0, 1.0, C.wood);       // loans desk
          break;
        }
        case "office": {
          desk(1.7, Dp - 1.2, 1.7, 0.8, C.woodDark); chairF(1.7, Dp - 1.9, [0.2, 0.2, 0.25]);
          fr.box(1.35, Dp - 1.0, 1.95, Dp - 0.9, 0.78, 1.1, C.black); fr.box(1.37, Dp - 1.01, 1.93, Dp - 1.0, 0.8, 1.08, [0.3, 0.55, 0.9], 1);
          chair(1.2, Dp - 0.45, [0.5, 0.5, 0.55]);
          fr.box(L - 0.7, 2.0, L - m, Dp - 2.0, 0, 1.8, C.wood);        // cabinets
          fr.box(L - 0.7, 2.0, L - 0.66, Dp - 2.0, 0.9, 0.95, C.steel);
          plant(L - 0.45, 1.0);
          break;
        }
        case "reception": {
          fr.box(0.9, 3.0, 4.2, 3.55, 0, 1.1, C.woodDark); fr.box(0.9, 3.0, 4.2, 3.55, 1.1, 1.14, C.white);
          fr.box(0.9, 3.55, 1.45, 5.2, 0, 1.1, C.woodDark); fr.box(0.9, 3.55, 1.45, 5.2, 1.1, 1.14, C.white);
          fr.box(1.0, 3.4, 1.4, 3.5, 1.14, 1.4, C.black);
          chair(2.6, 4.1, [0.2, 0.2, 0.25]);
          fr.box(L - 3.6, 2.0, L - 0.6, 2.8, 0.0, 0.42, [0.2, 0.35, 0.55]); fr.box(L - 3.6, 2.6, L - 0.6, 2.8, 0.42, 0.85, [0.2, 0.35, 0.55]);
          fr.box(L - 3.6, 5.2, L - 0.6, 6.0, 0.0, 0.42, [0.2, 0.35, 0.55]); fr.box(L - 3.6, 5.2, L - 0.6, 5.4, 0.42, 0.85, [0.2, 0.35, 0.55]);
          fr.box(L - 2.4, 3.6, L - 1.2, 4.6, 0.0, 0.35, C.woodDark);
          plant(0.6, 1.0); plant(L - 0.6, Dp - 0.8); plant(0.6, Dp - 0.8);
          fr.box(L * 0.25, Dp - m - 0.05, L * 0.45, Dp - m, 1.2, 2.3, [0.14, 0.32, 0.62], 1);   // wall sign panel
          break;
        }
        case "restroom": {
          const n = Math.max(2, Math.floor(L / 1.1)), sw = (L - 0.4) / n;
          for (let i = 0; i <= n; i++) fr.box(0.2 + i * sw - 0.02, Dp - 1.9, 0.2 + i * sw + 0.02, Dp - m, 0.15, 1.95, [0.74, 0.78, 0.82]);
          for (let i = 0; i < n; i++) {
            const uc = 0.2 + (i + 0.5) * sw;
            fr.box(0.2 + i * sw + 0.05, Dp - 1.92, 0.2 + (i + 1) * sw - 0.05, Dp - 1.9, 0.15, 1.9, [0.80, 0.55, 0.30]);
            fr.box(uc - 0.2, Dp - 0.9, uc + 0.2, Dp - 0.35, 0, 0.4, C.white); fr.box(uc - 0.18, Dp - 0.45, uc + 0.18, Dp - 0.25, 0.4, 0.85, C.white);
          }
          fr.box(0.15, 1.8, 0.75, 4.8, 0, 0.85, C.white);
          for (const v of [2.6, 4.0]) { fr.box(0.2, v - 0.25, 0.6, v + 0.25, 0.85, 0.93, [0.88, 0.9, 0.92]); fr.box(0.15, v - 0.4, 0.2, v + 0.4, 1.15, 1.95, [0.75, 0.88, 0.96], 1); }
          break;
        }
        case "stairwell": break;
        case "elevator": break;
        case "service": {
          for (let i = 0; i < 3; i++) fr.prism(1.0 + i * 1.4, Dp - 1.2, 0, 0.5, 1.8, [0.55, 0.62, 0.7]);
          fr.box(L - 1.0, 0.6, L - 0.2, Dp - 0.6, 0, 2.0, [0.35, 0.4, 0.45]);
          for (let i = 0; i < 4; i++) fr.box(0.5, 0.6 + i * 1.2, 2.4, 0.9 + i * 1.2, 0, 0.8, [0.9, 0.62, 0.15]);
          break;
        }
        default: break;
      }
    }

    // ---------------------------------------------------------------- lifts (cabin + sliding doors move at runtime)
    _buildLifts() {
      const lifts = [], byName = {};
      for (const r of this.data.rooms) if (r.type === "elevator") (byName[r.name] = byName[r.name] || []).push(r);
      for (const name of Object.keys(byName)) {
        const rs = byName[name].sort((a, b) => a.floor - b.floor), r0 = rs[0], c = this.centre(r0);
        const wall = (r0.door && r0.door.wall) || "S", front = { N: [0, 1], S: [0, -1], W: [-1, 0], E: [1, 0] }[wall];
        const rot = Math.atan2(front[1], front[0]);
        const cab = new MeshBuilder(), K = [0.78, 0.80, 0.82];
        const cw = Math.min(r0.rect[2], r0.rect[3]) - 0.5;                           // cabin size: shaft minus clearance
        const dep = cw, wid = cw - 0.1;
        // local frame: +x = towards the door, y = sideways
        cab.boxR(0, 0, 0, dep, wid, 0.06, 0, [0.55, 0.57, 0.6]);
        cab.boxR(-dep / 2 + 0.03, 0, 0.06, 0.06, wid, 2.15, 0, K);
        cab.boxR(0, wid / 2 - 0.03, 0.06, dep, 0.06, 2.15, 0, K);
        cab.boxR(0, -wid / 2 + 0.03, 0.06, dep, 0.06, 2.15, 0, K);
        cab.boxR(0, 0, 2.21, dep, wid, 0.06, 0, [0.55, 0.57, 0.6]);
        cab.boxR(0, 0, 2.15, dep * 0.6, wid * 0.6, 0.03, 0, [1, 1, 0.9], 1);
        cab.boxR(-dep / 2 + 0.07, 0, 0.95, 0.03, wid - 0.2, 0.05, 0, C.steelDark);
        cab.boxR(dep / 2 - 0.1, -wid / 2 + 0.2, 1.1, 0.04, 0.1, 0.25, 0, C.steelDark);
        const doors = [];
        for (const r of rs) {
          const d = r.door, ns = d.wall === "N" || d.wall === "S", w = d.width, pm = new MeshBuilder(), pn = new MeshBuilder();
          const mid = ns ? d.x : d.y, c0 = ns ? d.y : d.x, pw = w / 2 - 0.04;
          const z = this.z0(r.floor);
          const pa = ns ? [mid - w / 4, c0, pw, 0.05] : [c0, mid - w / 4, 0.05, pw];
          const pb = ns ? [mid + w / 4, c0, pw, 0.05] : [c0, mid + w / 4, 0.05, pw];
          pm.boxR(pa[0], pa[1], z, pa[2], pa[3], 2.12, 0, C.steel);
          pn.boxR(pb[0], pb[1], z, pb[2], pb[3], 2.12, 0, C.steel);
          doors.push({ floor: r.floor, room: r.id, a: pm, b: pn, axis: ns ? "x" : "y", slide: w / 2 - 0.04 });
        }
        lifts.push({ name, room0: r0.id, rooms: rs.map((r) => r.id), cx: c[0], cy: c[1], rot, cabin: cab, doors, size: cw });
      }
      return lifts;
    }

    // ---------------------------------------------------------------- ground, paving, trees
    _buildSite() {
      const b = new MeshBuilder(), W = this.W, D = this.D, g = -0.30;
      b.box(-200, -200, g - 0.05, 260, 220, g, C.grass, 0);
      b.box(-6, -7, g, W + 6, D + 6, g + 0.02, C.pave);                         // paving round the building
      b.box(W / 2 - 2.2, -24, g, W / 2 + 2.2, -7, g + 0.02, C.pave);           // entrance path
      b.box(-30, -34, g, 90, -24, g + 0.02, C.road); b.box(-30, -29.2, g + 0.021, 90, -28.8, g + 0.022, [0.9, 0.85, 0.3]);
      const rand = rng(99);
      const tree = (x, y, s) => { b.prism(x, y, g, 0.18 * s, 2.2 * s, 6, [0.38, 0.27, 0.18]); b.sphere(x, y, g + 3.4 * s, 1.7 * s, [0.2 + rand() * 0.1, 0.45 + rand() * 0.15, 0.22], 0, 9, 6); };
      for (let x = -3; x <= W + 3; x += 9) { tree(x, -4.5, 0.9 + rand() * 0.4); }
      for (let x = 2; x <= W; x += 11) tree(x, D + 4, 1.0 + rand() * 0.4);
      for (const [x, y] of [[-12, 6], [-13, 16], [W + 12, 4], [W + 13, 14], [-18, -12], [W + 20, -14]]) tree(x, y, 1.2 + rand() * 0.5);
      for (const x of [W / 2 - 6, W / 2 + 6]) { b.box(x - 0.8, -6.2, g, x + 0.8, -5.6, g + 0.45, C.woodDark); b.box(x - 0.8, -6.2, g + 0.45, x + 0.8, -6.1, g + 0.9, C.woodDark); }
      for (const x of [W / 2 - 3, W / 2 + 3]) { b.prism(x, -9, g, 0.05, 3.6, 6, C.steelDark); b.sphere(x, -9, g + 3.7, 0.18, [1, 0.95, 0.8], 1); }
      return b;
    }

    _buildRoof() {
      const b = new MeshBuilder(), W = this.W, D = this.D, z = this.z0(this.nFloors) - SLAB, t = 0.5;
      b.box(-0.2, -0.2, z, W + 0.2, D + 0.2, z + SLAB, C.slab, 0, true);
      b.box(-0.2, -0.2, z + SLAB, W + 0.2, 0.0, z + SLAB + t, C.wallTop); b.box(-0.2, D, z + SLAB, W + 0.2, D + 0.2, z + SLAB + t, C.wallTop);
      b.box(-0.2, 0, z + SLAB, 0, D, z + SLAB + t, C.wallTop); b.box(W, 0, z + SLAB, W + 0.2, D, z + SLAB + t, C.wallTop);
      b.box(0, 0, z + SLAB, W, D, z + SLAB + 0.03, [0.45, 0.46, 0.48]);
      return b;
    }
  }

  global.BuildingModel = BuildingModel;
})(window);
