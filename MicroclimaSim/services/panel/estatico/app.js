"use strict";
const $ = (id) => document.getElementById(id);
const NS = "http://www.w3.org/2000/svg";
const NOMBRES = { temperatura: "Temperatura", humedad: "Humedad", presion: "Presión", eco2: "eCO₂ (estimado)",
  tvoc: "TVOC", iluminancia: "Iluminancia", lluvia: "Lluvia (salida analógica)" };
const UNIDAD = { C: "°C", "%": "%", hPa: "hPa", ppm: "ppm", ppb: "ppb", lx: "lx", adc: "cuentas" };
const DECIMALES = { temperatura: 2, humedad: 1, presion: 1, eco2: 0, tvoc: 0, iluminancia: 0, lluvia: 0 };
const LINEAS = [["verdad", "Verdad"], ["cruda", "Cruda"], ["calibrada", "Calibrada"]];
const BANDERAS = ["Válido", "Rango", "Tasa de cambio", "Atípico", "Persistencia"];
// Cada bandera tiene una forma distinta, además del nombre en la leyenda.
const FORMAS = ["", "M-4-4H4V4H-4Z", "M0-5L5 4H-5Z", "M0-5.5L5.5 0L0 5.5L-5.5 0Z", "M-3.5 0a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0-7 0"];
const EVENTOS = { error_bme280: "BME280 sin respuesta", error_ccs811: "CCS811 sin respuesta",
  error_bh1750: "BH1750 sin respuesta", error_yl83: "Lluvia sin lectura válida", bh1750_saturado: "BH1750 en su tope",
  sin_energia: "Estación sin energía", encendido: "Estación encendida" };
const M = { iz: 58, de: 14, ar: 12, ab: 28 };
let opciones, estado, geo = null, indice = null, elegida = "";

function crear(tag, texto, clase) {
  const e = document.createElement(tag);
  if (texto !== undefined) e.textContent = texto;
  if (clase) e.className = clase;
  return e;
}
function svg(tag, attrs, texto) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (texto !== undefined) e.textContent = texto;
  return e;
}
const numero = (v, d) => v === null || v === undefined ? "sin dato"
  : v.toLocaleString("es-PE", { minimumFractionDigits: d, maximumFractionDigits: d });
// Hora de Perú, sea cual sea la zona del equipo.
const local = (t) => new Date((t - 5 * 3600) * 1000).toISOString();
const hora = (t) => local(t).slice(11, 16);
const dia = (t) => local(t).slice(8, 10) + "/" + local(t).slice(5, 7);

async function pedir(ruta, datos) {
  const r = await fetch(ruta, datos && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(datos) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error);
  return j;
}
async function ordenar(nombre, datos = {}) {
  try {
    await pedir("/api/" + nombre, datos);
    $("mensaje").textContent = "";
    await refrescar();
  } catch (e) { $("mensaje").textContent = e.message; }
}

function muestra(clase, forma) {
  const s = svg("svg", { width: forma ? 14 : 26, height: 14, "aria-hidden": "true" });
  s.append(forma ? svg("path", { d: forma, class: "marca", transform: "translate(7 7)" })
    : svg("line", { x1: 0, x2: 26, y1: 7, y2: 7, class: "trazo t-" + clase }));
  return s;
}

function marcasY(a, b) {
  const bruto = (b - a) / 5, p = 10 ** Math.floor(Math.log10(bruto));
  const paso = [1, 2, 5, 10].map((x) => x * p).find((x) => x >= bruto);
  const v = [];
  for (let y = Math.ceil(a / paso) * paso; y <= b + paso * 1e-6; y += paso) v.push(y);
  return [v, Math.max(0, -Math.floor(Math.log10(paso)))];
}

function dibujar(s) {
  const lienzo = $("svg"), W = lienzo.clientWidth, H = lienzo.clientHeight;
  lienzo.setAttribute("viewBox", `0 0 ${W} ${H}`);
  lienzo.replaceChildren();
  const lineas = LINEAS.filter(([k]) => s[k]);
  const valores = lineas.flatMap(([k]) => s[k]).filter((v) => v !== null);
  geo = null;
  if (!valores.length) {
    lienzo.append(svg("text", { x: W / 2, y: H / 2, "text-anchor": "middle" }, "Sin datos todavía. Pulsa Iniciar."));
    return;
  }
  let a = Math.min(...valores), b = Math.max(...valores);
  const holgura = (b - a) * 0.06 || 1;
  a -= holgura; b += holgura;
  const t0 = s.t[0], t1 = Math.max(s.t.at(-1), t0 + 3600);
  const X = (t) => M.iz + (t - t0) / (t1 - t0) * (W - M.iz - M.de);
  const Y = (v) => H - M.ab - (v - a) / (b - a) * (H - M.ab - M.ar);
  const [ys, dec] = marcasY(a, b);
  for (const y of ys) {
    lienzo.append(svg("line", { class: "rejilla", x1: M.iz, x2: W - M.de, y1: Y(y), y2: Y(y) }),
      svg("text", { x: M.iz - 8, y: Y(y) + 4, "text-anchor": "end" }, numero(y, dec)));
  }
  const paso = [900, 3600, 7200, 14400, 21600, 43200, 86400].find((p) => (t1 - t0) / p <= Math.max(3, W / 90)) || 86400;
  for (let t = Math.ceil((t0 - 18000) / paso) * paso + 18000; t <= t1; t += paso) {
    const medianoche = (t - 18000) % 86400 === 0;
    lienzo.append(svg("text", { x: X(t), y: H - 8, "text-anchor": "middle" }, medianoche ? dia(t) : hora(t)));
  }
  for (const [k] of lineas) {
    let d = "", pluma = "M";
    s[k].forEach((v, i) => {
      if (v === null) pluma = "M";
      else { d += pluma + X(s.t[i]).toFixed(1) + " " + Y(v).toFixed(1); pluma = "L"; }
    });
    lienzo.append(svg("path", { d, class: "trazo t-" + k }));
  }
  s.bandera.forEach((f, i) => {
    if (f && s.cruda[i] !== null) lienzo.append(svg("path", { d: FORMAS[f], class: "marca", transform: `translate(${X(s.t[i])} ${Y(s.cruda[i])})` }));
  });
  const cursor = svg("line", { class: "cursor", y1: M.ar, y2: H - M.ab, visibility: "hidden" });
  lienzo.append(cursor);
  geo = { X, t0, t1, W, cursor, s, lineas };
  if (indice !== null) senalar(indice);
}

function senalar(i) {
  if (!geo) return;
  const { s, X, W, cursor, lineas } = geo, pista = $("pista");
  indice = Math.max(0, Math.min(s.t.length - 1, i));
  const x = X(s.t[indice]), d = DECIMALES[s.variable];
  cursor.setAttribute("x1", x); cursor.setAttribute("x2", x); cursor.setAttribute("visibility", "visible");
  pista.replaceChildren(crear("div", `${dia(s.t[indice])} ${hora(s.t[indice])}`));
  for (const [k, n] of lineas) {
    const f = crear("div");
    f.append(muestra(k), crear("b", numero(s[k][indice], d)), crear("span", n, "nombre"));
    pista.append(f);
  }
  pista.append(crear("div", "Calidad: " + (s.cruda[indice] === null ? "sin lectura" : BANDERAS[s.bandera[indice]])));
  pista.hidden = false;
  pista.style.left = (x > W / 2 ? x - pista.offsetWidth - 12 : x + 12) + "px";
}
function ocultar() {
  indice = null; $("pista").hidden = true;
  if (geo) geo.cursor.setAttribute("visibility", "hidden");
}

function leyenda(s) {
  const caja = $("leyenda"), usadas = [...new Set(s.bandera)].filter(Boolean).sort();
  caja.replaceChildren();
  for (const [k, n] of LINEAS) if (s[k]) {
    const e = crear("span"); e.append(muestra(k), n); caja.append(e);
  }
  for (const f of usadas) {
    const e = crear("span"); e.append(muestra("", FORMAS[f]), `${BANDERAS[f]} (${s.bandera.filter((b) => b === f).length})`); caja.append(e);
  }
  $("nota-serie").textContent = !s.verdad ? "Esta variable no tiene un patrón de referencia: solo se muestra la lectura cruda."
    : s.calibrada ? "La calibración corrige el error que introdujo el propio modelo. No indica la exactitud del sensor real."
    : `La línea calibrada aparece tras ${s.calibracion_h} horas simuladas de comparación con el patrón.`;
}

function tabla(s) {
  const t = $("tabla"), d = DECIMALES[s.variable], cab = crear("tr");
  const lineas = LINEAS.filter(([k]) => s[k]);
  for (const n of ["Hora", ...lineas.map((l) => l[1]), "Calidad"]) cab.append(crear("th", n));
  t.tHead.replaceChildren(cab);
  const filas = [];
  for (let i = s.t.length - 1; i >= Math.max(0, s.t.length - 24); i--) {
    const f = crear("tr");
    f.append(crear("td", `${dia(s.t[i])} ${hora(s.t[i])}`), ...lineas.map(([k]) => crear("td", numero(s[k][i], d))),
      crear("td", s.cruda[i] === null ? "Sin lectura" : BANDERAS[s.bandera[i]]));
    filas.push(f);
  }
  t.tBodies[0].replaceChildren(...filas);
}

function tarjetas(e, s) {
  const caja = $("tarjetas");
  // Se conservan los botones para no perder el foco del teclado en cada actualización.
  if ([...caja.children].map((x) => x.dataset.id).join() !== e.estaciones.map((x) => x.id).join())
    caja.replaceChildren(...e.estaciones.map((x) => {
      const b = crear("button", undefined, "tarjeta");
      b.type = "button"; b.dataset.id = x.id;
      b.addEventListener("click", () => elegir(x.id));
      return b;
    }));
  e.estaciones.forEach((x, i) => {
    const b = caja.children[i], v = s.variable, arriba = crear("span", undefined, "arriba");
    b.classList.toggle("elegida", x.id === s.estacion);
    b.setAttribute("aria-current", String(x.id === s.estacion));
    arriba.append(crear("strong", x.id), crear("span", x.enlace ? "● Con enlace" : "✕ Sin enlace", x.enlace ? "" : "mal"));
    const pila = crear("span", undefined, "pila"), nivel = crear("i");
    nivel.style.width = 100 * x.carga + "%"; pila.append(nivel);
    const linea = (t, c) => { const n = crear("span", t, c); n.style.display = "block"; return n; };
    b.replaceChildren(arriba, linea(x.tipo, "tipo"),
      linea(v in x.ultima ? `${numero(x.ultima[v], DECIMALES[v])} ${UNIDAD[opciones.unidades[v]]}` : "Sin lectura", "lectura"),
      pila, linea(x.encendida ? `Batería ${numero(100 * x.carga, 0)} % (${numero(x.tension, 2)} V)` : "✕ Sin energía", x.encendida ? "pie" : "mal"),
      linea(`${x.pendientes} muestras pendientes`, "pie"),
      linea(x.ultima_ts ? "Última lectura " + x.ultima_ts.slice(11, 16) : "Sin lecturas aún", "pie"));
    if (x.aviso) b.append(linea("Pines: " + x.aviso, "mal"));
  });
}

function elegir(id) { elegida = id; ocultar(); refrescar(); }
function llenar(sel, pares, valor) {
  const firma = JSON.stringify(pares);
  if (sel.dataset.firma !== firma) {
    sel.replaceChildren(...pares.map(([v, t]) => { const o = crear("option", t); o.value = v; return o; }));
    sel.dataset.firma = firma;
  }
  if (valor !== undefined && document.activeElement !== sel) sel.value = valor;
}
function describir() {
  const e = opciones.escenarios.find((x) => x.nombre === $("escenario").value);
  llenar($("variante"), e.variantes.map((v) => [v, v]));
  $("caja-variante").hidden = !e.variantes.length;
  $("demuestra").textContent = `${e.descripcion} ${e.demuestra}`;
}

function pintar(e) {
  const s = e.serie, est = e.estaciones.find((x) => x.id === s.estacion);
  estado = e;
  elegida = s.estacion;
  const avance = `${dia(Date.parse(e.ts) / 1000)} ${e.ts.slice(11, 16)}`;
  $("tiempo").textContent = `${e.escenario}${e.variante ? " / " + e.variante : ""}, semilla ${e.semilla}. ` +
    `${e.terminado ? "Terminado" : e.corriendo ? "En marcha" : "En pausa"}: ${avance}`;
  if (e.error) $("mensaje").textContent = "La simulación se detuvo. " + e.error;
  $("pausa").textContent = e.corriendo ? "Pausar" : "Reanudar";
  $("pausa").disabled = e.terminado || Boolean(e.error);
  llenar($("velocidad"), opciones.velocidades.map((v) => [v, v * 5 < 60 ? `${v * 5} min por segundo` : `${v / 12} h por segundo`]), e.velocidad);
  llenar($("estacion"), e.estaciones.map((x) => [x.id, x.id]), s.estacion);
  $("t-serie").textContent = `${NOMBRES[s.variable]} en ${s.estacion} (${UNIDAD[s.unidad]})`;
  $("falla-en").textContent = $("bus-de").textContent = s.estacion;
  leyenda(s); dibujar(s); tabla(s); tarjetas(e, s);
  for (const b of document.querySelectorAll("[data-falla]")) b.setAttribute("aria-pressed", String(est.fallas[b.dataset.falla]));
  if (document.activeElement !== $("colgado")) $("colgado").value = est.fallas.colgado;
  $("eventos").replaceChildren(...(e.eventos.length ? e.eventos.map((x) =>
    crear("li", `${x.ts.slice(8, 10)}/${x.ts.slice(5, 7)} ${x.ts.slice(11, 16)} ${x.estacion}: ${EVENTOS[x.tipo] || x.tipo} (${x.detalle})`)) : [crear("li", "Sin eventos.")]));
  $("trafico").tBodies[0].replaceChildren(...e.trafico.map((x) => {
    const f = crear("tr");
    f.append(crear("td", x.t), crear("td", x.op === "W" ? "Escribe" : "Lee"), crear("td", x.dir), crear("td", x.hex || "vacío"), crear("td", x.ack ? "ACK" : "✕ NACK"));
    return f;
  }));
}

let ultimo = 0;
async function refrescar() {
  const n = ++ultimo;
  const q = new URLSearchParams({ estacion: elegida, variable: $("variable").value, horas: $("horas").value });
  const e = await pedir("/api/estado?" + q);
  if (n === ultimo) pintar(e);
}
async function sondear() {
  try {
    await refrescar();
    if ($("mensaje").dataset.red) { $("mensaje").textContent = ""; delete $("mensaje").dataset.red; }
  } catch (e) {
    $("mensaje").textContent = "Sin conexión con el simulador. ¿Sigue en marcha?";
    $("mensaje").dataset.red = "1";
  }
  setTimeout(sondear, 500);
}

async function empezar() {
  opciones = await pedir("/api/opciones");
  llenar($("escenario"), opciones.escenarios.map((e) => [e.nombre, e.nombre]));
  llenar($("variable"), Object.keys(opciones.unidades).map((v) => [v, NOMBRES[v]]));
  const e = await pedir("/api/estado");
  $("escenario").value = e.escenario; $("semilla").value = e.semilla;
  describir();
  if (e.variante) $("variante").value = e.variante;
  $("escenario").addEventListener("change", describir);
  $("corrida").addEventListener("submit", (ev) => {
    ev.preventDefault(); ocultar();
    ordenar("iniciar", { escenario: $("escenario").value, variante: $("caja-variante").hidden ? "" : $("variante").value, semilla: Number($("semilla").value) });
  });
  $("pausa").addEventListener("click", () => ordenar(estado.corriendo ? "pausar" : "reanudar"));
  $("velocidad").addEventListener("change", () => ordenar("velocidad", { valor: Number($("velocidad").value) }));
  $("estacion").addEventListener("change", () => elegir($("estacion").value));
  for (const id of ["variable", "horas"]) $(id).addEventListener("change", () => { ocultar(); refrescar(); });
  for (const b of document.querySelectorAll("[data-falla]"))
    b.addEventListener("click", () => ordenar("falla", { estacion: elegida, tipo: b.dataset.falla, activa: b.getAttribute("aria-pressed") !== "true" }));
  document.querySelector("[data-pico]").addEventListener("click", () => ordenar("falla", { estacion: elegida, tipo: "pico", activa: true }));
  $("colgado").addEventListener("change", () => ordenar("falla", { estacion: elegida, tipo: "colgado", valor: Number($("colgado").value) }));
  const g = $("svg");
  g.addEventListener("pointermove", (ev) => {
    if (!geo) return;
    const x = ev.clientX - g.getBoundingClientRect().left;
    const t = geo.t0 + (x - M.iz) / (geo.W - M.iz - M.de) * (geo.t1 - geo.t0);
    senalar(Math.round((t - geo.t0) / 300));
  });
  g.addEventListener("pointerleave", ocultar);
  g.addEventListener("blur", ocultar);
  g.addEventListener("keydown", (ev) => {
    const n = geo ? geo.s.t.length : 0, i = indice ?? n - 1;
    const destino = { ArrowLeft: i - 1, ArrowRight: i + 1, PageUp: i - 12, PageDown: i + 12, Home: 0, End: n - 1 }[ev.key];
    if (ev.key === "Escape") ocultar();
    else if (destino !== undefined) { ev.preventDefault(); senalar(destino); }
  });
  addEventListener("resize", () => estado && dibujar(estado.serie));
  sondear();
}
empezar().catch((e) => { $("mensaje").textContent = "No se pudo cargar el panel. " + e.message; });
