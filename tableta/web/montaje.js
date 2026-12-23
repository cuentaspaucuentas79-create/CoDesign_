// El ensamblaje en la tableta. Las piezas llegan una vez (triángulos y aristas) y cada copia es solo una posición.
// Gestos: un dedo (o el lápiz) sobre una pieza la elige; arrastrando, la desliza por el plano de la cara que se toca,
// y las flechas de la elegida la mueven por un solo eje. Dos y tres dedos, como siempre: mover la vista y girarla.
// Al soltar, el PC encaja lo que casi encaja (taladros y caras) y contesta con la posición buena.
"use strict";

const mont = { piezas: {}, instancias: [], normalizadas: {}, tornilleria: [], version: -1, elegida: null, arrastre: null, paso: 90, id: null };
const enMundo = (i, p) => [0, 1, 2].map((k) => i.r[3 * k] * p[0] + i.r[3 * k + 1] * p[1] + i.r[3 * k + 2] * p[2] + i.t[k]);
const elegida = () => mont.instancias.find((i) => i.id === mont.elegida);
const cajas = new WeakMap();                 // geometría → sus ocho esquinas
function esquinas(g) {
  if (!cajas.has(g)) {
    const a = [Infinity, Infinity, Infinity], b = [-Infinity, -Infinity, -Infinity];
    for (const c of g.caras) for (const v of c.v) for (let k = 0; k < 3; k++) { a[k] = Math.min(a[k], v[k]); b[k] = Math.max(b[k], v[k]); }
    cajas.set(g, [0, 1, 2, 3, 4, 5, 6, 7].map((n) => [n & 1 ? a[0] : b[0], n & 2 ? a[1] : b[1], n & 4 ? a[2] : b[2]]));
  }
  return cajas.get(g);
}
const puntosMontaje = () => mont.instancias.flatMap((i) => esquinas(mont.piezas[i.pieza]).map((p) => enMundo(i, p)));
function centroDe(pts) {
  if (!pts.length) return [0, 0, 0];
  return [0, 1, 2].map((k) => { const e = pts.map((p) => p[k]); return (Math.min(...e) + Math.max(...e)) / 2; });
}
const centroInstancia = (i) => centroDe(esquinas(mont.piezas[i.pieza]).map((p) => enMundo(i, p)));

// --- mensajes ------------------------------------------------------------------------------------
function recibirMontaje(m) {
  const otro = estado.modo !== "montaje" || mont.id !== m.id, mas = m.instancias.length > mont.instancias.length && !otro;
  Object.assign(mont.piezas, m.piezas);
  mont.instancias = m.instancias; mont.version = m.version; mont.id = m.id;
  if (mont.arrastre && !elegida()) mont.arrastre = null;
  if (otro) {
    limpiarHoja(); mont.elegida = null; mont.arrastre = null; mont.tornilleria = [];
    Object.assign(giro, { az: -45, el: 35.264 }); camara = CAM_ISO; ponerModo("montaje"); centrar();
  }
  if (!m.instancias.length) ponerEstado("Pulsa «Añadir pieza» para empezar");
  else if (otro || mas) ponerEstado("Un dedo desliza la pieza que tocas; las flechas la mueven por un eje");
  if (mas) { mont.elegida = m.instancias.at(-1).id; centrar(); }              // la recién puesta, elegida y a la vista
  pintarComponente(); pintar();
}
function recibirUniones(m) {
  if (m.version !== mont.version) return;
  mont.tornilleria = m.tornilleria; Object.assign(mont.normalizadas, m.normalizadas);
  $("#operaciones").textContent = [`${mont.instancias.length} pieza${mont.instancias.length === 1 ? "" : "s"}`, ...m.textos].join(" · ");
  $("#avisos").replaceChildren(...m.avisos.map((t) => { const p = document.createElement("div"); p.textContent = t; return p; }));
  $("#avisos").hidden = !m.avisos.length;
  if (estado.modo === "montaje") pintar();
}

// --- dibujo: WebGL, con la misma cámara y la misma vista que el resto ------------------------------
const gl = $("#gl").getContext("webgl", { antialias: true, alpha: true, premultipliedAlpha: true });
let prog = null, u = {};
const buffers = new WeakMap();
function prepararGL() {
  const sh = (tipo, src) => { const s = gl.createShader(tipo); gl.shaderSource(s, src); gl.compileShader(s); return s; };
  prog = gl.createProgram();
  gl.attachShader(prog, sh(gl.VERTEX_SHADER, `attribute vec3 p, n; uniform mat3 r; uniform vec3 t; uniform vec4 v; uniform vec3 d; varying float l;
    void main() { vec3 q = r * p + t; vec3 m = r * n;
      l = 0.62 + 0.38 * max(0.0, dot(m, vec3(-0.35, 0.75, 0.56)));
      gl_Position = vec4((q.xy - v.xy) * v.zw * 2.0 - 1.0 + d.xy, -(q.z + d.z) / 20000.0, 1.0); }`));
  gl.attachShader(prog, sh(gl.FRAGMENT_SHADER, `precision mediump float; uniform vec4 c; uniform float luz; varying float l;
    void main() { gl_FragColor = vec4(c.rgb * mix(1.0, l, luz), 1.0); }`));
  gl.bindAttribLocation(prog, 0, "p"); gl.bindAttribLocation(prog, 1, "n");
  gl.linkProgram(prog); gl.useProgram(prog);
  for (const k of ["r", "t", "v", "d", "c", "luz"]) u[k] = gl.getUniformLocation(prog, k);
  gl.enable(gl.DEPTH_TEST); gl.enableVertexAttribArray(0);
}
$("#gl").addEventListener("webglcontextlost", (e) => e.preventDefault());
$("#gl").addEventListener("webglcontextrestored", () => { prog = null; for (const g of [...Object.values(mont.piezas), ...Object.values(mont.normalizadas)]) buffers.delete(g); pintar(); });
function bufferDe(g) {
  if (buffers.has(g)) return buffers.get(g);
  const tri = [], lin = [];
  for (const c of g.caras) for (const t of c.t) {
    const [a, b, d] = t.map((k) => c.v[k]);
    const n = unidad(cruz(b.map((x, k) => x - a[k]), d.map((x, k) => x - a[k])));
    for (const q of [a, b, d]) tri.push(...q, ...n);
  }
  for (const l of g.aristas) for (let i = 1; i < l.length; i++) lin.push(...l[i - 1], ...l[i]);
  const hacer = (datos) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(datos), gl.STATIC_DRAW); return b; };
  const b = { tri: hacer(tri), nt: tri.length / 6, lin: hacer(lin), nl: lin.length / 3 };
  buffers.set(g, b);
  return b;
}
const PALETA = [[0.82, 0.88, 0.97], [0.85, 0.94, 0.86], [0.96, 0.89, 0.80], [0.91, 0.86, 0.96], [0.84, 0.94, 0.95], [0.97, 0.87, 0.88]];
function pintarGL() {
  const c = $("#gl"), w = Math.round(W * dpr), h = Math.round(H * dpr);
  if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
  if (!gl || gl.isContextLost()) return;
  if (!prog) prepararGL();
  gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  const k = mmPorPx(), ejes = [camara.x, camara.y, camara.z];
  gl.uniform4f(u.v, vista.x, vista.y, 1 / (W * k), 1 / (H * k));
  const orden = [...new Set(mont.instancias.map((i) => i.pieza))];
  const cosas = [...mont.instancias.map((i) => ({ g: mont.piezas[i.pieza], i, color: i.id === mont.elegida ? [1, 0.84, 0.55] : PALETA[orden.indexOf(i.pieza) % PALETA.length] })),
                 ...(mont.arrastre && mont.arrastre.movida ? [] : mont.tornilleria.map((i) => ({ g: mont.normalizadas[i.d], i, color: [0.72, 0.74, 0.77] })))];
  for (const { g, i, color } of cosas) {
    if (!g) continue;
    const b = bufferDe(g), r = [];
    for (let col = 0; col < 3; col++) for (const e of ejes) r.push(e[0] * i.r[col] + e[1] * i.r[3 + col] + e[2] * i.r[6 + col]);
    gl.uniformMatrix3fv(u.r, false, r); gl.uniform3f(u.t, ...ejes.map((e) => punto3(e, i.t)));
    gl.bindBuffer(gl.ARRAY_BUFFER, b.tri); gl.enableVertexAttribArray(1);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 24, 0); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 24, 12);
    gl.uniform4f(u.c, ...color, 1); gl.uniform1f(u.luz, 1); gl.uniform3f(u.d, 0, 0, 0);
    gl.drawArrays(gl.TRIANGLES, 0, b.nt);
    gl.bindBuffer(gl.ARRAY_BUFFER, b.lin); gl.disableVertexAttribArray(1); gl.vertexAttrib3f(1, 0, 0, 0);
    gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 12, 0);
    gl.uniform4f(u.c, 0.12, 0.3, 0.6, 1); gl.uniform1f(u.luz, 0);
    // las líneas de WebGL miden un píxel: cuatro pasadas corridas dan el grosor; algo hacia los ojos, para que no las tape su cara
    for (const [x, y] of dpr > 1 ? [[0, 0], [1, 0], [0, 1], [1, 1]] : [[0, 0], [1, 0]]) { gl.uniform3f(u.d, 2 * x / w, 2 * y / h, Math.max(0.15, 1.5 * k)); gl.drawArrays(gl.LINES, 0, b.nl); }
  }
}
const LARGO_FLECHA = 86;                     // px
function flechasDe(i) {                      // por el centro de la pieza, en los ejes de SolidWorks; en px, siempre igual de largas
  const c = centroInstancia(i), o = aPx(proyectar(c));
  return EJES_SW.map(([letra, v, color]) => {
    const d = [punto3(v, camara.x), -punto3(v, camara.y)], l = Math.hypot(...d);
    return { letra, v, color, o, l, p: [o[0] + LARGO_FLECHA * d[0] / (l || 1), o[1] + LARGO_FLECHA * d[1] / (l || 1)], u: [d[0] / (l || 1), d[1] / (l || 1)] };
  }).filter((f) => f.l > 0.2);               // el eje que viene hacia los ojos no se puede arrastrar
}
function pintarMontaje() {
  pintarGL(); pintarEjes();
  const i = elegida();
  if (!i || estado.anim) return;
  ctx.lineCap = "round";
  for (const f of flechasDe(i)) {
    if (mont.arrastre && mont.arrastre.movida && mont.arrastre.eje !== f.letra) continue;
    const [ux, uy] = f.u, [x, y] = f.p;
    for (const [ancho, color] of [[10, "#fff"], [5, f.color]]) {
      ctx.lineWidth = ancho; ctx.strokeStyle = ctx.fillStyle = color;
      ctx.beginPath(); ctx.moveTo(f.o[0] + 14 * ux, f.o[1] + 14 * uy); ctx.lineTo(x, y); ctx.stroke();
    }
    ctx.beginPath(); ctx.moveTo(x + 17 * ux, y + 17 * uy); ctx.lineTo(x - 10 * uy, y + 10 * ux); ctx.lineTo(x + 10 * uy, y - 10 * ux); ctx.fill();
    ctx.font = "600 15px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.fillText(f.letra, x + 30 * ux, y + 30 * uy);
  }
  const a = mont.arrastre;
  if (a && a.movida) {
    const d = EJES_SW.map(([l, v]) => [l, Math.round(10 * punto3(v, i.t.map((x, k) => x - a.t0[k]))) / 10]).filter(([, x]) => x);
    const [x, y] = aPx(proyectar(centroInstancia(i)));
    ctx.font = "600 18px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "bottom"; ctx.lineWidth = 5; ctx.strokeStyle = "#fff"; ctx.fillStyle = "#1d1d1f";
    const texto = d.map(([l, x_]) => `${l} ${x_ > 0 ? "+" : "−"}${String(Math.abs(x_)).replace(".", ",")}`).join("  ");
    ctx.strokeText(texto, x, y - 24); ctx.fillText(texto, x, y - 24);
  }
}

// --- tocar y mover -------------------------------------------------------------------------------
function tocarMontaje(px, py) {              // la pieza más cercana bajo ese punto: { i, p: punto 3D, n: normal, curva }
  const q = aMm(px, py);
  let mejor = null;
  for (const i of mont.instancias) for (const c of mont.piezas[i.pieza].caras) {
    const p = c.v.map((v) => { const m = enMundo(i, v); return [...proyectar(m), punto3(m, camara.z)]; });
    for (const [a, b, d] of c.t) {
      const [A, B, D] = [p[a], p[b], p[d]], area = (B[0] - A[0]) * (D[1] - A[1]) - (B[1] - A[1]) * (D[0] - A[0]);
      if (area < 1e-6) continue;
      const h = profundidad({ a: A, b: B, d: D, area, x0: Math.min(A[0], B[0], D[0]), x1: Math.max(A[0], B[0], D[0]),
                              y0: Math.min(A[1], B[1], D[1]), y1: Math.max(A[1], B[1], D[1]) }, q[0], q[1]);
      if (h !== null && (!mejor || h > mejor.h)) mejor = { i, h, c, t: [a, b, d] };
    }
  }
  if (!mejor) return null;
  const [a, b, d] = mejor.t.map((k) => enMundo(mejor.i, mejor.c.v[k]));
  return { i: mejor.i, p: a3D(q, mejor.h), n: unidad(cruz(b.map((x, k) => x - a[k]), d.map((x, k) => x - a[k]))), curva: mejor.c.i === null };
}
function enPlano(px, py, p, n) {             // el punto de la pantalla, sobre el plano (p, n)
  const q = a3D(aMm(px, py), 0), s = (punto3(p, n) - punto3(q, n)) / punto3(camara.z, n);
  return q.map((v, k) => v + s * camara.z[k]);
}
function cogerMontaje(e) {                   // principio de un toque o de un arrastre con un dedo, el lápiz o el ratón
  if (estado.anim) return;
  const x = e.clientX, y = e.clientY, a = { id: e.pointerId, x, y, t: e.timeStamp, movida: false };
  const sel = elegida();
  const f = sel && flechasDe(sel).find(({ o, p, u: d }) => {
    const s = Math.max(22, Math.min(LARGO_FLECHA + 24, (x - o[0]) * d[0] + (y - o[1]) * d[1]));
    return Math.hypot(x - o[0] - s * d[0], y - o[1] - s * d[1]) < (e.pointerType === "touch" ? 24 : 14);
  });
  if (f) Object.assign(a, { i: sel, eje: f.letra, v: f.v, libres: [f.v] });
  else {
    const h = tocarMontaje(x, y);
    if (h) {
      let n = h.curva ? [0, 0, 1] : h.n;                                       // en lo curvo, por el suelo
      if (Math.abs(punto3(n, camara.z)) < 0.25) n = [[1, 0, 0], [0, 1, 0], [0, 0, 1]].sort((p, q) => Math.abs(punto3(q, camara.z)) - Math.abs(punto3(p, camara.z)))[0];
      const b = unidad(cruz(n, Math.abs(n[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]));
      Object.assign(a, { i: h.i, n, p: h.p, libres: [b, cruz(n, b)] });
    }
  }
  if (a.i) a.t0 = [...a.i.t];
  mont.arrastre = a;
  try { lienzo.setPointerCapture(e.pointerId); } catch { /* sin captura */ }
}
function moverMontaje(e) {
  const a = mont.arrastre;
  if (!a || a.id !== e.pointerId || !a.i) return;
  if (!a.movida) {
    if (Math.hypot(e.clientX - a.x, e.clientY - a.y) < (e.pointerType === "touch" ? 10 : 5)) return;
    a.movida = true; mont.elegida = a.i.id; pintarComponente();
  }
  let d;
  if (a.eje) {
    const q = aMm(e.clientX, e.clientY), q0 = aMm(a.x, a.y), n = [punto3(a.v, camara.x), punto3(a.v, camara.y)];
    const s = Math.round(((q[0] - q0[0]) * n[0] + (q[1] - q0[1]) * n[1]) / (n[0] ** 2 + n[1] ** 2));
    d = a.v.map((v) => v * s);
  } else {
    const q = enPlano(e.clientX, e.clientY, a.p, a.n), dif = q.map((v, k) => v - a.p[k]);
    d = [0, 0, 0];                                                             // pasos de 1 mm en las dos direcciones del plano
    for (const b of a.libres) { const s = Math.round(punto3(dif, b)); d = d.map((v, k) => v + s * b[k]); }
  }
  const i = mont.instancias.find((x) => x.id === a.i.id);
  if (i) i.t = a.t0.map((v, k) => v + d[k]);
  pintar();
}
function soltarMontaje(e) {
  const a = mont.arrastre;
  if (!a || a.id !== e.pointerId) return;
  mont.arrastre = null;
  if (e.type === "pointercancel") { devolver(a); return; }
  if (a.movida) {
    const i = mont.instancias.find((x) => x.id === a.i.id);
    // el imán alcanza lo que mide la yema del dedo en la pantalla: con zoom se puede dejar a 1 mm
    if (i) enviar({ t: "mover", id: i.id, a: i.t, libres: a.libres, iman: red(Math.max(0.6, Math.min(5, 14 * mmPorPx()))) });
  } else if (e.timeStamp - a.t < 600 && !a.eje) mont.elegida = a.i ? a.i.id : null;
  pintarComponente(); pintar();
}
function devolver(a) { const i = a.i && mont.instancias.find((x) => x.id === a.i.id); if (i && a.movida) i.t = a.t0; pintar(); }
function cancelarMontaje() { const a = mont.arrastre; mont.arrastre = null; if (a) devolver(a); }      // llegó un segundo dedo

// --- panel de la pieza elegida ---------------------------------------------------------------------
function pintarComponente() {
  const i = estado.modo === "montaje" ? elegida() : null;
  $("#componente").hidden = !i;
  if (!i) return;
  $("#nombre-componente").textContent = i.nombre;
  $("#paso-90").classList.toggle("puesto", mont.paso === 90); $("#paso-15").classList.toggle("puesto", mont.paso === 15);
}
for (const paso of [90, 15]) $(`#paso-${paso}`).onclick = () => { mont.paso = paso; pintarComponente(); };
for (const b of document.querySelectorAll("[data-gira]")) b.onclick = () => { if (elegida()) enviar({ t: "girar", id: mont.elegida, eje: b.dataset.gira, grados: mont.paso }); };
$("#editar-pieza").onclick = () => { const i = elegida(); if (i) enviar({ t: "pieza_abrir", id: i.pieza, desde_montaje: true }); };
$("#quitar-pieza").onclick = () => { if (elegida()) enviar({ t: "quitar", id: mont.elegida }); mont.elegida = null; pintarComponente(); };
$("#poner").onclick = () => abrirPanel("poner");
$("#deshacer-montaje").onclick = () => enviar({ t: "deshacer_montaje" });
