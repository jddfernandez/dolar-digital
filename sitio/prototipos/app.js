// Lógica común a los tres prototipos. Los números vienen de Python (D);
// aquí solo se elige qué día mirar y se hace la cuenta de la calculadora.
const S = D.series, R = D.regla, N = S.fecha.length;
const MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(" ");

const num = (x, d = 2) => x.toLocaleString("es-BO", { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: "always" });
const entero = (x) => Math.round(x).toLocaleString("es-BO", { useGrouping: "always" });
const fechaCorta = (iso) => { const [, m, d] = iso.split("-").map(Number); return `${d} de ${MESES[m - 1]}`; };

function tamano(peso) {
  const margen = R.amplitud * R.umbral;
  return peso <= 1 - margen ? "chico" : peso >= 1 + margen ? "grande" : "normal";
}

// Qué decía la regla el día i.
function dia(i) {
  const t = S.tendencia[i];
  const peso = { vende: S.peso_venta[i], compra: S.peso_compra[i] };
  return {
    i, fecha: S.fecha[i], venta: S.digital[i], compra: S.compra[i], oficial: S.oficial[i],
    distancia: S.distancia[i], tendencia: t,
    estado: t >= R.umbral ? "alcista" : t <= -R.umbral ? "bajista" : "lateral",
    peso, tamano: { vende: tamano(peso.vende), compra: tamano(peso.compra) },
  };
}

function textos(lado, d) {
  const [titular, razon] = D.textos.titulares[lado][d.tamano[lado]];
  const contexto = D.textos.contextos[d.estado].replace("{lejos}", num(Math.abs(d.distancia), 1) + "%");
  return { titular, razon, contexto };
}

// La misma cuenta que repartir() en Python, para el primer tramo.
const tramoDeHoy = (monto, n, peso) => (n <= 1 ? monto : Math.min(monto, (monto / n) * peso));

function calculo(lado, d, monto, n) {
  const hoy = tramoDeHoy(monto, n, d.peso[lado]);
  return lado === "vende"
    ? { hoy, principal: `$us ${entero(hoy)}`, equivale: `≈ Bs ${entero(hoy * d.compra)} al precio de hoy`, fraccion: hoy / monto }
    : { hoy, principal: `Bs ${entero(hoy)}`, equivale: `≈ $us ${entero(hoy / d.venta)} al precio de hoy`, fraccion: hoy / monto };
}

const NOMBRE_TAMANO = { chico: "tramo chico", normal: "tramo normal", grande: "tramo grande" };
const MONTO_INICIAL = { vende: 1000, compra: 10000 };
const MONEDA = { vende: "$us", compra: "Bs" };

const memoria = {
  leer(clave, defecto) { try { return localStorage.getItem(clave) ?? defecto; } catch { return defecto; } },
  guardar(clave, valor) { try { localStorage.setItem(clave, valor); } catch {} },
};

function ultimo(condicion) {
  for (let i = N - 1; i >= 0; i--) if (condicion(S.tendencia[i])) return i;
  return N - 1;
}

// Camino SVG de una serie dentro de una caja de ancho x alto.
function camino(valores, ancho, alto, min, max) {
  const paso = ancho / (valores.length - 1);
  return valores.map((v, k) => `${k ? "L" : "M"}${(k * paso).toFixed(1)},${(alto - ((v - min) / (max - min)) * alto).toFixed(1)}`).join("");
}

// Barra solo del prototipo: deja ver cómo responde el diseño en otros días.
function montarDemo(alCambiar) {
  const dias = [["Hoy", N - 1], ["Día subiendo", ultimo((t) => t >= 0.95)], ["Día bajando", ultimo((t) => t <= -0.95)]];
  const barra = document.createElement("div");
  barra.style.cssText = "position:fixed;left:50%;bottom:10px;transform:translateX(-50%);z-index:50;display:flex;gap:6px;align-items:center;white-space:nowrap;padding:6px 8px;border-radius:12px;background:rgba(20,20,24,.9);color:#fff;font:12px/1.2 system-ui,sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.25)";
  barra.innerHTML = '<span style="opacity:.65;padding:0 4px">Prototipo</span>';
  dias.forEach(([etiqueta, i], k) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = etiqueta;
    b.style.cssText = "border:0;border-radius:8px;padding:6px 9px;font:inherit;cursor:pointer;color:#fff;background:" + (k ? "rgba(255,255,255,.14)" : "rgba(255,255,255,.34)");
    b.onclick = () => { [...barra.querySelectorAll("button")].forEach((x) => (x.style.background = "rgba(255,255,255,.14)")); b.style.background = "rgba(255,255,255,.34)"; alCambiar(i); };
    barra.appendChild(b);
  });
  document.body.appendChild(barra);
}
