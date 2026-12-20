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
const mmPorPx = () => HOJA_ANCHO_MM / W;
const aMm = (x, y) => [x * mmPorPx(), (H - y) * mmPorPx()];
const aPx = (p) => [p[0] / mmPorPx(), H - p[1] / mmPorPx()];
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
  if (estado.actual) { ctx.strokeStyle = "#1d1d1f"; ctx.lineWidth = 1.6; polilinea(estado.actual.pts, false); }
}

// --- captura del lápiz -------------------------------------------------------------------------
const admite = (e) => PERFIL.entradas.includes(e.pointerType);      // el dedo y la palma no dibujan en el iPad
const punto = (e) => [e.clientX, e.clientY, e.pointerType === "mouse" || !e.pressure ? 0.5 : e.pressure,
                      e.timeStamp, e.tiltX || 0, e.tiltY || 0];

lienzo.addEventListener("pointerdown", (e) => {
  if (!admite(e) || estado.actual) return;
  e.preventDefault();
  try { lienzo.setPointerCapture(e.pointerId); } catch { /* puntero sin captura: se sigue igual */ }
  estado.actual = { id: `s${Date.now().toString(36)}${estado.n++}`, pointerId: e.pointerId, tipo: e.pointerType,
                    pausaPrevia: estado.ultimoFin ? e.timeStamp - estado.ultimoFin : null, pts: [punto(e)] };
});
lienzo.addEventListener("pointermove", (e) => {
  const t = estado.actual;
  if (!t || e.pointerId !== t.pointerId) return;
  const co = e.getCoalescedEvents ? e.getCoalescedEvents() : [];
  const n0 = t.pts.length;
  for (const c of (co.length ? co : [e])) {
    const u = t.pts[t.pts.length - 1];
    if (Math.hypot(c.clientX - u[0], c.clientY - u[1]) >= 0.5) t.pts.push(punto(c));
  }
  ctx.strokeStyle = "#1d1d1f"; ctx.lineWidth = 1.6; ctx.lineCap = "round";
  polilinea(t.pts.slice(Math.max(0, n0 - 1)), false);                   // solo el tramo nuevo
});
function terminar(e) {
  const t = estado.actual;
  if (!t || e.pointerId !== t.pointerId) return;
  estado.actual = null; estado.ultimoFin = e.timeStamp;
  if (t.pts.length >= 2) {
    t.mm = t.pts.map(([x, y]) => aMm(x, y));
    estado.trazos.push(t);
    estado.fantasma = null; mostrarPropuesta(null);                  // al dibujar, la propuesta deja de valer
    const t0 = t.pts[0][3];
    enviar({ t: "stroke", id: t.id, tipo: t.tipo, k: red(mmPorPx()),
             pausa_previa_ms: t.pausaPrevia === null ? null : Math.round(t.pausaPrevia), entrada: "web",
             points: t.pts.map(([x, y, p, ts, tx, ty]) => [...aMm(x, y).map(red), red(p), Math.round(ts - t0), tx, ty]) });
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
    estado.cola.splice(0).forEach(enviar);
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
