// codesign · tableta. Captura del lápiz (Pointer Events), rejilla isométrica, fantasma de la lectura y ✓/✗.
// Tres vistas: «iso» (dibujo libre 3D, siempre la misma cámara), «libre» (girada con tres dedos, para mirar y elegir
// cara) y «cara» (una cara de frente: lo dibujado es un croquis 2D en su plano).
// La captura viene de la app antigua (codesign/app-tablet, probada con una Samsung el 17/12); el resto es nuevo.
// Coordenadas que se envían: mm de la hoja, origen abajo a la izquierda, eje Y hacia arriba.
"use strict";

const PERFILES = {
  ipad:     { nombre: "iPad + Apple Pencil", entradas: ["pen"] },
  android:  { nombre: "Android + lápiz", entradas: ["pen"] },
  raton:    { nombre: "Ratón (pruebas)", entradas: ["mouse", "pen"] },
  generico: { nombre: "Genérico", entradas: ["pen", "mouse"] },
};
function elegirPerfil() {
  const pedido = new URLSearchParams(location.search).get("perfil");
  if (pedido && PERFILES[pedido]) return pedido;
  const ua = navigator.userAgent;
  if (/iPad|Macintosh/.test(ua) && navigator.maxTouchPoints > 1) return "ipad";
  if (/Android/.test(ua)) return "android";
  return "generico";
}
const PERFIL_ID = elegirPerfil(), PERFIL = PERFILES[PERFIL_ID];
const HOJA_ANCHO_MM = 297;                 // la hoja visible mide un A4 apaisado de ancho

const $ = (s) => document.querySelector(s);
const lienzo = $("#lienzo"), ctx = lienzo.getContext("2d");
let W = 0, H = 0, dpr = 1;
// Vista: esquina inferior izquierda (mm) y zoom. Mover o acercar con dos dedos cambia solo la vista: los trazos
// se guardan y se envían en mm de la hoja, así que la lectura (isométrica fija) no se entera.
// Al empezar, el 0,0,0 (el mismo que en SolidWorks) queda centrado y algo por debajo de la mitad de la pantalla.
const vista = { x: -HOJA_ANCHO_MM / 2, y: 0, z: 1 };
let vistaPuesta = false;
const ZMIN = 0.3, ZMAX = 14;
const mmPorPx = () => HOJA_ANCHO_MM / W / vista.z;
const aMm = (x, y) => [vista.x + x * mmPorPx(), vista.y + (H - y) * mmPorPx()];
const aPx = (p) => [(p[0] - vista.x) / mmPorPx(), H - (p[1] - vista.y) / mmPorPx()];
function anclar(mm, px, py, z) {          // el punto `mm` de la hoja queda bajo (px, py) con zoom z
  vista.z = Math.min(ZMAX, Math.max(ZMIN, z));
  vista.x = mm[0] - px * mmPorPx(); vista.y = mm[1] - (H - py) * mmPorPx();
  pintar();
}
const red = (v) => Math.round(v * 1000) / 1000;

const estado = {
  ws: null, conectado: false, reintento: 500, cola: [],
  trazos: [], actual: null, n: 0, ultimoFin: null,
  pieza: [], fantasma: null, propuesta: null,
  modo: "iso", caras: [], aristas: [], version: 0, resueltos: new Set(),   // la pieza en 3D (núcleo, Z arriba)
  croquis: null, perfil: null, porCaer: null, empuje: null,                              // modo 2D
  rejilla_mm: 10, escala_iso: Math.sqrt(2 / 3),
};

// --- dibujo ---------------------------------------------------------------------------------------
function redimensionar() {
  W = window.innerWidth; H = window.innerHeight; dpr = window.devicePixelRatio || 1;
  lienzo.width = Math.round(W * dpr); lienzo.height = Math.round(H * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  if (!vistaPuesta && W) { vista.y = -0.38 * H * mmPorPx(); vistaPuesta = true; }
  pintar();
}
window.addEventListener("resize", redimensionar);

function rejillaIso() {          // tres familias de rectas (30°, 150° y vertical): la pieza vista en isométrica
  const mm = estado.rejilla_mm * estado.escala_iso, c = Math.cos(Math.PI / 6), t = Math.tan(Math.PI / 6);
  const [x0, y0] = aMm(0, H), [x1, y1] = aMm(W, 0);
  const recta = (a, b) => { const p = aPx(a), q = aPx(b); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); };
  ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--rejilla");
  ctx.lineWidth = 1; ctx.beginPath();
  for (let x = Math.ceil(x0 / (mm * c)) * mm * c; x < x1; x += mm * c) recta([x, y0], [x, y1]);
  for (const s of [1, -1]) {
    const b0 = Math.min(y0 - s * t * x0, y0 - s * t * x1), b1 = Math.max(y1 - s * t * x0, y1 - s * t * x1);
    for (let b = Math.ceil(b0 / mm) * mm; b < b1; b += mm) recta([x0, b + s * t * x0], [x1, b + s * t * x1]);
  }
  ctx.stroke();
}

// --- ejes: los de SolidWorks (Y arriba) y su mismo 0,0,0 ------------------------------------------
// El núcleo tiene Z arriba: X_sw = x, Y_sw = z, Z_sw = −y (`a_solidworks` en solidworks.py).
const EJES_SW = [["X", [1, 0, 0], "#d22"], ["Y", [0, 0, 1], "#1a8f2e"], ["Z", [0, -1, 0], "#2456d6"]];
const EJE_MM = 40;
const punto3 = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cruz = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unidad = (a) => { const l = Math.hypot(...a) || 1; return a.map((v) => v / l); };
function hacerCamara(dir, arriba) {            // la misma cuenta que vista.py (_ejes)
  const z = unidad(dir), x = unidad(cruz(arriba, z));
  return { x, y: cruz(z, x), z };
}
const CAM_ISO = hacerCamara([1, -1, 1], [0, 0, 1]);
let camara = CAM_ISO;
const GRADO = Math.PI / 180, giro = { az: -45, el: 35.264 };               // la isométrica, en grados
function camaraDeGiro() {
  const a = giro.az * GRADO, e = giro.el * GRADO, c = Math.cos, s = Math.sin;
  return hacerCamara([c(e) * c(a), c(e) * s(a), s(e)], [-s(e) * c(a), -s(e) * s(a), c(e)]);
}
const proyectar = (p) => [punto3(p, camara.x), punto3(p, camara.y)];

function pintarEjes() {
  const o = aPx(proyectar([0, 0, 0]));
  ctx.lineWidth = 2; ctx.font = "600 15px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.textBaseline = "middle";
  for (const [letra, v, color] of EJES_SW) {
    const q = aPx(proyectar(v.map((c) => c * EJE_MM))), dx = q[0] - o[0], dy = q[1] - o[1], l = Math.hypot(dx, dy);
    if (l < 6) continue;                                   // el eje viene hacia los ojos: no se ve
    const ux = dx / l, uy = dy / l;
    ctx.strokeStyle = ctx.fillStyle = color;
    ctx.beginPath(); ctx.moveTo(...o); ctx.lineTo(...q); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(q[0] + 9 * ux, q[1] + 9 * uy);
    ctx.lineTo(q[0] - 4 * uy, q[1] + 4 * ux); ctx.lineTo(q[0] + 4 * uy, q[1] - 4 * ux); ctx.fill();
    ctx.fillText(letra, q[0] + 20 * ux, q[1] + 20 * uy);
  }
  ctx.fillStyle = "#1d1d1f"; ctx.beginPath(); ctx.arc(o[0], o[1], 4, 0, 7); ctx.fill();
  ctx.font = "12px system-ui, sans-serif"; ctx.textAlign = "left"; ctx.fillText("0,0,0", o[0] + 8, o[1] + 14);
}

// --- la pieza en 3D: aristas vistas y ocultas, y qué cara hay bajo un punto ------------------------
let proyectada = null;                      // triángulos que miran a la cámara, ya en pantalla (se rehace al girar)
function proyectarPieza() {
  if (proyectada && proyectada.camara === camara && proyectada.caras === estado.caras) return proyectada;
  const tris = [], siluetas = [];
  for (const c of estado.caras) {
    const p = c.v.map((v) => [...proyectar(v), punto3(v, camara.z)]);
    const lados = new Map();
    for (const [i, j, k] of c.t) {
      const [a, b, d] = [p[i], p[j], p[k]];
      const area = (b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0]);
      if (c.i === null) for (const [m, n] of [[i, j], [j, k], [k, i]]) {     // cara curva: su contorno cambia al girar
        const clave = m < n ? `${m},${n}` : `${n},${m}`, l = lados.get(clave) || [m, n, 0, 0];
        l[area > 0 ? 2 : 3]++; lados.set(clave, l);
      }
      if (area < 1e-6) continue;
      tris.push({ a, b, d, area, i: c.i, x0: Math.min(a[0], b[0], d[0]), x1: Math.max(a[0], b[0], d[0]),
                  y0: Math.min(a[1], b[1], d[1]), y1: Math.max(a[1], b[1], d[1]) });
    }
    for (const [m, n, si, no] of lados.values()) if (si && no) siluetas.push([c.v[m], c.v[n]]);
  }
  proyectada = { camara, caras: estado.caras, tris, vistas: [], ocultas: [] };
  const paso = 2.5;
  for (const l of [...estado.aristas, ...siluetas]) for (let i = 1; i < l.length; i++) {
    const p = l[i - 1], q = l[i], n = Math.max(1, Math.min(60, Math.ceil(Math.hypot(q[0] - p[0], q[1] - p[1], q[2] - p[2]) / paso)));
    let desde = 0, antes = null;
    const en = (s) => p.map((v, k) => v + (q[k] - v) * s);
    for (let k = 0; k <= n; k++) {
      const m = k < n ? en((k + 0.5) / n) : null;
      const tapado = m && tapa([...proyectar(m), punto3(m, camara.z)]);
      if (k && (k === n || tapado !== antes)) {
        proyectada[antes ? "ocultas" : "vistas"].push([proyectar(en(desde / n)), proyectar(en(k / n))]); desde = k;
      }
      antes = tapado;
    }
  }
  return proyectada;
}
function profundidad(t, x, y) {             // distancia del triángulo a los ojos en (x, y), o null si no lo cubre
  if (x < t.x0 || x > t.x1 || y < t.y0 || y > t.y1) return null;
  const { a, b, d } = t;
  const u = ((d[0] - b[0]) * (y - b[1]) - (d[1] - b[1]) * (x - b[0])) / t.area;
  const v = ((a[0] - d[0]) * (y - d[1]) - (a[1] - d[1]) * (x - d[0])) / t.area, w = 1 - u - v;
  return u < -1e-6 || v < -1e-6 || w < -1e-6 ? null : u * a[2] + v * b[2] + w * d[2];
}
const tapa = ([x, y, z]) => proyectada.tris.some((t) => { const h = profundidad(t, x, y); return h !== null && h > z + 0.25; });
function tocar(px, py) {                    // la cara más cercana bajo ese punto: { i, p: punto 3D } o null
  const q = aMm(px, py);
  let mejor = null;
  for (const t of proyectarPieza().tris) {
    const h = profundidad(t, q[0], q[1]);
    if (h !== null && (!mejor || h > mejor.h)) mejor = { i: t.i, h };
  }
  return mejor;
}
const a3D = (q, h) => camara.z.map((v, k) => q[0] * camara.x[k] + q[1] * camara.y[k] + h * v);
function centroPieza() {
  if (estado.modo === "montaje") return centroDe(puntosMontaje());
  const v = estado.caras.flatMap((c) => c.v);
  if (!v.length) return [0, 0, 0];
  return [0, 1, 2].map((k) => { const e = v.map((p) => p[k]); return (Math.min(...e) + Math.max(...e)) / 2; });
}
function pintarPieza3D() {
  const p = proyectarPieza(), elegida = estado.modo === "cara" && estado.croquis ? estado.croquis.i : -1;
  ctx.lineWidth = 1;
  for (const t of p.tris) {
    ctx.fillStyle = ctx.strokeStyle = t.i === elegida ? "#fff3d6" : "#e6edf8";
    ctx.beginPath(); ctx.moveTo(...aPx(t.a)); ctx.lineTo(...aPx(t.b)); ctx.lineTo(...aPx(t.d)); ctx.closePath();
    ctx.fill(); ctx.stroke();
  }
}
function aristas3D() {
  const p = proyectarPieza();
  ctx.strokeStyle = "#9db4d6"; ctx.lineWidth = 1.2; ctx.setLineDash([4, 5]);
  if (estado.modo === "libre") for (const l of p.ocultas) polilinea(l);
  ctx.setLineDash([]); ctx.strokeStyle = "#1f5fbf"; ctx.lineWidth = 2.4;
  for (const l of p.vistas) polilinea(l);
}

// --- cambiar de vista --------------------------------------------------------------------------
let anterior = null;                        // vista a la que se vuelve al salir de una cara
function ponerModo(modo) {
  estado.modo = modo;
  const m = modo === "montaje";
  $("#isometrica").hidden = modo !== "libre" && !m; $("#salir-cara").hidden = modo !== "cara";
  $("#gl").hidden = $("#poner").hidden = $("#deshacer-montaje").hidden = !m;
  $("#deshacer-trazo").hidden = $("#deshacer-op").hidden = m;
  if (!m) { $("#componente").hidden = $("#avisos").hidden = true; }
}
function limpiarHoja() {                     // se abre otra pieza u otro ensamblaje: nada de lo de antes vale
  estado.animId = (estado.animId || 0) + 1; estado.anim = false;
  Object.assign(estado, { trazos: [], actual: null, pieza: [], caras: [], aristas: [], croquis: null, empuje: null, porCaer: null, guardada: null, resueltos: new Set() });
  mostrarPerfil(null); mostrarPropuesta(null); $("#modo-dibujo").hidden = true; $("#operaciones").textContent = "";
}
function irA(cam, v, alAcabar) {            // giro corto hasta la nueva vista, para no perder de vista la pieza
  const c0 = camara, v0 = { ...vista }, t0 = performance.now(), mezcla = (a, b, s) => a.map((x, k) => x + (b[k] - x) * s);
  const yo = estado.animId = (estado.animId || 0) + 1;
  estado.anim = true;
  const fin = () => { camara = cam; Object.assign(vista, v); estado.anim = false; pintar(); if (alAcabar) alAcabar(); };
  const paso = () => {
    if (estado.animId !== yo) return;        // otra vista, u otra pieza, ha pasado por delante
    const s = Math.min(1, (performance.now() - t0) / 250);
    if (s >= 1) return fin();
    camara = hacerCamara(mezcla(c0.z, cam.z, s), mezcla(c0.y, cam.y, s));
    for (const k of ["x", "y", "z"]) vista[k] = v0[k] + (v[k] - v0[k]) * s;
    pintar(); setTimeout(paso, 16);
  };
  paso();
}
function vistaCon(cam, z, p3, px, py) {     // vista en la que el punto 3D p3 cae en (px, py)
  const k = HOJA_ANCHO_MM / W / z, q = [punto3(p3, cam.x), punto3(p3, cam.y)];
  return { x: q[0] - px * k, y: q[1] - (H - py) * k, z };
}
function girar(dx, dy) {
  const c = centroPieza(), [px, py] = aPx(proyectar(c));
  if (estado.modo === "iso") { giro.az = -45; giro.el = 35.264; ponerModo("libre"); mostrarPropuesta(null, true);
    ponerEstado(estado.caras.length ? "Toca una cara para dibujar en ella" : "Vista girada: pulsa Isométrica para dibujar"); }
  giro.az -= dx * 0.4; giro.el = Math.max(-90, Math.min(90, giro.el + dy * 0.4));
  camara = camaraDeGiro();
  Object.assign(vista, vistaCon(camara, vista.z, c, px, py));
  pintar();
}
function volverAIso() {
  const c = centroPieza(), [px, py] = aPx(proyectar(c));
  if (estado.modo === "montaje") { Object.assign(giro, { az: -45, el: 35.264 }); irA(CAM_ISO, vistaCon(CAM_ISO, vista.z, c, px, py)); return; }
  ponerModo("iso");
  irA(CAM_ISO, vistaCon(CAM_ISO, vista.z, c, px, py), () => mostrarPropuesta(estado.guardada || null));
}
function centrar() {                         // encuadra lo que hay, con el mismo giro; sin nada, el 0,0,0 como al empezar
  let pts = estado.modo === "cara" && estado.croquis ? estado.caras.filter((c) => c.i === estado.croquis.i).flatMap((c) => c.v.map(proyectar))
    : estado.caras.flatMap((c) => c.v.map(proyectar));
  if (estado.modo === "cara" && estado.croquis) pts = pts.concat(estado.croquis.trazos.flatMap((t) => t.mm));
  if (estado.modo === "montaje") pts = puntosMontaje().map(proyectar);
  if (estado.modo === "iso") pts = pts.concat(estado.trazos.filter((t) => !estado.resueltos.has(t.id)).flatMap((t) => t.mm));
  if (!pts.length) {
    const k = HOJA_ANCHO_MM / W, o = proyectar([0, 0, 0]);
    return irA(camara, { x: o[0] - W * k / 2, y: o[1] - 0.38 * H * k, z: 1 });
  }
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const [x, y] of pts) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  // libre: entre la barra de arriba y el pie, y a la izquierda del panel si está abierto
  const panel = !$("#perfil").hidden || !$("#propuesta").hidden || !$("#componente").hidden, ancho = panel ? W - Math.min(360, 0.45 * W) - 24 : W;
  const alto = H - 64 - 40, base = HOJA_ANCHO_MM / W;
  const z = Math.max(ZMIN, Math.min(ZMAX, base * Math.min(0.8 * ancho / Math.max(1, x1 - x0), 0.85 * alto / Math.max(1, y1 - y0))));
  const k = base / z;
  irA(camara, { x: (x0 + x1) / 2 - ancho / 2 * k, y: (y0 + y1) / 2 - (40 + alto / 2) * k, z });
}
function abrirCara(toque, trazo) {          // trazo: lo dibujado con la vista girada, que ya es parte del croquis
  if (!toque) return false;
  if (toque.i === null) { ponerEstado("Esa cara es curva: de momento solo se dibuja en caras planas"); return true; }
  estado.porCaer = trazo || null;
  enviar({ t: "cara", i: toque.i, version: estado.version });
  return true;
}
function salirDeCara(normal) {               // a la vista de antes; para empujar, una en la que se vea bien hacia dónde
  const a = anterior || { modo: "iso", camara: CAM_ISO, vista: { ...vista } };
  if (normal && Math.hypot(...[punto3(normal, a.camara.x), punto3(normal, a.camara.y)]) < 0.45) {
    let mejor = null;                        // la vista de esquina más parecida que ve la cara
    for (const az of [-45, 45, 135, -135]) for (const el of [35.264, -35.264]) {
      Object.assign(giro, { az, el });
      const c = camaraDeGiro(), s = punto3(c.z, a.camara.z);
      if (punto3(c.z, normal) > 0.1 && (!mejor || s > mejor.s + 1e-6)) mejor = { s, az, el, c };
    }
    Object.assign(giro, { az: mejor.az, el: mejor.el });
    a.modo = "libre"; a.camara = mejor.c;
    a.vista = vistaCon(mejor.c, a.vista.z, centroPieza(), W * 0.42, H * 0.5);
  }
  ponerModo(a.modo);
  irA(a.camara, a.vista, () => { if (a.modo === "iso" && !estado.empuje) mostrarPropuesta(estado.guardada || null); });
}
function recibirCroquis(m) {
  $("#modo-dibujo").hidden = !m.abierto;
  $("#formal").classList.toggle("puesto", !m.literal); $("#literal").classList.toggle("puesto", !!m.literal);
  if (!m.abierto) {
    estado.croquis = null; estado.porCaer = null; estado.empuje = null; mostrarPerfil(null);
    if (estado.modo === "cara") salirDeCara(null); else pintar();
    return;
  }
  if (m.fuera && estado.caras.some((c) => c.i === m.i)) {             // el dibujo se queda sobre la cara: se empuja
    estado.croquis = { i: m.i, nombre: m.nombre, trazos: m.trazos.map(([id, mm]) => ({ id, mm })) };
    estado.empuje = { d: 0, pasante: false, arrastre: null };
    ponerEstado("Arrastra el dibujo: hacia fuera, saliente; hacia dentro, corte");
    if (estado.modo === "cara") salirDeCara(normalDe(m.i)); else pintar();
    return;
  }
  estado.empuje = null;
  const cam = hacerCamara(m.dir, m.arriba), [x0, y0, x1, y1] = m.caja;
  const nueva = estado.modo !== "cara" || !estado.croquis || estado.croquis.i !== m.i || estado.croquis.nombre !== m.nombre;
  if (estado.modo !== "cara") anterior = { modo: estado.modo, camara, vista: { ...vista } };
  estado.croquis = { i: m.i, nombre: m.nombre, trazos: m.trazos.map(([id, mm]) => ({ id, mm })) };
  ponerModo("cara");
  if (!nueva) { pintar(); return; }
  ponerEstado(`Cara ${m.nombre}: dibuja la forma y pulsa Salir para empujarla`);
  // la cara ocupa algo más de la mitad de la pantalla, a la izquierda del panel
  const z = Math.max(ZMIN, Math.min(ZMAX, HOJA_ANCHO_MM / W * Math.min(0.55 * W / Math.max(1, x1 - x0), 0.62 * H / Math.max(1, y1 - y0))));
  const k = HOJA_ANCHO_MM / W / z;
  irA(cam, { x: (x0 + x1) / 2 - 0.4 * W * k, y: (y0 + y1) / 2 - 0.47 * H * k, z }, () => {
    if (!estado.porCaer) return;
    const mm = estado.porCaer.map(proyectar); estado.porCaer = null;
    const id = `s${Date.now().toString(36)}${estado.n++}`;
    estado.croquis.trazos.push({ id, mm });
    enviar({ t: "stroke", hoja: estado.hoja, croquis: true, id, tipo: "pen", points: mm.map((p) => p.map(red)) });
    pintar();
  });
}

// --- empujar: arrastrar el perfil según la normal de la cara (d > 0 saliente, d < 0 corte) --------
const mover = (p, d) => p.map((v, k) => v + d * estado.perfil.normal[k]);
function centroPerfil() {
  const b = estado.perfil.base;
  return [0, 1, 2].map((k) => { const e = b.map((p) => p[k]); return (Math.min(...e) + Math.max(...e)) / 2; });
}
const normalEnPantalla = () => [punto3(estado.perfil.normal, camara.x), punto3(estado.perfil.normal, camara.y)];
function flecha() {                          // del centro del perfil, ya empujado, 60 px hacia fuera
  const [x, y] = aPx(proyectar(mover(centroPerfil(), estado.empuje.d))), n = normalEnPantalla(), l = Math.hypot(...n) || 1;
  return [[x, y], [x + 60 * n[0] / l, y - 60 * n[1] / l]];
}
function dentro(pol, x, y) {
  let si = false;
  for (let i = 0, j = pol.length - 1; i < pol.length; j = i++) {
    const [xi, yi] = pol[i], [xj, yj] = pol[j];
    if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) si = !si;
  }
  return si;
}
function cogeEmpuje(e) {                     // ¿el contacto cae en el perfil, en su punta o en la flecha?
  if (!estado.empuje || !estado.perfil || estado.anim || estado.modo === "cara") return false;
  const x = e.clientX, y = e.clientY, [a, b] = flecha(), dx = b[0] - a[0], dy = b[1] - a[1];
  const s = Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy)));
  const coge = Math.hypot(x - a[0] - s * dx, y - a[1] - s * dy) < 30
    || [0, estado.empuje.d].some((d) => dentro(estado.perfil.base.map((p) => aPx(proyectar(mover(p, d)))), x, y));
  if (!coge) return false;
  const n = normalEnPantalla();
  if (Math.hypot(...n) < 0.2) { ponerEstado("Desde aquí no se ve la profundidad: gira un poco la pieza"); return true; }
  estado.empuje.arrastre = { id: e.pointerId, q: aMm(x, y), d: estado.empuje.d };
  try { lienzo.setPointerCapture(e.pointerId); } catch { /* sin captura */ }
  return true;
}
function arrastrarEmpuje(e) {
  const a = estado.empuje.arrastre, q = aMm(e.clientX, e.clientY), n = normalEnPantalla();
  ponerEmpuje(Math.round(a.d + ((q[0] - a.q[0]) * n[0] + (q[1] - a.q[1]) * n[1]) / (n[0] ** 2 + n[1] ** 2)));
}
function ponerEmpuje(d, pasante = false) {   // un corte que llega al otro lado queda pasante
  const tope = estado.perfil.tope;
  if (pasante || d <= -tope + 0.01) { d = -tope; pasante = true; }
  Object.assign(estado.empuje, { d, pasante });
  pintarFondo(); pintar();
}
function pintarEmpuje() {
  const { d } = estado.empuje, base = estado.perfil.base, color = d < 0 ? "#c5221f" : "#e07b00";
  ctx.strokeStyle = ctx.fillStyle = color; ctx.lineWidth = 3;
  const punta = base.map((p) => proyectar(mover(p, d)));
  polilinea(base.map(proyectar));
  for (const h of estado.perfil.huecos) { polilinea(h.base.map(proyectar)); if (d) polilinea(h.base.map((p) => proyectar(mover(p, d)))); }
  if (d) {
    ctx.globalAlpha = 0.18; ctx.beginPath(); punta.forEach((p, i) => ctx[i ? "lineTo" : "moveTo"](...aPx(p))); ctx.fill();
    ctx.globalAlpha = 1; polilinea(punta); ctx.lineWidth = 1.5;
    const cada = Math.max(1, Math.floor(base.length / 8));
    for (let i = 0; i < base.length; i += cada) polilinea([proyectar(base[i]), punta[i]]);
  }
  const [a, b] = flecha(), l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, ux = (b[0] - a[0]) / l, uy = (b[1] - a[1]) / l;
  ctx.lineWidth = 5; ctx.beginPath(); ctx.moveTo(...a); ctx.lineTo(...b); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(b[0] + 14 * ux, b[1] + 14 * uy);
  ctx.lineTo(b[0] - 11 * uy, b[1] + 11 * ux); ctx.lineTo(b[0] + 11 * uy, b[1] - 11 * ux); ctx.fill();
  if (d) {
    const texto = estado.empuje.pasante ? "Pasante" : `${String(Math.abs(d)).replace(".", ",")} mm`;
    ctx.font = "600 20px system-ui, sans-serif"; ctx.textAlign = "left"; ctx.textBaseline = "middle";
    ctx.lineWidth = 5; ctx.strokeStyle = "#fff"; ctx.strokeText(texto, b[0] + 22, b[1]); ctx.fillText(texto, b[0] + 22, b[1]);
  }
}

function rejillaRecta() {                    // modo 2D: cuadrícula de 10 mm reales que pasa por el 0,0,0
  const mm = estado.rejilla_mm, [x0, y0] = aMm(0, H), [x1, y1] = aMm(W, 0);
  ctx.strokeStyle = getComputedStyle(document.documentElement).getPropertyValue("--rejilla");
  ctx.lineWidth = 1; ctx.beginPath();
  for (let x = Math.ceil(x0 / mm) * mm; x < x1; x += mm) { const a = aPx([x, y0]), b = aPx([x, y1]); ctx.moveTo(...a); ctx.lineTo(...b); }
  for (let y = Math.ceil(y0 / mm) * mm; y < y1; y += mm) { const a = aPx([x0, y]), b = aPx([x1, y]); ctx.moveTo(...a); ctx.lineTo(...b); }
  ctx.stroke();
}

function polilinea(pts, enMm = true) {
  ctx.beginPath();
  pts.forEach((p, i) => { const [x, y] = enMm ? aPx(p) : p; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
  ctx.stroke();
}

function pintar() {
  ctx.clearRect(0, 0, W, H);
  if (estado.modo === "montaje") { pintarMontaje(); return; }
  const iso = estado.modo === "iso" && !estado.anim, cara = estado.modo === "cara" && !estado.anim;
  if (!iso) pintarPieza3D();
  if (iso) rejillaIso(); else if (cara) rejillaRecta();
  ctx.lineCap = ctx.lineJoin = "round";
  ctx.strokeStyle = "#1d1d1f"; ctx.lineWidth = 1.6; ctx.globalAlpha = estado.pieza.length ? 0.45 : 1;
  if (iso) for (const t of estado.trazos) if (!estado.resueltos.has(t.id)) polilinea(t.mm);
  ctx.globalAlpha = 1;
  ctx.strokeStyle = "#1f5fbf"; ctx.lineWidth = 2.4;
  if (iso) for (const l of estado.pieza) polilinea(l); else aristas3D();
  if (cara && estado.croquis) {
    ctx.strokeStyle = "#1d1d1f"; ctx.lineWidth = 1.8;
    for (const t of estado.croquis.trazos) polilinea(t.mm);
    if (estado.perfil) { ctx.strokeStyle = "#e07b00"; ctx.lineWidth = 3; polilinea(estado.perfil.contorno); for (const h of estado.perfil.huecos) polilinea(h.contorno); }
  }
  if (iso && estado.fantasma) {
    ctx.strokeStyle = "#e07b00"; ctx.lineWidth = 2.6; ctx.setLineDash([9, 6]);
    for (const l of estado.fantasma) polilinea(l);
    ctx.setLineDash([]);
  }
  if (estado.empuje && estado.perfil && !cara && !estado.anim) pintarEmpuje();
  pintarEjes();
  if (estado.actual) { ctx.strokeStyle = "#1d1d1f"; ctx.lineWidth = 1.6; polilinea(estado.actual.pts, false); }
}

// --- captura del lápiz -------------------------------------------------------------------------
const admite = (e) => PERFIL.entradas.includes(e.pointerType) && !(e.pointerType === "touch" && dedos.size > 1);
// Un dedo: tocar una cara para dibujar en ella (y arrastrar el dibujo por empujar). Dos dedos: mover y acercar.
// Tres dedos: girar, como la rueda pulsada en SolidWorks (así lo pide Pau, 23/12). El lápiz manda siempre:
// mientras se dibuja, o si el lápiz acaba de estar cerca de la pantalla, un contacto es la palma y no hace nada.
let dedo = null, ultimoLapiz = -1e9;
let tres = null;                            // giro con tres dedos: { x, y (centro), gira }; dura hasta levantar todos
function centroDedos() { const v = [...dedos.values()]; return [0, 1].map((k) => v.reduce((s, p) => s + p[k], 0) / v.length); }
const GIRO_PX = 10, TOQUE_MS = 350, PALMA_MS = 700;
const esToque = (pts) => { const x = pts.map((p) => p[0]), y = pts.map((p) => p[1]);
  return Math.max(...x) - Math.min(...x) < 7 && Math.max(...y) - Math.min(...y) < 7 && pts.at(-1)[3] - pts[0][3] < TOQUE_MS; };
const dedos = new Map();
let pellizco = null;
function medirDedos() {
  const [a, b] = [...dedos.values()];
  return { cx: (a[0] + b[0]) / 2, cy: (a[1] + b[1]) / 2, d: Math.max(20, Math.hypot(a[0] - b[0], a[1] - b[1])) };
}
const punto = (e) => [e.clientX, e.clientY, e.pointerType === "mouse" || !e.pressure ? 0.5 : e.pressure,
                      e.timeStamp, e.tiltX || 0, e.tiltY || 0];

lienzo.addEventListener("pointerdown", (e) => {
  if (e.pointerType === "touch") {
    dedos.set(e.pointerId, [e.clientX, e.clientY]);
    if (estado.modo === "montaje") {
      if (dedos.size === 1 && e.timeStamp - ultimoLapiz > PALMA_MS && !mont.arrastre) { cogerMontaje(e); e.preventDefault(); return; }
      if (dedos.size === 2) cancelarMontaje();
    }
    if (dedos.size === 1 && e.timeStamp - ultimoLapiz > PALMA_MS && cogeEmpuje(e)) return;
    if (dedos.size === 1 && !estado.actual && !estado.anim && estado.modo !== "cara" && e.timeStamp - ultimoLapiz > PALMA_MS)
      dedo = { id: e.pointerId, x: e.clientX, y: e.clientY, t: e.timeStamp, gira: false };
    if (dedos.size === 2) {
      dedo = null; if (estado.empuje) estado.empuje.arrastre = null;
      const m = medirDedos();
      if (tres) return;                       // al soltar el giro no se vuelve al pellizco: daría un salto
      pellizco = { mm: aMm(m.cx, m.cy), d: m.d, z: vista.z, t: e.timeStamp, vista: { ...vista } };
      e.preventDefault(); pintar(); return;
    }
    if (dedos.size >= 3) {
      if (pellizco && e.timeStamp - pellizco.t < 300) Object.assign(vista, pellizco.vista);   // el pellizco era el principio del giro
      pellizco = null; dedo = null; if (estado.empuje) estado.empuje.arrastre = null;
      const [x, y] = centroDedos(); tres = { x, y, gira: !!(tres && tres.gira) };
      if (estado.modo === "cara") ponerEstado("Pulsa Salir para poder girar la pieza");
      e.preventDefault(); pintar(); return;
    }
  }
  if (e.pointerType === "mouse" && e.button > 0) {                          // en el PC: arrastrar con la rueda o el botón derecho gira; un clic elige la cara
    if (estado.modo !== "cara" && !estado.anim) dedo = { id: e.pointerId, x: e.clientX, y: e.clientY, t: e.timeStamp, gira: false };
    return;
  }
  if (e.pointerType === "pen") { ultimoLapiz = e.timeStamp; dedo = null; }
  if (estado.modo === "montaje") { if (e.pointerType !== "touch" && !mont.arrastre) { cogerMontaje(e); e.preventDefault(); } return; }
  if (!admite(e) || estado.actual || pellizco || estado.anim) return;
  if (estado.empuje) {                                               // con un dibujo por empujar, el lápiz también empuja
    if (!cogeEmpuje(e)) ponerEstado("Arrastra el dibujo naranja, o pulsa ✗ para borrarlo");
    return;
  }
  e.preventDefault();
  try { lienzo.setPointerCapture(e.pointerId); } catch { /* puntero sin captura: se sigue igual */ }
  estado.actual = { id: `s${Date.now().toString(36)}${estado.n++}`, pointerId: e.pointerId, tipo: e.pointerType,
                    pausaPrevia: estado.ultimoFin ? e.timeStamp - estado.ultimoFin : null, pts: [punto(e)],
                    mmVivo: [aMm(e.clientX, e.clientY)] };
});
lienzo.addEventListener("pointermove", (e) => {
  if (e.pointerType === "pen") { ultimoLapiz = e.timeStamp; dedo = null; }
  if (estado.empuje && estado.empuje.arrastre && estado.empuje.arrastre.id === e.pointerId) { arrastrarEmpuje(e); return; }
  if (mont.arrastre && mont.arrastre.id === e.pointerId) { moverMontaje(e); return; }
  if (dedo && e.pointerId === dedo.id) {
    if (!dedo.gira && Math.hypot(e.clientX - dedo.x, e.clientY - dedo.y) > (e.pointerType === "mouse" ? 4 : 14)) { dedo.gira = true; dedo.x = e.clientX; dedo.y = e.clientY; }
    if (dedo.gira && !estado.anim && e.pointerType === "mouse") { girar(e.clientX - dedo.x, e.clientY - dedo.y); dedo.x = e.clientX; dedo.y = e.clientY; }
  }
  if (dedos.has(e.pointerId)) dedos.set(e.pointerId, [e.clientX, e.clientY]);
  if (tres && dedos.size >= 3 && dedos.has(e.pointerId)) {
    const [x, y] = centroDedos();
    if (!tres.gira && Math.hypot(x - tres.x, y - tres.y) > GIRO_PX) { Object.assign(tres, { x, y, gira: true }); enviar({ t: "gesto", dedos: dedos.size }); }
    if (tres.gira && !estado.anim && estado.modo !== "cara") girar(x - tres.x, y - tres.y);
    if (tres.gira) { tres.x = x; tres.y = y; }
    return;
  }
  if (pellizco && dedos.size >= 2) {
    const m = medirDedos();
    anclar(pellizco.mm, m.cx, m.cy, pellizco.z * m.d / pellizco.d);
    return;
  }
  const t = estado.actual;
  if (!t || e.pointerId !== t.pointerId) return;
  const co = e.getCoalescedEvents ? e.getCoalescedEvents() : [];
  const n0 = t.pts.length;
  for (const c of (co.length ? co : [e])) {
    const u = t.pts[t.pts.length - 1];
    if (Math.hypot(c.clientX - u[0], c.clientY - u[1]) >= 0.5) { t.pts.push(punto(c)); t.mmVivo.push(aMm(c.clientX, c.clientY)); }
  }
  ctx.strokeStyle = "#1d1d1f"; ctx.lineWidth = 1.6; ctx.lineCap = "round";
  polilinea(t.pts.slice(Math.max(0, n0 - 1)), false);                   // solo el tramo nuevo
});
function terminar(e) {
  dedos.delete(e.pointerId);
  if (tres && dedos.size >= 3) [tres.x, tres.y] = centroDedos();
  if (!dedos.size) tres = null;
  if (e.pointerType === "pen") ultimoLapiz = e.timeStamp;
  if (mont.arrastre && mont.arrastre.id === e.pointerId) { soltarMontaje(e); return; }
  if (estado.empuje && estado.empuje.arrastre && estado.empuje.arrastre.id === e.pointerId) { estado.empuje.arrastre = null; return; }
  if (dedo && e.pointerId === dedo.id) {
    const d = dedo; dedo = null;
    if (!d.gira && e.type === "pointerup" && e.timeStamp - d.t < TOQUE_MS && !estado.anim && estado.modo !== "montaje") abrirCara(tocar(d.x, d.y));
    return;
  }
  if (pellizco && dedos.size < 2) pellizco = null;
  const t = estado.actual;
  if (!t || e.pointerId !== t.pointerId) return;
  estado.actual = null; estado.ultimoFin = e.timeStamp;
  if (e.type === "pointercancel" && estado.modo !== "iso") { pintar(); return; }
  if (esToque(t.pts)) {                                              // un punto no es un trazo: elige la cara
    if (estado.modo !== "cara") abrirCara(tocar(...t.pts[0]));
    pintar(); return;
  }
  if (estado.modo === "libre") {                                     // dibujar sobre una cara girada: croquis en ella
    const toque = tocar(...t.pts[0]);
    if (!toque) ponerEstado("Dibuja sobre una cara, o pulsa Isométrica para dibujar libre");
    else {
      const o = a3D(aMm(...t.pts[0]), toque.h), n = toque.i === null ? null : normalDe(toque.i);
      abrirCara(toque, n && t.pts.map((p) => {                       // cada punto, sobre el plano de la cara
        const q = a3D(aMm(p[0], p[1]), 0), s = (punto3(o, n) - punto3(q, n)) / punto3(camara.z, n);
        return q.map((v, k) => v + s * camara.z[k]);
      }));
    }
    pintar(); return;
  }
  if (t.pts.length >= 2) {
    t.mm = t.mmVivo;
    const croquis = estado.modo === "cara";
    if (croquis) { if (!estado.croquis) return; estado.croquis.trazos.push(t); mostrarPerfil(null); } else estado.trazos.push(t);
    estado.fantasma = null; mostrarPropuesta(null);                  // al dibujar, la propuesta deja de valer
    const t0 = t.pts[0][3];
    enviar({ t: "stroke", hoja: estado.hoja, ...(croquis ? { croquis } : {}), id: t.id, tipo: t.tipo, k: red(mmPorPx()),
             pausa_previa_ms: t.pausaPrevia === null ? null : Math.round(t.pausaPrevia), entrada: "web",
             points: t.pts.map(([, , p, ts, tx, ty], i) => [...t.mmVivo[i].map(red), red(p), Math.round(ts - t0), tx, ty]) });
  }
  pintar();
}
function normalDe(i) {
  const c = estado.caras.find((f) => f.i === i), [a, b, d] = c.t[0].map((k) => c.v[k]);
  return unidad(cruz(b.map((v, k) => v - a[k]), d.map((v, k) => v - a[k])));
}
lienzo.addEventListener("pointerup", terminar);
lienzo.addEventListener("pointercancel", terminar);
lienzo.addEventListener("contextmenu", (e) => e.preventDefault());
for (const ev of ["touchstart", "touchmove"])                              // sin lupa ni desplazamiento en Safari
  lienzo.addEventListener(ev, (e) => e.preventDefault(), { passive: false });

// --- propuesta y botones -----------------------------------------------------------------------
function mostrarPropuesta(m, guardar) {     // guardar: se está girando; la propuesta vuelve con la isométrica
  if (guardar) estado.guardada = estado.propuesta;
  else if (estado.modo !== "iso" || estado.anim) { estado.guardada = m && m.id ? m : null; m = null; }
  else estado.guardada = null;
  estado.propuesta = m && m.id ? m : null;
  estado.fantasma = estado.propuesta ? m.fantasma : null;
  const caja = $("#propuesta");
  caja.hidden = !estado.propuesta;
  if (estado.propuesta) {
    caja.classList.toggle("dudosa", !!m.dudosa);
    $("#texto-propuesta").textContent = (m.dudosa ? "¿Quizá? " : "¿Es esto? ") + m.texto
      + (m.alternativas ? ` (${m.alternativas} lectura${m.alternativas > 1 ? "s" : ""} más)` : "");
  }
  pintar();
}
$("#si").onclick = () => { if (estado.propuesta) { enviar({ t: "si", id: estado.propuesta.id }); mostrarPropuesta(null); } };
$("#no").onclick = () => { if (estado.propuesta) { enviar({ t: "no", id: estado.propuesta.id }); mostrarPropuesta(null); } };
// Panel del modo 2D: saliente o corte, y profundidad
// (con el dibujo por empujar; dentro de la cara solo se confirma qué forma se ha leído)
function mostrarPerfil(m) {
  estado.perfil = m && m.id ? m : null;
  $("#perfil").hidden = !estado.perfil;
  if (estado.perfil) { $("#texto-perfil").textContent = estado.perfil.texto; pintarFondo(); }
  pintar();
}
function pintarFondo() {
  const e = estado.empuje, d = e ? e.d : 0;
  for (const q of ["#perfil .modo", "#perfil .medida", "#pasante", "#si-perfil"]) $(q).hidden = !e;
  $("#empujar").hidden = !!e;
  $("#modo-suma").classList.toggle("puesto", d > 0); $("#modo-resta").classList.toggle("puesto", d < 0);
  $("#pasante").classList.toggle("puesto", !!e && e.pasante);
  $("#fondo").value = Math.abs(d); $("#si-perfil").disabled = !d;
}
const signo = () => (estado.empuje.d < 0 ? -1 : 1), ponerMedida = (mm) => ponerEmpuje(signo() * Math.max(0.5, mm));
$("#modo-suma").onclick = () => ponerEmpuje(Math.abs(estado.empuje.d) || 10);
$("#modo-resta").onclick = () => ponerEmpuje(-(Math.abs(estado.empuje.d) || Math.min(10, estado.perfil.tope)));
$("#pasante").onclick = () => ponerEmpuje(0, true);
$("#fondo").onchange = () => ponerMedida(Number($("#fondo").value) || Math.abs(estado.empuje.d));
for (const b of document.querySelectorAll("[data-mas]")) b.onclick = () => ponerMedida(Math.abs(estado.empuje.d) + Number(b.dataset.mas));
$("#si-perfil").onclick = () => {
  if (!estado.perfil || !estado.empuje || !estado.empuje.d) return;
  const { d, pasante } = estado.empuje;
  enviar({ t: "si_perfil", id: estado.perfil.id, modo: d > 0 ? "suma" : "resta", distancia: pasante ? null : Math.abs(d) });
};
$("#empujar").onclick = () => { if (!estado.anim) enviar({ t: "salir_cara" }); };
$("#no-perfil").onclick = () => { if (estado.perfil) enviar({ t: "no_perfil" }); };
for (const [q, literal] of [["#formal", false], ["#literal", true]]) $(q).onclick = () => {
  if (estado.anim || estado.actual) return;
  $("#formal").classList.toggle("puesto", !literal); $("#literal").classList.toggle("puesto", literal);
  enviar({ t: "literal", literal });
};
$("#centrar").onclick = () => { if (!estado.anim && !estado.actual) centrar(); };
$("#isometrica").onclick = () => { if (!estado.anim) volverAIso(); };
$("#salir-cara").onclick = () => { if (!estado.anim) enviar({ t: "salir_cara" }); };
$("#deshacer-trazo").onclick = () => {
  if (estado.croquis) { if (estado.croquis.trazos.pop()) { enviar({ t: "deshacer_trazo" }); mostrarPerfil(null); } return; }
  if (estado.trazos.pop()) { enviar({ t: "deshacer_trazo" }); mostrarPropuesta(null); } };
$("#deshacer-op").onclick = () => enviar({ t: "deshacer_operacion" });

// --- conexión ------------------------------------------------------------------------------------
function ponerEstado(t) { $("#estado").textContent = t; }
function enviar(m) {
  if (estado.ws && estado.ws.readyState === WebSocket.OPEN) estado.ws.send(JSON.stringify(m));
  else if (m.t === "stroke") { estado.cola.push(m); ponerEstado("Sin conexión: se enviará al reconectar"); }
}
function conectar() {
  const k = new URLSearchParams(location.search).get("k") || "";
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws?k=${encodeURIComponent(k)}`);
  estado.ws = ws;
  ws.onopen = () => {
    estado.conectado = true; estado.reintento = 500; $("#conexion").classList.add("ok");
    ponerEstado(`Conectado · ${PERFIL.nombre}`);
    enviar({ t: "hello", perfil: PERFIL_ID, dispositivo: PERFIL.nombre, entradas: PERFIL.entradas,
             hoja_mm: [HOJA_ANCHO_MM, red(H * mmPorPx())], pantalla_px: [W, H], dpr });
    enviar({ t: "rejilla", iso: true });
  };
  ws.onmessage = (ev) => recibir(JSON.parse(ev.data));
  ws.onclose = () => {
    estado.conectado = false; $("#conexion").classList.remove("ok");
    ponerEstado(k ? "Sin conexión · reintentando…" : "Falta el token: abre la URL completa que imprime el PC");
    setTimeout(conectar, estado.reintento); estado.reintento = Math.min(estado.reintento * 2, 8000);
  };
}
function recibir(m) {
  switch (m.t) {
    case "hola":
      if (estado.web && estado.web !== m.web && !estado.cola.length) { location.reload(); return; }      // hay una app más nueva
      estado.web = m.web;
      // El servidor manda: la hoja queda como él la tiene (sigue ahí aunque se reinicie). Lo dibujado sin conexión se
      // envía al final, si era de la pieza que sigue abierta.
      estado.cola = estado.cola.filter((c) => c.hoja === m.abierta);
      estado.rejilla_mm = m.rejilla_mm; estado.escala_iso = m.escala_iso;
      $("#escala").textContent = `· cuadro = ${m.rejilla_mm} mm${m.solidworks ? "" : " · sin SolidWorks"}`;
      pintar(); break;
    case "biblioteca": recibirBiblioteca(m); break;
    case "hoja":
      if (estado.hoja !== m.id || estado.modo === "montaje") {
        limpiarHoja(); ponerModo("iso"); camara = CAM_ISO; estado.porCentrar = true; ponerEstado("Dibuja, o toca una cara de la pieza");
      }
      estado.hoja = m.id; estado.trazos = m.trazos.map(([id, mm]) => ({ id, mm })); estado.alDia = true;
      pintar(); break;
    case "montaje": recibirMontaje(m); break;
    case "uniones": recibirUniones(m); break;
    case "pieza":
      estado.pieza = m.lineas;
      estado.caras = m.caras; estado.aristas = m.aristas; estado.version = m.version; estado.resueltos = new Set(m.resueltos);
      $("#operaciones").textContent = m.operaciones.length ? `${m.operaciones.length} operación(es): ${m.operaciones.at(-1)}` : "";
      pintar(); break;
    case "propuesta":
      if (estado.alDia) {                      // es lo último que llega al abrir una hoja
        estado.alDia = false;
        for (const c of estado.cola.splice(0)) {
          const t = { id: c.id, mm: c.points.map((p) => p.slice(0, 2)) };
          if (c.croquis && estado.croquis) estado.croquis.trazos.push(t); else if (!c.croquis) estado.trazos.push(t);
          enviar(c);
        }
        mostrarPropuesta(m);
        if (estado.porCentrar && estado.modo === "iso") centrar();
        estado.porCentrar = false; break;
      }
      mostrarPropuesta(m); break;
    case "croquis": recibirCroquis(m); break;
    case "perfil": mostrarPerfil(m); break;
    case "estado": ponerEstado(m.texto); break;
    case "sw": $("#sw").textContent = m.texto; $("#sw").classList.toggle("error", !m.ok); break;
  }
}

redimensionar();
conectar();
