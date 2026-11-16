// Los números vienen de Python (D). Aquí se dibuja, se anima y se hace la cuenta de la calculadora.
const S = D.series, R = D.regla, H = D.hallazgos, N = S.fecha.length;
const $ = (id) => document.getElementById(id);
const MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(" ");
const MES_CORTO = MESES.map((m) => m.slice(0, 3));

const num = (x, d = 2) => x.toLocaleString("es-BO", { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: "always" });
const entero = (x) => Math.round(x).toLocaleString("es-BO", { useGrouping: "always" });
const conSigno = (x, d = 1) => (x < 0 ? "−" : "+") + num(Math.abs(x), d);
const deCien = (p) => Math.round(p * 100);
const partes = (iso) => iso.slice(0, 10).split("-").map(Number);
const fechaCorta = (iso) => { const [, m, d] = partes(iso); return `${d} de ${MESES[m - 1]}`; };
const fechaBreve = (iso) => { const [, m, d] = partes(iso); return `${d} ${MES_CORTO[m - 1]}`; };
const fechaLarga = (iso) => { const [a, m, d] = partes(iso); return `${d} de ${MESES[m - 1]} de ${a}`; };
const masDias = (iso, n) => new Date(Date.parse(iso.slice(0, 10)) + n * 864e5).toISOString().slice(0, 10);
const acotar = (v, a, b) => Math.max(a, Math.min(b, v));

const MONEDA = { vende: "$us", compra: "Bs" };
const NOMBRE_TAMANO = { chico: "tramo chico", normal: "tramo normal", grande: "tramo grande" };
const CADA = { 7: "semanales", 15: "quincenales", 30: "mensuales" };
const COLORES = ["--fucsia", "--mandarina", "--morado", "--amarillo", "--azul"];

const memoria = {
  leer(clave, defecto) { try { return localStorage.getItem(clave) ?? defecto; } catch { return defecto; } },
  guardar(clave, valor) { try { localStorage.setItem(clave, valor); } catch {} },
};

const estado = {
  perfil: memoria.leer("perfil", "vende") === "compra" ? "compra" : "vende",
  monto: { vende: 1000, compra: 10000 },
  n: R.tramos, paso: R.paso,
  cursor: N - 1, rango: 365, capas: new Set(["ema50"]), indicador: "distancia",
};

// Antigüedad del dato, medida con el reloj de quien mira (hora de Bolivia, UTC-4).
const HOY_BOLIVIA = new Date(Date.now() - 4 * 3600e3).toISOString().slice(0, 10);
const EDAD = Math.round((Date.parse(HOY_BOLIVIA) - Date.parse(D.meta.corte)) / 864e5);
const VIEJO = EDAD > 3;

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

const precioDe = (lado, d) => (lado === "vende" ? d.compra : d.venta);
// La misma cuenta que repartir() en Python, para el primer tramo.
const tramoDeHoy = (monto, n, peso) => (n <= 1 ? monto : Math.min(monto, (monto / n) * peso));

/* ---------- 1 · La respuesta ---------- */

function pintarHoy() {
  const lado = estado.perfil, d = dia(N - 1), t = textos(lado, d);
  const monto = estado.monto[lado], hoy = tramoDeHoy(monto, estado.n, d.peso[lado]), fraccion = hoy / monto;
  document.body.dataset.perfil = lado;
  document.body.dataset.estado = d.estado;
  document.querySelectorAll(".perfil button").forEach((b) => b.setAttribute("aria-checked", b.dataset.perfil === lado));

  $("fecha").textContent = EDAD <= 0
    ? `Hoy, ${fechaCorta(d.fecha)}${D.meta.preliminar ? " · en curso" : ""}`
    : `Dato del ${fechaCorta(d.fecha)}`;
  const aviso = $("aviso");
  if (VIEJO) {
    document.body.dataset.viejo = "";
    aviso.hidden = false;
    aviso.textContent = `Los datos tienen ${EDAD} días: la última actualización fue el ${fechaCorta(d.fecha)}. Lo de abajo es el último consejo disponible, no el de hoy.`;
  } else if (D.hoy.salto) {
    aviso.hidden = false;
    aviso.textContent = `Hoy el precio se movió ${num(Math.abs(D.hoy.cambio_1d), 1)}% en un día, mucho más de lo habitual. Si la jornada no cerró, conviene volver a mirar más tarde.`;
  }
  $("ante").textContent = VIEJO ? `El ${fechaCorta(d.fecha)} convenía` : "Hoy conviene";

  // Solo se reescribe si cambió, para que la entrada no se repita al teclear el monto.
  if ($("titular").dataset.texto !== t.titular) {
    const [verbo, ...resto] = t.titular.split(" ");
    $("titular").dataset.texto = t.titular;
    $("titular").innerHTML = `<span class="linea" style="--n:0"><span>${verbo}</span></span>`
      + `<span class="linea" style="--n:1"><span class="medida">${resto.join(" ")}.</span></span>`;
  }
  $("razon").innerHTML = `<b>${t.contexto}</b> ${t.razon}`;

  // La banda: el tramo de hoy ocupa su fracción real; el resto se reparte el saldo.
  const banda = $("banda");
  const firma = `${estado.n}-${estado.paso}`;
  if (banda.dataset.firma !== firma) {
    banda.dataset.firma = firma;
    banda.innerHTML = Array.from({ length: estado.n }, (_, k) => k === 0
      ? `<div class="tramo hoy" style="--n:0"><small>${VIEJO ? fechaBreve(d.fecha) : "Hoy"}</small></div>`
      : `<div class="tramo futuro" style="--n:${k};--c:var(${COLORES[(k - 1) % COLORES.length]})"><span>${estado.n <= 6 ? fechaBreve(masDias(d.fecha, k * estado.paso)) : k + 1}</span></div>`).join("");
  }
  banda.firstElementChild.style.flexGrow = fraccion;
  [...banda.children].slice(1).forEach((e) => (e.style.flexGrow = (1 - fraccion) / (estado.n - 1)));

  $("moneda").textContent = MONEDA[lado];
  if (document.activeElement !== $("monto")) $("monto").value = entero(monto);
  // El equivalente se calcula con el tramo ya redondeado, para que la cuenta le cierre a quien la repita.
  const redondo = Math.round(hoy);
  $("monto-hoy").textContent = `${MONEDA[lado]} ${entero(hoy)}`;
  $("banda-hoy").innerHTML = estado.n > 1
    ? `Una parte igual serían ${MONEDA[lado]} ${entero(monto / estado.n)}. <b>Hoy toca ${num(d.peso[lado])} veces eso</b>: un ${NOMBRE_TAMANO[d.tamano[lado]]}.`
    : "En un solo tramo no hay nada que repartir: se cambia todo.";
  $("equivale").textContent = lado === "vende"
    ? `Precio de referencia: pagan Bs ${num(d.compra)} por dólar. El tramo de hoy son unos Bs ${entero(redondo * d.compra)}.`
    : `Precio de referencia: un dólar cuesta Bs ${num(d.venta)}. El tramo de hoy son unos $us ${entero(redondo / d.venta)}.`;
}

/* ---------- 2 · Por qué ---------- */

// Camino SVG de una serie dentro de una caja de ancho x alto.
function camino(valores, ancho, alto, min, max) {
  const paso = ancho / (valores.length - 1);
  return valores.map((v, k) => `${k ? "L" : "M"}${(k * paso).toFixed(1)},${(alto - ((v - min) / (max - min)) * alto).toFixed(1)}`).join("");
}

function pintarPorque() {
  const lado = estado.perfil, d = dia(N - 1);
  const umbral = num(R.escala * R.umbral * 100, 0);
  $("porque-titular").textContent = { alcista: "El dólar viene subiendo.", bajista: "El dólar viene bajando.", lateral: "El dólar no tiene tendencia." }[d.estado];
  const donde = Math.abs(d.distancia) < 0.05 ? "justo en" : `${num(Math.abs(d.distancia), 1)}% por ${d.distancia > 0 ? "encima" : "debajo"} de`;
  $("porque-texto").innerHTML = `<b>La página mira una sola cosa: cuánto se despegó el precio de su promedio de ${R.media} días. Hoy está ${donde} ese promedio.</b> `
    + `Cuando se despega más de ${umbral}% hacia arriba, el dólar viene subiendo y suele seguir: a quien vende le conviene ir despacio, para alcanzar precios más altos, y a quien compra, apurarse. Hacia abajo, al revés. `
    + `El tramo nunca baja de la mitad de una parte igual ni pasa de una vez y media.`;
  $("burbuja").style.transform = `translateX(${d.tendencia * 108}px)`;
  $("nivel").setAttribute("aria-label", textos(lado, d).contexto);
  document.querySelectorAll(".nivel-rotulos span").forEach((e) => e.setAttribute("aria-current", e.dataset.e === d.estado));

  const VENTANA = 200, ANCHO = 1000, ALTO = 400, FIN = 955;
  const precio = S.digital.slice(-VENTANA), media = S.ema50.slice(-VENTANA);
  const bajo = Math.min(...precio, ...media), alto = Math.max(...precio, ...media);
  // La montaña necesita masa: el mínimo de la ventana queda a media altura, no en el suelo.
  const min = bajo - (alto - bajo) * 1.1, max = alto + (alto - bajo) * 0.12;
  const y = (v) => ALTO - ((v - min) / (max - min)) * ALTO;
  const cerrar = (c, ultimo) => `${c}L${ANCHO},${y(ultimo).toFixed(1)}L${ANCHO},${ALTO}L0,${ALTO}Z`;
  $("p-cresta").setAttribute("d", cerrar(camino(precio, FIN, ALTO, min, max), precio.at(-1)));
  $("p-area").setAttribute("d", cerrar(camino(media, FIN, ALTO, min, max), media.at(-1)));
  $("p-linea").setAttribute("d", camino(media, FIN, ALTO, min, max) + `L${ANCHO},${y(media.at(-1)).toFixed(1)}`);
  $("marca").style.left = (FIN / ANCHO) * 100 + "%";
  $("marca").style.top = (y(precio.at(-1)) / ALTO) * 100 + "%";
  $("marca-texto").textContent = `${VIEJO ? fechaBreve(d.fecha) : "hoy"} · Bs ${num(precioDe(lado, d))}`;
}

function pintarPersistencia() {
  const sube = deCien(H.repite_subida), baja = deCien(H.repite_bajada);
  $("persistencia-texto").innerHTML = `Después de un día en que el dólar subió, al día siguiente volvió a subir <b>${sube} de cada 100 veces</b>. `
    + `Después de un día de bajada, volvió a bajar <b>${baja} de cada 100</b>. Por eso apostar a que «ya subió demasiado» pierde más veces de las que gana.`;
  $("proporciones").innerHTML = [["Tras un día de subida", sube, "volvió a subir", "--sube"], ["Tras un día de bajada", baja, "volvió a bajar", "--baja"]]
    .map(([rotulo, p, verbo, color]) => `<div class="proporcion"><div class="proporcion-rotulo"><span>${rotulo}</span><b>${p} de 100 ${verbo}</b></div>`
      + `<div class="proporcion-barra" style="--c:var(${color})"><i style="width:${p}%"></i><i style="width:${100 - p}%"></i></div></div>`).join("");

  // La cinta: una franja por racha de días con la misma tendencia.
  const desde = R.calentamiento, total = N - desde;
  const color = { alcista: "var(--sube)", bajista: "var(--baja)", lateral: "rgba(255,255,255,.2)" };
  let tiras = "", inicio = desde;
  for (let i = desde + 1; i <= N; i++) {
    if (i === N || dia(i).estado !== dia(inicio).estado) {
      tiras += `<i style="flex:${i - inicio};background:${color[dia(inicio).estado]}"></i>`;
      inicio = i;
    }
  }
  $("cinta").innerHTML = tiras;
  let marcas = `<span style="left:0">${MES_CORTO[partes(S.fecha[desde])[1] - 1]} ${partes(S.fecha[desde])[0]}</span>`;
  for (let i = desde + 45; i < N - 30; i++) {
    const [a, m, dd] = partes(S.fecha[i]);
    if (dd === 1 && (m === 1 || m === 7)) marcas += `<span style="left:${((i - desde) / total) * 100}%">${MES_CORTO[m - 1]} ${a}</span>`;
  }
  $("cinta-eje").innerHTML = marcas;
}

function pintarPrueba() {
  const lado = estado.perfil, v = D.validacion[lado];
  const verbo = lado === "vende" ? "vende" : "compra";
  const primero = S.fecha[v.inicios.i[0]], ultimo = S.fecha[v.inicios.i.at(-1)];
  $("prueba-texto").innerHTML = `La regla es esa: agrandar o achicar cada tramo según la tendencia. Para probarla se empezó un plan de ${v.tramos} tramos ${CADA[v.paso]} `
    + `cada día entre el ${fechaLarga(primero)} y el ${fechaLarga(ultimo)} (${entero(v.ventanas)} planes) y se comparó contra cambiar partes iguales. Esto resultó para quien <b>${verbo} dólares</b>.`;
  const enPlata = lado === "vende"
    ? `unos Bs ${entero(1000 * D.hoy.compra * v.ventaja / 100)} más por cada $us 1.000`
    : `unos $us ${entero((10000 / D.hoy.venta) * v.ventaja / 100)} más por cada Bs 10.000`;
  const pierde = 100 - deCien(v.a_favor);
  const peor = lado === "vende"
    ? [`Bs ${num(v.peor.regla)}`, `el peor precio que cobró un plan con la regla. En partes iguales, Bs ${num(v.peor.iguales)}. Quien vendió todo en el peor día cobró Bs ${num(v.peor.de_una)}: repartir protege, con regla o sin ella.`]
    : [`Bs ${num(v.peor.regla)}`, `el precio más caro que pagó un plan con la regla. En partes iguales, Bs ${num(v.peor.iguales)}. Quien compró todo en el peor día pagó Bs ${num(v.peor.de_una)}: repartir protege, con regla o sin ella.`];
  $("cifras").innerHTML = [
    [`${conSigno(v.ventaja)}%`, `mejor precio, en promedio, que cambiando partes iguales: ${enPlata}`],
    [`${deCien(v.a_favor)} de 100`, `planes en los que la regla ganó. En los otros ${pierde} perdió ${num(Math.abs(v.cuando_pierde), 1)}% en promedio, y ${num(Math.abs(v.peor_caso), 1)}% en el peor caso`],
    peor,
  ].map(([cifra, rotulo]) => `<div class="cifra"><strong>${cifra}</strong><span>${rotulo}</span></div>`).join("");

  // Barras por trimestre, con el cero donde corresponda.
  const valores = v.trimestres.map((q) => q.ventaja);
  const arriba = Math.max(0.01, ...valores), abajo = Math.max(0, -Math.min(...valores));
  const cero = (arriba / (arriba + abajo)) * 78 + 12; // % desde arriba; deja lugar para la cifra
  $("trimestres").innerHTML = v.trimestres.map((q, k) => {
    const alto = (Math.abs(q.ventaja) / (arriba + abajo)) * 78;
    const positiva = q.ventaja >= 0;
    const barra = positiva ? `top:${cero - alto}%;height:${alto}%` : `top:${cero}%;height:${alto}%`;
    const cifra = positiva ? `bottom:${100 - cero + alto + 2}%` : `top:${cero + alto + 2}%`;
    return `<div class="trimestre" style="--n:${k}"><div class="trimestre-area"><div class="trimestre-cero" style="top:${cero}%"></div>`
      + `<div class="trimestre-barra${positiva ? "" : " negativa"}" style="${barra}"></div>`
      + `<div class="trimestre-valor" style="${cifra}">${conSigno(q.ventaja)}%</div></div><div>${["ene–mar", "abr–jun", "jul–sep", "oct–dic"][Number(q.trimestre.slice(-1)) - 1]}<br>${q.trimestre.slice(0, 4)}</div></div>`;
  }).join("");
  $("limite").innerHTML = `Son ${entero(D.meta.observaciones)} días de datos, y en ellos el dólar tuvo solo ${H.rachas_largas} períodos largos de subida o de bajada: es poca historia. `
    + `Con planes de varios meses la ventaja ronda 1 a 2% del precio; con plazos cortos es menor, hubo trimestres en que fue negativa, y un cambio en las reglas del mercado puede borrarla.`;
}

/* ---------- 3 · Volver a cualquier día ---------- */

const INDICADORES = {
  distancia: { nombre: "Distancia al promedio de 50 días", sufijo: "%", dec: 1, lineas: [0] },
  rsi: { nombre: "RSI de 14 días", sufijo: "", dec: 0, lineas: [70, 30], min: 0, max: 100 },
  rsi_largo: { nombre: "RSI de 60 días", sufijo: "", dec: 0, lineas: [70, 30], min: 0, max: 100 },
  percentil: { nombre: "Posición dentro del último año", sufijo: "", dec: 0, lineas: [70, 30], min: 0, max: 100 },
  prima: { nombre: "Prima sobre el oficial", sufijo: "%", dec: 1, lineas: [0] },
  score: { nombre: "Puntaje de sobrecompra", sufijo: "", dec: 2, lineas: [0.6, 0, -0.6], min: -1, max: 1 },
};
const MARGEN = { t: 10, r: 46, b: 22, l: 2 };
let escala = null; // la última escala dibujada, para ubicar el cursor

const ventana = () => [estado.rango ? Math.max(0, N - estado.rango) : 0, N - 1];

function trazo(serie, a, b, x, y) {
  let d = "", abierto = false;
  for (let i = a; i <= b; i++) {
    const v = serie[i];
    if (v == null) { abierto = false; continue; }
    d += `${abierto ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
    abierto = true;
  }
  return d;
}

function marcasDeTiempo(a, b, x, ancho, alto) {
  const primeros = [];
  for (let i = a; i <= b; i++) if (partes(S.fecha[i])[2] === 1) primeros.push(i);
  const cada = Math.max(1, Math.ceil(primeros.length / (ancho < 520 ? 4 : 8)));
  // El año va en la primera marca y cada vez que cambia. Las marcas no se salen por la izquierda.
  let visto = 0;
  return primeros.filter((_, k) => k % cada === 0).map((i) => {
    const [anio, m] = partes(S.fecha[i]);
    const conAnio = anio !== visto;
    visto = anio;
    return `<text x="${Math.max(22, x(i)).toFixed(1)}" y="${alto - 6}" text-anchor="middle">${MES_CORTO[m - 1]}${conAnio ? " " + String(anio).slice(2) : ""}</text>`;
  }).join("");
}

function dibujarGrafico() {
  const svg = $("grafico"), W = svg.clientWidth, alto = svg.clientHeight;
  if (!W) return;
  const [a, b] = ventana(), m = MARGEN;
  const primerOficial = H.flexible ? S.fecha.findIndex((f) => f >= H.flexible.slice(0, 10)) : N;
  const visibles = [S.digital];
  if (estado.capas.has("ema50")) visibles.push(S.ema50);
  if (estado.capas.has("bollinger")) visibles.push(S.bb_sup, S.bb_inf);
  let min = Infinity, max = -Infinity;
  for (let i = a; i <= b; i++) {
    for (const s of visibles) if (s[i] != null) { min = Math.min(min, s[i]); max = Math.max(max, s[i]); }
    if (estado.capas.has("oficial") && i >= primerOficial) { min = Math.min(min, S.oficial[i]); max = Math.max(max, S.oficial[i]); }
  }
  const holgura = (max - min) * 0.07 || 0.1;
  min -= holgura; max += holgura;
  const x = (i) => m.l + ((i - a) / Math.max(1, b - a)) * (W - m.l - m.r);
  const y = (v) => m.t + (1 - (v - min) / (max - min)) * (alto - m.t - m.b);
  escala = { a, b, x, y, W, alto };

  // Franjas de tendencia: el fondo cuenta cuándo la regla decía "sube" o "baja".
  let franjas = "", inicio = a;
  for (let i = a + 1; i <= b + 1; i++) {
    if (i > b || dia(i).estado !== dia(inicio).estado) {
      const e = dia(inicio).estado;
      if (e !== "lateral") franjas += `<rect class="franja-${e}" x="${x(Math.max(a, inicio - 0.5)).toFixed(1)}" y="${m.t}" width="${(x(Math.min(b, i - 0.5)) - x(Math.max(a, inicio - 0.5))).toFixed(1)}" height="${alto - m.t - m.b}"/>`;
      inicio = i;
    }
  }
  // Marcas del eje de precios en números redondos.
  const paso = [0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5].find((p) => (max - min) / p <= 5) || 5;
  let rejilla = "";
  for (let v = Math.ceil(min / paso) * paso; v <= max; v += paso) {
    rejilla += `<line class="rejilla-linea" x1="${m.l}" x2="${W - m.r}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/>`
      + `<text x="${W - m.r + 6}" y="${(y(v) + 4).toFixed(1)}">${num(v, paso < 1 ? 2 : 0)}</text>`;
  }
  let capas = "";
  if (estado.capas.has("bollinger")) {
    let arriba = "", abajo = "";
    for (let i = a; i <= b; i++) if (S.bb_sup[i] != null) { arriba += `${arriba ? "L" : "M"}${x(i).toFixed(1)},${y(S.bb_sup[i]).toFixed(1)}`; abajo = `L${x(i).toFixed(1)},${y(S.bb_inf[i]).toFixed(1)}` + abajo; }
    if (arriba) capas += `<path class="bollinger" d="${arriba}${abajo}Z"/>`;
  }
  if (estado.capas.has("oficial") && primerOficial <= b) capas += `<path class="oficial" d="${trazo(S.oficial, Math.max(a, primerOficial), b, x, y)}"/>`;
  if (estado.capas.has("ema50")) capas += `<path class="media" d="${trazo(S.ema50, a, b, x, y)}"/>`;

  svg.setAttribute("viewBox", `0 0 ${W} ${alto}`);
  svg.innerHTML = franjas + rejilla + marcasDeTiempo(a, b, x, W, alto) + capas
    + `<path class="precio" d="${trazo(S.digital, a, b, x, y)}"/>`
    + `<line class="cursor-linea" id="c-linea" y1="${m.t}" y2="${alto - m.b}"/><circle class="cursor-punto" id="c-punto" r="5"/>`;

  dibujarIndicador();
  const deslizador = $("deslizador");
  deslizador.min = a; deslizador.max = b;
  fijarCursor(acotar(estado.cursor, a, b));
}

function dibujarIndicador() {
  const svg = $("grafico-2"), W = svg.clientWidth, alto = svg.clientHeight;
  if (!W || !escala) return;
  const cfg = INDICADORES[estado.indicador], serie = S[estado.indicador], { a, b, x } = escala, m = { t: 8, b: 8 };
  let min = cfg.min ?? Infinity, max = cfg.max ?? -Infinity;
  if (cfg.min == null) {
    for (let i = a; i <= b; i++) if (serie[i] != null) { min = Math.min(min, serie[i]); max = Math.max(max, serie[i]); }
    for (const l of cfg.lineas) { min = Math.min(min, l); max = Math.max(max, l); }
    const holgura = (max - min) * 0.1 || 1;
    min -= holgura; max += holgura;
  }
  const y = (v) => m.t + (1 - (v - min) / (max - min)) * (alto - m.t - m.b);
  const lineas = cfg.lineas.map((l) => `<line class="umbral" x1="${MARGEN.l}" x2="${W - MARGEN.r}" y1="${y(l).toFixed(1)}" y2="${y(l).toFixed(1)}"/>`
    + `<text x="${W - MARGEN.r + 6}" y="${(y(l) + 4).toFixed(1)}">${num(l, l % 1 ? 1 : 0)}</text>`).join("");
  svg.setAttribute("viewBox", `0 0 ${W} ${alto}`);
  svg.innerHTML = lineas + `<path class="indicador" d="${trazo(serie, a, b, x, y)}"/><line class="cursor-linea" id="c2-linea" y1="0" y2="${alto}"/>`;
}

function fijarCursor(i) {
  estado.cursor = i;
  if (!escala) return;
  const cx = escala.x(i).toFixed(1);
  $("c-linea").setAttribute("x1", cx); $("c-linea").setAttribute("x2", cx);
  $("c-punto").setAttribute("cx", cx); $("c-punto").setAttribute("cy", escala.y(S.digital[i]).toFixed(1));
  const l2 = $("c2-linea");
  if (l2) { l2.setAttribute("x1", cx); l2.setAttribute("x2", cx); }
  $("deslizador").value = i;
  const cfg = INDICADORES[estado.indicador], v = S[estado.indicador][i];
  $("indicador-valor").textContent = v == null ? "sin dato ese día" : `${cfg.sufijo === "%" ? conSigno(v, cfg.dec) : num(v, cfg.dec)}${cfg.sufijo}`;
  pintarLectura(i);
}

function pintarLectura(i) {
  const lado = estado.perfil, d = dia(i), t = textos(lado, d), esUltimo = i === N - 1, v = D.validacion[lado];
  const titular = t.titular.replace(" hoy", "");
  const [verbo, ...resto] = titular.toLowerCase().split(" ");
  $("resumen").innerHTML = `${fechaLarga(d.fecha)} · <b>${esUltimo && !VIEJO ? "conviene" : "convenía"} ${titular.toLowerCase()}</b>`;
  let html = `<p class="cuando">${fechaLarga(d.fecha)}${esUltimo && D.meta.preliminar ? " · jornada en curso" : ""}</p>`
    + `<p class="que">${esUltimo && !VIEJO ? "Conviene" : "Convenía"} ${verbo} <em>${resto.join(" ")}</em></p>`
    + `<p class="contexto">${t.contexto}</p><dl>`
    + `<dt>${lado === "vende" ? "Pagaban por dólar" : "Costaba un dólar"}</dt><dd>Bs ${num(precioDe(lado, d))}</dd>`
    + `<dt>Tamaño del tramo</dt><dd>${num(d.peso[lado])}×</dd>`;
  if (i + 30 < N) {
    const despues = precioDe(lado, dia(i + 30));
    html += `<dt>30 días después</dt><dd>Bs ${num(despues)} (${conSigno((despues / precioDe(lado, d) - 1) * 100)}%)</dd>`;
  }
  html += "</dl>";

  // Cómo le fue a quien empezó un plan ese día, si la historia alcanza para saberlo.
  const k = i - v.inicios.i[0];
  if (k >= 0 && k < v.inicios.i.length) {
    const regla = v.inicios.regla[k], iguales = v.inicios.iguales[k], deUna = v.inicios.de_una[k];
    const mejor = lado === "vende" ? Math.max(regla, iguales, deUna) : Math.min(regla, iguales, deUna);
    const fila = (rotulo, valor) => `<dt>${rotulo}</dt><dd${valor === mejor ? ' class="gana"' : ""}>Bs ${num(valor)}</dd>`;
    const ventaja = (lado === "vende" ? regla / iguales - 1 : iguales / regla - 1) * 100;
    html += `<p class="plan-titulo">Un plan de ${v.tramos} tramos ${CADA[v.paso]} empezado ese día</p><dl>`
      + fila("Con la regla", regla) + fila("En partes iguales", iguales) + fila("Todo de una vez", deUna) + "</dl>"
      + `<p class="nota">${Math.abs(ventaja) < 0.05 ? "La regla y las partes iguales dieron el mismo precio."
        : `La regla logró un precio ${num(Math.abs(ventaja), 1)}% ${ventaja > 0 ? "mejor" : "peor"} que las partes iguales.`}</p>`;
  } else {
    html += `<p class="nota">${k < 0
      ? `Antes del ${fechaLarga(S.fecha[v.inicios.i[0]])} no hay historia suficiente para probar un plan.`
      : `Un plan empezado ese día todavía no termina: hacen falta ${(v.tramos - 1) * v.paso} días para completar los ${v.tramos} tramos.`}</p>`;
  }
  $("lectura").innerHTML = html;
}

function pintarIndicadores() {
  const color = { alto: "var(--sube)", bajo: "var(--baja)", normal: "var(--quieto)" };
  $("indicadores").innerHTML = D.indicadores.map((e, k) => {
    let medidor = "";
    if (e.medidor?.tipo === "simple") medidor = `<div class="medidor"><b style="left:${e.medidor.bajo}%"></b><b style="left:${e.medidor.alto}%"></b><i style="left:0;width:${e.medidor.pos}%"></i></div>`;
    if (e.medidor?.tipo === "divergente") {
      const p = e.medidor.pos * 50;
      medidor = `<div class="medidor"><b style="left:calc(50% - 1px)"></b><i style="left:${p >= 0 ? 50 : 50 + p}%;width:${Math.abs(p)}%"></i></div>`;
    }
    return `<div class="tarjeta${k === 0 ? " principal" : ""}" style="--nivel:${color[e.nivel]}"><div class="nombre">${e.nombre}</div><div class="valor">${e.valor}</div>${medidor}`
      + `<div class="pista-corta">${e.pista}</div><details><summary>Qué es y cómo se lee</summary><p><b>Qué es.</b> ${e.que_es}</p><p><b>Cómo se lee.</b> ${e.como_se_lee}</p><p><b>Hoy.</b> ${e.hoy}</p></details></div>`;
  }).join("");
}

/* ---------- 4 · Método ---------- */

const signoClase = (v) => (v > 0 ? "mas" : "menos");

function pintarMetodo() {
  const lado = estado.perfil, v = D.validacion[lado];
  $("metodo-texto").innerHTML = `La regla se ejecutó como lo haría una persona. Cada día desde el ${fechaLarga(S.fecha[v.inicios.i[0]])} se empezó un plan de ${v.tramos} tramos ${CADA[v.paso]}, `
    + `se cambió el monto completo y se comparó el precio logrado contra cambiar partes iguales. En la prueba, el tamaño de cada tramo se decide con el cierre del día anterior; el consejo de hoy usa el precio más reciente, y con un día de diferencia el resultado casi no cambia. `
    + `Abajo, el resultado para quien <b>${lado === "vende" ? "vende" : "compra"} dólares</b>, separado por tipo de período.`;
  $("tabla-particiones").innerHTML = `<tr><th>Planes empezados</th><th class="n">Cuántos</th><th class="n">Ventaja</th><th class="n">A favor</th></tr>`
    + v.particiones.map((p) => `<tr><td>${p.nombre}</td><td class="n">${entero(p.n)}</td><td class="n ${signoClase(p.ventaja)}">${conSigno(p.ventaja, 2)}%</td><td class="n">${deCien(p.a_favor)}%</td></tr>`).join("");

  const pasos = [...new Set(D.validacion.grilla.map((g) => g.paso))], tramos = [...new Set(D.validacion.grilla.map((g) => g.tramos))];
  $("tabla-grilla").innerHTML = `<tr><th>Espaciado</th>${tramos.map((n) => `<th class="n">${n} tramos</th>`).join("")}</tr>`
    + pasos.map((paso) => `<tr${paso === v.paso ? ' class="destacada"' : ""}><td>${{ 7: "Uno por semana", 15: "Uno por quincena", 30: "Uno por mes" }[paso]}</td>`
      + tramos.map((n) => {
        const g = D.validacion.grilla.find((f) => f.paso === paso && f.tramos === n)[lado];
        return `<td class="n"><span class="${signoClase(g.ventaja)}">${conSigno(g.ventaja, 2)}%</span><small>${deCien(g.a_favor)}% a favor</small></td>`;
      }).join("") + "</tr>").join("");

  // Contraste: barras a los dos lados del cero. Una regla confiable queda siempre del mismo lado.
  const tope = Math.max(...D.validacion.contraste.map((c) => Math.abs(c[lado].ventaja)));
  const grupo = (nombre, titulo, unidad) => `<div class="contraste-grupo">${titulo}</div>` + D.validacion.contraste.filter((c) => c.regla === nombre).map((c) => {
    const val = c[lado].ventaja, ancho = (Math.abs(val) / tope) * 48;
    return `<div class="contraste-fila"><span>${c.parametro} ${unidad}</span><div class="contraste-pista"><i style="left:${val >= 0 ? 50 : 50 - ancho}%;width:${ancho}%;background:var(${val >= 0 ? "--verde" : "--fucsia"})"></i></div><span class="n ${signoClase(val)}">${conSigno(val, 2)}%</span></div>`;
  }).join("");
  $("contraste").innerHTML = grupo("tendencia", "Regla de tendencia, según los días del promedio", "días")
    + grupo("percentil", "Regla por percentil (caro o barato en su historia), según los días de historia", "días");

  $("limites").innerHTML = [
    `<b>No predice el precio.</b> Dice cuánto cambiar hoy, no hacia dónde va el dólar.`,
    `<b>Tiene poca historia.</b> Son ${entero(D.meta.observaciones)} días y ${H.rachas_largas} períodos largos de subida o de bajada. Si el mercado cambia de reglas, la ventaja puede desaparecer.`,
    `<b>No ve venir las decisiones del Banco Central.</b> Los giros bruscos de esta serie fueron decisiones administrativas, y ningún indicador las anticipa.`,
    `<b>Usa precios de referencia.</b> El «dólar digital» es el dólar paralelo que se negocia por medios digitales, fuera del sistema oficial. El precio que consigas depende de con quién cambies. La prueba no descuenta comisiones ni la diferencia entre el precio de compra y el de venta, que hoy es de ${num(Math.abs(D.hoy.venta / D.hoy.compra - 1) * 100, 1)}%.`,
    `<b>No es asesoría financiera.</b> Sirve para repartir una operación que ya decidiste hacer.`,
  ].map((t) => `<li>${t}</li>`).join("");

  const P = D.parametros, lecturas = D.lecturas.score;
  const nombres = { reversion: "Reversión", tendencia: "Giro confirmado", momentum: "Momentum" };
  $("tabla-lecturas").innerHTML = `<tr><th>Lectura</th><th class="n">Señales</th><th class="n">Episodios</th>${P.horizontes.map((h) => `<th class="n">a ${h} días</th>`).join("")}</tr>`
    + Object.entries(lecturas).map(([nombre, l]) => `<tr><td>${nombres[nombre]}</td><td class="n">${l.n}</td><td class="n">${l.episodios}</td>`
      + P.horizontes.map((h) => { const par = l.por_horizonte[h]; return par ? `<td class="n"><span class="${signoClase(par[1])}">${deCien(par[0])}%</span><small>${conSigno(par[1])}%</small></td>` : `<td class="n">—</td>`; }).join("") + "</tr>").join("");
  $("tabla-rsi").innerHTML = `<tr><th>Ventana del RSI</th><th class="n">Rango observado</th>${P.bandas_rsi.map((b) => `<th class="n">Bandas ${b}/${100 - b}</th>`).join("")}</tr>`
    + D.sensibilidad.map((f) => `<tr><td>${f.ventana} días</td><td class="n">${num(f.rango[0], 0)} a ${num(f.rango[1], 0)}</td>`
      + P.bandas_rsi.map((b) => { const c = f.bandas[b]; return `<td class="n">${!c.cruces ? "nunca señala" : `${c.cruces} ${c.cruces === 1 ? "vez" : "veces"}<small>${c.acierto == null ? "sin evaluar" : `acierta ${deCien(c.acierto)}%`}</small>`}</td>`; }).join("") + "</tr>").join("");

  $("oficial-texto").innerHTML = H.flexible
    ? `El oficial estuvo fijo en Bs ${num(H.oficial_fijo)} durante ${entero(H.dias_fijo)} días y empezó a moverse el ${fechaLarga(H.flexible)}. Desde entonces, el movimiento del digital de hoy se parece al del oficial de mañana `
      + `(correlación ${num(H.digital_lidera)}) y no al revés (${num(H.oficial_lidera)}): el digital va adelante. La prima sobre el oficial solo tiene sentido desde esa fecha, y promedió ${conSigno(H.prima_media)}%.`
    : "El oficial no se movió en todo el período: no hay nada que comparar.";
  $("fuente").textContent = `Fuente: ${D.meta.fuente}. ${entero(D.meta.observaciones)} días desde el ${fechaLarga(D.meta.desde)}. Actualizado el ${fechaLarga(D.meta.generado)} a las ${D.meta.generado.slice(11, 16)} (hora de Bolivia).`;
}

/* ---------- Arranque e interacción ---------- */

function pintarPerfil() {
  pintarHoy(); pintarPorque(); pintarPrueba(); pintarMetodo(); pintarLectura(estado.cursor);
}

document.querySelectorAll(".perfil button").forEach((b) => b.addEventListener("click", () => {
  estado.perfil = b.dataset.perfil;
  memoria.guardar("perfil", estado.perfil);
  pintarPerfil();
}));
$("monto").addEventListener("input", (e) => { const v = Number(e.target.value.replace(/\D/g, "")); if (v > 0) { estado.monto[estado.perfil] = v; pintarHoy(); } });
$("monto").addEventListener("blur", pintarHoy);
$("tramos").addEventListener("change", (e) => { estado.n = Number(e.target.value); pintarHoy(); });
$("paso").addEventListener("change", (e) => { estado.paso = Number(e.target.value); pintarHoy(); });

$("rangos").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  estado.rango = Number(b.dataset.rango);
  $("rangos").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", x === b));
  dibujarGrafico();
});
$("capas").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  const activa = !estado.capas.has(b.dataset.capa);
  estado.capas[activa ? "add" : "delete"](b.dataset.capa);
  b.setAttribute("aria-pressed", activa);
  dibujarGrafico();
});
$("indicador").innerHTML = Object.entries(INDICADORES).map(([clave, c]) => `<option value="${clave}">${c.nombre}</option>`).join("");
$("indicador").addEventListener("change", (e) => { estado.indicador = e.target.value; dibujarIndicador(); fijarCursor(estado.cursor); });
$("deslizador").addEventListener("input", (e) => fijarCursor(Number(e.target.value)));

// Arrastrar sobre cualquiera de los dos gráficos mueve el día elegido.
for (const svg of [$("grafico"), $("grafico-2")]) {
  const apuntar = (e) => {
    if (!escala) return;
    const caja = svg.getBoundingClientRect();
    const fraccion = (e.clientX - caja.left - MARGEN.l) / (caja.width - MARGEN.l - MARGEN.r);
    fijarCursor(acotar(Math.round(escala.a + fraccion * (escala.b - escala.a)), escala.a, escala.b));
  };
  svg.addEventListener("pointerdown", (e) => { svg.setPointerCapture(e.pointerId); apuntar(e); });
  svg.addEventListener("pointermove", (e) => { if (e.pointerType === "mouse" || e.buttons) apuntar(e); });
}
new ResizeObserver(dibujarGrafico).observe($("grafico"));

// Cada evidencia se arma al llegar a ella, una sola vez.
const alVer = new IntersectionObserver((entradas) => entradas.forEach((e) => {
  if (e.isIntersecting) { e.target.classList.add("visto"); alVer.unobserve(e.target); }
}), { threshold: 0.2 });
document.querySelectorAll("[data-revela]").forEach((e) => alVer.observe(e));

// El índice marca la sección que se está leyendo.
const enlaces = [...document.querySelectorAll(".indice a")];
const alLeer = new IntersectionObserver((entradas) => entradas.forEach((e) => {
  if (e.isIntersecting) enlaces.forEach((a) => a.setAttribute("aria-current", a.getAttribute("href") === "#" + e.target.id));
}), { rootMargin: "-30% 0px -60% 0px" });
enlaces.forEach((a) => alLeer.observe(document.querySelector(a.getAttribute("href"))));

pintarPersistencia();
pintarIndicadores();
pintarPerfil();
dibujarGrafico();
