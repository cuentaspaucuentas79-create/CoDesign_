// Panel de piezas y ensamblajes: la lista con su miniatura, crear, abrir, nombrar y borrar; y, dentro de un
// ensamblaje, elegir qué pieza se pone. El PC guarda todo: aquí solo se enseña lo que manda (mensaje «biblioteca»).
"use strict";

let biblio = { piezas: [], montajes: [], abierta: {}, volver: null }, panel = null;       // panel: null | "piezas" | "montajes" | "poner"
const SVG = "http://www.w3.org/2000/svg";

function miniatura(lineas) {
  const svg = document.createElementNS(SVG, "svg");
  if (!lineas.length) return svg;
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const l of lineas) for (const [x, y] of l) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  const m = 0.06 * Math.max(x1 - x0, y1 - y0, 1);
  svg.setAttribute("viewBox", `${x0 - m} ${-y1 - m} ${x1 - x0 + 2 * m} ${y1 - y0 + 2 * m}`);
  for (const l of lineas) {
    const p = document.createElementNS(SVG, "polyline");
    p.setAttribute("points", l.map(([x, y]) => `${x},${-y}`).join(" "));
    svg.append(p);
  }
  return svg;
}
function boton(texto, titulo, f, clase) {
  const b = document.createElement("button");
  b.textContent = texto; b.title = titulo; b.setAttribute("aria-label", titulo); b.onclick = f;
  if (clase) b.className = clase;
  return b;
}
function tarjeta(tipo, x) {
  const div = document.createElement("div"), abrir = document.createElement("button"), poner = panel === "poner";
  const abierta = biblio.abierta.tipo === tipo && biblio.abierta.id === x.id;
  div.className = "tarjeta" + (abierta && !poner ? " puesta" : "");
  abrir.className = "abrir"; abrir.disabled = poner && !x.n;
  const nombre = document.createElement("b"), detalle = document.createElement("small");
  nombre.textContent = x.nombre;
  detalle.textContent = tipo === "montaje" ? `${x.n} pieza${x.n === 1 ? "" : "s"}` : x.n ? `${x.n} operaci${x.n === 1 ? "ón" : "ones"}` : "vacía";
  abrir.append(tipo === "pieza" ? miniatura(x.mini) : miniaturaMontaje(x), nombre, detalle);
  abrir.onclick = () => {
    abrirPanel(null);
    if (poner) enviar({ t: "poner", pieza: x.id });
    else if (!abierta) enviar({ t: tipo === "pieza" ? "pieza_abrir" : "montaje_abrir", id: x.id });
  };
  div.append(abrir);
  if (!poner) {
    const fila = document.createElement("div"); fila.className = "fila";
    fila.append(boton("Nombre", `Cambiar el nombre de ${x.nombre}`, () => renombrar(tipo, x)),
                boton("Borrar", `Borrar ${x.nombre}`, () => {
                  if (x.usos && x.usos.length) return avisar(`${x.nombre} está puesta en ${x.usos.join(", ")}: quítala de ahí antes de borrarla`);
                  if (confirm(`¿Borrar «${x.nombre}»?`)) enviar({ t: "borrar", tipo, id: x.id });
                }));
    div.append(fila);
  }
  return div;
}
function miniaturaMontaje() {                 // un ensamblaje no tiene miniatura propia: dos cajas
  return miniatura([[[0, 0], [20, -10], [40, 0], [20, 10], [0, 0]], [[0, 0], [0, 10], [20, 20], [40, 10], [40, 0]], [[0, 10], [20, 0], [40, 10]],
                    [[20, 0], [20, -10]], [[10, 15], [10, 25], [20, 30], [30, 25], [30, 15]], [[10, 25], [20, 20], [30, 25]], [[20, 20], [20, 10]]]);
}
function avisar(texto) { $("#aviso-panel").textContent = texto; }
function renombrar(tipo, x) {
  const nombre = prompt("Nombre:", x.nombre);
  if (nombre && nombre.trim() && nombre.trim() !== x.nombre) enviar({ t: "renombrar", tipo, id: x.id, nombre: nombre.trim() });
}
function abrirPanel(cual) { panel = panel === cual ? null : cual; avisar(""); pintarPanel(); }
function pintarPanel() {
  $("#panel").hidden = !panel;
  $("#ver-piezas").classList.toggle("puesto", biblio.abierta.tipo === "pieza");
  $("#ver-montajes").classList.toggle("puesto", biblio.abierta.tipo === "montaje");
  $("#nombre").textContent = biblio.abierta.nombre || "";
  $("#volver").hidden = !biblio.volver;
  if (biblio.volver) $("#volver").textContent = `← ${biblio.volver.nombre}`;
  if (!panel) return;
  const montajes = panel === "montajes", lista = $("#lista");
  $("#titulo-panel").textContent = montajes ? "Ensamblajes" : panel === "poner" ? "¿Qué pieza pones?" : "Piezas";
  $("#crear").hidden = panel === "poner"; $("#crear").textContent = montajes ? "+ Ensamblaje nuevo" : "+ Pieza nueva";
  lista.replaceChildren(...(montajes ? biblio.montajes.map((x) => tarjeta("montaje", x)) : biblio.piezas.map((x) => tarjeta("pieza", x))));
  if (montajes && !biblio.montajes.length) avisar("Todavía no hay ninguno: crea uno y pon en él tus piezas");
}
function recibirBiblioteca(m) { biblio = m; pintarPanel(); }

$("#ver-piezas").onclick = () => abrirPanel("piezas");
$("#ver-montajes").onclick = () => abrirPanel("montajes");
$("#cerrar-panel").onclick = () => abrirPanel(null);
$("#crear").onclick = () => { enviar({ t: panel === "montajes" ? "montaje_nuevo" : "pieza_nueva" }); abrirPanel(null); };
$("#nombre").onclick = () => renombrar(biblio.abierta.tipo, biblio.abierta);
$("#volver").onclick = () => { if (biblio.volver) enviar({ t: "montaje_abrir", id: biblio.volver.id }); };
