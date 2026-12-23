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
const CADA = { 7: "semanales", 15: "quincenales", 30: "mensuales" };
const COLORES = ["--fucsia", "--mandarina", "--morado", "--amarillo", "--azul"];

const memoria = {
  leer(clave, defecto) { try { return localStorage.getItem(clave) ?? defecto; } catch { return defecto; } },
  guardar(clave, valor) { try { localStorage.setItem(clave, valor); } catch {} },
};

const recordado = memoria.leer("perfil", "");
const estado = {
  // Quien llega por primera vez elige: nadie lee por descuido el consejo del otro.
  elegido: recordado === "vende" || recordado === "compra",
  perfil: recordado === "compra" ? "compra" : "vende",
  meta: null, // para cuándo se necesita el dinero
  monto: { vende: 1000, compra: 10000 },
  n: R.tramos, paso: R.paso,
  cursor: N - 1, rango: 365, capas: new Set(["ema50"]), indicador: "distancia",
};

// Antigüedad del dato, medida con el reloj de quien mira (hora de Bolivia, UTC-4).
const HOY_BOLIVIA = new Date(Date.now() - 4 * 3600e3).toISOString().slice(0, 10);
const EDAD = Math.round((Date.parse(HOY_BOLIVIA) - Date.parse(D.meta.corte)) / 864e5);
const ATRASADO = EDAD > 0; // ya no es el precio de hoy: los textos dejan de decir «hoy»
const VIEJO = EDAD > 3; // además merece un aviso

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

// «originales» son las señales antes de retirar las que vienen fallando: con ellas se cuenta el pasado.
function textos(lado, d, respuestas = D.textos.respuestas) {
  const contexto = D.textos.contextos[d.estado].replace("{lejos}", num(Math.abs(d.distancia), 1) + "%");
  return { ...respuestas[lado][d.estado], contexto };
}

// Qué pasó después de los días con la tendencia e, al plazo que la página cita.
const despuesDe = (lado) => D.validacion.despues[lado];
const antecedente = (lado, e) => despuesDe(lado).por_estado[e]?.find((f) => f.dias === despuesDe(lado).plazo);
// A quien vende y espera, y a quien compra ya, les da la razón que el precio suba. A los otros dos, que baje.
const ganaSiSube = (lado, accion) => (lado === "vende") === (accion === "esperar");
const VERBO = { vende: "vender", compra: "comprar" };
const VENIA = { alcista: "Venía subiendo", lateral: "Sin tendencia", bajista: "Venía bajando" };
const LARGAS = `${H.rachas_largas.alcista + H.rachas_largas.bajista} períodos largos (${H.rachas_largas.alcista} de subida y ${H.rachas_largas.bajista} de bajada)`;
const ESTADOS = ["alcista", "lateral", "bajista"];
// La respuesta en una o dos palabras, para las zonas de la regla.
const corto = (lado, e, { accion, retirada }) => (retirada ? `${e === "alcista" ? "Sube" : "Baja"}: sin señal` : accion === "igual" ? "Sin señal" : accion === "esperar" ? "Esperar" : `${mayuscula(VERBO[lado])} ahora`);
const mayuscula = (t) => t[0].toUpperCase() + t.slice(1);

const precioDe = (lado, d) => (lado === "vende" ? d.compra : d.venta);
// La misma cuenta que repartir() en Python, para el primer tramo.
const tramoDeHoy = (monto, n, peso) => (n <= 1 ? monto : Math.min(monto, (monto / n) * peso));

/* ---------- 1 · La respuesta ---------- */

const RECIENTE = (() => { const [a, m] = partes(D.validacion.despues.vende.reciente_desde); return `${MESES[m - 1]} de ${a}`; })();
// Qué tan en serio tomar la señal: de cuántas rachas sale y si siguió acertando en la mitad reciente de los datos.
function textoConfianza(lado, d, t) {
  const a = antecedente(lado, d.estado);
  if (!a) return "";
  if (d.estado === "lateral") {
    return `<b>No sabemos hacia dónde va.</b> En días así, un mes después el dólar estaba más caro ${deCien(a.sube)} de cada 100 veces`
      + `${a.si_baja == null ? "" : `, pero cuando bajó, bajó ${num(Math.abs(a.si_baja), 1)}% en promedio`}. No alcanza para aconsejar.`;
  }
  const original = D.textos.originales[lado][d.estado], acierto = (x) => (x == null ? null : deCien(ganaSiSube(lado, original.accion) ? x : 1 - x));
  const total = acierto(a.sube), favor = acierto(a.sube_reciente), que = d.estado === "alcista" ? "subida" : "bajada";
  if (t.retirada) {
    return `<b>La señal de ${que} viene fallando.</b> ${mayuscula(original.pasado.replace("señal: ", ""))} acertó ${total} de cada 100 veces en toda la historia`
      + `${favor == null ? "" : ` y ${favor} de cada 100 desde ${RECIENTE}`}. Por eso ${ATRASADO ? "" : "hoy "}la página no aconseja.`;
  }
  return `<b>Confianza ${a.rachas < 10 || favor == null ? "baja" : "media"}.</b> Los días parecidos vienen casi todos de ${a.rachas === 1 ? `una sola ${que}` : `solo ${a.rachas} ${que}s`}`
    + `${favor == null ? "" : `, y desde ${RECIENTE} la señal acertó ${favor} de cada 100 veces, contra ${total} en toda la historia`}. `
    + "No muevas tus ahorros solo por esto.";
}

function pintarHoy() {
  const lado = estado.perfil, d = dia(N - 1), t = textos(lado, d), precio = precioDe(lado, d);
  const cuando = ATRASADO ? "ese día" : "hoy", respuestas = D.textos.respuestas[lado];
  document.body.dataset.perfil = lado;
  document.body.dataset.estado = d.estado;
  document.body.dataset.elegido = estado.elegido ? "si" : "no";
  $("elige").innerHTML = `<b>El dólar digital ${{ alcista: "viene subiendo", bajista: "viene bajando", lateral: "no muestra un rumbo claro" }[d.estado]}.</b> `
    + `${ATRASADO ? `El ${fechaCorta(d.fecha)}` : "Hoy"} comprar uno ${ATRASADO ? "costaba" : "cuesta"} Bs ${num(d.venta)}, y quien lo vende ${ATRASADO ? "recibía" : "recibe"} Bs ${num(d.compra)}. Toca una opción para ver qué significa para ti.`;
  document.querySelectorAll(".perfil button").forEach((b) => b.setAttribute("aria-pressed", estado.elegido && b.dataset.perfil === lado));

  $("fecha").textContent = ATRASADO
    ? `Dato del ${fechaCorta(d.fecha)}`
    : `Hoy, ${fechaCorta(d.fecha)}${D.meta.preliminar ? " · en curso" : ""}`;
  const aviso = $("aviso");
  if (VIEJO) {
    document.body.dataset.viejo = "";
    aviso.hidden = false;
    aviso.textContent = `Los datos tienen ${EDAD} días: la última actualización fue el ${fechaCorta(d.fecha)}. Lo de abajo es la última respuesta disponible, no la de hoy.`;
  } else if (D.hoy.salto) {
    aviso.hidden = false;
    aviso.textContent = `${ATRASADO ? "Ese día" : "Hoy"} el precio se movió ${num(Math.abs(D.hoy.cambio_1d), 1)}% en un día, mucho más de lo habitual. Conviene volver a mirar más tarde.`;
  }
  $("ante").textContent = ATRASADO ? `Último dato: ${fechaCorta(d.fecha)}` : "Hoy";

  // Solo se reescribe si cambió, para que la entrada no se repita.
  const titular = t.lineas.join(" ");
  if ($("titular").dataset.texto !== titular) {
    $("titular").dataset.texto = titular;
    $("titular").innerHTML = `<span class="linea" style="--n:0"><span>${t.lineas[0]}</span></span> `
      + `<span class="linea" style="--n:1"><span class="medida">${t.lineas[1]}.</span></span>`;
  }
  $("razon").innerHTML = `<b>${t.contexto}</b> ${t.razon}`;
  $("equivale").innerHTML = (lado === "vende" ? `${ATRASADO ? "Ese día pagaban" : "Hoy pagan"} <b>Bs ${num(d.compra)}</b> por dólar digital. ` : `${ATRASADO ? "Ese día un dólar digital costaba" : "Hoy un dólar digital cuesta"} <b>Bs ${num(d.venta)}</b>. `)
    + "Es el que se cambia en línea. El billete puede tener otro precio y no moverse igual. <a href=\"#cuidado\">Cómo cambiar con cuidado</a>.";
  $("confianza").innerHTML = textoConfianza(lado, d, t) + ' Es una referencia, no asesoría financiera: <a href="#limites">lo que esta página no hace</a>.';

  // La regla: a la izquierda el dólar viene bajando; a la derecha, subiendo. Cada zona dice qué le toca a este perfil.
  $("regla-zonas").innerHTML = ["bajista", "lateral", "alcista"].map((e) => `<span aria-current="${e === d.estado}">${corto(lado, e, respuestas[e])}</span>`).join("");
  // Los dos precios que separan las zonas, llevados al precio que mira este perfil.
  const factor = precio / d.venta, alza = D.hoy.umbral_alza * factor, baja = D.hoy.umbral_baja * factor;
  $("regla-limites").innerHTML = `<span style="left:25%"><b>Bs ${num(baja)}</b></span><span style="left:75%"><b>Bs ${num(alza)}</b></span>`;
  const lugar = acotar((d.tendencia + 1) * 50, 1, 99);
  $("regla-marca").style.left = lugar + "%";
  $("regla-marca").classList.toggle("derecha", lugar > 55);
  $("regla-precio").textContent = `${cuando} · Bs ${num(precio)}`;
  $("regla").setAttribute("aria-label", `${t.contexto} ${titular}.`);

  // Cuándo cambia la respuesta y cuánto suele durar, para que nadie crea que la página se equivocó de un día para otro.
  const centavos = Math.round(Math.abs(precio - (d.estado === "alcista" ? alza : baja)) * 100);
  const falta = centavos < 1 ? "a menos de un centavo" : centavos === 1 ? "a 1 centavo" : centavos < 100 ? `a ${centavos} centavos` : `a Bs ${num(centavos / 100)}`;
  const fin = t.accion === "esperar" ? ` Si eso pasa, la ${d.estado === "alcista" ? "subida" : "bajada"} terminó y ya no hay razón para esperar.` : " Si eso pasa, ya no hay señal para apurarse.";
  // Sin señal, lo que importa es a qué precio volvería a haber una.
  const cruces = ["alcista", "bajista"].filter((e) => e !== d.estado && respuestas[e].accion !== "igual")
    .map((e) => `${e === "alcista" ? `pasa de Bs ${num(alza)}` : `cae de Bs ${num(baja)}`} («${respuestas[e].lineas.join(" ").toLowerCase()}»)`);
  $("cambia").innerHTML = (t.accion !== "igual"
    ? `<b>La respuesta cambia si el dólar ${d.estado === "alcista" ? "baja" : "sube"} de Bs ${num(d.estado === "alcista" ? alza : baja)}: está ${falta}.</b>${fin} `
    : cruces.length ? `<b>${d.estado === "lateral" ? "Habrá" : "Volverá a haber"} señal si el dólar ${cruces.join(" o si ")}.</b> ` : "<b>Por ahora ninguna señal viene acertando lo suficiente.</b> ")
    + `${cruces.length || t.accion !== "igual" ? "Ese límite se mueve cada día. " : ""}La tendencia ya cambió ${H.cambios} veces en ${H.dias_senal} días: vuelve a mirar antes de cambiar tu dinero.`;

  // El antecedente: cuántas veces le fue mejor a quien hizo lo que la respuesta dice.
  const a = antecedente(lado, d.estado), caja = $("antecedente");
  if (!a) {
    caja.innerHTML = "";
  } else if (d.estado === "lateral") {
    caja.innerHTML = `En <b>${a.n} días como este</b> hubo de todo: un mes después el dólar había cambiado entre ${conSigno(a.minimo, 0)}% y ${conSigno(a.maximo, 0)}%.`;
  } else {
    const { accion } = D.textos.originales[lado][d.estado]; // también si la señal se retiró: aquí se ve por qué
    const sube = ganaSiSube(lado, accion), favor = deCien(sube ? a.sube : 1 - a.sube), mal = sube ? a.si_baja : a.si_sube;
    const esperar = "esperar un mes", yaMismo = `${VERBO[lado]} ese día`;
    const reciente = a.sube_reciente == null ? null : deCien(sube ? a.sube_reciente : 1 - a.sube_reciente);
    const barra = (rotulo, x) => `<div class="proporcion-rotulo"><span>${rotulo}</span><b>${x} de cada 100</b></div><div class="proporcion-barra" style="--c:var(--acento)"><i style="width:${x}%"></i><i style="width:${100 - x}%"></i></div>`;
    const enBs = (p) => `Bs ${entero(Math.round(Math.abs(p) * precio) * 10)}`; // por cada $us 1.000, al precio del último dato
    caja.innerHTML = `Desde ${MESES[partes(S.fecha[R.calentamiento])[1] - 1]} de ${partes(S.fecha[R.calentamiento])[0]} hubo ${a.n} días con el dólar ${d.estado === "alcista" ? "subiendo" : "bajando"} así. `
      + `${mayuscula(accion === "esperar" ? esperar : yaMismo)} salió mejor que ${accion === "esperar" ? yaMismo : esperar}:`
      + barra("En toda la historia", favor) + (reciente == null ? "" : barra(`Solo desde ${RECIENTE}`, reciente))
      + `En toda la historia, contando aciertos y fallos, un mes después el dólar valía ${num(Math.abs(a.media), 1)}% ${a.media > 0 ? "más" : "menos"}: unos ${enBs(a.media)} por cada $us 1.000. `
      + `${mal == null ? "" : `Cuando la señal falló, costó unos ${enBs(mal)} en promedio.`}`;
  }
}

/* ---------- Cambiar por partes ---------- */

function pintarPartes() {
  const lado = estado.perfil, d = dia(N - 1), v = D.validacion[lado];
  const monto = estado.monto[lado], hoy = tramoDeHoy(monto, estado.n, d.peso[lado]), fraccion = hoy / monto;
  const reciente = v.particiones.find((x) => x.nombre.startsWith("Segunda mitad"));
  $("partes-texto").textContent = "Nadie acierta siempre el mejor día. Si equivocarte te dolería, no cambies todo de una vez: repártelo en varias partes. "
    + `La tendencia decide el tamaño de cada una: más grande si el dólar viene ${lado === "vende" ? "bajando" : "subiendo"}, más chica si viene ${lado === "vende" ? "subiendo" : "bajando"}. `
    + (D.textos.respuestas[lado][d.estado].retirada && reciente?.ventaja > 0 ? `Para repartir, la tendencia sí siguió ayudando: en la mitad más reciente de la prueba ganó en ${deCien(reciente.a_favor)} de cada 100 planes frente a partes iguales.` : "");

  // La banda: el tramo de hoy ocupa su fracción real; el resto se reparte el saldo.
  const banda = $("banda");
  const firma = `${estado.n}-${estado.paso}`;
  if (banda.dataset.firma !== firma) {
    banda.dataset.firma = firma;
    banda.innerHTML = Array.from({ length: estado.n }, (_, k) => k === 0
      ? `<div class="tramo hoy" style="--n:0"><small>${ATRASADO ? fechaBreve(d.fecha) : "Hoy"}</small></div>`
      : `<div class="tramo futuro" style="--n:${k};--c:var(${COLORES[(k - 1) % COLORES.length]})"><span>${estado.n <= 6 ? fechaBreve(masDias(d.fecha, k * estado.paso)) : k + 1}</span></div>`).join("");
  }
  banda.firstElementChild.style.flexGrow = fraccion;
  [...banda.children].slice(1).forEach((e) => (e.style.flexGrow = (1 - fraccion) / (estado.n - 1)));

  $("moneda").textContent = MONEDA[lado];
  if (document.activeElement !== $("monto")) $("monto").value = entero(monto);
  // El equivalente se calcula con el tramo ya redondeado, para que la cuenta le cierre a quien la repita.
  const redondo = Math.round(hoy);
  const equivale = lado === "vende" ? `Bs ${entero(redondo * d.compra)}` : `$us ${entero(redondo / d.venta)}`;
  $("monto-hoy").textContent = `${MONEDA[lado]} ${entero(hoy)}`;
  const dif = Math.round((d.peso[lado] - 1) * 100);
  $("palabra-partes").textContent = estado.n === 1 ? "parte" : "partes,";
  $("cada").hidden = estado.n === 1;
  $("banda-hoy").innerHTML = estado.n === 1 ? `<b>Es todo el monto</b>, unos ${equivale} al precio de referencia.` : `<b>Es la parte que toca hoy</b>, unos ${equivale} al precio de referencia. `
    + (dif === 0 ? "Es igual a las demás, porque no hay una tendencia marcada." : `Es ${Math.abs(dif)}% ${dif > 0 ? "más" : "menos"} que una parte igual (${MONEDA[lado]} ${entero(monto / estado.n)}), porque el dólar viene ${d.tendencia > 0 ? "subiendo" : "bajando"}.`);
  const termina = masDias(d.fecha, (estado.n - 1) * estado.paso), exacta = " Si necesitas una cantidad exacta, no esperes con todo.";
  $("partes-fin").innerHTML = !estado.meta
    ? `<b>Con este plan terminas el ${fechaCorta(termina)}.</b> Si necesitas el dinero para una fecha, ponla arriba y el plan se ajusta.`
    : termina > estado.meta
      ? `<b>Cuidado: este plan termina el ${fechaCorta(termina)}, después de tu fecha.</b> Elige menos partes o más seguidas.${exacta}`
      : estado.n === 1
        ? `<b>Falta muy poco para repartir.</b> Cambia en estos días, sin esperar al último.${exacta}`
        : `<b>Con este plan terminas el ${fechaCorta(termina)}, antes de tu fecha.</b>${exacta}`;

  // La prueba del plan elegido. Si esa cantidad de partes no se probó, se cita la más parecida y se dice.
  const mismoPaso = D.validacion.grilla.filter((g) => g.paso === estado.paso);
  const cerca = mismoPaso.reduce((x, g) => (Math.abs(g.tramos - estado.n) < Math.abs(x.tramos - estado.n) ? g : x)), r = cerca[lado];
  $("prueba-texto").innerHTML = estado.n === 1 ? "" : `${cerca.tramos === estado.n ? "Este plan se probó" : `Un plan de ${estado.n} partes no se probó; el más parecido, de ${cerca.tramos} partes ${CADA[cerca.paso]}, sí:`} `
    + `empezándolo cada día de la historia desde el ${fechaLarga(S.fecha[v.inicios.i[0]])}. Para quien <b>${lado === "vende" ? "vende" : "compra"} dólares</b>, logró un precio ${num(Math.abs(r.ventaja), 1)}% ${r.ventaja >= 0 ? "mejor" : "peor"} que repartir en partes iguales, `
    + `y ganó en ${deCien(r.a_favor)} de cada 100 intentos. Se compara con partes iguales, no con cambiar todo hoy. El detalle está en <a href="#prueba-partes">Cómo se probó</a>.`;
}

// El plan que mejor aprovecha el tiempo hasta la fecha, entre los que se probaron, con tres días de margen.
function planPara(meta) {
  const dias = Math.round((Date.parse(meta) - Date.parse(S.fecha[N - 1])) / 864e5), dura = (g) => (g.tramos - 1) * g.paso;
  const [mejor] = D.validacion.grilla.filter((g) => dura(g) <= dias - 3).sort((x, y) => dura(y) - dura(x) || y.tramos - x.tramos);
  return mejor ? [mejor.tramos, mejor.paso] : dias >= 10 ? [2, 7] : [1, 7];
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
  $("porque-titular").textContent = { alcista: "El dólar viene subiendo.", bajista: "El dólar viene bajando.", lateral: "El dólar no tiene un rumbo claro." }[d.estado];
  const donde = Math.abs(d.distancia) < 0.05 ? "justo en" : `${num(Math.abs(d.distancia), 1)}% por ${d.distancia > 0 ? "encima" : "debajo"} de`;
  $("porque-texto").innerHTML = `<b>La página mira una sola cosa: cuánto se alejó el precio de lo típico en las últimas semanas, que es su promedio de ${R.media} días. ${ATRASADO ? "En el último dato estaba" : "Hoy está"} ${donde} ese promedio.</b> `
    + `Si se aleja más de ${umbral}% hacia arriba, lo toma como subida; hacia abajo, como bajada. Entre medio no hay señal clara.`;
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
  $("marca-texto").textContent = `${ATRASADO ? fechaBreve(d.fecha) : "hoy"} · Bs ${num(precioDe(lado, d))}`;
}

function pintarPersistencia() {
  const sube = deCien(H.repite_subida), baja = deCien(H.repite_bajada);
  $("persistencia-texto").innerHTML = `Después de un día en que el dólar subió, al día siguiente volvió a subir <b>${sube} de cada 100 veces</b>. `
    + `Después de un día de bajada, volvió a bajar <b>${baja} de cada 100</b>. Vale de un día al siguiente: no dice qué va a pasar en un mes.`;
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
  $("cinta-nota").textContent = `Cada franja es un día. Hay pocas tendencias largas y muchas señales cortas: de ${H.senales} señales de subida o de bajada, solo ${H.senales_semana} duraron una semana o más.`;
  let marcas = `<span style="left:0">${MES_CORTO[partes(S.fecha[desde])[1] - 1]} ${partes(S.fecha[desde])[0]}</span>`;
  for (let i = desde + 45; i < N - 30; i++) {
    const [a, m, dd] = partes(S.fecha[i]);
    if (dd === 1 && (m === 1 || m === 7)) marcas += `<span style="left:${((i - desde) / total) * 100}%">${MES_CORTO[m - 1]} ${a}</span>`;
  }
  $("cinta-eje").innerHTML = marcas;
}

function pintarDespues() {
  const lado = estado.perfil, hoy = dia(N - 1).estado, plazo = despuesDe(lado).plazo;
  $("despues-texto").innerHTML = `Para cada día desde el ${fechaLarga(S.fecha[R.calentamiento])} se anotó la tendencia y se comparó el precio de ese día con el de ${plazo} días después. `
    + `Es la cuenta de quien duda entre <b>${VERBO[lado]} hoy o esperar un mes</b>.`;
  $("despues").innerHTML = ESTADOS.map((e) => {
    const a = antecedente(lado, e);
    if (!a) return "";
    const p = deCien(a.sube);
    return `<div class="proporcion" aria-current="${e === hoy}"><div class="proporcion-rotulo"><span>${VENIA[e]} · ${a.n} días</span><b>${p} de 100 más caro · ${conSigno(a.media)}% en promedio</b></div>`
      + `<div class="proporcion-barra" style="--c:var(--sube)"><i style="width:${p}%"></i><i style="width:${100 - p}%"></i></div></div>`;
  }).join("");

  const [sube, quieto, baja] = ESTADOS.map((e) => antecedente(lado, e));
  const mitades = (a) => a.mitades.map((m) => (m == null ? "sin datos" : `${conSigno(m)}%`)).join(" y ");
  $("limite").innerHTML = `Son ${entero(D.meta.observaciones)} días de datos y solo ${LARGAS}: es poca historia, y un cambio en las reglas del mercado puede borrar el patrón. `
    + (sube && baja ? `Por mitades de la historia, el cambio promedio fue de ${mitades(sube)} tras los días de subida, y de ${mitades(baja)} tras los de bajada${sube.mitades.every((m) => m > 0) && baja.mitades.every((m) => m < 0) ? ": el mismo sentido, con distinta fuerza" : ""}. ` : "")
    + (quieto ? `Sin tendencia hubo de todo, desde ${conSigno(quieto.minimo, 0)}% hasta ${conSigno(quieto.maximo, 0)}%: por eso ahí la página no aconseja.` : "");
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
  $("deslizador").setAttribute("aria-valuetext", `${fechaLarga(S.fecha[i])}, ${textos(estado.perfil, dia(i), D.textos.originales).pasado}`);
  document.querySelectorAll("[data-dia]").forEach((b) => (b.disabled = !S.fecha[i + Number(b.dataset.dia)]));
  if (document.activeElement !== $("ir-fecha")) $("ir-fecha").value = S.fecha[i];
  const cfg = INDICADORES[estado.indicador], v = S[estado.indicador][i];
  $("indicador-valor").textContent = v == null ? "sin dato ese día" : `${cfg.sufijo === "%" ? conSigno(v, cfg.dec) : num(v, cfg.dec)}${cfg.sufijo}`;
  pintarLectura(i);
}

function pintarLectura(i) {
  const lado = estado.perfil, d = dia(i), t = textos(lado, d, i === N - 1 ? undefined : D.textos.originales), actual = i === N - 1 && !ATRASADO;
  const plazo = despuesDe(lado).plazo, precio = precioDe(lado, d);
  const frase = t.pasado;
  const [primera, ...resto] = frase.split(" ");
  $("resumen").innerHTML = `${fechaLarga(d.fecha)} · <b>${frase}</b>`;
  let html = `<p class="cuando">${fechaLarga(d.fecha)}${i === N - 1 && D.meta.preliminar ? " · jornada en curso" : ""}</p>`
    + `<p class="que">${mayuscula(primera)} <em>${resto.join(" ")}</em></p>`
    + `<p class="contexto">${actual ? t.contexto : t.contexto.replace("las últimas semanas", "las semanas previas")}</p><dl>`
    + `<dt>${lado === "vende" ? (actual ? "Pagan por dólar" : "Pagaban por dólar") : actual ? "Cuesta un dólar" : "Costaba un dólar"}</dt><dd>Bs ${num(precio)}</dd>`;
  if (i + plazo >= N) {
    html += `</dl><p class="nota">Todavía no pasaron ${plazo} días para saber cómo salió.</p>`;
  } else {
    const luego = precioDe(lado, dia(i + plazo)), movio = (luego / precio - 1) * 100;
    html += `<dt>${plazo} días después</dt><dd>Bs ${num(luego)} (${conSigno(movio)}%)</dd></dl>`;
    if (t.accion === "igual" || Math.abs(movio) < 0.05) {
      html += `<p class="nota">${t.accion === "igual" ? "Ese día no había señal: no hay acierto ni error que anotar." : "El precio quedó igual: daba lo mismo."}</p>`;
    } else {
      const bien = ganaSiSube(lado, t.accion) === movio > 0;
      const hizo = t.accion === "esperar" ? "Esperar" : mayuscula(VERBO[lado]) + " ese día";
      html += `<p class="nota"><b class="${bien ? "mas" : "menos"}">${hizo} salió ${bien ? "bien" : "mal"}.</b> `
        + `${plazo} días después ${lado === "vende" ? "pagaban" : "el dólar costaba"} ${num(Math.abs(movio), 1)}% ${movio > 0 ? "más" : "menos"}.</p>`;
    }
  }
  if (i < N - 1 && D.textos.respuestas[lado][d.estado].retirada) html += '<p class="nota">La página ya no usa esta señal, porque últimamente falló más de lo que acertó.</p>';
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
  const lado = estado.perfil, v = D.validacion[lado], dd = despuesDe(lado), hoy = dia(N - 1).estado;
  $("metodo-directo").innerHTML = `Para cada día desde el ${fechaLarga(S.fecha[R.calentamiento])} se anotó la tendencia y se comparó el precio de ese día con el de 7, 15 y ${dd.plazo} días después: `
    + `lo que habría ganado o perdido quien esperó en vez de cambiar. La tendencia se toma con el cierre del día anterior; la respuesta de hoy usa el precio más reciente. `
    + `Cada celda muestra el cambio promedio del precio, cuántas veces terminó más caro y el promedio en cada mitad de la historia. Abajo, con el precio que le toca a quien <b>${lado === "vende" ? "vende" : "compra"} dólares</b>.`;
  // Primero el plazo que cita la respuesta: en el celular es la columna que se ve sin desplazar la tabla.
  const plazos = [...new Set(Object.values(dd.por_estado).flat().map((f) => f.dias))].sort((x, y) => y - x);
  const pct = (m) => (m == null ? "s/d" : `${conSigno(m)}%`);
  $("tabla-despues").innerHTML = `<tr><th>Tendencia del día</th>${plazos.map((h) => `<th class="n">${h} días después</th>`).join("")}</tr>`
    + ESTADOS.map((e) => `<tr${e === hoy ? ' class="destacada"' : ""}><td>${VENIA[e]}<small>${antecedente(lado, e)?.n ?? 0} días</small></td>`
      + plazos.map((h) => {
        const f = dd.por_estado[e].find((x) => x.dias === h);
        return f ? `<td class="n"><b>${pct(f.media)}</b><small>${deCien(f.sube)}% más caro</small><small>mitades ${pct(f.mitades[0])} / ${pct(f.mitades[1])}</small></td>` : `<td class="n">—</td>`;
      }).join("") + "</tr>").join("");

  $("metodo-texto").innerHTML = `La prueba se hizo como lo haría una persona. Cada día desde el ${fechaLarga(S.fecha[v.inicios.i[0]])} se empezó un plan de ${v.tramos} partes ${CADA[v.paso]}, `
    + `se cambió el monto completo y se comparó el precio logrado contra cambiar partes iguales. En la prueba, el tamaño de cada parte se decide con el cierre del día anterior; el consejo de hoy usa el precio más reciente, y con un día de diferencia el resultado casi no cambia. `
    + `Abajo, el resultado para quien <b>${lado === "vende" ? "vende" : "compra"} dólares</b>, separado por tipo de período.`;
  $("tabla-particiones").innerHTML = `<tr><th>Planes empezados</th><th class="n">Cuántos</th><th class="n">Ventaja</th><th class="n">A favor</th></tr>`
    + v.particiones.map((p) => `<tr><td>${p.nombre}</td><td class="n">${entero(p.n)}</td><td class="n ${signoClase(p.ventaja)}">${conSigno(p.ventaja, 2)}%</td><td class="n">${deCien(p.a_favor)}%</td></tr>`).join("");

  const pasos = [...new Set(D.validacion.grilla.map((g) => g.paso))], tramos = [...new Set(D.validacion.grilla.map((g) => g.tramos))];
  $("tabla-grilla").innerHTML = `<tr><th>Espaciado</th>${tramos.map((n) => `<th class="n">${n} partes</th>`).join("")}</tr>`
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

  const falla = (e, campo) => { const x = antecedente(lado, e)?.[campo]; return x == null ? "s/d" : 100 - deCien(e === "alcista" ? x : 1 - x); };
  $("limites").innerHTML = [
    `<b>No predice el precio.</b> En toda la historia, la señal de subida falló ${falla("alcista", "sube")} de cada 100 veces y la de bajada, ${falla("bajista", "sube")}. Solo desde ${RECIENTE}, fallaron ${falla("alcista", "sube_reciente")} y ${falla("bajista", "sube_reciente")}.`,
    `<b>Tiene poca historia.</b> Son ${entero(D.meta.observaciones)} días y ${LARGAS}. Si el mercado cambia de reglas, la ventaja puede desaparecer.`,
    `<b>No ve venir las decisiones del Banco Central.</b> Los giros bruscos de esta serie fueron decisiones administrativas, y ningún indicador las anticipa.`,
    `<b>Usa precios de referencia.</b> El «dólar digital» es el dólar paralelo que se negocia por medios digitales, fuera del sistema oficial. No es el billete ni el dólar del banco. El precio que consigas depende de con quién cambies. La prueba no descuenta comisiones ni la diferencia entre el precio de compra y el de venta, que hoy es de ${num(Math.abs(D.hoy.venta / D.hoy.compra - 1) * 100, 1)}%.`,
    `<b>No es asesoría financiera.</b> Es una referencia para decidir, no una recomendación personal.`,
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
  pintarHoy(); pintarPartes(); pintarPorque(); pintarDespues(); pintarMetodo(); pintarLectura(estado.cursor);
}

document.querySelectorAll(".perfil button").forEach((b) => b.addEventListener("click", () => {
  estado.perfil = b.dataset.perfil;
  estado.elegido = true;
  memoria.guardar("perfil", estado.perfil);
  pintarPerfil();
}));
// Los decimales se descartan: «1000,50» son mil, no cien mil. Un punto seguido de tres cifras es separador de miles.
const leerMonto = (texto) => Number(texto.replace(/[.,]\d{0,2}$/, "").replace(/\D/g, ""));
$("monto").addEventListener("focus", (e) => { e.target.value = estado.monto[estado.perfil]; e.target.select(); });
$("monto").addEventListener("input", (e) => { const v = leerMonto(e.target.value); if (v > 0) { estado.monto[estado.perfil] = v; pintarPartes(); } });
$("monto").addEventListener("blur", pintarPartes);
$("tramos").addEventListener("change", (e) => { estado.n = Number(e.target.value); pintarPartes(); });
$("paso").addEventListener("change", (e) => { estado.paso = Number(e.target.value); pintarPartes(); });

function elegirRango(dias) {
  estado.rango = dias;
  $("rangos").querySelectorAll("button").forEach((x) => x.setAttribute("aria-pressed", Number(x.dataset.rango) === dias));
  dibujarGrafico();
}
$("rangos").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) elegirRango(Number(b.dataset.rango)); });
document.querySelectorAll("[data-capa]").forEach((b) => b.addEventListener("click", () => {
  const activa = !estado.capas.has(b.dataset.capa);
  estado.capas[activa ? "add" : "delete"](b.dataset.capa);
  b.setAttribute("aria-pressed", activa);
  dibujarGrafico();
}));
function irA(i) {
  if (!S.fecha[i]) return;
  estado.cursor = i;
  if (i < ventana()[0]) elegirRango(0); else fijarCursor(i);
}
document.querySelectorAll("[data-dia]").forEach((b) => b.addEventListener("click", () => irA(estado.cursor + Number(b.dataset.dia))));
$("ir-fecha").min = S.fecha[0];
$("ir-fecha").max = S.fecha[N - 1];
$("ir-fecha").addEventListener("change", (e) => irA(S.fecha.indexOf(e.target.value)));
$("meta").min = masDias(S.fecha[N - 1], 1);
$("meta").addEventListener("change", (e) => {
  estado.meta = e.target.value > S.fecha[N - 1] ? e.target.value : null;
  if (estado.meta) {
    [estado.n, estado.paso] = planPara(estado.meta);
    $("tramos").value = estado.n;
    $("paso").value = estado.paso;
  }
  pintarPartes();
});
$("comparar").addEventListener("toggle", dibujarGrafico); // plegado no tiene ancho: se dibuja al abrirlo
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
  // Con el dedo, bajar por la página no elige un día: hace falta un toque o arrastrar de lado.
  let dedo = null;
  svg.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "touch") { svg.setPointerCapture(e.pointerId); return apuntar(e); }
    dedo = { x: e.clientX, y: e.clientY, arrastra: false };
  });
  svg.addEventListener("pointermove", (e) => {
    if (e.pointerType === "mouse" || (e.pointerType === "pen" && e.buttons)) return apuntar(e);
    if (!dedo) return;
    const dx = Math.abs(e.clientX - dedo.x), dy = Math.abs(e.clientY - dedo.y);
    if (!dedo.arrastra && dx > 6 && dx > dy) dedo.arrastra = true;
    if (dedo.arrastra) apuntar(e);
  });
  svg.addEventListener("pointerup", (e) => {
    if (dedo && !dedo.arrastra && Math.hypot(e.clientX - dedo.x, e.clientY - dedo.y) < 8) apuntar(e);
    dedo = null;
  });
  svg.addEventListener("pointercancel", () => (dedo = null));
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
