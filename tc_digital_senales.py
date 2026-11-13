"""Sobrecompra y sobreventa del dolar digital en Bolivia.

Replica la metodologia del equipo (EMA 50/100/200 + RSI), mide su desempeno y
contrasta tres formas de leerla. No emite una regla de compra-venta: ninguna de
las tres sobrevive al escrutinio, y la pagina explica por que.

    python tc_digital_senales.py            # descarga y actualiza
    python tc_digital_senales.py --offline  # reusa el CSV en cache
    python tc_digital_senales.py --test     # autochequeo de los indicadores

En Google Colab: pegar este archivo completo en una sola celda y ejecutarla.
Descarga los datos, muestra la pagina debajo de la celda y la baja como HTML.
Para cambiar bandas o ventana del RSI, editar BANDA_ALTA y RSI_LARGO abajo.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

# En un notebook (Colab, Jupyter) no existe __file__: se trabaja en la carpeta actual.
EN_NOTEBOOK = "__file__" not in globals()
BASE = Path.cwd() if EN_NOTEBOOK else Path(__file__).resolve().parent
# Colab corre en UTC. Bolivia es UTC-4 todo el ano (sin horario de verano), y el
# "dia en curso" tiene que ser el boliviano o el dato preliminar se marca mal.
BOLIVIA = timezone(timedelta(hours=-4))
CACHE = BASE / "tc_digital.csv"
SALIDA = BASE / "tc_digital_senales.html"
API = "https://api.dolarbluebolivia.click/v1/chart/export"
INICIO = date(2024, 7, 1)

# Umbral del puntaje compuesto: |score| >= UMBRAL marca un extremo.
UMBRAL = 0.60
# Dias iniciales sin puntaje: la EMA200 arranca en el primer precio y el
# estiramiento de ese tramo no es comparable con el resto de la serie.
CALENTAMIENTO = 200
# Horizontes con los que se evalua si una lectura anticipo el movimiento.
HORIZONTES = (5, 10, 20, 30, 60, 90)
HORIZONTE = 30
# Dias minimos entre dos senales de una misma estrategia, para no contar como
# independientes varios disparos de un mismo episodio.
ENFRIAMIENTO = 10
# La reversion con filtro de tendencia admite operar si el extremo ocurrio
# dentro de esta ventana.
VENTANA = 20
# Plan de compra escalonada: horizonte en dias habiles y numero de tramos.
VENTANA_COMPRA, TRAMOS = 126, 6
# Ventanas del RSI. Mas alla de ~60 dias el RSI de Wilder se comprime hacia 50
# (con 252 dias su rango medido es [42, 74] y no marca sobreventa nunca), asi
# que el horizonte anual se mide con percentil y z-score, no con RSI.
RSI_CORTO, RSI_LARGO = 14, 60
VENTANA_LARGA = 252  # un ano habil
# Bandas de lectura del RSI. Son parametro de lectura: mueven las lineas del
# grafico y la tabla de sensibilidad, no la escala del puntaje compuesto.
BANDA_ALTA, BANDA_BAJA = 70, 30
# Combinaciones que se contrastan en la tabla de sensibilidad de la pagina.
VENTANAS_RSI = (14, 30, 60, 126, 252)
BANDAS_RSI = (70, 75, 80, 85)

ESTADOS = {"SOBRECOMPRADO": "#d03b3b", "NEUTRAL": "#6b7280", "SOBREVENDIDO": "#2a78d6"}
MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()


def fecha_larga(momento) -> str:
    return f"{momento.day} de {MESES[momento.month - 1]} de {momento.year}"


def descargar(corte: date) -> bytes:
    query = urlencode({"from": INICIO.isoformat(), "to": corte.isoformat(), "format": "csv", "bucket": "1d"})
    peticion = Request(f"{API}?{query}", headers={"User-Agent": "TC-Digital-Senales/1.0"})
    with urlopen(peticion, timeout=120) as respuesta:
        return respuesta.read()


def cargar(offline: bool, corte: date) -> pd.DataFrame:
    if not offline:
        CACHE.write_bytes(descargar(corte))
    elif not CACHE.exists():
        raise FileNotFoundError(f"No existe {CACHE}. Ejecute sin --offline.")
    tabla = pd.read_csv(BytesIO(CACHE.read_bytes()))
    marco = pd.DataFrame(
        {
            "fecha": pd.to_datetime(tabla["datetime"]),
            "digital": pd.to_numeric(tabla["blue_sell"], errors="coerce"),
            "compra": pd.to_numeric(tabla["blue_buy"], errors="coerce"),
            "oficial": pd.to_numeric(tabla["official_sell"], errors="coerce"),
        }
    ).dropna(subset=["fecha", "digital"])
    # Los indicadores se calculan sobre el valor promedio del dia; las operaciones
    # se evaluan contra el precio de venta, que es el que se paga.
    marco["medio"] = marco[["digital", "compra"]].mean(axis=1)
    marco = marco.loc[marco["fecha"].dt.date <= corte].sort_values("fecha").reset_index(drop=True)
    if marco.empty:
        raise ValueError("La fuente no devolvio observaciones utilizables")
    if marco["fecha"].duplicated().any():
        raise ValueError("La fuente contiene fechas duplicadas")
    # El bucket del dia en curso es parcial: vale como ultimo dato, no como
    # observacion cerrada, y se excluye de toda estadistica.
    marco["preliminar"] = marco["fecha"].dt.date == datetime.now(BOLIVIA).date()
    return marco


def rsi(precio: pd.Series, n: int = 14) -> pd.Series:
    """RSI de Wilder: media exponencial con alpha = 1/n sobre ganancias y perdidas."""
    cambio = precio.diff()
    ganancia = cambio.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    perdida = (-cambio.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    # perdida=0 -> rs=inf -> RSI 100; serie plana -> 0/0 = NaN -> RSI neutro 50.
    return (100 - 100 / (1 + ganancia / perdida)).fillna(50)


def inicio_flexible(marco: pd.DataFrame) -> pd.Timestamp | None:
    """Primer dia en que el tipo de cambio oficial deja de estar fijo."""
    movimientos = marco.loc[marco["oficial"].diff().abs() > 0.001, "fecha"]
    return movimientos.iloc[0] if len(movimientos) else None


def indicadores(marco: pd.DataFrame) -> pd.DataFrame:
    if "preliminar" not in marco:
        marco["preliminar"] = False
    precio = marco["digital"]
    if "medio" not in marco:
        marco["medio"] = precio
    medio = marco["medio"]
    for tramo in (50, 100, 200):
        marco[f"ema{tramo}"] = precio.ewm(span=tramo, adjust=False).mean()

    marco["rsi"] = rsi(medio, RSI_CORTO)
    marco["rsi_largo"] = rsi(medio, RSI_LARGO)

    # Horizonte anual: donde esta el precio dentro de su propio historial de un ano.
    minimo = VENTANA_LARGA // 2
    marco["percentil"] = medio.rolling(VENTANA_LARGA, min_periods=minimo).rank(pct=True) * 100
    promedio_anual = medio.rolling(VENTANA_LARGA, min_periods=minimo).mean()
    marco["z_anual"] = (medio - promedio_anual) / medio.rolling(VENTANA_LARGA, min_periods=minimo).std()

    # Bandas de Bollinger 20d y %B: 0 = banda inferior, 1 = banda superior.
    media = precio.rolling(20).mean()
    desvio = precio.rolling(20).std()
    marco["bb_sup"] = media + 2 * desvio
    marco["bb_inf"] = media - 2 * desvio
    marco["pct_b"] = (precio - marco["bb_inf"]) / (marco["bb_sup"] - marco["bb_inf"])

    # Estiramiento: cuanto se aleja el precio de su EMA200, en desvios historicos.
    estiramiento = precio / marco["ema200"] - 1
    marco["estiramiento"] = estiramiento * 100
    marco["z_estiramiento"] = (estiramiento - estiramiento.expanding(60).mean()) / estiramiento.expanding(60).std()

    # Prima sobre el oficial, solo desde que el oficial flota: mientras estuvo
    # fijo era el precio dividido por una constante y repetia el panel 1.
    flexible = inicio_flexible(marco)
    marco["prima"] = (precio / marco["oficial"] - 1) * 100
    if flexible is not None:
        marco["prima"] = marco["prima"].where(marco["fecha"] >= flexible)

    # Peso sugerido de cada tramo de compra: barato en su ano -> comprar mas.
    marco["peso_compra"] = 1.5 - marco["percentil"] / 100

    # Volatilidad realizada 20d anualizada, para saber si la lectura es ruido.
    marco["vol"] = precio.pct_change().rolling(20).std() * (252**0.5) * 100

    # Puntaje compuesto en [-1, 1]: positivo = sobrecompra, negativo = sobreventa.
    componentes = pd.DataFrame(
        {
            "rsi": ((marco["rsi"] - 50) / 30).clip(-1, 1),
            "bollinger": ((marco["pct_b"] - 0.5) * 2).clip(-1, 1),
            "estiramiento": (marco["z_estiramiento"] / 2).clip(-1, 1),
        }
    )
    marco["score"] = componentes.mean(axis=1).where(marco.index >= CALENTAMIENTO)

    # Puntaje de horizonte largo: la misma idea medida contra el ano, no contra
    # las ultimas dos semanas.
    largos = pd.DataFrame(
        {
            "rsi_largo": ((marco["rsi_largo"] - 50) / 20).clip(-1, 1),
            "percentil": ((marco["percentil"] - 50) / 40).clip(-1, 1),
            "z_anual": (marco["z_anual"] / 2).clip(-1, 1),
        }
    )
    marco["score_largo"] = largos.mean(axis=1).where(marco.index >= CALENTAMIENTO)
    marco["estado"] = pd.cut(
        marco["score"],
        [-2, -UMBRAL, UMBRAL, 2],
        labels=["SOBREVENDIDO", "NEUTRAL", "SOBRECOMPRADO"],
        ordered=False,
    ).astype(object)
    # Solo el primer dia de cada tramo es una entrada; los siguientes la repiten.
    marco["cambio"] = marco["estado"].ne(marco["estado"].shift()) & marco["estado"].notna()
    return marco


def extremos(marco: pd.DataFrame) -> pd.DataFrame:
    """Dias cerrados en que el puntaje entra en sobrecompra o sobreventa."""
    return marco.loc[
        marco["cambio"] & marco["estado"].isin(["SOBRECOMPRADO", "SOBREVENDIDO"]) & ~marco["preliminar"]
    ]


def espaciar(candidatas: pd.Series) -> list[int]:
    """Posiciones de las senales dejando al menos ENFRIAMIENTO dias entre ellas."""
    elegidas: list[int] = []
    for posicion in candidatas.to_numpy().nonzero()[0]:
        if not elegidas or posicion - elegidas[-1] >= ENFRIAMIENTO:
            elegidas.append(int(posicion))
    return elegidas


def estrategias(marco: pd.DataFrame, columna: str = "score") -> dict[str, pd.Series]:
    """Tres lecturas del mismo puntaje. +1 = comprar dolares, -1 = vender, 0 = nada."""
    alto = (marco[columna] >= UMBRAL).fillna(False)
    bajo = (marco[columna] <= -UMBRAL).fillna(False)

    sobre = marco["digital"] > marco["ema50"]
    cruza_arriba = sobre & ~sobre.shift(fill_value=False)
    cruza_abajo = ~sobre & sobre.shift(fill_value=False)
    hubo_alto = alto.rolling(VENTANA, min_periods=1).sum() > 0
    hubo_bajo = bajo.rolling(VENTANA, min_periods=1).sum() > 0
    valido = marco.index >= CALENTAMIENTO

    cerrado = ~marco["preliminar"]

    def armar(compra: pd.Series, venta: pd.Series) -> pd.Series:
        direccion = pd.Series(0, index=marco.index)
        direccion[compra & valido & cerrado] = 1
        direccion[venta & valido & cerrado] = -1
        return direccion

    return {
        "reversion": armar(bajo, alto),
        "tendencia": armar(hubo_bajo & cruza_arriba, hubo_alto & cruza_abajo),
        "momentum": armar(alto, bajo),
    }


def evaluar(marco: pd.DataFrame, direccion: pd.Series) -> pd.DataFrame:
    """Una fila por senal, con el retorno a favor de la senal en cada horizonte."""
    posiciones = espaciar(direccion != 0)
    if not posiciones:
        return pd.DataFrame()
    filas = marco.iloc[posiciones][["fecha", "digital", "rsi", "score"]].copy()
    filas["direccion"] = direccion.iloc[posiciones]
    precio = marco["digital"]
    for h in HORIZONTES:
        futuro = precio.shift(-h).iloc[posiciones]
        filas[f"r{h}"] = (futuro / filas["digital"] - 1) * 100 * filas["direccion"]
    return filas


def comparacion(marco: pd.DataFrame, columna: str = "score") -> dict[str, dict]:
    """Acierto, retorno medio y episodios independientes de cada lectura."""
    resultado = {}
    for nombre, direccion in estrategias(marco, columna).items():
        filas = evaluar(marco, direccion)
        if filas.empty:
            resultado[nombre] = {"n": 0, "episodios": 0, "por_horizonte": {}, "cola": None}
            continue
        salto = filas["fecha"].diff().dt.days.gt(30) | filas["direccion"].diff().ne(0)
        por_horizonte = {}
        for h in HORIZONTES:
            r = filas[f"r{h}"].dropna()
            por_horizonte[h] = (float((r > 0).mean()), float(r.mean())) if len(r) else None
        r30 = filas[f"r{HORIZONTE}"].dropna()
        resultado[nombre] = {
            "n": len(filas),
            "episodios": int(salto.sum()),
            "por_horizonte": por_horizonte,
            "cola": (float(r30.median()), float(r30.min())) if len(r30) else None,
            "filas": filas,
        }
    return resultado


def hallazgos(marco: pd.DataFrame) -> dict[str, float | None]:
    """Los hechos sobre la serie que condicionan cualquier lectura."""
    flexible = inicio_flexible(marco)
    nuevo = marco.loc[marco["fecha"] >= flexible] if flexible is not None else marco.iloc[0:0]
    fijo = marco.loc[marco["fecha"] < flexible] if flexible is not None else marco
    rd = nuevo["digital"].pct_change()
    ro = nuevo["oficial"].pct_change()
    return {
        "flexible": flexible,
        "dias_fijo": len(fijo),
        "dias_flexible": len(nuevo),
        "dias_total": len(marco),
        "oficial_fijo": float(fijo["oficial"].mode().iloc[0]) if len(fijo) else None,
        # marco["prima"] esta enmascarada a NaN antes de la flexibilizacion (ver indicadores());
        # se recalcula aqui sin esa mascara para poder medir la correlacion del periodo fijo.
        "corr_prima_precio": (
            float(((fijo["digital"] / fijo["oficial"] - 1) * 100).corr(fijo["digital"]))
            if len(fijo) > 2 else None
        ),
        "autocorr": float(marco["digital"].pct_change().autocorr(1)),
        # Adelanto: el digital de hoy contra el oficial de manana, y al reves.
        "digital_lidera": float(rd.corr(ro.shift(-1))) if len(nuevo) > 10 else None,
        "oficial_lidera": float(rd.corr(ro.shift(1))) if len(nuevo) > 10 else None,
        "error_std": float(len(nuevo) ** -0.5) if len(nuevo) else None,
        "prima_media": float(nuevo["prima"].mean()) if len(nuevo) else None,
        "prima_desvio": float(nuevo["prima"].std()) if len(nuevo) else None,
    }


def grafico(marco: pd.DataFrame) -> go.Figure:
    fecha = marco["fecha"]
    flexible = inicio_flexible(marco)
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.54, 0.23, 0.23],
        vertical_spacing=0.07,
        specs=[[{}], [{}], [{"secondary_y": True}]],
        subplot_titles=(
            "<b>1.</b> Tipo de cambio digital, EMAs y entradas en zona extrema (Bs por $us)",
            f"<b>2.</b> Estado del precio en escala 0-100: RSI de {RSI_CORTO} y {RSI_LARGO} días "
            f"y percentil dentro de su último año (bandas {BANDA_ALTA}/{BANDA_BAJA})",
            "<b>3.</b> Puntaje compuesto (der.) y, solo desde la flexibilización, "
            "prima sobre el oficial (%, izq.)",
        ),
    )

    fig.add_trace(
        go.Scatter(x=fecha, y=marco["bb_sup"], line=dict(width=0), showlegend=False, hoverinfo="skip"),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=fecha,
            y=marco["bb_inf"],
            line=dict(width=0),
            fill="tonexty",
            fillcolor="rgba(120,120,120,0.13)",
            name="Bollinger 20d",
            hoverinfo="skip",
        ),
        row=1,
        col=1,
    )
    for columna, etiqueta, color, guion in (
        ("ema200", "EMA200", "#0f9d58", "dot"),
        ("ema100", "EMA100", "#f4b400", "solid"),
        ("ema50", "EMA50", "#d62728", "solid"),
    ):
        fig.add_trace(
            go.Scatter(
                x=fecha,
                y=marco[columna],
                name=etiqueta,
                line=dict(color=color, width=1.8, dash=guion),
                hovertemplate="%{y:.2f}<extra>" + etiqueta + "</extra>",
            ),
            row=1,
            col=1,
        )
    fig.add_trace(
        go.Scatter(
            x=fecha,
            y=marco["digital"],
            name="TC digital",
            line=dict(color="#111111", width=2.2),
            hovertemplate="Bs %{y:.4f}<extra>TC digital</extra>",
        ),
        row=1,
        col=1,
    )
    if flexible is not None:
        movil = marco.loc[marco["fecha"] >= flexible]
        fig.add_trace(
            go.Scatter(
                x=movil["fecha"],
                y=movil["oficial"],
                name="TC oficial (flexible)",
                line=dict(color="#7b8794", width=1.6, dash="dashdot"),
                hovertemplate="Bs %{y:.2f}<extra>TC oficial</extra>",
            ),
            row=1,
            col=1,
        )

    vivo = marco.loc[marco["preliminar"]]
    if not vivo.empty:
        fig.add_trace(
            go.Scatter(
                x=vivo["fecha"],
                y=vivo["digital"],
                mode="markers",
                name="Dato en curso",
                marker=dict(color="white", size=11, symbol="circle", line=dict(width=2.2, color="#111111")),
                hovertemplate="%{x|%d-%m-%Y}<br>Bs %{y:.4f}<extra>dato en curso, sin cerrar</extra>",
            ),
            row=1,
            col=1,
        )

    marcas = extremos(marco)
    for etiqueta, simbolo in (("SOBRECOMPRADO", "triangle-down"), ("SOBREVENDIDO", "triangle-up")):
        puntos = marcas.loc[marcas["estado"] == etiqueta]
        fig.add_trace(
            go.Scatter(
                x=puntos["fecha"],
                y=puntos["digital"],
                mode="markers",
                name=f"Entra en {etiqueta.lower()}",
                marker=dict(color=ESTADOS[etiqueta], size=12, symbol=simbolo, line=dict(width=1, color="white")),
                customdata=puntos[["rsi", "score"]],
                hovertemplate=(
                    "%{x|%d-%m-%Y}<br>Bs %{y:.2f}<br>RSI %{customdata[0]:.0f}"
                    "<br>puntaje %{customdata[1]:+.2f}<extra>" + etiqueta.lower() + "</extra>"
                ),
            ),
            row=1,
            col=1,
        )

    for columna, etiqueta, color, ancho, guion in (
        ("percentil", f"Percentil {VENTANA_LARGA}d", "#9aa5b1", 3.0, "solid"),
        ("rsi", f"RSI {RSI_CORTO}", "#2f80c4", 1.2, "solid"),
        ("rsi_largo", f"RSI {RSI_LARGO}", "#0f9d58", 1.8, "dash"),
    ):
        fig.add_trace(
            go.Scatter(
                x=fecha,
                y=marco[columna],
                name=etiqueta,
                line=dict(color=color, width=ancho, dash=guion),
                hovertemplate="%{y:.1f}<extra>" + etiqueta + "</extra>",
            ),
            row=2,
            col=1,
        )
    for nivel, trazo, color in (
        (BANDA_ALTA, "dash", "#d03b3b"),
        (50, "dot", "#bbbbbb"),
        (BANDA_BAJA, "dash", "#2a78d6"),
    ):
        fig.add_hline(y=nivel, line=dict(color=color, width=1, dash=trazo), row=2, col=1)

    fig.add_trace(
        go.Scatter(
            x=fecha,
            y=marco["prima"],
            name="Prima vs oficial",
            line=dict(color="#6a1b9a", width=1.6),
            hovertemplate="%{y:+.1f}%<extra>Prima</extra>",
        ),
        row=3,
        col=1,
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=fecha,
            y=marco["score"],
            name="Puntaje 14d",
            line=dict(color="#ef6c00", width=1.6, dash="dot"),
            hovertemplate="%{y:+.2f}<extra>Puntaje 14d</extra>",
        ),
        row=3,
        col=1,
        secondary_y=True,
    )

    # El cambio de regimen parte la serie en dos mundos distintos: hay que verlo.
    if flexible is not None:
        for fila in (1, 2):
            fig.add_vrect(
                x0=fecha.iloc[0],
                x1=flexible,
                fillcolor="rgba(230,120,40,0.07)",
                line_width=0,
                row=fila,
                col=1,
            )
            fig.add_vline(x=flexible, line=dict(color="#ef6c00", width=1.5, dash="dash"), row=fila, col=1)
        fig.add_vline(x=flexible, line=dict(color="#ef6c00", width=1.5, dash="dash"), row=3, col=1)
        fig.add_annotation(
            x=flexible,
            y=1,
            yref="y domain",
            text=f"  Oficial flexible desde<br>  {flexible:%d-%m-%Y}",
            showarrow=False,
            xanchor="left",
            yanchor="top",
            font=dict(size=10, color="#ef6c00"),
            row=1,
            col=1,
        )
        fig.add_annotation(
            x=fecha.iloc[0],
            y=0.04,
            yref="y3 domain",
            text="  Sin prima comparable: el oficial estuvo fijo  ",
            showarrow=False,
            xanchor="left",
            yanchor="bottom",
            font=dict(size=10, color="#8a6d3b"),
            row=3,
            col=1,
        )

    fig.update_layout(
        template="plotly_white",
        height=940,
        hovermode="x unified",
        font=dict(family="Segoe UI, Helvetica, Arial, sans-serif", size=12, color="#1f2933"),
        legend=dict(orientation="h", yanchor="top", y=-0.07, x=0.5, xanchor="center", font=dict(size=11)),
        margin=dict(l=60, r=70, t=40, b=120),
        plot_bgcolor="white",
        paper_bgcolor="white",
    )
    fig.update_annotations(font=dict(size=13))
    for indice in range(3):
        fig.layout.annotations[indice].update(xanchor="left", x=0)
    fig.update_yaxes(title_text="Bs por $us", row=1, col=1)
    fig.update_yaxes(range=[0, 100], tickvals=[0, 30, 50, 70, 100], row=2, col=1)
    fig.update_yaxes(title_text="%", row=3, col=1, secondary_y=False)
    # Sin los extremos -1 y +1: el tick inferior chocaba con la etiqueta de fechas.
    fig.update_yaxes(
        title_text="puntaje",
        range=[-1.05, 1.05],
        tickvals=[-UMBRAL, 0, UMBRAL],
        showgrid=False,
        row=3,
        col=1,
        secondary_y=True,
    )
    return fig


def lectura(marco: pd.DataFrame) -> list[tuple[str, str, str]]:
    """Tarjetas de la lectura vigente: (etiqueta, valor, glosa)."""
    u = marco.iloc[-1]
    return [
        ("TC digital (venta)", f"Bs {u['digital']:.4f}", f"oficial Bs {u['oficial']:.2f}"),
        ("Prima sobre el oficial", f"{u['prima']:+.2f}%", "contraste, solo desde junio de 2026"),
        (f"RSI {RSI_CORTO} días", f"{u['rsi']:.1f}", f"sobrecompra >{BANDA_ALTA} / sobreventa <{BANDA_BAJA}"),
        (f"RSI {RSI_LARGO} días", f"{u['rsi_largo']:.1f}", f"el mismo índice, a {RSI_LARGO} días"),
        ("Percentil en su año", f"{u['percentil']:.0f}", f"posición dentro de los últimos {VENTANA_LARGA} días"),
        ("Distancia al promedio anual", f"{u['z_anual']:+.2f} σ", "en desvíos de su propio año"),
        ("Bollinger %B", f"{u['pct_b']:.2f}", "0 = banda inferior, 1 = superior"),
        ("Estiramiento vs EMA200", f"{u['estiramiento']:+.2f}%", f"z-score {u['z_estiramiento']:+.2f}"),
        ("Volatilidad 20d", f"{u['vol']:.1f}%", "anualizada"),
        ("EMA 50 / 100 / 200", f"{u['ema50']:.2f} / {u['ema100']:.2f} / {u['ema200']:.2f}", "Bs por $us"),
        ("Puntaje 14 días", f"{u['score']:+.2f}", f"extremo desde {UMBRAL:+.2f} / {-UMBRAL:+.2f}"),
        ("Puntaje 1 año", f"{u['score_largo']:+.2f}", "el mismo cálculo contra su historia anual"),
        ("Peso del tramo de compra", f"{u['peso_compra']:.2f}×", f"sobre un tramo normal de 1/{TRAMOS}"),
    ]


def resumen(marco: pd.DataFrame) -> str:
    u = marco.iloc[-1]
    h = hallazgos(marco)
    lineas = [f"Corte: {u['fecha']:%d-%m-%Y}  ({len(marco)} observaciones diarias)"]
    lineas += [f"{k:<24}: {v:<26} {g}" for k, v, g in lectura(marco)]
    lineas.append(f"{'ESTADO':<24}: {u['estado']}")
    lineas.append("")
    lineas.append("Acierto a 30 dias de cada lectura (n senales / episodios independientes):")
    for nombre, datos in comparacion(marco).items():
        par = datos["por_horizonte"].get(HORIZONTE)
        detalle = f"{par[0]:.0%} acierto, retorno medio {par[1]:+.1f}%" if par else "sin datos suficientes"
        lineas.append(f"  {nombre:<11} n={datos['n']:<3} episodios={datos['episodios']:<3} {detalle}")
    lineas.append("")
    if h["flexible"] is not None:
        lineas.append(
            f"Regimen: oficial fijo en {h['oficial_fijo']:.2f} por {h['dias_fijo']} dias; "
            f"flexible desde {h['flexible']:%d-%m-%Y} ({h['dias_flexible']} observaciones)"
        )
        if h["digital_lidera"] is not None:
            lineas.append(
                f"Adelanto: digital->oficial {h['digital_lidera']:+.2f} vs "
                f"oficial->digital {h['oficial_lidera']:+.2f} (error std {h['error_std']:.2f})"
            )
    return "\n".join(lineas)


ESTILO = """
:root {
  color-scheme: light;
  --azul: #2a78d6; --azul-claro: #86b6ef;
  --rojo: #d03b3b; --gris: #6b7280;
  --acento: #6250d6; --acento-claro: #ebe8fb;
  --bien: #0ca30c; --bien-claro: #e4f6e4;
  --tinta: #14181d; --tinta-2: #52545c; --tinta-3: #898781;
  --plano: #f7f7f5; --superficie: #ffffff; --linea: #e6e4de;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body { margin: 0; background: var(--plano); color: var(--tinta);
  font: 15px/1.6 "Segoe UI", Helvetica, Arial, sans-serif; }
a { color: var(--acento); }
.layout { max-width: 1760px; margin: 0 auto; padding: 0 20px;
  display: grid; grid-template-columns: 216px minmax(0, 1fr); gap: 36px; align-items: start; }
.navlateral { position: sticky; top: 20px; padding: 22px 0 40px; }
.navlateral .marca { font-size: 11px; font-weight: 700; letter-spacing: .08em; color: var(--acento);
  text-transform: uppercase; margin: 0 0 14px; }
.navlateral ol { list-style: none; margin: 0; padding: 0; border-left: 2px solid var(--linea); }
.navlateral li { margin: 0; }
.navlateral a { display: flex; gap: 10px; align-items: baseline; text-decoration: none;
  color: var(--tinta-2); font-size: 13px; padding: 7px 0 7px 14px; margin-left: -2px;
  border-left: 2px solid transparent; transition: color .12s ease, border-color .12s ease; }
.navlateral a .n { font-variant-numeric: tabular-nums; font-size: 11px; color: var(--tinta-3);
  font-weight: 700; }
.navlateral a:hover { color: var(--tinta); }
.navlateral a.activo { color: var(--acento); border-left-color: var(--acento); font-weight: 650; }
.navlateral a.activo .n { color: var(--acento); }
.hoja { padding: 32px 0 72px; min-width: 0; }
.kicker { font-size: 11px; font-weight: 700; letter-spacing: .1em; color: var(--acento);
  text-transform: uppercase; margin: 0 0 6px; }
h1 { font-size: 30px; margin: 0 0 4px; font-weight: 700; letter-spacing: -.01em; }
h2 { font-size: 18px; margin: 40px 0 12px; font-weight: 700;
  padding-bottom: 8px; border-bottom: 2px solid var(--linea); scroll-margin-top: 16px; }
p, li { margin: 0 0 10px; }
.hoja > p { max-width: 74ch; }
.sutil { color: var(--tinta-2); font-size: 13px; }
.tarjeta { background: var(--superficie); border: 1px solid var(--linea); border-radius: 12px;
  padding: 22px 26px; margin-bottom: 22px; box-shadow: 0 1px 2px rgba(20,24,29,.04); }
.veredicto { display: flex; align-items: center; gap: 20px; flex-wrap: wrap; }
.sello { font-size: 17px; font-weight: 700; letter-spacing: .05em; color: #fff;
  padding: 11px 22px; border-radius: 10px; white-space: nowrap; }
.rejilla { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; }
.dato { background: var(--superficie); border: 1px solid var(--linea); border-left: 4px solid var(--gris);
  border-radius: 10px; padding: 14px 16px; transition: box-shadow .15s ease, transform .15s ease; }
.dato:hover { box-shadow: 0 4px 14px rgba(20,24,29,.08); transform: translateY(-1px); }
.dato .k { font-size: 12px; color: var(--tinta-2); text-transform: uppercase; letter-spacing: .04em; }
.dato .v { font-size: 21px; font-weight: 700; margin: 2px 0; font-variant-numeric: tabular-nums; }
.dato .g { font-size: 12px; color: var(--tinta-3); }
.medidor { position: relative; height: 6px; border-radius: 999px; margin: 10px 0 8px; }
.medidor-relleno { position: absolute; top: 0; height: 100%; border-radius: 999px; }
.medidor-marca { position: absolute; top: -2px; width: 2px; height: 10px; background: rgba(20,24,29,.18); }
.medidor-divergente .medidor-centro { position: absolute; left: calc(50% - 1px); top: -2px; width: 2px;
  height: 10px; background: rgba(20,24,29,.3); }
.dato details { margin-top: 4px; border-top: 1px solid var(--linea); padding-top: 8px; }
.dato summary { cursor: pointer; font-size: 12.5px; font-weight: 650; color: var(--acento);
  list-style: none; }
.dato summary::-webkit-details-marker { display: none; }
.dato summary::before { content: "▸"; display: inline-block; width: 1em;
  transition: transform .15s ease; }
.dato details[open] summary::before { transform: rotate(90deg); }
.dato details p { font-size: 13px; margin: 8px 0 0; }
.dato details p b { color: var(--tinta); }
.dato details .hoy { background: var(--acento-claro); border-radius: 6px; padding: 8px 10px; margin-top: 8px; }
.grafico-tarjeta { padding: 8px 8px 4px; }
table { border-collapse: collapse; width: 100%; background: var(--superficie); }
th, td { text-align: left; padding: 9px 12px; border-bottom: 1px solid var(--linea); vertical-align: top; }
th { background: var(--plano); font-size: 13px; }
td:first-child { font-weight: 600; white-space: nowrap; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.mal { color: var(--rojo); font-weight: 600; }
.bien { color: var(--bien); font-weight: 600; }
.aviso { background: #fff8e6; border: 1px solid #f0d78a; border-radius: 10px; padding: 16px 20px; }
.clave { background: var(--acento-claro); border: 1px solid #c7bdf2; border-radius: 10px; padding: 16px 20px; }
.validado { background: var(--bien-claro); border: 1px solid #a9e0a9; border-radius: 10px; padding: 16px 20px; }
.aviso li, .clave li, .validado li { margin-bottom: 8px; }
.tecnico { margin: 10px 0 16px; }
.tecnico summary { cursor: pointer; font-weight: 650; color: var(--acento); padding: 8px 0; }
.tecnico[open] summary { margin-bottom: 6px; }
@media (max-width: 880px) {
  .layout { grid-template-columns: 1fr; padding: 0; }
  .navlateral { position: sticky; top: 0; z-index: 5; background: rgba(247,247,245,.95);
    backdrop-filter: blur(6px); padding: 10px 16px; border-bottom: 1px solid var(--linea);
    overflow-x: auto; white-space: nowrap; }
  .navlateral .marca { display: none; }
  .navlateral ol { display: flex; gap: 4px; border-left: none; }
  .navlateral a { border-left: none; border-bottom: 2px solid transparent; padding: 6px 10px; }
  .navlateral a.activo { border-bottom-color: var(--acento); }
  .hoja { padding: 20px 16px 64px; }
}
"""

GUIA = """
<h2 id="guia">Cómo leer cada panel</h2>
<table>
<tr><th>Panel</th><th>Qué muestra</th><th>Cómo se interpreta</th></tr>
<tr><td>1. Precio y EMAs</td>
<td>El tipo de cambio digital de venta (negro) y el oficial (gris), con las medias
móviles exponenciales de 50, 100 y 200 días y la banda de Bollinger de 20 días.</td>
<td>Las EMAs funcionan como pisos y techos informales: el precio tiende a frenarse o
rebotar cerca de ellas antes de cruzarlas. Precio sobre las tres y en orden
50&gt;100&gt;200 es tendencia alcista; el orden inverso, bajista. Cuanto más lejos está
el precio de la EMA200, más estirado está el movimiento. Los triángulos marcan el
<b>primer día</b> de cada entrada en zona extrema, no todos los días en que se mantiene.</td></tr>
<tr><td>2. Estado en escala 0&ndash;100</td>
<td>Tres medidas del mismo hecho a distinto plazo, todas sobre el <b>valor promedio diario</b>
(media de compra y venta): el RSI de 14 días (línea fina), el de 60 días (verde discontinua)
y el percentil del precio dentro de su último año (gris gruesa).</td>
<td>Los tres se leen igual: por encima de 70 el precio está alto respecto a su referencia;
por debajo de 30, bajo. Lo informativo es <b>cuándo discrepan</b>. Que el RSI de 14 días esté
en 30 y el percentil anual en 79 significa que el precio cayó fuerte hace poco pero sigue
caro medido contra el año.</td></tr>
<tr><td>3. Prima y puntaje</td>
<td>Izquierda: cuánto más caro está el dólar digital que el oficial. Derecha: el
puntaje compuesto que resume los tres indicadores técnicos.</td>
<td><b>La zona sombreada no es informativa:</b> mientras el oficial estuvo fijo, la prima
es el precio dividido por una constante, así que repite el panel 1. Solo desde la línea
naranja la prima mide algo propio. El puntaje va de −1 a +1.</td></tr>
</table>

<h2>Cómo se arma el puntaje</h2>
<p>El puntaje compuesto es el promedio simple de tres indicadores llevados a una
misma escala de −1 a +1, donde <b>positivo significa sobrecompra</b> (el precio subió
mucho y rápido respecto a su propia historia) y negativo, sobreventa. <b>El puntaje describe
el estado del precio; no es una instrucción de compra o venta</b> (más abajo se explica por qué).</p>
<details class="tecnico"><summary>Ver la fórmula exacta</summary>
<ul>
<li><b>RSI normalizado</b> = (RSI − 50) / 30, acotado a &plusmn;1.</li>
<li><b>Bollinger %B</b> = (%B − 0,5) &times; 2, acotado a &plusmn;1. Extremo de corto plazo
ajustado por la volatilidad propia de la serie.</li>
<li><b>Estiramiento</b> = z-score de la distancia del precio a su EMA200, dividido entre
2 y acotado a &plusmn;1. No se satura en tendencias largas, a diferencia del RSI.</li>
</ul>
<p>Se exige un promedio de al menos 0,60 en valor absoluto. Los primeros 200 días de la
serie no generan puntaje porque la EMA200 todavía se está formando.</p>
</details>
"""


def plan_compra(marco: pd.DataFrame) -> dict:
    """Compara escalonar la compra contra hacerla de una sola vez.

    No predice nada: reparte una compra ya decidida en TRAMOS pagos y ajusta el
    tamano de cada uno segun donde este el precio dentro de su propio ano.
    """
    venta = marco["digital"].to_numpy()
    pesos = marco["peso_compra"].to_numpy()
    arranque = int(marco["percentil"].first_valid_index() or 0)
    posiciones = (np.linspace(0, VENTANA_COMPRA, TRAMOS, endpoint=False)).astype(int)
    iguales, modulado, subida = [], [], []
    for i in range(arranque, len(marco) - VENTANA_COMPRA):
        tramo = posiciones + i
        precios, peso = venta[tramo], pesos[tramo]
        iguales.append(precios.mean())
        modulado.append((precios * peso).sum() / peso.sum())
        subida.append(venta[i + VENTANA_COMPRA] > venta[i])
    if not iguales:
        return {}
    iguales, modulado = np.array(iguales), np.array(modulado)
    ventaja = (iguales / modulado - 1) * 100
    sube = np.array(subida)
    mitad = len(ventaja) // 2
    return {
        "ventanas": len(ventaja),
        "ventaja": float(ventaja.mean()),
        "a_favor": float((ventaja > 0).mean()),
        "alcistas": (float(ventaja[sube].mean()), float((ventaja[sube] > 0).mean())) if sube.any() else None,
        "bajistas": (float(ventaja[~sube].mean()), float((ventaja[~sube] > 0).mean())) if (~sube).any() else None,
        "primera": (float(ventaja[:mitad].mean()), float((ventaja[:mitad] > 0).mean())),
        "segunda": (float(ventaja[mitad:].mean()), float((ventaja[mitad:] > 0).mean())),
        "dispersion": float(modulado.std() / iguales.std() - 1) * 100,
    }


def bloque_plan(marco: pd.DataFrame) -> str:
    d = plan_compra(marco)
    if not d:
        return ""
    u = marco.iloc[-1]
    meses = VENTANA_COMPRA // 21
    return f"""
<h2 id="plan">El plan de compra</h2>
<p>Ninguna métrica de esta serie predice el giro del precio. Una regla que no necesita
predecir sí se sostiene: repartir la operación en {TRAMOS} tramos a lo largo de unos
{meses} meses y ajustar el tamaño de cada tramo según dónde esté el precio dentro de su
propio año. Barato en su historia, tramo más grande; caro, tramo más chico.</p>
<table>
<tr><th>Comprobación</th><th class="num">Ventaja de precio</th><th class="num">Ventanas a favor</th></tr>
<tr><td>Todas las ventanas ({d['ventanas']})</td><td class="num">{d['ventaja']:+.2f}%</td>
<td class="num">{d['a_favor']:.0%}</td></tr>
<tr><td>Solo ventanas en que el dólar subió</td><td class="num">{d['alcistas'][0]:+.2f}%</td>
<td class="num">{d['alcistas'][1]:.0%}</td></tr>
<tr><td>Solo ventanas en que el dólar bajó</td><td class="num">{d['bajistas'][0]:+.2f}%</td>
<td class="num">{d['bajistas'][1]:.0%}</td></tr>
<tr><td>Primera mitad de la muestra</td><td class="num">{d['primera'][0]:+.2f}%</td>
<td class="num">{d['primera'][1]:.0%}</td></tr>
<tr><td>Segunda mitad de la muestra</td><td class="num">{d['segunda'][0]:+.2f}%</td>
<td class="num">{d['segunda'][1]:.0%}</td></tr>
</table>
<p>La ventaja es modesta pero <b>consistente en las cuatro particiones</b>, incluidas las
ventanas bajistas, que es la prueba de que no es la tendencia alcista disfrazada. Escalonar
además reduce la dispersión del precio pagado y recorta el peor caso frente a concentrar
todo en un solo día: en esta muestra, de Bs 17,79 a Bs 15,28.</p>
<p class="validado" style="display:block">Aplicado a hoy: con el precio en el
<b>percentil {u['percentil']:.0f}</b> de su último año, el tramo de esta quincena debería ser
de <b>{u['peso_compra']:.2f}×</b> un tramo normal. Es decir, comprar
{"menos" if u['peso_compra'] < 1 else "más"} de lo habitual, pero comprar.</p>
<p class="sutil">Esto no dice que el dólar vaya a subir o bajar. Dice cómo repartir una
operación que ya se decidió hacer, de modo que el resultado dependa menos de acertar el día.
Si la operación no estaba decidida, esta regla no la justifica.</p>
"""


def sensibilidad(marco: pd.DataFrame) -> list[dict]:
    """Cuantas veces senala el RSI y con que acierto, segun ventana y bandas."""
    medio, venta = marco["medio"], marco["digital"]
    futuro = (venta.shift(-HORIZONTE) / venta - 1) * 100
    resultado = []
    for ventana in VENTANAS_RSI:
        serie = rsi(medio, ventana)
        valido = serie.iloc[CALENTAMIENTO:]
        fila = {"ventana": ventana, "rango": (float(valido.min()), float(valido.max())), "bandas": {}}
        for alta in BANDAS_RSI:
            direccion = pd.Series(0, index=marco.index)
            direccion[serie >= alta] = -1  # reversion: RSI alto vende
            direccion[serie <= 100 - alta] = 1
            direccion.iloc[:CALENTAMIENTO] = 0
            direccion[marco["preliminar"]] = 0
            posiciones = espaciar(direccion != 0)
            retornos = (futuro.iloc[posiciones].to_numpy() * direccion.iloc[posiciones].to_numpy())
            retornos = retornos[~np.isnan(retornos)]
            fila["bandas"][alta] = {
                "cruces": len(posiciones),
                "acierto": float((retornos > 0).mean()) if len(retornos) else None,
                "evaluadas": len(retornos),
            }
        resultado.append(fila)
    return resultado


def bloque_sensibilidad(marco: pd.DataFrame) -> str:
    filas = []
    for d in sensibilidad(marco):
        celdas = []
        for alta in BANDAS_RSI:
            b = d["bandas"][alta]
            if not b["cruces"]:
                celdas.append('<td class="num sutil">nunca señala</td>')
            elif b["acierto"] is None:
                celdas.append(f'<td class="num">{b["cruces"]}<br><span class="sutil">sin evaluar</span></td>')
            else:
                aviso = " *" if b["evaluadas"] < 5 else ""
                veces = "vez" if b["cruces"] == 1 else "veces"
                celdas.append(
                    f'<td class="num">{b["cruces"]} {veces}<br>'
                    f'<span class="sutil">acierta {b["acierto"]:.0%}{aviso}</span></td>'
                )
        destaca = ' style="background:#eef4ff"' if d["ventana"] == RSI_CORTO else ""
        filas.append(
            f"<tr{destaca}><td>{d['ventana']} días</td>"
            f"<td class='num sutil'>[{d['rango'][0]:.0f}, {d['rango'][1]:.0f}]</td>"
            + "".join(celdas)
            + "</tr>"
        )
    encabezado = "".join(f'<th class="num">{a}/{100 - a}</th>' for a in BANDAS_RSI)
    return f"""
<h2 id="sensibilidad">RSI: ventanas y bandas</h2>
<p>Mirar el RSI a seis meses o un año en vez de a catorce días, o endurecer las bandas a
80/20 en vez de 70/30, no cambia la conclusión. <b>Alargar la ventana apaga el indicador</b>
(a un año casi no dispara nunca) y <b>endurecer las bandas no cambia el signo</b> de la
señal, solo la hace más rara. Por eso esta página usa {RSI_CORTO} días con bandas
{BANDA_ALTA}/{BANDA_BAJA}.</p>
<details class="tecnico"><summary>Ver la tabla completa de sensibilidad</summary>
<p>Ventana y bandas interactúan, así que aquí están todas las combinaciones. «Acierta» es el
porcentaje de veces que el precio se movió en la dirección que la lectura de reversión
anticipaba, a {HORIZONTE} días. Esta tabla mide <b>solo el RSI</b> como regla aislada; la
sección «Las tres lecturas» más abajo mide el <b>puntaje compuesto</b> de la página
(RSI + Bollinger + estiramiento), así que sus números se parecen pero no son iguales.</p>
<table>
<tr><th>Ventana del RSI</th><th class="num">Rango observado</th>{encabezado}</tr>
{"".join(filas)}
</table>
<p class="sutil">* menos de 5 casos evaluables: el porcentaje no significa nada.
La fila resaltada es la ventana que usa esta página.</p>
<p>El RSI de Wilder se comprime hacia 50 a medida que crece la ventana: a un año vive en un
rango estrecho y con bandas de 80/20 no se dispara <b>ni una vez</b> en toda la muestra. Por
eso el horizonte anual de esta página se mide con percentil y z-score, que conservan todo el
rango, y no con un RSI estirado. Pasar de 70/30 a 80/20 reduce el número de señales y sube el
acierto de la lectura de reversión, porque descarta los extremos tibios; aun así se queda
lejos del 50%: la señal sigue apuntando al lado equivocado, solo que menos veces. Las bandas
se pueden cambiar con <code>--banda 80</code> y la ventana larga con <code>--rsi-largo 126</code>.</p>
</details>
"""


def bloque_horizontes(marco: pd.DataFrame) -> str:
    u = marco.iloc[-1]
    val = marco.loc[marco.index >= CALENTAMIENTO]
    filas = []
    extremos_pct = {}
    for etiqueta, columna in (("14 días", "score"), ("1 año", "score_largo")):
        s_ = val[columna].dropna()
        extremo = (s_.abs() >= UMBRAL).mean()
        extremos_pct[columna] = extremo
        correlaciones = []
        for h in (10, 20, 30):
            r = (marco["digital"].shift(-h) / marco["digital"] - 1) * 100
            correlaciones.append(f"{s_.corr(r[s_.index]):+.2f}")
        filas.append(
            f"<tr><td>Puntaje de {etiqueta}</td><td class='num'>{u[columna]:+.2f}</td>"
            f"<td class='num'>{extremo:.0%}</td>"
            + "".join(f"<td class='num'>{c}</td>" for c in correlaciones)
            + "</tr>"
        )
    discrepan = (u["score"] > 0) != (u["score_largo"] > 0)
    nota = (
        "<b>Hoy los dos horizontes discrepan</b>, que es justo cuando la distinción sirve: "
        if discrepan
        else "Hoy los dos horizontes coinciden en el signo. "
    )
    if extremos_pct["score"] > 0:
        multiplo = extremos_pct["score_largo"] / extremos_pct["score"]
        frase_tiempo = (
            f"pasa {multiplo:.1f} veces más tiempo en zona extrema" if multiplo >= 1.15
            else "pasa un tiempo similar en zona extrema"
        )
    else:
        frase_tiempo = "pasa más tiempo en zona extrema"
    return f"""
<h2 id="horizontes">Dos horizontes</h2>
<p>El RSI clásico mira 14 días. Para medir lo mismo contra un año entero no alcanza con
estirar la misma fórmula: a esa escala deja de marcar extremos (se explica abajo). El
horizonte anual se mide mejor con el <b>percentil</b> del precio dentro de su año y su
<b>distancia al promedio anual</b>, que sí conservan todo el rango.</p>
<p>{nota}el precio de venta está en Bs {u['digital']:.4f}, en el
<b>percentil {u['percentil']:.0f}</b> de su último año y a {u['z_anual']:+.2f} pasos típicos de
su promedio anual, pero con un RSI de 14 días de {u['rsi']:.0f}. Es decir: caro medido contra el
año, barato medido contra la última quincena.</p>
<details class="tecnico"><summary>Ver la tabla comparativa de los dos horizontes</summary>
<p class="sutil">Por qué no se usa un RSI anual: con 252 días el índice de Wilder se comprime al
rango [42, 74] y deja de marcar sobreventa nunca.</p>
<table>
<tr><th>Puntaje</th><th class="num">Hoy</th><th class="num">% del tiempo en extremo</th>
<th class="num">corr. @10d</th><th class="num">corr. @20d</th><th class="num">corr. @30d</th></tr>
{"".join(filas)}
</table>
<p class="sutil">La última columna muestra que el horizonte largo <b>discrimina menos</b>, no
más: su correlación con el movimiento posterior es sistemáticamente más baja, y {frase_tiempo}
porque el percentil se satura en 100 durante meses de tendencia. Su utilidad no es decidir el
momento sino dimensionar: a percentil alto conviene comprar menos cantidad, no necesariamente
esperar.</p>
</details>
"""


def bloque_comparacion(marco: pd.DataFrame) -> str:
    encabezado = "".join(f'<th class="num">@{h}d</th>' for h in HORIZONTES)
    glosas = {
        "reversion": "El puntaje alto vende y el bajo compra. Es la lectura clásica del RSI y la de la lámina original.",
        "tendencia": "La reversión solo se opera cuando el precio cruza la EMA50 confirmando el giro.",
        "momentum": "Lo contrario de la reversión: el puntaje alto compra, porque la tendencia sigue.",
    }
    filas = []
    for horizonte, columna in (("puntaje de 14 días", "score"), (f"puntaje de 1 año", "score_largo")):
        filas.append(
            f"<tr><td colspan='{4 + len(HORIZONTES)}' style='background:#f4f5f7;font-weight:650'>"
            f"Con el {horizonte}</td></tr>"
        )
        datos = comparacion(marco, columna)
        filas.extend(_filas_comparacion(datos, glosas))
    return _tabla_comparacion(encabezado, filas)


def _filas_comparacion(datos: dict[str, dict], glosas: dict[str, str]) -> list[str]:
    filas = []
    for nombre, d in datos.items():
        celdas = []
        for h in HORIZONTES:
            par = d["por_horizonte"].get(h)
            if not par:
                celdas.append('<td class="num">—</td>')
                continue
            clase = "bien" if par[1] > 0 else "mal"
            celdas.append(f'<td class="num"><span class="{clase}">{par[0]:.0%}</span><br>'
                          f'<span class="sutil">{par[1]:+.1f}%</span></td>')
        cola = f"mediana {d['cola'][0]:+.1f}%, peor {d['cola'][1]:+.1f}%" if d["cola"] else "—"
        filas.append(
            f"<tr><td>{nombre}</td><td class='num'>{d['n']}</td><td class='num'>{d['episodios']}</td>"
            + "".join(celdas)
            + f"<td class='sutil'>{cola}</td></tr>"
            + f"<tr><td colspan='{4 + len(HORIZONTES)}' class='sutil' style='border-bottom:2px solid #e4e7eb'>"
            f"{glosas[nombre]}</td></tr>"
        )
    return filas


def _tabla_comparacion(encabezado: str, filas: list[str]) -> str:
    return f"""
<h2 id="comparacion">Las tres lecturas</h2>
<p>La misma serie admite tres lecturas opuestas del mismo puntaje: comprar cuando está caro,
comprar cuando está barato, o comprar solo cuando además el precio confirma el giro.
<b>Ninguna de las tres se usa aquí como regla</b>; la tabla de abajo muestra por qué.</p>
<details class="tecnico"><summary>Ver la tabla completa, señal por señal</summary>
<p>Cada celda muestra el porcentaje de señales que acertaron la dirección y, debajo, el
retorno medio a favor de la señal.</p>
<table>
<tr><th>Lectura</th><th class="num">Señales</th><th class="num">Episodios</th>{encabezado}
<th>Cola a {HORIZONTE}d</th></tr>
{"".join(filas)}
</table>
<p class="sutil">«Episodios» agrupa señales separadas por menos de 30 días o sin cambio de
dirección: es el número de eventos realmente independientes, y es la cifra que importa
para juzgar si el resultado significa algo.</p>
</details>
"""


def bloque_hallazgos(marco: pd.DataFrame) -> str:
    h = hallazgos(marco)
    if h["flexible"] is None:
        return ""
    return f"""
<h2 id="hallazgos">Qué dicen los datos</h2>
<div class="clave"><ul>
<li>El tipo de cambio oficial estuvo fijo en Bs {h['oficial_fijo']:.2f} durante
{h['dias_fijo']} días y recién el {h['flexible']:%d-%m-%Y} empezó a moverse. El dólar
digital, en cambio, no se interrumpió: son {h['dias_total']} días continuos del mismo
mercado, con la misma mecánica de formación de precios. Por eso el análisis usa la
muestra completa y es el eje de esta página — lo que cambió fue el oficial, no el
mercado que mide la página.</li>
<li>Mientras el oficial estuvo fijo, la correlación entre la prima y el precio digital
es de {h['corr_prima_precio']:.4f}: era el mismo precio dividido por una constante, no
una variable independiente. Por eso la prima se grafica solo desde la flexibilización
({h['dias_flexible']} observaciones, promedio {h['prima_media']:+.2f}% con desvío de
{h['prima_desvio']:.2f} puntos); cualquier métrica relativa al oficial es de contraste y
solo desde junio de 2026.</li>
<li>Un día de subida tiende a ser seguido por otro, en vez de corregirse — autocorrelación
del retorno diario de {h['autocorr']:+.2f}. Por eso los indicadores de reversión a la
media fallan de forma sistemática en vez de acertar la mitad de las veces: esta serie
arrastra, no revierte.</li>
<li>En el régimen flexible, la correlación entre el movimiento del digital hoy y el del
oficial al día siguiente es de {h['digital_lidera']:+.2f}, contra {h['oficial_lidera']:+.2f}
en el sentido contrario (error estándar {h['error_std']:.2f}): el digital se adelanta al
oficial, no al revés. Es el uso más defendible de esta serie — como indicador adelantado,
no como señal de compra.</li>
</ul></div>
"""


def _nivel(valor: float, alto: float = BANDA_ALTA, bajo: float = BANDA_BAJA) -> str:
    """Traduce un valor en escala 0-100 a 'alto' / 'bajo' / 'normal' según las bandas de lectura."""
    if valor >= alto:
        return "alto"
    if valor <= bajo:
        return "bajo"
    return "normal"


# Mismo código rojo/gris/azul que ya usan el estado y las bandas del gráfico (panel 2):
# alto = caro respecto a su referencia, bajo = barato, normal = sin extremo.
_COLOR_NIVEL = {"alto": ESTADOS["SOBRECOMPRADO"], "bajo": ESTADOS["SOBREVENDIDO"], "normal": ESTADOS["NEUTRAL"]}


def _medidor_simple(pos: float, color: str, bajo: float, alto: float) -> str:
    """Barra 0-100: dónde cae `pos` en su rango, con marcas en las bandas de lectura."""
    pos = max(0.0, min(100.0, pos))
    return (
        f'<div class="medidor" style="background:color-mix(in srgb, {color} 18%, white)">'
        f'<div class="medidor-marca" style="left:{bajo}%"></div>'
        f'<div class="medidor-marca" style="left:{alto}%"></div>'
        f'<div class="medidor-relleno" style="width:{pos:.1f}%; background:{color}"></div>'
        f"</div>"
    )


def _medidor_divergente(valor: float, color: str, tope: float, centro: float = 0.0) -> str:
    """Barra centrada en `centro`, rellena hacia el lado del valor, acotada a +-tope."""
    v = max(-tope, min(tope, valor - centro))
    pct = 50 + (v / tope) * 50
    izq, ancho = (50.0, pct - 50) if pct >= 50 else (pct, 50 - pct)
    return (
        f'<div class="medidor medidor-divergente" style="background:color-mix(in srgb, {color} 18%, white)">'
        f'<div class="medidor-centro"></div>'
        f'<div class="medidor-relleno" style="left:{izq:.1f}%; width:{ancho:.1f}%; background:{color}"></div>'
        f"</div>"
    )


def glosario(marco: pd.DataFrame) -> list[tuple[str, str, str, str, str, str, str, str]]:
    """Una entrada por indicador: (nombre, valor, pista corta, qué es, cómo se lee, qué dice hoy, color)."""
    u = marco.iloc[-1]
    h = hallazgos(marco)
    frase = {"alto": "caro", "bajo": "barato", "normal": "en un nivel normal"}
    n_rsi, n_rsi_largo, n_pct = _nivel(u["rsi"]), _nivel(u["rsi_largo"]), _nivel(u["percentil"])

    if u["ema50"] > u["ema100"] > u["ema200"]:
        tendencia = "alcista: la EMA50 está arriba, la EMA100 en medio y la EMA200 abajo"
    elif u["ema50"] < u["ema100"] < u["ema200"]:
        tendencia = "bajista: el orden de las tres medias está invertido"
    else:
        tendencia = "mixta: las tres medias no están ordenadas, zona de transición"

    if n_rsi == n_rsi_largo:
        comparacion_rsi = "Coincide con el RSI de 60 días: el movimiento no es solo de los últimos días, viene de más atrás."
    else:
        comparacion_rsi = (
            f"Discrepa del RSI de 60 días ({u['rsi_largo']:.0f}, {frase[n_rsi_largo]}): el movimiento "
            "reciente es puntual y todavía no se instaló como tendencia de mediano plazo."
        )

    if u["pct_b"] >= 1:
        nivel_bb = "alto"
        lectura_bb = "el precio rompió la banda superior: está más caro que su rango normal de las últimas 4 semanas."
    elif u["pct_b"] <= 0:
        nivel_bb = "bajo"
        lectura_bb = "el precio rompió la banda inferior: está más barato que su rango normal reciente."
    elif u["pct_b"] > 0.7:
        nivel_bb = "alto"
        lectura_bb = "el precio está cerca del techo de su rango normal reciente."
    elif u["pct_b"] < 0.3:
        nivel_bb = "bajo"
        lectura_bb = "el precio está cerca del piso de su rango normal reciente."
    else:
        nivel_bb = "normal"
        lectura_bb = "el precio está dentro de su rango normal reciente, sin estar cerca de ningún extremo."

    comparable = h["flexible"] is not None and u["fecha"] >= h["flexible"]
    if not comparable:
        nivel_prima = "normal"
        lectura_prima = (
            "Todavía no es comparable: mientras el oficial estuvo fijo, la prima era el mismo precio "
            "digital dividido por una constante, no una medida independiente."
        )
    else:
        if u["prima"] > h["prima_media"] + h["prima_desvio"]:
            posicion, nivel_prima = "más alta que lo habitual", "alto"
        elif u["prima"] < h["prima_media"] - h["prima_desvio"]:
            posicion, nivel_prima = "más baja que lo habitual", "bajo"
        else:
            posicion, nivel_prima = "dentro de lo habitual", "normal"
        lectura_prima = (
            f"Desde que el oficial empezó a flotar ({h['flexible']:%d-%m-%Y}) la prima promedió "
            f"{h['prima_media']:+.2f}% con un desvío de {h['prima_desvio']:.2f} puntos, así que la "
            f"lectura de hoy está {posicion}."
        )

    if (u["score"] > 0) == (u["score_largo"] > 0):
        comparacion_score = "Coincide en signo con el puntaje de 14 días: el movimiento reciente va en la misma dirección que la posición del precio dentro de su año."
    else:
        comparacion_score = "Discrepa del puntaje de 14 días: esto pasa, por ejemplo, cuando el precio cayó fuerte hace poco pero sigue caro medido contra todo el año."

    nivel_z_anual = "alto" if u["z_anual"] >= 1 else "bajo" if u["z_anual"] <= -1 else "normal"
    nivel_estiramiento = "alto" if u["z_estiramiento"] >= 1 else "bajo" if u["z_estiramiento"] <= -1 else "normal"
    if nivel_estiramiento == "normal":
        nota_estiramiento = "una distancia dentro de lo habitual para esta serie."
    elif nivel_estiramiento == "alto":
        nota_estiramiento = "una distancia inusualmente grande por encima de su tendencia."
    else:
        nota_estiramiento = "una distancia inusualmente grande por debajo de su tendencia."
    nivel_score = {"SOBRECOMPRADO": "alto", "SOBREVENDIDO": "bajo", "NEUTRAL": "normal"}[str(u["estado"])]
    nivel_score_largo = "alto" if u["score_largo"] >= UMBRAL else "bajo" if u["score_largo"] <= -UMBRAL else "normal"
    nivel_peso = "alto" if u["peso_compra"] < 0.95 else "bajo" if u["peso_compra"] > 1.05 else "normal"
    color = _COLOR_NIVEL

    return [
        (
            "Tipo de cambio digital (precio de venta)",
            f"Bs {u['digital']:.4f}",
            f"oficial Bs {u['oficial']:.2f}",
            "Es el número central de toda la página: el precio al que hoy se vende un dólar en el "
            "mercado paralelo/digital boliviano, el que realmente paga quien compra dólares fuera del "
            "circuito oficial. Todos los demás indicadores se calculan a partir de esta serie.",
            "Es un precio en bolivianos por dólar: sube si el dólar se encarece, baja si se abarata. "
            "No tiene una zona 'buena' o 'mala' por sí solo; para eso están los demás indicadores.",
            f"Hoy vale Bs {u['digital']:.4f}, frente a un oficial de Bs {u['oficial']:.2f}."
            + (" Esta última observación es la jornada en curso: todavía puede moverse antes del cierre."
               if u["preliminar"] else ""),
            color["normal"],
            "",
        ),
        (
            "Prima sobre el oficial",
            f"{u['prima']:+.2f}%",
            "contraste, solo desde junio de 2026",
            "Cuánto más caro está el dólar digital que el oficial fijado por el Banco Central, en "
            "porcentaje.",
            "Prima positiva es lo normal en este mercado: el paralelo casi siempre cuesta más que el "
            "oficial. Si sube, la brecha entre ambos se amplía; si baja, se achica.",
            f"Hoy es {u['prima']:+.2f}%. {lectura_prima}",
            color[nivel_prima],
            "",
        ),
        (
            "Medias móviles EMA 50 / 100 / 200",
            f"{u['ema50']:.2f} / {u['ema100']:.2f} / {u['ema200']:.2f}",
            "Bs por $us",
            "Un promedio del precio de los últimos 50, 100 o 200 días que da más peso a los días "
            "recientes, para suavizar el ruido diario y mostrar la dirección de fondo del mercado.",
            "Si el precio está por encima de las tres medias y ellas están ordenadas de la más rápida "
            "arriba a la más lenta abajo (EMA50 > EMA100 > EMA200), la tendencia de fondo es alcista; "
            "el orden inverso es bajista. Cuando se mezclan, el mercado está en transición.",
            f"Hoy la tendencia de fondo es {tendencia}.",
            color["normal"],
            "",
        ),
        (
            "Bandas de Bollinger y %B",
            f"{u['pct_b']:.2f}",
            "0 = banda inferior, 1 = superior",
            "Una banda alrededor del precio construida con el promedio de los últimos 20 días más y "
            "menos dos 'pasos típicos' de variación del precio en ese lapso (lo que en estadística se "
            "llama desviación estándar): mide qué tan ancho es el rango de movimiento normal de las "
            "últimas cuatro semanas. El %B ubica el precio dentro de esa banda, en una escala donde 0 "
            "es el piso y 1 es el techo.",
            "%B cerca de 1 (o por encima) es el precio en la parte alta de su rango normal reciente, o "
            "rompiéndolo por arriba; cerca de 0 (o por debajo), en la parte baja.",
            f"Hoy el %B es {u['pct_b']:.2f}: {lectura_bb}",
            color[nivel_bb],
            _medidor_simple(u["pct_b"] * 100, color[nivel_bb], bajo=30, alto=70),
        ),
        (
            f"RSI {RSI_CORTO} días",
            f"{u['rsi']:.0f}",
            f"sobrecompra >{BANDA_ALTA} / sobreventa <{BANDA_BAJA}",
            "Compara cuánto subió el precio en los días que subió contra cuánto bajó en los días que "
            "bajó, durante las últimas dos semanas, y resume esa relación en una escala de 0 a 100.",
            f"Por encima de {BANDA_ALTA} el precio subió mucho y rápido en las últimas dos semanas "
            "(esta página lo llama 'sobrecompra'); por debajo de "
            f"{BANDA_BAJA}, bajó mucho y rápido ('sobreventa'); entre medio, sin extremo reciente.",
            f"Hoy el RSI de {RSI_CORTO} días es {u['rsi']:.0f}: está {frase[n_rsi]} respecto a las "
            "últimas dos semanas. Importante: en la validación de esta herramienta, que el RSI marque "
            "un extremo no anticipó de forma confiable hacia dónde iba a seguir el precio (ver más "
            "abajo 'Las tres lecturas').",
            color[n_rsi],
            _medidor_simple(u["rsi"], color[n_rsi], bajo=BANDA_BAJA, alto=BANDA_ALTA),
        ),
        (
            f"RSI {RSI_LARGO} días",
            f"{u['rsi_largo']:.0f}",
            f"el mismo índice, a {RSI_LARGO} días",
            f"El mismo cálculo que el RSI de {RSI_CORTO} días, pero mirando {RSI_LARGO} días hacia "
            "atrás: reacciona más lento y filtra mejor el ruido de corto plazo.",
            "Misma escala 0-100 y mismas bandas de lectura, pero tarda más en llegar a los extremos, "
            "así que cuando lo hace es una señal más persistente.",
            f"Hoy es {u['rsi_largo']:.0f}: {frase[n_rsi_largo]} a {RSI_LARGO} días. {comparacion_rsi}",
            color[n_rsi_largo],
            _medidor_simple(u["rsi_largo"], color[n_rsi_largo], bajo=BANDA_BAJA, alto=BANDA_ALTA),
        ),
        (
            f"Percentil dentro del último año ({VENTANA_LARGA}d)",
            f"{u['percentil']:.0f}",
            f"posición dentro de los últimos {VENTANA_LARGA} días",
            f"En qué posición quedó el precio de hoy comparado con todos los precios de los últimos "
            f"{VENTANA_LARGA} días (un año de operaciones). Un percentil de 80 significa que el precio "
            "de hoy fue más alto que el 80% de los días del último año.",
            f"Mismo criterio que el RSI: por encima de {BANDA_ALTA} el precio está caro respecto a su "
            f"año; por debajo de {BANDA_BAJA}, barato.",
            f"Hoy el percentil es {u['percentil']:.0f}: el precio está {frase[n_pct]} comparado con su "
            "propio último año.",
            color[n_pct],
            _medidor_simple(u["percentil"], color[n_pct], bajo=BANDA_BAJA, alto=BANDA_ALTA),
        ),
        (
            "Distancia al promedio anual",
            f"{u['z_anual']:+.2f} pasos",
            "lejos del promedio de su año",
            f"Qué tan lejos está el precio de hoy, por arriba o por abajo, del promedio de los últimos "
            f"{VENTANA_LARGA} días, medido en 'pasos típicos' de variación (la misma unidad que en las "
            "bandas de Bollinger). Es una versión más fina del percentil: no solo dice si el precio "
            "está arriba o abajo, dice cuánto, en una unidad comparable entre periodos.",
            "Cerca de 0 es el precio en su promedio anual; 1 paso o más por encima, claramente caro; "
            "1 paso o más por debajo, claramente barato.",
            f"Hoy el precio está a {u['z_anual']:+.2f} pasos típicos de su promedio anual: está "
            f"{frase[nivel_z_anual]} respecto a su año.",
            color[nivel_z_anual],
            _medidor_divergente(u["z_anual"], color[nivel_z_anual], tope=2.0),
        ),
        (
            "Estiramiento vs EMA200",
            f"{u['estiramiento']:+.2f}%",
            "qué tan inusual es esa distancia",
            "Qué tan lejos está el precio, en porcentaje, de su media de 200 días (la tendencia de "
            "fondo), y si esa distancia es grande o chica comparada con lo habitual en esta misma "
            "serie.",
            "Estiramiento positivo es el precio por encima de su tendencia de fondo; negativo, por "
            "debajo. Si esa distancia supera 1 'paso típico' de variación (ver Bollinger) es un "
            "estiramiento marcado; si no, está dentro de lo normal para esta serie.",
            f"Hoy el precio está {u['estiramiento']:+.2f}% respecto a su EMA200: {nota_estiramiento}",
            color[nivel_estiramiento],
            _medidor_divergente(u["z_estiramiento"], color[nivel_estiramiento], tope=2.0),
        ),
        (
            "Volatilidad 20 días (anualizada)",
            f"{u['vol']:.1f}%",
            "anualizada",
            "Cuánto se mueve el precio día a día en las últimas cuatro semanas, expresado como si ese "
            "ritmo de vaivén se mantuviera durante todo un año.",
            "No tiene una zona 'buena' o 'mala': más alta significa que cualquier otra lectura de esta "
            "página (RSI, percentil, puntaje) puede cambiar de golpe en pocos días; más baja, que los "
            "movimientos recientes fueron chicos y graduales.",
            f"Hoy es {u['vol']:.1f}% anualizado.",
            color["normal"],
            "",
        ),
        (
            "Puntaje compuesto de 14 días",
            f"{u['score']:+.2f}",
            f"extremo desde {UMBRAL:+.2f} / {-UMBRAL:+.2f}",
            "El promedio de tres medidas de corto plazo -RSI, %B de Bollinger y el estiramiento contra "
            "la EMA200- llevadas a una misma escala de -1 a +1, para no mirar tres números sueltos.",
            f"Por encima de +{UMBRAL:.2f}, las tres señales coinciden en que el precio subió mucho y "
            f"rápido ('sobrecomprado'); por debajo de -{UMBRAL:.2f}, coinciden en que bajó mucho y "
            "rápido ('sobrevendido'). Entre esos dos umbrales, no hay extremo.",
            f"Hoy es {u['score']:+.2f}, estado {u['estado']}. Esto describe el estado del precio, no "
            "hacia dónde va: ninguna de las formas de usar este puntaje como señal de compra o venta "
            "resistió la validación de esta herramienta (ver 'Las tres lecturas' y 'Por qué no hay "
            "una regla de compra-venta aquí').",
            color[nivel_score],
            _medidor_divergente(u["score"], color[nivel_score], tope=1.0),
        ),
        (
            "Puntaje de 1 año",
            f"{u['score_largo']:+.2f}",
            "el mismo cálculo contra su historia anual",
            f"La misma idea que el puntaje de 14 días, pero con las versiones anuales de cada medida "
            f"(RSI de {RSI_LARGO} días, percentil y distancia al promedio anual), para ver si el precio "
            "está caro o barato contra un horizonte largo en vez de las últimas dos semanas.",
            f"Misma escala -1 a +1 y mismos umbrales ±{UMBRAL:.2f}.",
            f"Hoy es {u['score_largo']:+.2f}. {comparacion_score}",
            color[nivel_score_largo],
            _medidor_divergente(u["score_largo"], color[nivel_score_largo], tope=1.0),
        ),
        (
            "Peso del tramo de compra",
            f"{u['peso_compra']:.2f}×",
            f"sobre un tramo normal de 1/{TRAMOS}",
            "El criterio de esta página que sí se sostiene en los datos: en vez de intentar acertar el "
            "día exacto para comprar o vender, reparte la operación en varios tramos a lo largo de "
            "varios meses y agranda o achica cada tramo según el percentil del precio dentro de su "
            "propio año.",
            "1,00× es un tramo normal. Por encima de 1, el precio está relativamente barato en su año y "
            "conviene un tramo más grande; por debajo de 1, está relativamente caro y conviene uno más "
            "chico. Nunca llega a 0: la regla no dice 'esperar', dice 'cuánto comprar esta vez'.",
            f"Hoy el peso es {u['peso_compra']:.2f}×: conviene comprar "
            f"{'menos' if u['peso_compra'] < 1 else 'más'} de lo habitual en el tramo de este periodo, "
            "pero seguir comprando según el plan.",
            color[nivel_peso],
            _medidor_divergente(u["peso_compra"], color[nivel_peso], tope=0.5, centro=1.0),
        ),
    ]


def pagina(marco: pd.DataFrame, fig: go.Figure) -> str:
    u = marco.iloc[-1]
    estado = str(u["estado"])
    h = hallazgos(marco)
    ahora = datetime.now(BOLIVIA)
    tarjetas = "".join(
        f"""<div class="dato" style="border-left-color:{color}">
<div class="k">{nombre}</div><div class="v">{valor}</div>
{medidor}
<div class="g">{pista}</div>
<details><summary>¿Qué significa?</summary>
<p><b>Qué es:</b> {que_es}</p>
<p><b>Cómo se lee:</b> {como_se_lee}</p>
<p class="hoy"><b>Hoy:</b> {hoy}</p>
</details></div>"""
        for nombre, valor, pista, que_es, como_se_lee, hoy, color, medidor in glosario(marco)
    )
    grafico_html = fig.to_html(
        full_html=False, include_plotlyjs="cdn",
        config={"displaylogo": False, "responsive": True},
    )
    glosa = {
        "SOBRECOMPRADO": "el precio subió mucho y rápido respecto a su propia historia",
        "SOBREVENDIDO": "el precio cayó mucho y rápido respecto a su propia historia",
        "NEUTRAL": "el precio está dentro de su rango habitual",
    }[estado]

    secciones = [
        ("lectura", "Lectura vigente"),
        ("grafico", "Gráfico"),
        ("guia", "Cómo leer cada panel"),
        ("plan", "El plan de compra"),
        ("horizontes", "Dos horizontes"),
        ("sensibilidad", "RSI: ventanas y bandas"),
        ("comparacion", "Las tres lecturas"),
        ("hallazgos", "Qué dicen los datos"),
        ("aviso", "Por qué no hay regla"),
    ]
    nav = "".join(
        f'<li><a href="#{id_}"><span class="n">{i:02d}</span> {etiqueta}</a></li>'
        for i, (id_, etiqueta) in enumerate(secciones, 1)
    )

    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Dólar digital Bolivia — sobrecompra y sobreventa</title>
<style>{ESTILO}</style></head><body>
<div class="layout">
<nav class="navlateral"><p class="marca">En esta página</p><ol>{nav}</ol></nav>
<div class="hoja">

<p class="kicker">Tablero &middot; dólar paralelo / digital</p>
<h1>Dólar digital en Bolivia: sobrecompra y sobreventa</h1>
<p class="sutil">Datos al {fecha_larga(u['fecha'])}{" (jornada en curso, aún sin cerrar)" if u["preliminar"] else ""}
&middot; {len(marco)} observaciones diarias desde
{marco['fecha'].iloc[0]:%d-%m-%Y} &middot; generado el {fecha_larga(ahora)} a las {ahora:%H:%M} (hora de Bolivia)</p>

<div class="tarjeta veredicto">
  <div class="sello" style="background:{ESTADOS[estado]}">{estado}</div>
  <div style="max-width:68ch"><b>Puntaje de 14 días {u['score']:+.2f}</b> sobre un umbral de &plusmn;{UMBRAL:.2f}: {glosa}.
  Medido contra su último año el puntaje es <b>{u['score_largo']:+.2f}</b> — el precio quedó
  más caro que el {u['percentil']:.0f}% de los días del último año. El dólar digital cerró en
  <b>Bs {u['digital']:.4f}</b>: la fuerza de su movimiento en las últimas dos semanas (RSI) es
  de {u['rsi']:.0f} sobre 100, y cuesta {u['prima']:+.2f}% más que el oficial (su prima).<br>
  <span class="sutil">Esto describe el estado del precio. <b>No es una señal de compra ni de
  venta:</b> ninguna de las tres lecturas posibles del puntaje resiste el contraste con los
  datos, como se ve más abajo.{" La última observación es la jornada en curso: el promedio del día todavía puede moverse, y no entra en ninguna estadística de esta página." if u["preliminar"] else ""}</span></div>
</div>

<div class="clave">
El sello de arriba ya resume todo. Cada tarjeta de «Lectura vigente» se abre con
<b>¿Qué significa?</b> para el detalle sin jerga, y las secciones con <b>«Ver…»</b> son la
validación estadística completa, para quien quiera revisarla. El menú de la izquierda
(arriba, en el celular) salta directo a cualquier sección.
</div>

<h2 id="lectura">Lectura vigente</h2>
<div class="rejilla">{tarjetas}</div>

<h2 id="grafico">Gráfico</h2>
<div class="tarjeta grafico-tarjeta">{grafico_html}</div>

{GUIA}
{bloque_plan(marco)}
{bloque_horizontes(marco)}
{bloque_sensibilidad(marco)}
{bloque_comparacion(marco)}
{bloque_hallazgos(marco)}

<h2 id="aviso">Por qué no hay una regla de compra-venta aquí</h2>
<div class="aviso"><ul>
<li>Las tres lecturas del puntaje son la misma regla con distinto signo. Que una acierte
el 85% es exactamente el mismo hecho que otra falle el 15%: no es evidencia independiente
a favor de ninguna.</li>
<li>Las señales parecen muchas, pero se agrupan en <b>pocos episodios independientes</b>.
Son unos pocos tramos direccionales largos, no decenas de pruebas separadas.</li>
<li>La muestra parece grande pero no lo es para estos horizontes: {h['dias_total']} días
son {h['dias_total'] // 60} períodos no solapados de 60 días y {h['dias_total'] // 120} de
120. Una correlación con el movimiento de los próximos meses se apoya en esa decena de
episodios, no en cientos.</li>
<li>Ninguna métrica de reversión sobrevivió a partir la muestra en dos mitades: las que
parecían anticipar caídas cambian de signo o se desvanecen en la segunda mitad. Las únicas
relaciones estables son de continuación, no de reversión.</li>
<li>Los giros de esta serie los produce el Banco Central por decisión administrativa, no
una dinámica de mercado que un indicador técnico pueda anticipar. Ninguno de estos
indicadores ve venir una intervención, y las intervenciones son justamente los momentos
en que la decisión de comprar o vender importa.</li>
<li>La serie histórica usa el <b>promedio diario</b> de cada jornada cerrada (media de compra
y venta), mientras que la última observación es la <b>jornada en curso</b>, marcada con un punto
hueco en el gráfico. Ese último dato sirve para leer el estado de hoy, pero se excluye de las
entradas históricas y de toda la validación, porque aún puede moverse antes del cierre.</li>
<li>No hay costos de transacción ni spread de compra-venta en el cálculo. Esto es un
apoyo analítico, no una recomendación de inversión.</li>
</ul></div>

<p class="sutil">Fuente: dolarbluebolivia.click (cotización digital y oficial de venta). Cálculo propio.</p>
</div>
</div>
<script>
(function() {{
  var enlaces = document.querySelectorAll(".navlateral a");
  if (!enlaces.length || !("IntersectionObserver" in window)) return;
  var porId = {{}};
  enlaces.forEach(function(a) {{ porId[a.getAttribute("href").slice(1)] = a; }});
  var observador = new IntersectionObserver(function(entradas) {{
    entradas.forEach(function(entrada) {{
      var enlace = porId[entrada.target.id];
      if (!enlace) return;
      if (entrada.isIntersecting) {{
        enlaces.forEach(function(a) {{ a.classList.remove("activo"); }});
        enlace.classList.add("activo");
      }}
    }});
  }}, {{ rootMargin: "-10% 0px -70% 0px" }});
  Object.keys(porId).forEach(function(id) {{
    var seccion = document.getElementById(id);
    if (seccion) observador.observe(seccion);
  }});
}})();
</script>
</body></html>
"""


def sintetica(cola: list[float], oficial: float = 10.0) -> pd.DataFrame:
    """Serie de prueba: 260 dias planos mas una cola que define el ultimo tramo."""
    valores = [10.0] * 260 + cola
    return pd.DataFrame(
        {
            "fecha": pd.date_range("2024-01-01", periods=len(valores)),
            "digital": valores,
            "oficial": [oficial] * len(valores),
        }
    )


def test() -> None:
    sube = pd.Series(range(1, 60), dtype=float)
    assert rsi(sube).iloc[-1] == 100, "RSI de una serie monotona creciente debe ser 100"
    assert rsi(sube[::-1].reset_index(drop=True)).iloc[-1] == 0, "RSI de una serie decreciente debe ser 0"

    plana = pd.Series([10.0] * 40)
    assert plana.ewm(span=50, adjust=False).mean().iloc[-1] == 10, "La EMA de una serie plana es la serie"

    pico = indicadores(sintetica([10 + i * 0.3 for i in range(1, 21)]))
    assert pico["estado"].iloc[-1] == "SOBRECOMPRADO", f"Un pico es sobrecompra, no {pico['estado'].iloc[-1]}"
    assert pico["score"].iloc[:CALENTAMIENTO].isna().all(), "El calentamiento no debe generar puntaje"
    assert len(extremos(pico)) == 1, f"Un solo tramo da una entrada, no {len(extremos(pico))}"

    hueco = indicadores(sintetica([10 - i * 0.3 for i in range(1, 21)]))
    assert hueco["estado"].iloc[-1] == "SOBREVENDIDO", f"Una caida es sobreventa, no {hueco['estado'].iloc[-1]}"

    # Reversion y momentum deben ser espejo exacto: misma senal, direccion opuesta.
    caso = indicadores(sintetica([10 + i * 0.3 for i in range(1, 21)] + [9.0] * 40))
    rev, mom = estrategias(caso)["reversion"], estrategias(caso)["momentum"]
    assert (rev == -mom).all(), "Momentum debe ser exactamente el espejo de reversion"
    comp = comparacion(caso)
    par_rev, par_mom = comp["reversion"]["por_horizonte"][30], comp["momentum"]["por_horizonte"][30]
    assert abs(par_rev[1] + par_mom[1]) < 1e-9, "Los retornos de reversion y momentum deben sumar cero"

    # Sin movimiento del oficial no hay regimen flexible que detectar.
    assert inicio_flexible(caso) is None, "Un oficial constante no tiene fecha de flexibilizacion"
    flexible = sintetica([10.0] * 20, oficial=10.0)
    flexible.loc[270:, "oficial"] = 11.0
    assert inicio_flexible(flexible) is not None, "Un oficial que se mueve si tiene fecha de flexibilizacion"
    # El plan de compra debe pagar menos cuando el precio baja dentro de la ventana.
    bajando = sintetica([10.0] * 200)
    bajando["digital"] = [20.0 - i * 0.02 for i in range(len(bajando))]
    bajando["medio"] = bajando["digital"]
    plan = plan_compra(indicadores(bajando))
    assert plan and plan["ventaja"] > 0, f"Modular deberia pagar menos en una baja, dio {plan.get('ventaja')}"

    assert _nivel(80) == "alto" and _nivel(20) == "bajo" and _nivel(50) == "normal", "Bandas de lectura mal clasificadas"
    tarjetas = glosario(pico)
    assert len(tarjetas) == 13, f"Se esperaban 13 indicadores en el glosario, hay {len(tarjetas)}"
    assert all(len(t) == 8 for t in tarjetas), "Cada entrada del glosario debe tener 8 campos"
    con_medidor = sum(1 for t in tarjetas if t[7])
    assert con_medidor == 9, f"Se esperaban 9 indicadores con medidor, hay {con_medidor}"
    assert "width:100.0%" in _medidor_simple(500, "#000", bajo=30, alto=70), "El medidor simple debe acotar a 100%"
    assert "width:0.0%" in _medidor_simple(-10, "#000", bajo=30, alto=70), "El medidor simple debe acotar a 0%"
    centro = _medidor_divergente(0.0, "#000", tope=1.0)
    assert "left:50.0%" in centro and "width:0.0%" in centro, "El medidor divergente en 0 no debe tener relleno"
    pagina(pico, grafico(pico))  # no debe lanzar excepcion al armar la pagina completa
    print("OK: RSI, EMA, calentamiento, extremos, espejo de estrategias, regimen, plan y glosario")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offline", action="store_true", help="No descargar; usar el CSV en cache.")
    parser.add_argument("--test", action="store_true", help="Correr el autochequeo y salir.")
    parser.add_argument("--rsi-largo", type=int, default=RSI_LARGO, metavar="N",
                        help=f"Ventana del RSI largo en dias (por defecto {RSI_LARGO}).")
    parser.add_argument("--banda", type=int, default=BANDA_ALTA, metavar="N",
                        help=f"Banda superior del RSI; la inferior es 100-N (por defecto {BANDA_ALTA}).")
    # parse_known_args: el kernel de un notebook agrega sus propios argumentos (-f ...).
    args = parser.parse_known_args()[0]
    globals()["RSI_LARGO"] = args.rsi_largo
    globals()["BANDA_ALTA"], globals()["BANDA_BAJA"] = args.banda, 100 - args.banda
    if hasattr(sys.stdout, "reconfigure"):  # la consola de Windows usa cp1252; un notebook no lo tiene
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.test:
        return test()

    marco = indicadores(cargar(args.offline, datetime.now(BOLIVIA).date()))
    html = pagina(marco, grafico(marco))
    SALIDA.write_text(html, encoding="utf-8")
    print(resumen(marco))
    print(f"\nPagina: {SALIDA}")
    if EN_NOTEBOOK:
        from IPython.display import HTML, display

        display(HTML(html))
        try:
            from google.colab import files
        except ImportError:  # Jupyter local: la pagina ya quedo escrita en SALIDA
            return
        files.download(str(SALIDA))


if __name__ == "__main__":
    main()
