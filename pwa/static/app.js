// Costos — chat con el agente. La persona solo conversa; el agente usa los programas.
const APP_NUM = 1;                       // subir junto con CACHE en sw.js en cada cambio
const MODELO_DEFECTO = "Opus 5.5";
const CLAVE = { token: "costos_token", sesion: "costos_sesion", nueva: "costos_sesion_nueva", chat: "costos_chat" };
const MAX_HISTORIAL = 120;
const $ = (id) => document.getElementById(id);

const almacen = {
  leer(k, def = null) { try { const v = localStorage.getItem(k); return v === null ? def : v; } catch { return def; } },
  guardar(k, v) { try { localStorage.setItem(k, v); } catch { /* modo privado */ } },
  borrar(k) { try { localStorage.removeItem(k); } catch { /* nada */ } },
};

const estado = { adjuntos: [], enviando: false, historial: [] };

// ─── Utilidades ───
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const nuevoId = () => (crypto.randomUUID ? crypto.randomUUID() :
  "10000000-1000-4000-8000-100000000000".replace(/[018]/g, (c) => (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & (15 >> (c / 4)))).toString(16)));
const nombreModelo = (id) => {
  if (!id) return MODELO_DEFECTO;
  const m = /claude-(\w+)-(\d+)-(\d+)/.exec(id);
  return m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}.${m[3]}` : id;
};
function sesion() {
  let s = almacen.leer(CLAVE.sesion);
  if (!s) { s = nuevoId(); almacen.guardar(CLAVE.sesion, s); almacen.guardar(CLAVE.nueva, "1"); }
  return s;
}

// ─── Markdown mínimo (lo que usa el agente: párrafos, negrita, código, listas, tablas) ───
function enLinea(t) {
  return t
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/(^|[\s(])\*([^*\s][^*]*)\*/g, "$1<em>$2</em>")
    .replace(/(?:^|\s)(salida\/[A-Za-z0-9._-]+\.xlsx)/g, (m, ruta) => {
      const nombre = ruta.slice(7);
      const t = encodeURIComponent(almacen.leer(CLAVE.token, ""));
      return ` <a class="descarga" href="/salida/${nombre}?t=${t}" download>⬇ ${nombre}</a>`;
    });
}
function markdown(texto) {
  const lineas = esc(texto).split("\n");
  const out = [];
  let i = 0;
  while (i < lineas.length) {
    const l = lineas[i];
    if (l.startsWith("```")) {
      const bloque = [];
      i++;
      while (i < lineas.length && !lineas[i].startsWith("```")) bloque.push(lineas[i++]);
      i++;
      out.push(`<pre>${bloque.join("\n")}</pre>`);
      continue;
    }
    if (/^\s*\|.*\|\s*$/.test(l)) {
      const filas = [];
      while (i < lineas.length && /^\s*\|.*\|\s*$/.test(lineas[i])) filas.push(lineas[i++]);
      const celdas = filas.filter((f) => !/^\s*\|[\s:|-]+\|\s*$/.test(f))
        .map((f) => f.trim().slice(1, -1).split("|").map((c) => c.trim()));
      const num = (c) => /^[-+$\s]*[\d.,]+\s*(%|kg|L|u|un|h)?$/.test(c);
      const [cab, ...cuerpo] = celdas;
      out.push(`<div class="tabla"><table><thead><tr>${cab.map((c) => `<th>${enLinea(c)}</th>`).join("")}</tr></thead><tbody>` +
        cuerpo.map((f) => `<tr>${f.map((c) => `<td${num(c) ? ' class="num"' : ""}>${enLinea(c)}</td>`).join("")}</tr>`).join("") +
        "</tbody></table></div>");
      continue;
    }
    if (/^\s*([-*•]|\d+\.)\s+/.test(l)) {
      const ordenada = /^\s*\d+\./.test(l);
      const items = [];
      while (i < lineas.length && /^\s*([-*•]|\d+\.)\s+/.test(lineas[i])) items.push(lineas[i++].replace(/^\s*([-*•]|\d+\.)\s+/, ""));
      out.push(`<${ordenada ? "ol" : "ul"}>${items.map((x) => `<li>${enLinea(x)}</li>`).join("")}</${ordenada ? "ol" : "ul"}>`);
      continue;
    }
    const h = /^(#{1,4})\s+(.*)$/.exec(l);
    if (h) { out.push(`<h4>${enLinea(h[2])}</h4>`); i++; continue; }
    if (!l.trim()) { i++; continue; }
    const parrafo = [];
    while (i < lineas.length && lineas[i].trim() && !/^(```|\s*\||\s*([-*•]|\d+\.)\s+|#{1,4}\s)/.test(lineas[i])) parrafo.push(lineas[i++]);
    out.push(`<p>${parrafo.map(enLinea).join("<br>")}</p>`);
  }
  return out.join("");
}

// ─── Mensajes ───
function pintarMensaje(m) {
  const div = document.createElement("div");
  div.className = `msj ${m.de}`;
  if (m.de === "agente") {
    div.innerHTML = markdown(m.texto) + (m.modelo ? `<span class="pie">${esc(nombreModelo(m.modelo))}</span>` : "");
  } else if (m.de === "yo") {
    div.textContent = m.texto;
    if (m.adjuntos?.length) {
      const a = document.createElement("span");
      a.className = "adj";
      a.textContent = "📎 " + m.adjuntos.join(", ");
      div.appendChild(a);
    }
  } else {
    div.textContent = m.texto;
  }
  $("mensajes").appendChild(div);
  return div;
}
function agregar(m, guardar = true) {
  $("mensajes").querySelector(".bienvenida")?.remove();
  const nodo = pintarMensaje(m);
  if (guardar && m.de !== "error") {
    estado.historial.push(m);
    estado.historial = estado.historial.slice(-MAX_HISTORIAL);
    almacen.guardar(CLAVE.chat, JSON.stringify(estado.historial));
  }
  nodo.scrollIntoView({ block: "end", behavior: "smooth" });
  return nodo;
}
function bienvenida() {
  const d = document.createElement("div");
  d.className = "bienvenida";
  d.innerHTML = `<p><b>Hola, soy el jefe de costos.</b> Contame compras, consumos, producción, horas, gastos o ventas
    y yo los cargo en el sistema. También te explico cuánto cuesta cada producto y por qué.</p>
    <div class="sugerencias">
      <button type="button">¿Cuánto costó el kg de queso el mes pasado?</button>
      <button type="button">¿Qué insumos están por debajo del mínimo?</button>
      <button type="button">¿Qué falta para cerrar el mes?</button>
    </div>`;
  d.querySelectorAll("button").forEach((b) => b.addEventListener("click", () => { $("entrada").value = b.textContent; enviar(); }));
  $("mensajes").appendChild(d);
}
function cargarHistorial() {
  try { estado.historial = JSON.parse(almacen.leer(CLAVE.chat, "[]")) || []; } catch { estado.historial = []; }
  $("mensajes").innerHTML = "";
  if (!estado.historial.length) bienvenida();
  estado.historial.forEach((m) => pintarMensaje(m));
  $("mensajes").scrollTop = $("mensajes").scrollHeight;
}

// ─── Adjuntos (fotos de facturas, PDF) ───
async function achicarImagen(archivo) {
  if (!/^image\/(jpeg|png|webp)$/.test(archivo.type) || archivo.size < 900 * 1024) return archivo;
  try {
    const bmp = await createImageBitmap(archivo);
    const escala = Math.min(1, 2000 / Math.max(bmp.width, bmp.height));
    const lienzo = document.createElement("canvas");
    lienzo.width = Math.round(bmp.width * escala);
    lienzo.height = Math.round(bmp.height * escala);
    lienzo.getContext("2d").drawImage(bmp, 0, 0, lienzo.width, lienzo.height);
    const blob = await new Promise((ok) => lienzo.toBlob(ok, "image/jpeg", 0.85));
    return blob ? new File([blob], archivo.name.replace(/\.\w+$/, ".jpg"), { type: "image/jpeg" }) : archivo;
  } catch { return archivo; }
}
const aBase64 = (f) => new Promise((ok, mal) => {
  const r = new FileReader();
  r.onload = () => ok(String(r.result).split(",")[1]);
  r.onerror = () => mal(r.error);
  r.readAsDataURL(f);
});
async function sumarAdjuntos(archivos) {
  for (const f of archivos) {
    if (!/^image\/|^application\/pdf$/.test(f.type)) { agregar({ de: "error", texto: `${f.name}: solo se pueden mandar fotos o PDF.` }, false); continue; }
    if (estado.adjuntos.length >= 8) break;
    estado.adjuntos.push(await achicarImagen(f));
  }
  pintarAdjuntos();
}
function pintarAdjuntos() {
  const cont = $("adjuntos");
  cont.innerHTML = "";
  estado.adjuntos.forEach((f, i) => {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.innerHTML = `${f.type === "application/pdf" ? "📄" : "🖼"} ${esc(f.name.slice(0, 28))} <button type="button" aria-label="Quitar">×</button>`;
    chip.querySelector("button").addEventListener("click", () => { estado.adjuntos.splice(i, 1); pintarAdjuntos(); });
    cont.appendChild(chip);
  });
  cont.hidden = !estado.adjuntos.length;
}

// ─── Envío ───
async function api(ruta, opciones = {}) {
  const res = await fetch(ruta, { ...opciones, cache: "no-store",
    headers: { ...(opciones.headers || {}), Authorization: `Bearer ${almacen.leer(CLAVE.token, "")}` } });
  if (res.status === 401) { pedirToken("La clave de acceso no es válida."); throw new Error("Clave inválida"); }
  const datos = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(datos.error || `Error ${res.status}`);
  return datos;
}
const esperar = (ms) => new Promise((ok) => setTimeout(ok, ms));

async function enviar() {
  if (estado.enviando) return;
  const texto = $("entrada").value.trim();
  if (!texto && !estado.adjuntos.length) return;
  estado.enviando = true;
  $("enviar").disabled = true;
  const archivos = estado.adjuntos.splice(0);
  pintarAdjuntos();
  $("entrada").value = "";
  ajustarAlto();
  agregar({ de: "yo", texto: texto || "(archivos)", adjuntos: archivos.map((f) => f.name) });
  const pensando = agregar({ de: "agente-pensando", texto: "" }, false);
  pensando.className = "msj agente";
  pensando.innerHTML = '<span class="pensando" aria-label="Pensando"><i></i><i></i><i></i></span>';
  try {
    const adjuntos = await Promise.all(archivos.map(async (f) => ({ nombre: f.name, tipo: f.type, datos: await aBase64(f) })));
    const { id } = await api("/api/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mensaje: texto, sesion: sesion(), nueva: almacen.leer(CLAVE.nueva) === "1", adjuntos }),
    });
    almacen.borrar(CLAVE.nueva);
    let r;
    for (let vuelta = 0; ; vuelta++) {
      await esperar(vuelta < 10 ? 1500 : 3000);
      try { r = await api(`/api/chat/estado?id=${id}`); } catch (e) { if (vuelta > 400) throw e; continue; }
      if (r.estado !== "pensando") break;
    }
    pensando.remove();
    if (r.estado === "listo") {
      agregar({ de: "agente", texto: r.respuesta, modelo: r.modelo });
      $("version").textContent = `v${APP_NUM} · ${nombreModelo(r.modelo)}`;
      window.dispatchEvent(new Event("costos:respuesta"));
    } else {
      agregar({ de: "error", texto: r.error || "El agente no pudo responder." }, false);
    }
  } catch (e) {
    pensando.remove();
    agregar({ de: "error", texto: `No se pudo enviar: ${e.message}` }, false);
  } finally {
    estado.enviando = false;
    $("enviar").disabled = false;
  }
}

function ajustarAlto() {
  const t = $("entrada");
  t.style.height = "auto";
  t.style.height = Math.min(t.scrollHeight, 160) + "px";
}

// ─── Acceso ───
function pedirToken(error) {
  $("app").hidden = true;
  $("acceso").hidden = false;
  $("acceso-error").hidden = !error;
  $("acceso-error").textContent = error || "";
  $("acceso-token").focus();
}
function abrirApp() {
  $("acceso").hidden = true;
  $("app").hidden = false;
  $("version").textContent = `v${APP_NUM} · ${MODELO_DEFECTO}`;
  $("ajustes-version").textContent = `Versión ${APP_NUM} de la app.`;
  cargarHistorial();
  window.dispatchEvent(new Event("costos:abierta"));
  recogerCompartido();
}

// ─── "Compartir" hacia la app (Android): el service worker deja los archivos en una cache ───
async function recogerCompartido() {
  if (!location.search.includes("compartido=1") || !("caches" in window)) return;
  history.replaceState(null, "", "/");
  try {
    const cache = await caches.open("compartido");
    const meta = await (await cache.match("/__compartido/meta"))?.json();
    if (!meta) return;
    const archivos = [];
    for (const a of meta.archivos) {
      const res = await cache.match(a.key);
      if (res) archivos.push(new File([await res.blob()], a.name || "compartido", { type: a.type }));
    }
    await caches.delete("compartido");
    if (meta.text || meta.title) $("entrada").value = [meta.title, meta.text, meta.url].filter(Boolean).join("\n");
    await sumarAdjuntos(archivos);
  } catch { /* nada que recoger */ }
}

// ─── Instalación ───
let eventoInstalar = null;
window.addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); eventoInstalar = e; $("instalar").hidden = false; });
$("instalar").addEventListener("click", async () => {
  if (!eventoInstalar) return;
  eventoInstalar.prompt();
  await eventoInstalar.userChoice.catch(() => null);
  eventoInstalar = null;
  $("instalar").hidden = true;
});
const esIOS = /iphone|ipad|ipod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const instalada = matchMedia("(display-mode: standalone)").matches || matchMedia("(display-mode: window-controls-overlay)").matches || navigator.standalone;
$("instalar-ios").hidden = !(esIOS && !instalada);

// ─── Eventos ───
$("acceso-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const t = $("acceso-token").value.trim();
  if (!t) return;
  almacen.guardar(CLAVE.token, t);
  $("acceso-token").value = "";
  abrirApp();
});
$("redactor").addEventListener("submit", (e) => { e.preventDefault(); enviar(); });
$("entrada").addEventListener("input", ajustarAlto);
$("entrada").addEventListener("keydown", (e) => {
  const escritorio = matchMedia("(pointer: fine)").matches;
  if (e.key === "Enter" && !e.shiftKey && escritorio) { e.preventDefault(); enviar(); }
});
$("entrada").addEventListener("paste", (e) => {
  const archivos = [...(e.clipboardData?.files || [])];
  if (archivos.length) { e.preventDefault(); sumarAdjuntos(archivos); }
});
$("btn-camara").addEventListener("click", () => $("in-camara").click());
$("btn-archivo").addEventListener("click", () => $("in-archivo").click());
for (const id of ["in-camara", "in-archivo"]) {
  $(id).addEventListener("change", (e) => { sumarAdjuntos([...e.target.files]); e.target.value = ""; });
}
document.addEventListener("dragover", (e) => e.preventDefault());
document.addEventListener("drop", (e) => { e.preventDefault(); sumarAdjuntos([...(e.dataTransfer?.files || [])]); });
$("abrir-ajustes").addEventListener("click", () => { $("ajustes").hidden = false; });
$("cerrar-ajustes").addEventListener("click", () => { $("ajustes").hidden = true; });
$("ajustes").addEventListener("click", (e) => { if (e.target.id === "ajustes") $("ajustes").hidden = true; });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") $("ajustes").hidden = true; });
$("nueva-conversacion").addEventListener("click", () => {
  almacen.borrar(CLAVE.chat);
  almacen.guardar(CLAVE.sesion, nuevoId());
  almacen.guardar(CLAVE.nueva, "1");
  $("ajustes").hidden = true;
  cargarHistorial();
});
$("cambiar-token").addEventListener("click", () => { $("ajustes").hidden = true; almacen.borrar(CLAVE.token); pedirToken(); });

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
if (almacen.leer(CLAVE.token)) abrirApp(); else pedirToken();
