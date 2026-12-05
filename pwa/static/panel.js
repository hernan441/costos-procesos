// Panel de la PC (≥ 1000 px): costo unitario, procesos, resultado, stock y alertas.
// Lee /api/panel, que el servidor arma con el motor directamente: no pasa por la IA.
(() => {
  const ANCHO = window.matchMedia("(min-width: 1000px)");
  const REFRESCO_MS = 5 * 60 * 1000;
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
  const num = (n, d = 0) => Number(n || 0).toLocaleString("es-AR", { minimumFractionDigits: d, maximumFractionDigits: d });
  const pesos = (n) => `$ ${num(n, 2)}`;
  const millones = (n) => Math.abs(n) >= 1e6 ? `$ ${num(n / 1e6, 1)} M` : pesos(n);
  const pct = (x) => x == null ? "—" : `${x > 0 ? "+" : ""}${num(x * 100, 1)} %`;
  const ETIQUETA = { stock: "stock", desvio: "desvío", cierre: "cierre" };

  function costos(d) {
    if (!d.costos.length) return '<p class="vacio">Todavía no hay meses cerrados.</p>';
    return `<table class="ptabla"><tr><th>Producto</th><th class="n">Real</th><th class="n">Estándar</th><th class="n">Desvío</th></tr>` +
      d.costos.map((c) => `<tr><td>${esc(c.nombre)}<div class="sub">${num(c.terminadas)} ${esc(c.unidad)} terminados</div></td>
        <td class="n">${pesos(c.costo_unitario)}<div class="sub">por ${esc(c.unidad)}</div></td>
        <td class="n">${pesos(c.costo_estandar)}</td>
        <td class="n"><span class="desvio ${Math.abs(c.desvio_pct || 0) > 0.1 ? "malo" : ""}">${pct(c.desvio_pct)}</span></td></tr>`).join("") +
      "</table>";
  }

  function procesos(d) {
    if (!d.procesos.length) return '<p class="vacio">Sin datos.</p>';
    const lineas = {};
    d.procesos.forEach((p) => (lineas[p.linea] ||= []).push(p));
    return Object.entries(lineas).map(([linea, ps]) => {
      const max = Math.max(...ps.map((p) => p.costo_terminadas || 0), 1);
      return `<table class="ptabla"><tr><th>Línea ${esc(linea)}</th><th class="n">$ / unidad acumulado</th></tr>` +
        ps.map((p) => `<tr><td>${esc(p.nombre)}<div class="barra-proceso" style="width:${Math.max(4, (p.costo_terminadas / max) * 100)}%"></div></td>
          <td class="n">${pesos(p.cu_total)}<div class="sub">por ${esc(p.unidad)}${p.merma_anormal ? ` · pérdida ${pesos(p.merma_anormal)}` : ""}</div></td></tr>`).join("") +
        "</table>";
    }).join("");
  }

  function resultado(d) {
    const r = d.resultado;
    if (!r) return '<p class="vacio">Sin datos.</p>';
    const fila = (t, v, cls = "") => `<tr class="${cls}"><td>${t}</td><td class="n">${millones(v)}</td></tr>`;
    return `<table class="ptabla">${fila("Ventas netas", r.ventas)}${fila("Costo de lo vendido", -r.cmv)}${fila("Margen bruto", r.margen_bruto)}
      ${fila("Gastos comerciales", -r.gastos_comerciales)}${fila("Gastos de administración", -r.gastos_administracion)}
      ${r.perdida_merma_anormal ? fila("Pérdida por merma anormal", -r.perdida_merma_anormal) : ""}
      ${fila(`Resultado operativo · ${num(r.resultado_pct * 100, 1)} %`, r.resultado_operativo, "total")}</table>`;
  }

  function stock(d) {
    const lista = [...d.stock].sort((a, b) => b.importe - a.importe).slice(0, 8);
    if (!lista.length) return '<p class="vacio">Sin stock.</p>';
    return `<table class="ptabla">` + lista.map((s) => `<tr><td>${esc(s.descripcion)}<div class="sub">${num(s.cantidad, 1)} ${esc(s.unidad)}${s.bajo_minimo ? " · bajo mínimo" : ""}</div></td>
      <td class="n">${millones(s.importe)}</td></tr>`).join("") + "</table>";
  }

  async function cargar() {
    let token = null;
    try { token = localStorage.getItem("costos_token"); } catch { /* nada */ }
    if (!ANCHO.matches || !token || $("app").hidden) return;
    try {
      const res = await fetch("/api/panel", { headers: { Authorization: `Bearer ${token}` }, cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const d = await res.json();
      if (d.vacio || !d.empresa) {
        $("panel-alertas").innerHTML = '<p class="vacio">La base está vacía: pedile al agente que cargue la empresa.</p>';
        return;
      }
      $("panel-sub").textContent = `${d.empresa.razon_social} · act. ${new Date().toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit" })}`;
      $("panel-periodo").textContent = d.ultimo_cierre ? `· cierre ${d.ultimo_cierre}` : "";
      $("panel-alertas").innerHTML = d.alertas.map((a) => `<div class="alerta"><b>${ETIQUETA[a.nivel] || esc(a.nivel)}</b><span>${esc(a.texto)}</span></div>`).join("") +
        (d.periodos_abiertos.length ? `<p class="panel-nota">Abierto: ${d.periodos_abiertos.join(", ")} (los números de este mes son provisorios hasta el cierre).</p>` : "");
      $("panel-costos").innerHTML = costos(d);
      $("panel-procesos").innerHTML = procesos(d);
      $("panel-resultado").innerHTML = resultado(d);
      $("panel-stock").innerHTML = stock(d);
      $("panel-stock-total").textContent = `· ${millones(d.stock_total)}`;
    } catch (e) {
      $("panel-alertas").innerHTML = `<p class="vacio">No pude actualizar el panel (${esc(e.message)}).</p>`;
    }
  }

  $("panel-refrescar").addEventListener("click", cargar);
  window.addEventListener("costos:abierta", cargar);
  window.addEventListener("costos:respuesta", cargar);
  ANCHO.addEventListener("change", cargar);
  setInterval(cargar, REFRESCO_MS);
  cargar();
})();
