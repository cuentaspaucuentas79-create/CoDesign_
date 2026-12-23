// codesign · tableta. Captura del lápiz (Pointer Events), rejilla isométrica, fantasma de la lectura y ✓/✗.
// La captura viene de la app antigua (codesign/app-tablet, probada con una Samsung el 17/12); el resto es nuevo.
// Coordenadas que se envían: mm de la hoja, origen abajo a la izquierda, eje Y hacia arriba.
"use strict";

const PERFILES = {
  ipad:     { nombre: "iPad + Apple Pencil", entradas: ["pen"] },
  android:  { nombre: "Android + lápiz", entradas: ["pen"] },
  raton:    { nombre: "Ratón o dedo (pruebas)", entradas: ["mouse", "touch", "pen"] },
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
const ZMIN = 0.3, ZMAX = 8;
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

function polilinea(pts, enMm = true) {
  ctx.beginPath();
  pts.forEach((p, i) => { const [x, y] = enMm ? aPx(p) : p; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
  ctx.stroke();
}

function pintar() {
  ctx.clearRect(0, 0, W, H);
  rejillaIso();
  ctx.lineCap = ctx.lineJoin = "round";
  ctx.strokeStyle = "#1d1d1f"; ctx.lineWidth = 1.6; ctx.globalAlpha = estado.pieza.length ? 0.45 : 1;
  for (const t of estado.trazos) polilinea(t.mm);
  ctx.globalAlpha = 1;
  ctx.strokeStyle = "#1f5fbf"; ctx.lineWidth = 2.4;
  for (const l of estado.pieza) polilinea(l);
  if (estado.fantasma) {
    ctx.strokeStyle = "#e07b00"; ctx.lineWidth = 2.6; ctx.setLineDash([9, 6]);
    for (const l of estado.fantasma) polilinea(l);
    ctx.setLineDash([]);
  }
  pintarEjes();
  if (estado.actual) { ctx.strokeStyle = "#1d1d1f"; ctx.lineWidth = 1.6; polilinea(estado.actual.mmVivo, true); }
}

// --- captura del lápiz -------------------------------------------------------------------------
const admite = (e) => PERFIL.entradas.includes(e.pointerType) && !(e.pointerType === "touch" && dedos.size > 1);
// Dos dedos: mover y acercar la hoja (el lápiz manda siempre; un dedo o la palma no hacen nada en iPad/Android)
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
    if (dedos.size === 2) {
      if (estado.actual && estado.actual.tipo === "touch") estado.actual = null;   // el primer dedo no era un trazo
      const m = medirDedos();
      pellizco = { mm: aMm(m.cx, m.cy), d: m.d, z: vista.z };
      e.preventDefault(); pintar(); return;
    }
    if (dedos.size > 2) return;
  }
  if (!admite(e) || estado.actual || pellizco) return;
  e.preventDefault();
  try { lienzo.setPointerCapture(e.pointerId); } catch { /* puntero sin captura: se sigue igual */ }
  estado.actual = { id: `s${Date.now().toString(36)}${estado.n++}`, pointerId: e.pointerId, tipo: e.pointerType,
                    pausaPrevia: estado.ultimoFin ? e.timeStamp - estado.ultimoFin : null, pts: [punto(e)],
                    mmVivo: [aMm(e.clientX, e.clientY)] };
});
lienzo.addEventListener("pointermove", (e) => {
  if (dedos.has(e.pointerId)) dedos.set(e.pointerId, [e.clientX, e.clientY]);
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
  if (pellizco && dedos.size < 2) pellizco = null;
  const t = estado.actual;
  if (!t || e.pointerId !== t.pointerId) return;
  estado.actual = null; estado.ultimoFin = e.timeStamp;
  if (t.pts.length >= 2) {
    t.mm = t.mmVivo;
    estado.trazos.push(t);
    estado.fantasma = null; mostrarPropuesta(null);                  // al dibujar, la propuesta deja de valer
    const t0 = t.pts[0][3];
    enviar({ t: "stroke", id: t.id, tipo: t.tipo, k: red(mmPorPx()),
             pausa_previa_ms: t.pausaPrevia === null ? null : Math.round(t.pausaPrevia), entrada: "web",
             points: t.pts.map(([, , p, ts, tx, ty], i) => [...t.mmVivo[i].map(red), red(p), Math.round(ts - t0), tx, ty]) });
  }
  pintar();
}
lienzo.addEventListener("pointerup", terminar);
lienzo.addEventListener("pointercancel", terminar);
lienzo.addEventListener("contextmenu", (e) => e.preventDefault());
for (const ev of ["touchstart", "touchmove"])                              // sin lupa ni desplazamiento en Safari
  lienzo.addEventListener(ev, (e) => e.preventDefault(), { passive: false });

// --- propuesta y botones -----------------------------------------------------------------------
function mostrarPropuesta(m) {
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
$("#deshacer-trazo").onclick = () => { if (estado.trazos.pop()) { enviar({ t: "deshacer_trazo" }); mostrarPropuesta(null); } };
$("#deshacer-op").onclick = () => enviar({ t: "deshacer_operacion" });
$("#nueva").onclick = () => {
  if (!confirm("¿Empezar una pieza nueva? La de SolidWorks se queda abierta.")) return;
  estado.trazos = []; estado.pieza = []; enviar({ t: "nueva" }); mostrarPropuesta(null);
};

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
      // El servidor manda: si se reinició, lo dibujado sin conexión era de antes y se tira; la hoja queda como él la tiene.
      if (estado.servidor && estado.servidor !== m.servidor) estado.cola = [];
      estado.servidor = m.servidor;
      estado.trazos = (m.trazos || []).map(([id, mm]) => ({ id, mm }));
      estado.cola.splice(0).forEach((c) => { estado.trazos.push({ id: c.id, mm: c.points.map((p) => p.slice(0, 2)) }); enviar(c); });
      estado.rejilla_mm = m.rejilla_mm; estado.escala_iso = m.escala_iso;
      $("#escala").textContent = `· cuadro = ${m.rejilla_mm} mm${m.solidworks ? "" : " · sin SolidWorks"}`;
      pintar(); break;
    case "pieza":
      estado.pieza = m.lineas;
      $("#operaciones").textContent = m.operaciones.length ? `${m.operaciones.length} operación(es): ${m.operaciones.at(-1)}` : "";
      pintar(); break;
    case "propuesta": mostrarPropuesta(m); break;
    case "estado": ponerEstado(m.texto); break;
    case "sw": $("#sw").textContent = m.texto; $("#sw").classList.toggle("error", !m.ok); break;
  }
}

redimensionar();
conectar();
