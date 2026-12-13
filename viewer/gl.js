/* gl.js - small self-contained WebGL renderer (no libraries, works offline).
 * Coordinates: x = east, y = north, z = up (metres).
 * Provides: M4 (matrices), MeshBuilder (boxes, prisms, spheres, quads), Renderer (lighting, shadows, picking helpers).
 */
"use strict";
(function (global) {

  // ------------------------------------------------------------------ vectors / matrices
  const V = {
    sub: (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]],
    add: (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]],
    mul: (a, s) => [a[0] * s, a[1] * s, a[2] * s],
    dot: (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2],
    cross: (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
    len: (a) => Math.hypot(a[0], a[1], a[2]),
    norm: (a) => { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; },
  };

  const M4 = {
    mul(a, b) {
      const o = new Float32Array(16);
      for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
        let s = 0; for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k];
        o[c * 4 + r] = s;
      }
      return o;
    },
    persp(fovy, asp, n, f) {
      const t = 1 / Math.tan(fovy / 2), o = new Float32Array(16);
      o[0] = t / asp; o[5] = t; o[10] = (f + n) / (n - f); o[11] = -1; o[14] = 2 * f * n / (n - f);
      return o;
    },
    ortho(l, r, b, t, n, f) {
      const o = new Float32Array(16);
      o[0] = 2 / (r - l); o[5] = 2 / (t - b); o[10] = -2 / (f - n);
      o[12] = -(r + l) / (r - l); o[13] = -(t + b) / (t - b); o[14] = -(f + n) / (f - n); o[15] = 1;
      return o;
    },
    lookAt(e, c, up) {
      const z = V.norm(V.sub(e, c)), x = V.norm(V.cross(up, z)), y = V.cross(z, x), o = new Float32Array(16);
      o[0] = x[0]; o[4] = x[1]; o[8] = x[2]; o[12] = -V.dot(x, e);
      o[1] = y[0]; o[5] = y[1]; o[9] = y[2]; o[13] = -V.dot(y, e);
      o[2] = z[0]; o[6] = z[1]; o[10] = z[2]; o[14] = -V.dot(z, e);
      o[15] = 1;
      return o;
    },
    invert(m) {
      const o = new Float32Array(16);
      const a00 = m[0], a01 = m[1], a02 = m[2], a03 = m[3], a10 = m[4], a11 = m[5], a12 = m[6], a13 = m[7],
        a20 = m[8], a21 = m[9], a22 = m[10], a23 = m[11], a30 = m[12], a31 = m[13], a32 = m[14], a33 = m[15];
      const b00 = a00 * a11 - a01 * a10, b01 = a00 * a12 - a02 * a10, b02 = a00 * a13 - a03 * a10,
        b03 = a01 * a12 - a02 * a11, b04 = a01 * a13 - a03 * a11, b05 = a02 * a13 - a03 * a12,
        b06 = a20 * a31 - a21 * a30, b07 = a20 * a32 - a22 * a30, b08 = a20 * a33 - a23 * a30,
        b09 = a21 * a32 - a22 * a31, b10 = a21 * a33 - a23 * a31, b11 = a22 * a33 - a23 * a32;
      let det = b00 * b11 - b01 * b10 + b02 * b09 + b03 * b08 - b04 * b07 + b05 * b06;
      if (!det) return null;
      det = 1 / det;
      o[0] = (a11 * b11 - a12 * b10 + a13 * b09) * det; o[1] = (a02 * b10 - a01 * b11 - a03 * b09) * det;
      o[2] = (a31 * b05 - a32 * b04 + a33 * b03) * det; o[3] = (a22 * b04 - a21 * b05 - a23 * b03) * det;
      o[4] = (a12 * b08 - a10 * b11 - a13 * b07) * det; o[5] = (a00 * b11 - a02 * b08 + a03 * b07) * det;
      o[6] = (a32 * b02 - a30 * b05 - a33 * b01) * det; o[7] = (a20 * b05 - a22 * b02 + a23 * b01) * det;
      o[8] = (a10 * b10 - a11 * b08 + a13 * b06) * det; o[9] = (a01 * b08 - a00 * b10 - a03 * b06) * det;
      o[10] = (a30 * b04 - a31 * b02 + a33 * b00) * det; o[11] = (a21 * b02 - a20 * b04 - a23 * b00) * det;
      o[12] = (a11 * b07 - a10 * b09 - a12 * b06) * det; o[13] = (a00 * b09 - a01 * b07 + a02 * b06) * det;
      o[14] = (a31 * b01 - a30 * b03 - a32 * b00) * det; o[15] = (a20 * b03 - a21 * b01 + a22 * b00) * det;
      return o;
    },
    apply(m, p) {            // returns [x,y,z,w]
      return [m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12], m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13],
        m[2] * p[0] + m[6] * p[1] + m[10] * p[2] + m[14], m[3] * p[0] + m[7] * p[1] + m[11] * p[2] + m[15]];
    },
  };

  // ------------------------------------------------------------------ geometry builder
  // vertex = pos(3) normal(3) colour(3) material(1)   material: 0 lit, 1 emissive (no lighting)
  class MeshBuilder {
    constructor() { this.v = []; }
    get count() { return this.v.length / 10; }
    tri(a, b, c, n, col, mat) {
      const v = this.v;
      v.push(a[0], a[1], a[2], n[0], n[1], n[2], col[0], col[1], col[2], mat,
        b[0], b[1], b[2], n[0], n[1], n[2], col[0], col[1], col[2], mat,
        c[0], c[1], c[2], n[0], n[1], n[2], col[0], col[1], col[2], mat);
    }
    quad(a, b, c, d, n, col, mat = 0) { this.tri(a, b, c, n, col, mat); this.tri(a, c, d, n, col, mat); }
    // axis-aligned box from corner to corner. bottom face only if asked.
    box(x0, y0, z0, x1, y1, z1, col, mat = 0, bottom = false) {
      if (x1 < x0) [x0, x1] = [x1, x0];
      if (y1 < y0) [y0, y1] = [y1, y0];
      if (z1 < z0) [z0, z1] = [z1, z0];
      this.quad([x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1], [0, 0, 1], col, mat);
      this.quad([x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1], [0, -1, 0], col, mat);
      this.quad([x1, y0, z0], [x1, y1, z0], [x1, y1, z1], [x1, y0, z1], [1, 0, 0], col, mat);
      this.quad([x1, y1, z0], [x0, y1, z0], [x0, y1, z1], [x1, y1, z1], [0, 1, 0], col, mat);
      this.quad([x0, y1, z0], [x0, y0, z0], [x0, y0, z1], [x0, y1, z1], [-1, 0, 0], col, mat);
      if (bottom) this.quad([x0, y1, z0], [x1, y1, z0], [x1, y0, z0], [x0, y0, z0], [0, 0, -1], col, mat);
    }
    // box centred on (cx,cy), size sx*sy*sz starting at height z0, rotated rot radians around the vertical axis
    boxR(cx, cy, z0, sx, sy, sz, rot, col, mat = 0) {
      const c = Math.cos(rot), s = Math.sin(rot), hx = sx / 2, hy = sy / 2, z1 = z0 + sz;
      const P = (lx, ly, z) => [cx + lx * c - ly * s, cy + lx * s + ly * c, z];
      const N = (lx, ly) => [lx * c - ly * s, lx * s + ly * c, 0];
      this.quad(P(-hx, -hy, z1), P(hx, -hy, z1), P(hx, hy, z1), P(-hx, hy, z1), [0, 0, 1], col, mat);
      this.quad(P(-hx, -hy, z0), P(hx, -hy, z0), P(hx, -hy, z1), P(-hx, -hy, z1), N(0, -1), col, mat);
      this.quad(P(hx, -hy, z0), P(hx, hy, z0), P(hx, hy, z1), P(hx, -hy, z1), N(1, 0), col, mat);
      this.quad(P(hx, hy, z0), P(-hx, hy, z0), P(-hx, hy, z1), P(hx, hy, z1), N(0, 1), col, mat);
      this.quad(P(-hx, hy, z0), P(-hx, -hy, z0), P(-hx, -hy, z1), P(-hx, hy, z1), N(-1, 0), col, mat);
    }
    // upright cylinder / cone / truncated cone
    prism(cx, cy, z0, r, h, n, col, rTop = r, mat = 0) {
      const dz = r - rTop;
      for (let i = 0; i < n; i++) {
        const a0 = i / n * Math.PI * 2, a1 = (i + 1) / n * Math.PI * 2;
        const c0 = Math.cos(a0), s0 = Math.sin(a0), c1 = Math.cos(a1), s1 = Math.sin(a1);
        const p0 = [cx + c0 * r, cy + s0 * r, z0], p1 = [cx + c1 * r, cy + s1 * r, z0];
        const q0 = [cx + c0 * rTop, cy + s0 * rTop, z0 + h], q1 = [cx + c1 * rTop, cy + s1 * rTop, z0 + h];
        const nz = h > 0 ? dz / h : 0;
        const n0 = V.norm([c0, s0, nz]), n1 = V.norm([c1, s1, nz]);
        this.tri(p0, p1, q1, n0, col, mat); this.tri(p0, q1, q0, n1, col, mat);
        if (rTop > 0) this.tri([cx, cy, z0 + h], q0, q1, [0, 0, 1], col, mat);
      }
    }
    sphere(cx, cy, cz, r, col, mat = 0, seg = 8, rings = 5) {
      for (let j = 0; j < rings; j++) {
        const t0 = j / rings * Math.PI, t1 = (j + 1) / rings * Math.PI;
        for (let i = 0; i < seg; i++) {
          const a0 = i / seg * Math.PI * 2, a1 = (i + 1) / seg * Math.PI * 2;
          const P = (t, a) => [Math.sin(t) * Math.cos(a), Math.sin(t) * Math.sin(a), Math.cos(t)];
          const p00 = P(t0, a0), p01 = P(t0, a1), p10 = P(t1, a0), p11 = P(t1, a1);
          const w = (p) => [cx + p[0] * r, cy + p[1] * r, cz + p[2] * r];
          if (j > 0) this.tri(w(p00), w(p10), w(p01), V.norm(V.add(V.add(p00, p10), p01)), col, mat);
          if (j < rings - 1) this.tri(w(p01), w(p10), w(p11), V.norm(V.add(V.add(p01, p10), p11)), col, mat);
        }
      }
    }
    // flat strip from p to q (3D points), width w; double crossing quads when the strip is not horizontal
    ribbon(p, q, w, col, mat = 1) {
      const d = V.sub(q, p), l = V.len(d);
      if (l < 1e-6) return;
      const dn = V.mul(d, 1 / l);
      let s = V.cross(dn, [0, 0, 1]);
      if (V.len(s) < 1e-4) s = [1, 0, 0];
      s = V.mul(V.norm(s), w / 2);
      this.quad(V.sub(p, s), V.add(p, s), V.add(q, s), V.sub(q, s), [0, 0, 1], col, mat);
      if (Math.abs(dn[2]) > 0.05) {
        let s2 = V.mul(V.norm(V.cross(dn, s)), w / 2);
        this.quad(V.sub(p, s2), V.add(p, s2), V.add(q, s2), V.sub(q, s2), [1, 0, 0], col, mat);
      }
    }
    append(o) { for (let i = 0; i < o.v.length; i += 4096) Array.prototype.push.apply(this.v, o.v.slice(i, i + 4096)); }
  }

  // ------------------------------------------------------------------ shaders
  const VS = `
attribute vec3 aPos; attribute vec3 aNor; attribute vec3 aCol; attribute float aMat;
uniform mat4 uVP; uniform mat4 uLightVP; uniform vec3 uOff; uniform float uRot;
varying vec3 vN; varying vec3 vC; varying vec4 vLP; varying float vM; varying vec3 vW;
void main(){
  float c=cos(uRot), s=sin(uRot);
  vec3 p=vec3(aPos.x*c-aPos.y*s, aPos.x*s+aPos.y*c, aPos.z)+uOff;
  vec3 n=vec3(aNor.x*c-aNor.y*s, aNor.x*s+aNor.y*c, aNor.z);
  vW=p; vN=n; vC=aCol; vM=aMat;
  vLP=uLightVP*vec4(p+n*0.06,1.0);
  gl_Position=uVP*vec4(p,1.0);
}`;
  const FS = `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
uniform sampler2D uShadow; uniform vec3 uSun; uniform vec3 uEye; uniform float uAlpha; uniform float uShadowOn;
uniform float uTexel; uniform float uMode; uniform vec3 uSky; uniform float uFogNear; uniform float uFogFar;
varying vec3 vN; varying vec3 vC; varying vec4 vLP; varying float vM; varying vec3 vW;
float unpackD(vec4 c){ return dot(c, vec4(1.0, 1.0/255.0, 1.0/65025.0, 1.0/16581375.0)); }
float shadowAt(vec2 uv, float z){ return (z - 0.0012 > unpackD(texture2D(uShadow, uv))) ? 0.0 : 1.0; }
void main(){
  vec3 col = pow(vC, vec3(2.2));
  vec3 outc;
  if (vM > 0.5) { outc = col; }
  else {
    vec3 n = normalize(vN);
    vec3 v = normalize(uEye - vW);
    float diff = max(dot(n, uSun), 0.0);
    float sh = 1.0;
    if (uShadowOn > 0.5) {
      vec3 pc = vLP.xyz / vLP.w * 0.5 + 0.5;
      if (pc.x > 0.0 && pc.x < 1.0 && pc.y > 0.0 && pc.y < 1.0 && pc.z < 1.0) {
        float acc = 0.0;
        for (int i = -1; i <= 1; i++) for (int j = -1; j <= 1; j++)
          acc += shadowAt(pc.xy + vec2(float(i), float(j)) * uTexel, pc.z);
        sh = acc / 9.0;
      }
    }
    vec3 skyC = vec3(0.60, 0.70, 0.85), gndC = vec3(0.36, 0.34, 0.31);
    vec3 hemi = mix(gndC, skyC, n.z * 0.5 + 0.5);
    vec3 lit = col * (hemi * 0.95 + vec3(1.0, 0.95, 0.86) * diff * sh * 1.05);
    vec3 h = normalize(uSun + v);
    float spec = pow(max(dot(n, h), 0.0), 48.0) * sh * 0.18;
    if (uAlpha < 0.99) spec *= 4.0;
    outc = lit + vec3(spec);
  }
  float dist = length(uEye - vW);
  float fog = smoothstep(uFogNear, uFogFar, dist);
  outc = mix(outc, pow(uSky, vec3(2.2)), fog);
  outc = pow(outc, vec3(1.0/2.2));
  float a = uAlpha;
  if (uMode > 0.5) { a = uAlpha; outc = vC; }
  gl_FragColor = vec4(outc, a);
}`;
  const VS_D = `
attribute vec3 aPos; uniform mat4 uLightVP; uniform vec3 uOff; uniform float uRot;
void main(){ float c=cos(uRot), s=sin(uRot);
  vec3 p=vec3(aPos.x*c-aPos.y*s, aPos.x*s+aPos.y*c, aPos.z)+uOff; gl_Position=uLightVP*vec4(p,1.0); }`;
  const FS_D = `
#ifdef GL_FRAGMENT_PRECISION_HIGH
precision highp float;
#else
precision mediump float;
#endif
vec4 packD(float d){ vec4 e=vec4(1.0,255.0,65025.0,16581375.0)*d; e=fract(e); e-=e.yzww*vec4(1.0/255.0,1.0/255.0,1.0/255.0,0.0); return e; }
void main(){ gl_FragColor = packD(gl_FragCoord.z); }`;

  function compile(gl, type, src) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error("Shader error: " + gl.getShaderInfoLog(s));
    return s;
  }
  function program(gl, vs, fs) {
    const p = gl.createProgram();
    gl.attachShader(p, compile(gl, gl.VERTEX_SHADER, vs)); gl.attachShader(p, compile(gl, gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error("Link error: " + gl.getProgramInfoLog(p));
    const u = {}, n = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS);
    for (let i = 0; i < n; i++) { const a = gl.getActiveUniform(p, i); u[a.name] = gl.getUniformLocation(p, a.name); }
    return { p, u };
  }

  // ------------------------------------------------------------------ layers
  class Layer {
    constructor(gl, builder, opts) {
      this.gl = gl; this.buf = gl.createBuffer(); this.count = 0;
      this.off = [0, 0, 0]; this.rot = 0; this.visible = true;
      this.pass = (opts && opts.pass) || "opaque";      // opaque | glass | xray (drawn again, ghosted, behind walls)
      this.shadow = !opts || opts.shadow !== false;
      this.alpha = (opts && opts.alpha) || 1;
      this.xray = !!(opts && opts.xray);
      if (builder) this.set(builder);
    }
    set(builder) {
      const gl = this.gl;
      gl.bindBuffer(gl.ARRAY_BUFFER, this.buf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(builder.v), gl.DYNAMIC_DRAW);
      this.count = builder.count;
    }
  }

  // ------------------------------------------------------------------ renderer
  class Renderer {
    constructor(canvas, opts) {
      opts = opts || {};
      const gl = canvas.getContext("webgl", { antialias: true, alpha: false, preserveDrawingBuffer: true });
      if (!gl) throw new Error("WebGL is not available on this device");
      this.gl = gl; this.canvas = canvas; this.layers = [];
      this.sky = [0.78, 0.86, 0.94];
      this.sun = V.norm([0.42, -0.52, 0.74]);
      this.center = [24, 10, 3]; this.radius = 46;
      this.fogNear = 90; this.fogFar = 260;
      this.main = program(gl, VS, FS);
      this.depth = program(gl, VS_D, FS_D);
      this.shadowOn = opts.shadows !== false;
      this.shadowSize = Math.min(opts.shadowSize || 2048, gl.getParameter(gl.MAX_TEXTURE_SIZE));
      this._initShadow();
      gl.enable(gl.DEPTH_TEST);
      this.cam = null; this.vp = M4.ident ? null : null;
    }
    _initShadow() {
      const gl = this.gl, S = this.shadowSize;
      this.shTex = gl.createTexture();
      gl.bindTexture(gl.TEXTURE_2D, this.shTex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, S, S, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      this.shFb = gl.createFramebuffer();
      const rb = gl.createRenderbuffer();
      gl.bindRenderbuffer(gl.RENDERBUFFER, rb);
      gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT16, S, S);
      gl.bindFramebuffer(gl.FRAMEBUFFER, this.shFb);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, this.shTex, 0);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, rb);
      if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE) this.shadowOn = false;
      gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    }
    layer(builder, opts) { const l = new Layer(this.gl, builder, opts); this.layers.push(l); return l; }
    remove(l) { const i = this.layers.indexOf(l); if (i >= 0) this.layers.splice(i, 1); this.gl.deleteBuffer(l.buf); }

    resize() {
      const c = this.canvas, dpr = Math.min(global.devicePixelRatio || 1, 2);
      const w = Math.max(2, Math.floor(c.clientWidth * dpr)), h = Math.max(2, Math.floor(c.clientHeight * dpr));
      if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
      this.cssW = c.clientWidth; this.cssH = c.clientHeight;
    }
    _bindLayer(prog, l, withAttrs) {
      const gl = this.gl;
      gl.bindBuffer(gl.ARRAY_BUFFER, l.buf);
      const S = 40, pa = gl.getAttribLocation(prog.p, "aPos");
      gl.enableVertexAttribArray(pa); gl.vertexAttribPointer(pa, 3, gl.FLOAT, false, S, 0);
      if (withAttrs) {
        const na = gl.getAttribLocation(prog.p, "aNor"), ca = gl.getAttribLocation(prog.p, "aCol"), ma = gl.getAttribLocation(prog.p, "aMat");
        gl.enableVertexAttribArray(na); gl.vertexAttribPointer(na, 3, gl.FLOAT, false, S, 12);
        gl.enableVertexAttribArray(ca); gl.vertexAttribPointer(ca, 3, gl.FLOAT, false, S, 24);
        gl.enableVertexAttribArray(ma); gl.vertexAttribPointer(ma, 1, gl.FLOAT, false, S, 36);
      }
      gl.uniform3fv(prog.u.uOff, l.off); gl.uniform1f(prog.u.uRot, l.rot);
      gl.drawArrays(gl.TRIANGLES, 0, l.count);
    }
    render(cam) {
      const gl = this.gl;
      this.resize();
      const aspect = this.canvas.width / this.canvas.height;
      const proj = M4.persp(cam.fov || 0.7, aspect, cam.near || 0.3, cam.far || 500);
      const view = M4.lookAt(cam.eye, cam.target, [0, 0, 1]);
      this.vp = M4.mul(proj, view); this.invVp = M4.invert(this.vp); this.eye = cam.eye;
      // light matrix
      const R = this.radius, C = this.center;
      const lpos = V.add(C, V.mul(this.sun, R * 1.6));
      const lview = M4.lookAt(lpos, C, Math.abs(this.sun[2]) > 0.95 ? [0, 1, 0] : [0, 0, 1]);
      const lvp = M4.mul(M4.ortho(-R, R, -R, R, 0.5, R * 3.4), lview);
      const lay = this.layers.filter((l) => l.visible && l.count > 0);

      if (this.shadowOn) {
        gl.bindFramebuffer(gl.FRAMEBUFFER, this.shFb);
        gl.viewport(0, 0, this.shadowSize, this.shadowSize);
        gl.clearColor(1, 1, 1, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        gl.useProgram(this.depth.p); gl.disable(gl.BLEND); gl.depthMask(true); gl.depthFunc(gl.LESS);
        gl.uniformMatrix4fv(this.depth.u.uLightVP, false, lvp);
        for (const l of lay) if (l.shadow && l.pass === "opaque") this._bindLayer(this.depth, l, false);
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
      }
      gl.viewport(0, 0, this.canvas.width, this.canvas.height);
      gl.clearColor(this.sky[0], this.sky[1], this.sky[2], 1);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      const m = this.main, u = m.u;
      gl.useProgram(m.p);
      gl.uniformMatrix4fv(u.uVP, false, this.vp); gl.uniformMatrix4fv(u.uLightVP, false, lvp);
      gl.uniform3fv(u.uSun, this.sun); gl.uniform3fv(u.uEye, cam.eye);
      gl.uniform3fv(u.uSky, this.sky); gl.uniform1f(u.uFogNear, this.fogNear); gl.uniform1f(u.uFogFar, this.fogFar);
      gl.uniform1f(u.uShadowOn, this.shadowOn ? 1 : 0); gl.uniform1f(u.uTexel, 1 / this.shadowSize);
      gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, this.shTex); gl.uniform1i(u.uShadow, 0);
      gl.uniform1f(u.uMode, 0);
      // opaque
      gl.disable(gl.BLEND); gl.depthMask(true); gl.depthFunc(gl.LEQUAL); gl.uniform1f(u.uAlpha, 1);
      for (const l of lay) if (l.pass === "opaque") this._bindLayer(m, l, true);
      // ghost of things hidden behind walls (route, marker)
      gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.depthMask(false); gl.depthFunc(gl.GREATER);
      for (const l of lay) if (l.xray) { gl.uniform1f(u.uAlpha, 0.28); this._bindLayer(m, l, true); }
      // glass and other transparent layers
      gl.depthFunc(gl.LEQUAL);
      for (const l of lay) if (l.pass === "glass") { gl.uniform1f(u.uAlpha, l.alpha); this._bindLayer(m, l, true); }
      gl.depthMask(true); gl.disable(gl.BLEND); gl.uniform1f(u.uAlpha, 1);
    }
    // 3D point -> CSS pixels; visible=false when behind the camera
    project(p) {
      if (!this.vp) return { x: 0, y: 0, visible: false, depth: 0 };
      const c = M4.apply(this.vp, p);
      if (c[3] <= 0.01) return { x: 0, y: 0, visible: false, depth: 0 };
      return { x: (c[0] / c[3] * 0.5 + 0.5) * this.cssW, y: (1 - (c[1] / c[3] * 0.5 + 0.5)) * this.cssH, visible: true, depth: c[3] };
    }
    // CSS pixel -> ray {o, d}
    ray(sx, sy) {
      if (!this.invVp) return null;
      const nx = sx / this.cssW * 2 - 1, ny = 1 - sy / this.cssH * 2;
      const un = (z) => { const r = M4.apply(this.invVp, [nx, ny, z]); return [r[0] / r[3], r[1] / r[3], r[2] / r[3]]; };
      const a = un(-1), b = un(1);
      return { o: a, d: V.norm(V.sub(b, a)) };
    }
  }

  global.GL3 = { V, M4, MeshBuilder, Renderer };
})(window);
