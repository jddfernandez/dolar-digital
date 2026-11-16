# Dólar digital Bolivia: ¿vender, comprar o esperar?

Una página que dice si hoy conviene cambiar o esperar, para quien tiene dólares
y para quien tiene bolivianos, y deja explorar por qué.

No predice el precio. Mira la tendencia y muestra qué pasó más veces en días
parecidos: si el dólar viene subiendo, a quien tiene dólares le conviene esperar
y a quien tiene bolivianos, comprar ya; si viene bajando, al revés; sin
tendencia, no toma partido. Para montos grandes ofrece repartir el cambio en
varios tramos.

## Usarla en tu computadora

Hace falta Python 3.11 o más nuevo.

```
pip install -r requirements.txt
python tc_digital_senales.py
```

Eso descarga la cotización, la valida y escribe `publico/index.html`. Es un solo
archivo: se abre con doble clic y funciona sin conexión.

| Comando | Qué hace |
|---|---|
| `python tc_digital_senales.py` | Descarga, valida y arma la página |
| `python tc_digital_senales.py --offline` | Arma la página con los datos ya guardados |
| `python tc_digital_senales.py --test` | Autochequeo de los cálculos |

## Publicar tu propia copia

1. Crea una copia del repositorio en tu cuenta de GitHub (botón **Fork**).
2. En tu copia: **Settings → Pages → Source: GitHub Actions**.
3. En **Actions**, habilita los flujos y ejecuta **Actualizar la página**.

Desde entonces se actualiza sola cuatro veces al día. Si la fuente falla o un
chequeo no pasa, no se publica nada y queda la última página buena.

## Cómo está armada

```
tc_digital_senales.py   cálculo, validación y exportación: la única fuente de números
sitio/plantilla.html    estructura de la página
sitio/estilo.css        estilo
sitio/app.js            dibuja los datos y hace la cuenta de la calculadora
tc_digital.csv          historia de precios (la actualiza el flujo automático)
publico/                la página armada (no se guarda en el repositorio)
```

El script incrusta el estilo, el código y los datos dentro de la plantilla. El
navegador no recalcula ningún indicador.

## La regla, en dos líneas

Tendencia = distancia del precio a su promedio exponencial de 50 días. Más de 1%
por encima, el dólar viene subiendo; más de 1% por debajo, bajando. La respuesta
sale de ahí. Al repartir por tramos, el de hoy es `(saldo ÷ tramos que quedan) ×
peso`, con un peso entre 0,5 y 1,5; el último tramo liquida el saldo.

La respuesta se probó comparando el precio de cada día con el de 7, 15 y 30 días
después, según la tendencia de ese día. El reparto, empezando un plan cada día
de la historia y comparando contra cambiar partes iguales. Los resultados, sus
variantes y sus límites están en la sección «Método» de la página.

## Fuente y aviso

Datos de [dolarbluebolivia.click](https://dolarbluebolivia.click). Los precios
son referencias de mercado. Esto no es asesoría financiera.
