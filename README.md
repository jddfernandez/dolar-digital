# Dólar digital Bolivia: ¿vender, comprar o esperar?

Una página que dice qué señal da hoy el dólar digital, para quien tiene dólares y
para quien tiene bolivianos, y cuánto confiar en ella.

No predice el precio. Mira la tendencia: si el dólar viene subiendo, quien tiene
dólares puede esperar y quien va a comprar, mejor ahora; si viene bajando, al
revés; en medio, no hay señal clara. Al lado de cada respuesta dice cuántas veces
acertó, de cuántos períodos sale esa cuenta y si siguió funcionando en la mitad
más reciente de los datos. Una señal que falla más de lo que acierta, en toda la
historia o en esa mitad reciente, se retira sola y la respuesta pasa a «sin señal
clara» hasta que vuelva a acertar. Para montos grandes, o si hay una fecha
límite, ofrece cambiar por partes.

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

Desde entonces se actualiza sola cada hora, de 08:17 a 20:17 (hora de Bolivia). Si la fuente falla o un
chequeo no pasa, no se publica nada y queda la última página buena.

## Cómo está armada

```
tc_digital_senales.py   cálculo, validación y exportación: la única fuente de números
sitio/plantilla.html    estructura de la página
sitio/estilo.css        estilo
sitio/app.js            dibuja los datos y hace la cuenta de la calculadora
sitio/vista.png         imagen de la vista previa del enlace
tc_digital.csv          historia de precios (la actualiza el flujo automático)
publico/                la página armada (no se guarda en el repositorio)
```

El script incrusta el estilo, el código y los datos dentro de la plantilla. El
navegador no recalcula ningún indicador.

## La regla, en dos líneas

Tendencia = distancia del precio a su promedio exponencial de 50 días. Más de 1%
por encima, el dólar viene subiendo; más de 1% por debajo, bajando. La respuesta
sale de ahí. Al cambiar por partes, la de hoy es `(saldo ÷ partes que quedan) ×
peso`, con un peso entre 0,5 y 1,5; la última liquida el saldo.

La respuesta se probó comparando el precio de cada día con el de 7, 15 y 30 días
después, según la tendencia de ese día. El reparto, empezando un plan cada día
de la historia y comparando contra cambiar partes iguales. Los resultados, sus
variantes y sus límites están en la sección «Límites» de la página.

## Fuente y aviso

Datos de [dolarbluebolivia.click](https://dolarbluebolivia.click). Los precios
son referencias de mercado, no el precio del billete. Hasta el 29 de abril de 2026
la fuente traía invertidas las columnas de compra y venta; el script las ordena.
Esto no es asesoría financiera.
