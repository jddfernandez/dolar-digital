"""Dólar digital en Bolivia: si hoy conviene vender, comprar o esperar.

Descarga la cotización, calcula los indicadores, mide qué pasó después de cada
tendencia, valida la regla de tramos y arma la página. Este módulo es la única
fuente de números: la página solo dibuja lo que sale de exportar().

    python tc_digital_senales.py            # descarga, valida y genera publico/
    python tc_digital_senales.py --offline  # reusa el CSV en cache
    python tc_digital_senales.py --test     # autochequeo
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from datetime import date, datetime, timedelta, timezone
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parent
# Bolivia es UTC-4 todo el año. El "día en curso" tiene que ser el boliviano
# aunque el script corra en un servidor en UTC.
BOLIVIA = timezone(timedelta(hours=-4))
CACHE = BASE / "tc_digital.csv"
SITIO = BASE / "sitio"
PUBLICO = BASE / "publico"
API = "https://api.dolarbluebolivia.click/v1/chart/export"
INICIO = date(2024, 7, 1)

# Chequeos de la descarga: un salto diario o un hueco mayores que esto son un
# error de la fuente, no un dato. El mayor salto real de la serie es 9,3%.
SALTO_MAXIMO = 0.25
HUECO_MAXIMO = 7

# --- Regla de tramos: seguir la tendencia -------------------------------------
# Tendencia = distancia del precio a su EMA de 50 días, en una escala de -1 a +1
# que se satura a los 2% de distancia. El peso de cada tramo va de 0,5x a 1,5x.
# Ninguno de estos valores se optimizó: son los primeros que se probaron, y la
# regla resiste con EMA de 20 a 100 días y con escalas de 1% a 5%.
MEDIA_TENDENCIA = 50
ESCALA_TENDENCIA = 0.02
AMPLITUD = 0.5
UMBRAL_TENDENCIA = 0.5
# Plan de referencia y combinaciones en las que se comprueba la regla.
TRAMOS, PASO = 6, 30
GRILLA_TRAMOS, GRILLA_PASOS = (3, 4, 6), (7, 15, 30)
# Plazos a los que se mira qué pasó con el precio después de cada tendencia. El
# último es el que la página cita en su respuesta.
PLAZOS_DESPUES = (7, 15, 30)
# Variantes con las que se contrasta la regla: otras medias para la tendencia y
# la regla por percentil (caro en su historia -> vender más) a varias ventanas.
MEDIAS_CONTRASTE = (20, 50, 100)
VENTANAS_CONTRASTE = (90, 180, 252, 365, 500)

# --- Indicadores descriptivos -------------------------------------------------
# Umbral del puntaje compuesto: |score| >= UMBRAL marca un extremo.
UMBRAL = 0.60
# Días iniciales sin puntaje ni validación: las medias largas arrancan en el
# primer precio y ese tramo no es comparable con el resto de la serie.
CALENTAMIENTO = 200
# Horizontes con los que se evalúa si una lectura anticipó el movimiento.
HORIZONTES = (5, 10, 20, 30, 60, 90)
HORIZONTE = 30
# Días mínimos entre dos señales de una misma lectura, para no contar como
# independientes varios disparos de un mismo episodio.
ENFRIAMIENTO = 10
VENTANA = 20
RSI_CORTO, RSI_LARGO = 14, 60
# La fuente publica los siete días de la semana: un año son 365 observaciones.
VENTANA_LARGA = 365
BANDA_ALTA, BANDA_BAJA = 70, 30
VENTANAS_RSI = (14, 30, 60, 180, 365)
BANDAS_RSI = (70, 75, 80, 85)

MESES = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()


def fecha_larga(momento) -> str:
    return f"{momento.day} de {MESES[momento.month - 1]} de {momento.year}"


# --- Datos --------------------------------------------------------------------


def descargar(corte: date) -> bytes:
    query = urlencode({"from": INICIO.isoformat(), "to": corte.isoformat(), "format": "csv", "bucket": "1d"})
    peticion = Request(f"{API}?{query}", headers={"User-Agent": "TC-Digital-Senales/2.0"})
    with urlopen(peticion, timeout=120) as respuesta:
        return respuesta.read()


def leer(crudo: bytes, corte: date) -> pd.DataFrame:
    tabla = pd.read_csv(BytesIO(crudo))
    marco = pd.DataFrame(
        {
            "fecha": pd.to_datetime(tabla["datetime"]),
            "digital": pd.to_numeric(tabla["blue_sell"], errors="coerce"),
            "compra": pd.to_numeric(tabla["blue_buy"], errors="coerce"),
            "oficial": pd.to_numeric(tabla["official_sell"], errors="coerce"),
        }
    ).dropna(subset=["fecha", "digital"])
    marco = marco.loc[marco["fecha"].dt.date <= corte].sort_values("fecha").reset_index(drop=True)
    validar(marco)
    # Los indicadores se calculan sobre el valor promedio del día. Quien compra
    # dólares paga "digital" (venta); quien los vende cobra "compra".
    marco["compra"] = marco["compra"].fillna(marco["digital"])
    # Hasta el 29 de abril de 2026 la fuente traía las dos columnas al revés: de
    # un día para otro cambió el signo de la brecha, con el mismo tamaño. Nadie
    # vende más barato de lo que compra, así que el mayor es siempre el de venta.
    marco["digital"], marco["compra"] = marco[["digital", "compra"]].max(axis=1), marco[["digital", "compra"]].min(axis=1)
    marco["medio"] = marco[["digital", "compra"]].mean(axis=1)
    # El día en curso es parcial: vale como último dato, no como observación
    # cerrada, y se excluye de toda estadística.
    marco["preliminar"] = marco["fecha"].dt.date == datetime.now(BOLIVIA).date()
    return marco


def validar(marco: pd.DataFrame) -> None:
    """Rechaza una descarga que no se puede publicar."""
    if marco.empty:
        raise ValueError("La fuente no devolvió observaciones utilizables")
    if marco["fecha"].duplicated().any():
        raise ValueError("La fuente contiene fechas duplicadas")
    if (marco["digital"] <= 0).any():
        raise ValueError("La fuente contiene precios no positivos")
    hueco = marco["fecha"].diff().dt.days.max()
    if hueco > HUECO_MAXIMO:
        raise ValueError(f"La serie tiene un hueco de {hueco:.0f} días")
    salto = marco["digital"].pct_change().abs().max()
    if salto > SALTO_MAXIMO:
        raise ValueError(f"La serie tiene un salto diario de {salto:.0%}: parece un error de la fuente")


def cargar(offline: bool, corte: date) -> pd.DataFrame:
    if offline:
        if not CACHE.exists():
            raise FileNotFoundError(f"No existe {CACHE}. Ejecute sin --offline.")
        return leer(CACHE.read_bytes(), corte)
    crudo = descargar(corte)
    marco = leer(crudo, corte)
    # La descarga solo reemplaza al cache si es válida y no perdió historia.
    if CACHE.exists():
        previo = pd.to_datetime(pd.read_csv(CACHE, usecols=["datetime"])["datetime"])
        if marco["fecha"].iloc[0] > previo.min() or marco["fecha"].iloc[-1] < previo.max():
            raise ValueError("La descarga trae menos historia que el cache: no se reemplaza")
    CACHE.write_bytes(crudo)
    return marco


# --- Indicadores --------------------------------------------------------------


def rsi(precio: pd.Series, n: int = 14) -> pd.Series:
    """RSI de Wilder: media exponencial con alpha = 1/n sobre ganancias y pérdidas."""
    cambio = precio.diff()
    ganancia = cambio.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    perdida = (-cambio.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    # perdida=0 -> rs=inf -> RSI 100; serie plana -> 0/0 = NaN -> RSI neutro 50.
    return (100 - 100 / (1 + ganancia / perdida)).fillna(50)


def inicio_flexible(marco: pd.DataFrame) -> pd.Timestamp | None:
    """Primer día en que el tipo de cambio oficial deja de estar fijo."""
    movimientos = marco.loc[marco["oficial"].diff().abs() > 0.001, "fecha"]
    return movimientos.iloc[0] if len(movimientos) else None


def tendencia(precio: pd.Series, media: int = MEDIA_TENDENCIA) -> pd.Series:
    """Distancia del precio a su EMA, de -1 (viene bajando) a +1 (viene subiendo)."""
    return ((precio / precio.ewm(span=media, adjust=False).mean() - 1) / ESCALA_TENDENCIA).clip(-1, 1)


def estados(serie: pd.Series) -> np.ndarray:
    """Clasifica cada valor de la tendencia: alcista, bajista o lateral."""
    return np.where(serie >= UMBRAL_TENDENCIA, "alcista", np.where(serie <= -UMBRAL_TENDENCIA, "bajista", "lateral"))


def indicadores(marco: pd.DataFrame) -> pd.DataFrame:
    for columna, defecto in (("preliminar", False), ("compra", marco["digital"]), ("medio", marco["digital"])):
        if columna not in marco:
            marco[columna] = defecto
    precio, medio = marco["digital"], marco["medio"]
    for tramo in (50, 100, 200):
        marco[f"ema{tramo}"] = precio.ewm(span=tramo, adjust=False).mean()

    # Tendencia y peso del tramo: el corazón del consejo. Si el dólar viene
    # subiendo, quien compra agranda el tramo y quien vende lo achica.
    marco["distancia"] = (precio / marco[f"ema{MEDIA_TENDENCIA}"] - 1) * 100
    marco["tendencia"] = tendencia(precio)
    marco["peso_compra"] = 1 + AMPLITUD * marco["tendencia"]
    marco["peso_venta"] = 1 - AMPLITUD * marco["tendencia"]

    marco["rsi"] = rsi(medio, RSI_CORTO)
    marco["rsi_largo"] = rsi(medio, RSI_LARGO)

    # Dónde está el precio dentro de su propio último año. Es contexto, no consejo.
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

    # Estiramiento: cuánto se aleja el precio de su EMA200, en desvíos históricos.
    estiramiento = precio / marco["ema200"] - 1
    marco["estiramiento"] = estiramiento * 100
    marco["z_estiramiento"] = (estiramiento - estiramiento.expanding(60).mean()) / estiramiento.expanding(60).std()

    # Prima sobre el oficial, solo desde que el oficial flota: mientras estuvo
    # fijo era el precio dividido por una constante.
    flexible = inicio_flexible(marco)
    marco["prima"] = (precio / marco["oficial"] - 1) * 100
    if flexible is not None:
        marco["prima"] = marco["prima"].where(marco["fecha"] >= flexible)

    # Volatilidad realizada 20d anualizada (la serie tiene 365 días por año).
    marco["vol"] = precio.pct_change().rolling(20).std() * (365**0.5) * 100

    # Puntaje compuesto en [-1, 1]: positivo = sobrecompra, negativo = sobreventa.
    componentes = pd.DataFrame(
        {
            "rsi": ((marco["rsi"] - 50) / 30).clip(-1, 1),
            "bollinger": ((marco["pct_b"] - 0.5) * 2).clip(-1, 1),
            "estiramiento": (marco["z_estiramiento"] / 2).clip(-1, 1),
        }
    )
    marco["score"] = componentes.mean(axis=1).where(marco.index >= CALENTAMIENTO)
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
    # Solo el primer día de cada tramo es una entrada; los siguientes la repiten.
    marco["cambio"] = marco["estado"].ne(marco["estado"].shift()) & marco["estado"].notna()
    return marco


# --- La regla de tramos y su validación ----------------------------------------


def repartir(pesos) -> np.ndarray:
    """Fracción del monto que se cambia en cada tramo.

    Tramo = (saldo / tramos restantes) x peso, y el último liquida el saldo.
    Es la misma cuenta que hace la calculadora de la página.
    """
    saldo, fracciones = 1.0, []
    for k, peso in enumerate(pesos):
        restantes = len(pesos) - k
        tramo = saldo if restantes == 1 else min(saldo, saldo / restantes * peso)
        fracciones.append(tramo)
        saldo -= tramo
    return np.array(fracciones)


def precio_logrado(lado: str, precios: np.ndarray, fracciones: np.ndarray) -> float:
    """Bolivianos por dólar que resultan de la operación completa."""
    if lado == "vende":  # entrega dólares, cobra bolivianos
        return float((fracciones * precios).sum())
    return float(1 / (fracciones / precios).sum())  # entrega bolivianos, recibe dólares


def pesos_tendencia(marco: pd.DataFrame, lado: str, media: int = MEDIA_TENDENCIA) -> np.ndarray:
    """Peso de cada día según la tendencia del cierre anterior: no mira el precio del día."""
    s = tendencia(marco["digital"], media).shift(1).fillna(0)
    return (1 - AMPLITUD * s if lado == "vende" else 1 + AMPLITUD * s).to_numpy()


def pesos_percentil(marco: pd.DataFrame, lado: str, ventana: int = VENTANA_LARGA) -> np.ndarray:
    """La regla descartada: caro dentro de su historia -> comprar menos y vender más."""
    p = marco["medio"].rolling(ventana, min_periods=ventana // 2).rank(pct=True).shift(1)
    return ((0.5 + p) if lado == "vende" else (1.5 - p)).fillna(1.0).to_numpy()


def plan(
    marco: pd.DataFrame,
    lado: str,
    n: int = TRAMOS,
    paso: int = PASO,
    regla: Callable[[pd.DataFrame, str], np.ndarray] = pesos_tendencia,
) -> dict:
    """Mide la regla ejecutada de verdad contra repartir en tramos iguales.

    Cada ventana cambia el monto completo en n tramos separados por `paso` días.
    'Ventaja' es cuánto mejor fue el precio logrado: positivo siempre es a favor
    de la regla, tanto para quien compra (pagó menos) como para quien vende.
    """
    cerrado = marco.loc[~marco["preliminar"]].reset_index(drop=True)
    precio = cerrado["compra" if lado == "vende" else "digital"].to_numpy()
    pesos = regla(cerrado, lado)
    mejor = 1 if lado == "vende" else -1
    largo = (n - 1) * paso
    iguales_f = np.full(n, 1 / n)
    filas = []
    for i in range(CALENTAMIENTO, len(cerrado) - largo):
        dias = i + paso * np.arange(n)
        filas.append(
            (
                i,
                precio_logrado(lado, precio[dias], repartir(pesos[dias])),
                precio_logrado(lado, precio[dias], iguales_f),
                precio[i],
                precio[i + largo] > precio[i],
            )
        )
    if not filas:
        return {}
    t = pd.DataFrame(filas, columns=["i", "regla", "iguales", "de_una", "sube"])
    t["ventaja"] = mejor * (t["regla"] / t["iguales"] - 1) * 100
    t["reparto"] = mejor * (t["iguales"] / t["de_una"] - 1) * 100
    mitad = len(t) // 2
    grupos = (
        ("Todos los planes", t),
        ("Mientras el dólar subía", t[t["sube"]]),
        ("Mientras el dólar bajaba", t[~t["sube"]]),
        ("Primera mitad de la historia", t.iloc[:mitad]),
        ("Segunda mitad de la historia", t.iloc[mitad:]),
    )
    periodo = cerrado["fecha"].iloc[t["i"]].dt.to_period("Q")
    por_trimestre = t["ventaja"].groupby(periodo.to_numpy()).mean()
    peor = (lambda s: float(s.min())) if lado == "vende" else (lambda s: float(s.max()))
    return {
        "lado": lado,
        "tramos": n,
        "paso": paso,
        "ventanas": len(t),
        "ventaja": float(t["ventaja"].mean()),
        "a_favor": float((t["ventaja"] > 0).mean()),
        # Cuánto se pierde cuando se pierde: la otra mitad de "ganó en 3 de cada 4".
        "cuando_pierde": float(t.loc[t["ventaja"] < 0, "ventaja"].mean()) if (t["ventaja"] < 0).any() else 0.0,
        "peor_caso": float(t["ventaja"].min()),
        "particiones": [
            {"nombre": nombre, "ventaja": float(g["ventaja"].mean()), "a_favor": float((g["ventaja"] > 0).mean()), "n": len(g)}
            for nombre, g in grupos
            if len(g)
        ],
        "trimestres": [{"trimestre": f"{q.year} T{q.quarter}", "ventaja": float(v)} for q, v in por_trimestre.items()],
        "reparto": {"ventaja": float(t["reparto"].mean()), "a_favor": float((t["reparto"] > 0).mean())},
        "peor": {c: peor(t[c]) for c in ("de_una", "iguales", "regla")},
        "dispersion": {c: float(t[c].std()) for c in ("de_una", "iguales", "regla")},
        "inicios": {c: t[c].tolist() for c in ("i", "regla", "iguales", "de_una")},
    }


def _sintesis(marco: pd.DataFrame, **argumentos) -> dict:
    """Los dos lados de un plan resumidos en lo que importa para compararlos."""
    fila = {}
    for lado in ("vende", "compra"):
        d = plan(marco, lado, **argumentos)
        if d:  # una serie demasiado corta no da ventanas
            fila[lado] = {
                "ventaja": d["ventaja"],
                "a_favor": d["a_favor"],
                "peor_particion": min(p["ventaja"] for p in d["particiones"]),
                "trimestres_a_favor": sum(q["ventaja"] > 0 for q in d["trimestres"]),
                "trimestres": len(d["trimestres"]),
            }
    return fila


def robustez(marco: pd.DataFrame) -> list[dict]:
    """La regla en cada combinación de cantidad de tramos y espaciado."""
    return [
        {"tramos": n, "paso": paso, **_sintesis(marco, n=n, paso=paso)}
        for paso in GRILLA_PASOS
        for n in GRILLA_TRAMOS
    ]


def contraste(marco: pd.DataFrame) -> list[dict]:
    """La misma prueba cambiando el parámetro de cada regla.

    Una regla sirve si no cambia de signo al mover su parámetro. La de tendencia
    no cambia; la de percentil pasa de perder a ganar según la ventana.
    """
    variantes = [("tendencia", media, partial(pesos_tendencia, media=media)) for media in MEDIAS_CONTRASTE]
    variantes += [("percentil", ventana, partial(pesos_percentil, ventana=ventana)) for ventana in VENTANAS_CONTRASTE]
    return [{"regla": nombre, "parametro": valor, **_sintesis(marco, regla=regla)} for nombre, valor, regla in variantes]


def despues(marco: pd.DataFrame, lado: str) -> dict:
    """Qué pasó con el precio después de los días de cada tendencia: la evidencia de «cambiar hoy o esperar».

    Compara cambiar hoy contra cambiar dentro de 7, 15 o 30 días. La tendencia es
    la del cierre anterior y se opera al precio del día, como en plan(). Quien
    vende mira el precio al que le pagan; quien compra, el que paga.
    """
    precio = marco["compra" if lado == "vende" else "digital"].to_numpy()
    estado = estados(marco["tendencia"].shift(1))
    n, mitad = len(marco), (CALENTAMIENTO + len(marco)) // 2
    racha = (pd.Series(estado) != pd.Series(estado).shift()).cumsum().to_numpy()
    por_estado = {}

    def media(valores: np.ndarray) -> float | None:
        return float(valores.mean()) if len(valores) else None

    for nombre in ("alcista", "lateral", "bajista"):
        filas = []
        for dias in PLAZOS_DESPUES:
            i = np.arange(CALENTAMIENTO, n - dias)
            i = i[estado[i] == nombre]
            if not len(i):
                continue
            cambio = (precio[i + dias] / precio[i] - 1) * 100
            filas.append({
                "dias": dias, "n": len(i), "media": media(cambio), "mediana": float(np.median(cambio)),
                "sube": float((cambio > 0).mean()), "si_sube": media(cambio[cambio > 0]), "si_baja": media(cambio[cambio < 0]),
                "mitades": [media(cambio[i < mitad]), media(cambio[i >= mitad])],
                "minimo": float(cambio.min()), "maximo": float(cambio.max()),
                "sube_reciente": media(cambio[i >= mitad] > 0),
                # Los días seguidos se parecen entre sí: lo que cuenta es de cuántas rachas sale el 90% de ellos.
                "rachas": int((pd.Series(racha[i]).value_counts(normalize=True).cumsum() < 0.9).sum()) + 1,
            })
        por_estado[nombre] = filas
    return {"plazo": PLAZOS_DESPUES[-1], "reciente_desde": marco["fecha"].iloc[mitad], "por_estado": por_estado}


def respuestas_vigentes(evidencia: dict) -> dict:
    """Las respuestas que los datos todavía respaldan.

    La página se actualiza sola: una señal que no acierta la mayoría de las
    veces, en toda la historia o en su mitad más reciente, se retira y la
    respuesta pasa a «sin señal clara» hasta que vuelva a acertar.
    """
    vigentes = {}
    for lado, textos in RESPUESTAS.items():
        vigentes[lado] = dict(textos)
        for estado, texto in textos.items():
            filas = evidencia[lado]["por_estado"][estado]
            if texto["accion"] == "igual" or not filas:
                continue
            gana_si_sube = (lado == "vende") == (texto["accion"] == "esperar")
            subidas = [filas[-1][c] for c in ("sube", "sube_reciente") if filas[-1][c] is not None]
            if min(s if gana_si_sube else 1 - s for s in subidas) <= 0.5:
                vigentes[lado][estado] = {**textos["lateral"], "razon": RAZON_RETIRADA[lado], "retirada": True}
    return vigentes


def tamano(peso: float) -> str:
    return "chico" if peso <= 1 - AMPLITUD * UMBRAL_TENDENCIA else "grande" if peso >= 1 + AMPLITUD * UMBRAL_TENDENCIA else "normal"


def veredicto(marco: pd.DataFrame, respuestas: dict | None = None) -> dict:
    """Qué conviene hoy a quien tiene dólares y a quien tiene bolivianos: cambiar ahora, esperar o da lo mismo."""
    u = marco.iloc[-1]
    todos = estados(marco["tendencia"])
    estado = str(todos[-1])
    racha = int((todos[::-1] == estado).argmin()) or len(todos)
    lejos = f"{abs(u['distancia']):.1f}%".replace(".", ",")
    resultado = {"tendencia": float(u["tendencia"]), "estado": estado, "racha_dias": racha, "contexto": CONTEXTOS[estado].replace("{lejos}", lejos)}
    for lado, columna in (("vende", "peso_venta"), ("compra", "peso_compra")):
        peso = float(u[columna])
        resultado[lado] = {**(respuestas or RESPUESTAS)[lado][estado], "peso": peso, "tamano": tamano(peso)}
    return resultado


# Los textos del veredicto viven aquí y viajan con los datos: la página los usa
# también para decir qué habría aconsejado cualquier día pasado.
CONTEXTOS = {
    "alcista": "El dólar viene subiendo: está {lejos} por encima de su precio típico de las últimas semanas.",
    "bajista": "El dólar viene bajando: está {lejos} por debajo de su precio típico de las últimas semanas.",
    "lateral": "El dólar no muestra una tendencia clara: está a {lejos} de su precio típico de las últimas semanas.",
}


# Cuando una señal se retira porque viene fallando.
RAZON_RETIRADA = {
    "vende": "Antes eso servía de señal, pero últimamente falló más de lo que acertó. Si necesitas los bolivianos, vende; si no, no hay apuro.",
    "compra": "Antes eso servía de señal, pero últimamente falló más de lo que acertó. Si necesitas los dólares, compra; si no, no hay apuro.",
}


def _respuesta(accion: str, lineas: tuple[str, str], pasado: str, razon: str) -> dict:
    return {"accion": accion, "lineas": list(lineas), "pasado": pasado, "razon": razon}


# La respuesta directa, por perfil y por tendencia. «lineas» es el titular en dos
# renglones; «pasado», la señal tal como se nombra al mirar otro día.
RESPUESTAS = {
    "vende": {
        "alcista": _respuesta("esperar", ("Si puedes,", "espera para vender"), "señal: esperar para vender",
                              "Mientras siga subiendo, quien espera para vender cobra más. Nadie sabe cuánto va a durar."),
        "lateral": _respuesta("igual", ("Sin señal clara:", "vende cuando lo necesites"), "sin señal clara",
                              "El precio no muestra un rumbo. Si necesitas los bolivianos, vende; si no, no hay apuro."),
        "bajista": _respuesta("ahora", ("Si vas a vender,", "mejor ahora"), "señal: vender cuanto antes",
                              "Mientras siga bajando, quien espera para vender cobra menos. Nadie sabe cuánto va a durar."),
    },
    "compra": {
        "alcista": _respuesta("ahora", ("Si vas a comprar,", "mejor ahora"), "señal: comprar cuanto antes",
                              "Mientras siga subiendo, quien espera para comprar paga más. Nadie sabe cuánto va a durar."),
        "lateral": _respuesta("igual", ("Sin señal clara:", "compra cuando lo necesites"), "sin señal clara",
                              "El precio no muestra un rumbo. Si necesitas los dólares, compra; si no, no hay apuro."),
        "bajista": _respuesta("esperar", ("Si puedes,", "espera para comprar"), "señal: esperar para comprar",
                              "Mientras siga bajando, quien espera para comprar paga menos. Nadie sabe cuánto va a durar."),
    },
}


# --- Lecturas clásicas del puntaje (para mostrar por qué no se usan) ------------


def extremos(marco: pd.DataFrame) -> pd.DataFrame:
    """Días cerrados en que el puntaje entra en sobrecompra o sobreventa."""
    return marco.loc[
        marco["cambio"] & marco["estado"].isin(["SOBRECOMPRADO", "SOBREVENDIDO"]) & ~marco["preliminar"]
    ]


def espaciar(candidatas: pd.Series) -> list[int]:
    """Posiciones de las señales dejando al menos ENFRIAMIENTO días entre ellas."""
    elegidas: list[int] = []
    for posicion in candidatas.to_numpy().nonzero()[0]:
        if not elegidas or posicion - elegidas[-1] >= ENFRIAMIENTO:
            elegidas.append(int(posicion))
    return elegidas


def estrategias(marco: pd.DataFrame, columna: str = "score") -> dict[str, pd.Series]:
    """Tres lecturas del mismo puntaje. +1 = comprar dólares, -1 = vender, 0 = nada."""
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
    """Una fila por señal, con el retorno a favor de la señal en cada horizonte."""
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
        }
    return resultado


def sensibilidad(marco: pd.DataFrame) -> list[dict]:
    """Cuántas veces señala el RSI y con qué acierto, según ventana y bandas."""
    medio, venta = marco["medio"], marco["digital"]
    futuro = (venta.shift(-HORIZONTE) / venta - 1) * 100
    resultado = []
    for ventana in VENTANAS_RSI:
        serie = rsi(medio, ventana)
        valido = serie.iloc[CALENTAMIENTO:]
        fila = {"ventana": ventana, "rango": (float(valido.min()), float(valido.max())), "bandas": {}}
        for alta in BANDAS_RSI:
            direccion = pd.Series(0, index=marco.index)
            direccion[serie >= alta] = -1  # reversión: RSI alto vende
            direccion[serie <= 100 - alta] = 1
            direccion.iloc[:CALENTAMIENTO] = 0
            direccion[marco["preliminar"]] = 0
            posiciones = espaciar(direccion != 0)
            retornos = futuro.iloc[posiciones].to_numpy() * direccion.iloc[posiciones].to_numpy()
            retornos = retornos[~np.isnan(retornos)]
            fila["bandas"][alta] = {
                "cruces": len(posiciones),
                "acierto": float((retornos > 0).mean()) if len(retornos) else None,
                "evaluadas": len(retornos),
            }
        resultado.append(fila)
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
        "autocorr": float(marco["digital"].pct_change().autocorr(1)),
        # Adelanto: el digital de hoy contra el oficial de mañana, y al revés.
        "digital_lidera": float(rd.corr(ro.shift(-1))) if len(nuevo) > 10 else None,
        "oficial_lidera": float(rd.corr(ro.shift(1))) if len(nuevo) > 10 else None,
        "error_std": float(len(nuevo) ** -0.5) if len(nuevo) else None,
        "prima_media": float(nuevo["prima"].mean()) if len(nuevo) else None,
        "prima_desvio": float(nuevo["prima"].std()) if len(nuevo) else None,
        # Señales de subida o de bajada de 20 días o más: la evidencia realmente
        # independiente detrás de la regla de tendencia.
        "rachas_largas": _rachas_largas(marco),
        **persistencia(marco),
    }


def _rachas_largas(marco: pd.DataFrame, minimo: int = 20) -> dict[str, int]:
    estado = pd.Series(estados(marco["tendencia"])).iloc[CALENTAMIENTO:]
    rachas = estado.groupby((estado != estado.shift()).cumsum()).agg(["first", "size"])
    return {e: int(((rachas["first"] == e) & (rachas["size"] >= minimo)).sum()) for e in ("alcista", "bajista")}


def persistencia(marco: pd.DataFrame) -> dict:
    """Cuánto dura una dirección: la razón de fondo por la que seguir la tendencia funciona aquí."""
    cerrado = marco.loc[~marco["preliminar"]]
    cambio = cerrado["digital"].diff()
    hoy, manana = cambio.iloc[1:-1].to_numpy(), cambio.iloc[2:].to_numpy()
    sube, baja = hoy > 0, hoy < 0
    estado = pd.Series(estados(cerrado["tendencia"])).iloc[CALENTAMIENTO:]
    rachas = estado.groupby((estado != estado.shift()).cumsum()).agg(["first", "size"])
    duracion = {
        e: {"cantidad": int((rachas["first"] == e).sum()), "mediana": float(rachas.loc[rachas["first"] == e, "size"].median())}
        for e in ("alcista", "lateral", "bajista")
        if (rachas["first"] == e).any()
    }
    # La racha en curso no cuenta: todavía no se sabe cuánto va a durar.
    senales = rachas.iloc[:-1].loc[lambda r: r["first"] != "lateral", "size"]
    return {
        "cambios": max(len(rachas) - 1, 0),
        "dias_senal": len(estado),
        "senales": len(senales),
        "senales_semana": int((senales >= 7).sum()),
        "repite_subida": float((manana[sube] > 0).mean()) if sube.any() else None,
        "repite_bajada": float((manana[baja] < 0).mean()) if baja.any() else None,
        "rachas": duracion,
        "dias_por_estado": {e: float((estado == e).mean()) for e in ("alcista", "lateral", "bajista")} if len(estado) else {},
    }


# --- Glosario: una entrada por indicador ---------------------------------------


def _nivel(valor: float, alto: float = BANDA_ALTA, bajo: float = BANDA_BAJA) -> str:
    """Traduce un valor en escala 0-100 a 'alto' / 'bajo' / 'normal' según las bandas de lectura."""
    if valor >= alto:
        return "alto"
    if valor <= bajo:
        return "bajo"
    return "normal"


def _simple(pos: float, bajo: float = BANDA_BAJA, alto: float = BANDA_ALTA) -> dict:
    """Medidor 0-100 con marcas en las bandas de lectura."""
    return {"tipo": "simple", "pos": max(0.0, min(100.0, float(pos))), "bajo": bajo, "alto": alto}


def _divergente(valor: float, tope: float) -> dict:
    """Medidor centrado en cero, acotado a +-tope y expresado de -1 a +1."""
    return {"tipo": "divergente", "pos": max(-1.0, min(1.0, float(valor) / tope))}


def glosario(marco: pd.DataFrame) -> list[dict]:
    """Qué es cada indicador, cómo se lee y qué dice hoy. 'nivel' es alto / bajo / normal."""
    u = marco.iloc[-1]
    h = hallazgos(marco)
    frase = {"alto": "caro", "bajo": "barato", "normal": "en un nivel normal"}
    n_rsi, n_rsi_largo, n_pct = _nivel(u["rsi"]), _nivel(u["rsi_largo"]), _nivel(u["percentil"])
    estado_tendencia = veredicto(marco)["estado"]

    if u["ema50"] > u["ema100"] > u["ema200"]:
        orden = "alcista: la EMA50 está arriba, la EMA100 en medio y la EMA200 abajo"
    elif u["ema50"] < u["ema100"] < u["ema200"]:
        orden = "bajista: el orden de las tres medias está invertido"
    else:
        orden = "mixta: las tres medias no están ordenadas, zona de transición"

    if n_rsi == n_rsi_largo:
        comparacion_rsi = "Coincide con el RSI de 14 días: el movimiento no es solo de los últimos días."
    else:
        comparacion_rsi = (
            f"Discrepa del RSI de 14 días ({u['rsi']:.0f}): el movimiento reciente es puntual y todavía "
            "no se instaló como tendencia de mediano plazo."
        )

    if u["pct_b"] >= 1:
        nivel_bb, lectura_bb = "alto", "el precio rompió la banda superior: está más caro que su rango normal de las últimas semanas."
    elif u["pct_b"] <= 0:
        nivel_bb, lectura_bb = "bajo", "el precio rompió la banda inferior: está más barato que su rango normal reciente."
    elif u["pct_b"] > 0.7:
        nivel_bb, lectura_bb = "alto", "el precio está cerca del techo de su rango normal reciente."
    elif u["pct_b"] < 0.3:
        nivel_bb, lectura_bb = "bajo", "el precio está cerca del piso de su rango normal reciente."
    else:
        nivel_bb, lectura_bb = "normal", "el precio está dentro de su rango normal reciente, lejos de los extremos."

    comparable = h["flexible"] is not None and u["fecha"] >= h["flexible"]
    if not comparable:
        nivel_prima = "normal"
        lectura_prima = (
            "Todavía no es comparable: mientras el oficial estuvo fijo, la prima era el mismo precio "
            "digital dividido por una constante."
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
            f"{h['prima_media']:+.1f}% y casi siempre estuvo entre {h['prima_media'] - h['prima_desvio']:+.1f}% y "
            f"{h['prima_media'] + h['prima_desvio']:+.1f}%, así que la lectura de hoy está {posicion}."
        )

    nivel_z = "alto" if u["z_anual"] >= 1 else "bajo" if u["z_anual"] <= -1 else "normal"
    nivel_est = "alto" if u["z_estiramiento"] >= 1 else "bajo" if u["z_estiramiento"] <= -1 else "normal"
    nota_est = {
        "normal": "una distancia dentro de lo habitual para esta serie.",
        "alto": "una distancia inusualmente grande por encima de su tendencia de fondo.",
        "bajo": "una distancia inusualmente grande por debajo de su tendencia de fondo.",
    }[nivel_est]
    nivel_score = {"SOBRECOMPRADO": "alto", "SOBREVENDIDO": "bajo", "NEUTRAL": "normal"}.get(str(u["estado"]), "normal")
    nivel_tendencia = {"alcista": "alto", "bajista": "bajo", "lateral": "normal"}[estado_tendencia]
    no_predice = (
        " En la validación, que este indicador marque un extremo no anticipó de forma confiable hacia "
        "dónde iba a seguir el precio."
    )

    def entrada(id_, nombre, valor, pista, que_es, como_se_lee, hoy, nivel="normal", medidor=None):
        # Los números se escriben con coma decimal, como se leen en Bolivia.
        coma = lambda texto: re.sub(r"(?<=\d)\.(?=\d)", ",", texto)
        return {"id": id_, "nombre": nombre, "valor": coma(valor), "pista": coma(pista), "que_es": coma(que_es),
                "como_se_lee": coma(como_se_lee), "hoy": coma(hoy), "nivel": nivel, "medidor": medidor}

    return [
        entrada(
            "tendencia", f"Tendencia: distancia al promedio de {MEDIA_TENDENCIA} días", f"{u['distancia']:+.1f}%",
            "es lo único que mueve el consejo de la página",
            f"Cuánto se alejó el precio de su promedio de los últimos {MEDIA_TENDENCIA} días, que da más peso "
            "a los días recientes. Dice si el dólar viene subiendo o bajando.",
            f"Por encima de +{ESCALA_TENDENCIA * UMBRAL_TENDENCIA:.0%} el dólar viene subiendo; por debajo de "
            f"-{ESCALA_TENDENCIA * UMBRAL_TENDENCIA:.0%}, bajando; entre medio, sin tendencia clara. Es el único "
            "indicador de esta página que mejoró el precio logrado en la validación.",
            f"Hoy el precio está {u['distancia']:+.1f}% respecto a esa media: tendencia {estado_tendencia}.",
            nivel_tendencia, _divergente(u["tendencia"], 1.0),
        ),
        entrada(
            "precio", "Tipo de cambio digital", f"Bs {u['digital']:.2f}", f"para comprar; vender paga Bs {u['compra']:.2f}",
            "El precio del dólar en el mercado digital boliviano: lo que paga quien compra dólares fuera del "
            "circuito oficial. Todos los demás indicadores se calculan a partir de esta serie.",
            "Es un precio en bolivianos por dólar: sube si el dólar se encarece y baja si se abarata.",
            f"Hoy comprar un dólar cuesta Bs {u['digital']:.4f} y venderlo paga Bs {u['compra']:.4f}; "
            f"el oficial está en Bs {u['oficial']:.2f}."
            + (" Es la jornada en curso: todavía puede moverse antes del cierre." if u["preliminar"] else ""),
        ),
        entrada(
            "prima", "Prima sobre el oficial", f"{u['prima']:+.2f}%", "cuánto más caro que el oficial",
            "Cuánto más caro está el dólar digital que el oficial, en porcentaje.",
            "Si es positiva, el digital cuesta más que el oficial; si es negativa, menos. Cuando sube, la brecha "
            "entre ambos se amplía.",
            f"Hoy es {u['prima']:+.2f}%. {lectura_prima}",
            nivel_prima,
        ),
        entrada(
            "emas", "Medias móviles EMA 50 / 100 / 200",
            f"{u['ema50']:.2f} / {u['ema100']:.2f} / {u['ema200']:.2f}", "Bs por $us",
            "Promedios del precio de los últimos 50, 100 y 200 días que dan más peso a los días recientes: "
            "suavizan el ruido diario y muestran la dirección de fondo.",
            "Precio sobre las tres medias y ordenadas de la más rápida arriba a la más lenta abajo es tendencia "
            "de fondo alcista; el orden inverso, bajista. Cuando se mezclan, el mercado está en transición.",
            f"Hoy el fondo de largo plazo es {orden}. No es la tendencia que usa el consejo, que mira solo el "
            "promedio de 50 días.",
        ),
        entrada(
            "percentil", "Posición dentro del último año", f"{u['percentil']:.0f} de 100",
            "0 = lo más barato del año, 100 = lo más caro",
            "En qué posición queda el precio de hoy comparado con todos los días del último año. Un valor de "
            "80 significa que hoy está más caro que el 80% de esos días.",
            f"Por encima de {BANDA_ALTA} el precio está caro respecto a su año; por debajo de {BANDA_BAJA}, barato. "
            "Es contexto: en esta serie, estar caro no anticipó que fuera a bajar.",
            f"Hoy es {u['percentil']:.0f}: el precio está {frase[n_pct]} comparado con su último año.",
            n_pct, _simple(u["percentil"]),
        ),
        entrada(
            "z_anual", "Distancia al promedio anual", f"{u['z_anual']:+.2f} pasos", "lejos del promedio de su año",
            "Qué tan lejos está el precio del promedio del último año, medido en 'pasos típicos' de variación "
            "(lo que en estadística se llama desviación estándar).",
            "Cerca de 0 es el precio en su promedio anual; 1 paso o más por encima, claramente caro; 1 paso o "
            "más por debajo, claramente barato.",
            f"Hoy está a {u['z_anual']:+.2f} pasos de su promedio anual: {frase[nivel_z]} respecto a su año.",
            nivel_z, _divergente(u["z_anual"], 2.0),
        ),
        entrada(
            "rsi", f"RSI {RSI_CORTO} días", f"{u['rsi']:.0f}", f"sobrecompra >{BANDA_ALTA} / sobreventa <{BANDA_BAJA}",
            "Compara cuánto subió el precio en los días que subió contra cuánto bajó en los que bajó, durante "
            "las últimas dos semanas, y lo resume de 0 a 100.",
            f"Por encima de {BANDA_ALTA} el precio subió mucho y rápido ('sobrecompra'); por debajo de "
            f"{BANDA_BAJA}, bajó mucho y rápido ('sobreventa').",
            f"Hoy es {u['rsi']:.0f}: {frase[n_rsi]} respecto a las últimas dos semanas." + no_predice,
            n_rsi, _simple(u["rsi"]),
        ),
        entrada(
            "rsi_largo", f"RSI {RSI_LARGO} días", f"{u['rsi_largo']:.0f}", f"el mismo índice, a {RSI_LARGO} días",
            f"El mismo cálculo que el RSI de {RSI_CORTO} días mirando {RSI_LARGO} días hacia atrás: reacciona "
            "más lento y filtra el ruido de corto plazo.",
            "Misma escala y mismas bandas, pero tarda más en llegar a los extremos.",
            f"Hoy es {u['rsi_largo']:.0f}: {frase[n_rsi_largo]} a {RSI_LARGO} días. {comparacion_rsi}",
            n_rsi_largo, _simple(u["rsi_largo"]),
        ),
        entrada(
            "bollinger", "Bandas de Bollinger (%B)", f"{u['pct_b']:.2f}", "0 = banda inferior, 1 = superior",
            "Una banda alrededor del precio: el promedio de 20 días más y menos dos pasos típicos de variación. "
            "El %B ubica el precio dentro de esa banda, donde 0 es el piso y 1 el techo.",
            "Cerca de 1 (o por encima) el precio está en la parte alta de su rango reciente; cerca de 0 (o por "
            "debajo), en la parte baja.",
            f"Hoy el %B es {u['pct_b']:.2f}: {lectura_bb}",
            nivel_bb, _simple(u["pct_b"] * 100),
        ),
        entrada(
            "estiramiento", "Estiramiento vs EMA200", f"{u['estiramiento']:+.1f}%", "distancia a la tendencia de fondo",
            "Qué tan lejos está el precio de su media de 200 días, y si esa distancia es grande o chica "
            "comparada con lo habitual en esta misma serie.",
            "Positivo es el precio por encima de su tendencia de fondo; negativo, por debajo. Más de un paso "
            "típico es un estiramiento marcado.",
            f"Hoy el precio está {u['estiramiento']:+.1f}% respecto a su EMA200: {nota_est}",
            nivel_est, _divergente(u["z_estiramiento"], 2.0),
        ),
        entrada(
            "vol", "Volatilidad de 20 días", f"{u['vol']:.0f}%", "anualizada",
            "Cuánto se mueve el precio día a día en las últimas semanas, expresado como si ese ritmo se "
            "mantuviera un año entero.",
            "No tiene zona buena ni mala: más alta significa que cualquier lectura de esta página puede cambiar "
            "en pocos días.",
            f"Hoy es {u['vol']:.0f}% anualizado.",
        ),
        entrada(
            "score", "Puntaje de sobrecompra (14 días)", f"{u['score']:+.2f}", f"extremo desde ±{UMBRAL:.2f}",
            "El promedio de tres medidas de corto plazo (RSI, %B y estiramiento) llevadas a una misma escala "
            "de -1 a +1.",
            f"Por encima de +{UMBRAL:.2f} las tres coinciden en que el precio subió mucho y rápido; por debajo "
            f"de -{UMBRAL:.2f}, en que bajó mucho y rápido.",
            f"Hoy es {u['score']:+.2f}." + no_predice,
            nivel_score, _divergente(u["score"], 1.0),
        ),
    ]


# --- Exportación ---------------------------------------------------------------


def _limpio(obj):
    """Convierte tipos de numpy y pandas a JSON puro; NaN e infinitos pasan a None."""
    if isinstance(obj, dict):
        return {str(k): _limpio(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, np.ndarray)):
        return [_limpio(v) for v in obj]
    if isinstance(obj, (pd.Timestamp, datetime, date)):
        return obj.isoformat()
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        return float(obj) if np.isfinite(obj) else None
    return obj


def _serie(marco: pd.DataFrame, columna: str, decimales: int) -> list:
    return [None if pd.isna(v) else round(float(v), decimales) for v in marco[columna]]


def _cambio(marco: pd.DataFrame, dias: int) -> float | None:
    precio = marco["digital"]
    return float((precio.iloc[-1] / precio.iloc[-1 - dias] - 1) * 100) if len(precio) > dias else None


def exportar(marco: pd.DataFrame) -> dict:
    """Todo lo que la página necesita, en JSON puro."""
    u = marco.iloc[-1]
    ahora = datetime.now(BOLIVIA)
    anual = marco["digital"].iloc[-VENTANA_LARGA:]
    planes = {lado: plan(marco, lado) for lado in ("vende", "compra")}
    evidencia = {lado: despues(marco, lado) for lado in ("vende", "compra")}
    respuestas = respuestas_vigentes(evidencia)
    datos = {
        "meta": {
            "generado": ahora.isoformat(timespec="minutes"),
            "corte": u["fecha"].date(),
            "corte_texto": fecha_larga(u["fecha"]),
            "preliminar": u["preliminar"],
            "observaciones": len(marco),
            "desde": marco["fecha"].iloc[0].date(),
            "fuente": "dolarbluebolivia.click",
        },
        "hoy": {
            "venta": u["digital"],
            "compra": u["compra"],
            "oficial": u["oficial"],
            "prima": u["prima"],
            "ema": u[f"ema{MEDIA_TENDENCIA}"],
            "distancia": u["distancia"],
            "percentil": u["percentil"],
            "cambio_1d": _cambio(marco, 1),
            "cambio_7d": _cambio(marco, 7),
            "cambio_30d": _cambio(marco, 30),
            # Un movimiento de más de tres veces lo habitual merece un aviso: suele ser una
            # intervención o un dato que todavía se está acomodando.
            "salto": bool(len(marco) > 61 and abs(marco["digital"].pct_change().iloc[-1])
                          > 3 * marco["digital"].pct_change().iloc[-61:-1].std()),
            "minimo_anual": anual.min(),
            "maximo_anual": anual.max(),
            # Precios a los que la respuesta cambiaría: el promedio más y menos el umbral de tendencia.
            "umbral_alza": u[f"ema{MEDIA_TENDENCIA}"] * (1 + ESCALA_TENDENCIA * UMBRAL_TENDENCIA),
            "umbral_baja": u[f"ema{MEDIA_TENDENCIA}"] * (1 - ESCALA_TENDENCIA * UMBRAL_TENDENCIA),
        },
        "veredicto": veredicto(marco, respuestas),
        "regla": {
            "media": MEDIA_TENDENCIA, "escala": ESCALA_TENDENCIA, "amplitud": AMPLITUD,
            "umbral": UMBRAL_TENDENCIA, "tramos": TRAMOS, "paso": PASO, "calentamiento": CALENTAMIENTO,
        },
        "validacion": {
            "despues": evidencia,
            "vende": planes["vende"],
            "compra": planes["compra"],
            "grilla": robustez(marco),
            "contraste": contraste(marco),
        },
        "series": {
            "fecha": [f.strftime("%Y-%m-%d") for f in marco["fecha"]],
            # Tendencia y pesos con 4 decimales: la página clasifica cada día con los mismos umbrales.
            **{c: _serie(marco, c, 4) for c in ("digital", "compra", "oficial", "ema50", "ema100", "ema200", "bb_sup",
                                                "bb_inf", "tendencia", "peso_venta", "peso_compra")},
            **{c: _serie(marco, c, 2) for c in ("distancia", "rsi", "rsi_largo", "percentil", "prima", "score", "score_largo")},
        },
        "textos": {"contextos": CONTEXTOS, "respuestas": respuestas, "originales": RESPUESTAS},
        "indicadores": glosario(marco),
        "hallazgos": hallazgos(marco),
        "lecturas": {columna: comparacion(marco, columna) for columna in ("score", "score_largo")},
        "sensibilidad": sensibilidad(marco),
        "parametros": {
            "umbral": UMBRAL, "horizontes": HORIZONTES, "horizonte": HORIZONTE, "rsi_corto": RSI_CORTO,
            "rsi_largo": RSI_LARGO, "banda_alta": BANDA_ALTA, "banda_baja": BANDA_BAJA, "bandas_rsi": BANDAS_RSI,
        },
    }
    return _limpio(datos)


def construir(datos: dict, plantilla: Path) -> str:
    """Incrusta estilo, código y datos en la plantilla: sale un único HTML autocontenido."""
    carpeta = plantilla.parent
    incrustado = json.dumps(datos, ensure_ascii=False, allow_nan=False, separators=(",", ":")).replace("</", "<\\/")
    html = plantilla.read_text(encoding="utf-8")
    for marca, archivo in (("/*__ESTILO__*/", "estilo.css"), ("/*__CODIGO__*/", "app.js")):
        if marca in html:
            html = html.replace(marca, (carpeta / archivo).read_text(encoding="utf-8"))
    # WhatsApp solo muestra la imagen si su dirección es completa. La pone el flujo que publica.
    direccion = os.environ.get("PAGINA_URL", "").rstrip("/")
    html = html.replace("__URL__", direccion + "/" if direccion else "")
    return html.replace('"__DATOS__"', incrustado)


def resumen(datos: dict) -> str:
    v, hoy, val = datos["veredicto"], datos["hoy"], datos["validacion"]
    lineas = [
        f"Corte: {datos['meta']['corte']}  ({datos['meta']['observaciones']} observaciones diarias)"
        + ("  [jornada en curso]" if datos["meta"]["preliminar"] else ""),
        f"Precio: comprar Bs {hoy['venta']:.4f} | vender Bs {hoy['compra']:.4f} | oficial Bs {hoy['oficial']:.2f}",
        f"Tendencia: {v['estado']} ({hoy['distancia']:+.2f}% sobre la EMA{datos['regla']['media']}, hace {v['racha_dias']} días)",
        "",
    ]
    for lado, quien in (("vende", "Tengo dólares   "), ("compra", "Tengo bolivianos")):
        d = val[lado]
        lineas.append(
            f"{quien}: {' '.join(v[lado]['lineas'])}  |  por tramos {v[lado]['peso']:.2f}x, {d['tramos']} cada "
            f"{d['paso']}d: {d['ventaja']:+.2f}% vs tramos iguales, {d['a_favor']:.0%} de {d['ventanas']} ventanas, "
            f"peor partición {min(p['ventaja'] for p in d['particiones']):+.2f}%"
        )
    plazo = val["despues"]["vende"]["plazo"]
    lineas += ["", f"Precio de venta {plazo} días después, según la tendencia del día:"]
    for estado, filas in val["despues"]["vende"]["por_estado"].items():
        f = next((f for f in filas if f["dias"] == plazo), None)
        if f:
            m1, m2 = (f"{m:+.1f}%" if m is not None else "s/d" for m in f["mitades"])
            lineas.append(f"  {estado:8} {f['n']:>3} días: {f['media']:+.2f}% en promedio, más caro {f['sube']:.0%} de las veces (mitades {m1} / {m2})")
    return "\n".join(lineas)


# --- Autochequeo ---------------------------------------------------------------


def sintetica(cola: list[float], oficial: float = 10.0) -> pd.DataFrame:
    """Serie de prueba: 260 días planos más una cola que define el último tramo."""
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
    assert rsi(sube).iloc[-1] == 100, "RSI de una serie monótona creciente debe ser 100"
    assert rsi(sube[::-1].reset_index(drop=True)).iloc[-1] == 0, "RSI de una serie decreciente debe ser 0"
    assert pd.Series([10.0] * 40).ewm(span=50, adjust=False).mean().iloc[-1] == 10, "La EMA de una serie plana es la serie"

    pico = indicadores(sintetica([10 + i * 0.3 for i in range(1, 21)]))
    assert pico["estado"].iloc[-1] == "SOBRECOMPRADO", f"Un pico es sobrecompra, no {pico['estado'].iloc[-1]}"
    assert pico["score"].iloc[:CALENTAMIENTO].isna().all(), "El calentamiento no debe generar puntaje"
    assert len(extremos(pico)) == 1, f"Un solo tramo da una entrada, no {len(extremos(pico))}"
    hueco = indicadores(sintetica([10 - i * 0.3 for i in range(1, 21)]))
    assert hueco["estado"].iloc[-1] == "SOBREVENDIDO", f"Una caída es sobreventa, no {hueco['estado'].iloc[-1]}"

    # Reversión y momentum deben ser espejo exacto: misma señal, dirección opuesta.
    caso = indicadores(sintetica([10 + i * 0.3 for i in range(1, 21)] + [9.0] * 40))
    rev, mom = estrategias(caso)["reversion"], estrategias(caso)["momentum"]
    assert (rev == -mom).all(), "Momentum debe ser exactamente el espejo de reversión"
    comp = comparacion(caso)
    par_rev, par_mom = comp["reversion"]["por_horizonte"][30], comp["momentum"]["por_horizonte"][30]
    assert abs(par_rev[1] + par_mom[1]) < 1e-9, "Los retornos de reversión y momentum deben sumar cero"

    assert inicio_flexible(caso) is None, "Un oficial constante no tiene fecha de flexibilización"
    flexible = sintetica([10.0] * 20, oficial=10.0)
    flexible.loc[270:, "oficial"] = 11.0
    assert inicio_flexible(flexible) is not None, "Un oficial que se mueve sí tiene fecha de flexibilización"

    # La calculadora siempre cambia el monto completo, con cualquier combinación de pesos.
    azar = np.random.default_rng(7)
    for _ in range(200):
        fracciones = repartir(azar.uniform(0.5, 1.5, azar.integers(1, 13)))
        assert abs(fracciones.sum() - 1) < 1e-12 and (fracciones >= 0).all(), "Los tramos deben sumar el monto"
    assert np.allclose(repartir([1.0] * 4), 0.25), "Con peso 1 los tramos son iguales"
    precios = np.array([10.0, 12.0])
    assert precio_logrado("vende", precios, np.array([0.5, 0.5])) == 11.0, "Vender mitad y mitad cobra el promedio"
    assert abs(precio_logrado("compra", precios, np.array([0.5, 0.5])) - 2 / (1 / 10 + 1 / 12)) < 1e-12

    # El peso de quien compra y el de quien vende son espejo, y siguen la tendencia.
    assert np.allclose(pico["peso_compra"] + pico["peso_venta"], 2), "Los pesos de compra y venta deben sumar 2"
    assert np.allclose(pesos_tendencia(pico, "compra")[1:], pico["peso_compra"].to_numpy()[:-1]), "La validación usa el peso del cierre anterior"
    v_sube, v_baja, v_plano = veredicto(pico), veredicto(hueco), veredicto(indicadores(sintetica([10.0] * 20)))
    assert (v_sube["estado"], v_sube["vende"]["tamano"], v_sube["compra"]["tamano"]) == ("alcista", "chico", "grande")
    assert (v_baja["estado"], v_baja["vende"]["tamano"], v_baja["compra"]["tamano"]) == ("bajista", "grande", "chico")
    assert (v_plano["estado"], v_plano["vende"]["tamano"], v_plano["compra"]["tamano"]) == ("lateral", "normal", "normal")
    # La respuesta directa es espejo: lo que a uno le conviene esperar, al otro le conviene hacerlo ya.
    assert (v_sube["vende"]["accion"], v_sube["compra"]["accion"]) == ("esperar", "ahora")
    assert (v_baja["vende"]["accion"], v_baja["compra"]["accion"]) == ("ahora", "esperar")
    assert (v_plano["vende"]["accion"], v_plano["compra"]["accion"]) == ("igual", "igual")
    assert v_sube["racha_dias"] >= 1

    # En una tendencia sostenida la regla tiene que ganarle a los tramos iguales, para ambos lados,
    # y el precio tiene que quedar después del lado que la tendencia anunciaba.
    for direccion, estado in ((0.02, "alcista"), (-0.02, "bajista")):
        serie = sintetica([10.0] * 400)
        serie["digital"] = [20.0 + direccion * i for i in range(len(serie))]
        tendido = indicadores(serie)
        for lado in ("vende", "compra"):
            d = plan(tendido, lado)
            assert d["ventaja"] > 0 and d["a_favor"] == 1, f"La regla debe ganar en tendencia ({lado}, {direccion})"
            assert len(d["inicios"]["i"]) == d["ventanas"]
            fila = despues(tendido, lado)["por_estado"][estado][-1]
            assert fila["dias"] == PLAZOS_DESPUES[-1] and fila["sube"] == (direccion > 0), f"despues() no sigue la tendencia ({lado}, {estado})"

            assert fila["rachas"] == 1, "Una sola tendencia es una sola racha, por muchos días que dure"

    # Si los datos dejan de respaldar una respuesta, en toda la historia o en la mitad reciente, la página deja de darla.
    def acciones(sube, reciente):
        fila = [{"sube": sube, "sube_reciente": reciente}]
        vigentes = respuestas_vigentes({lado: {"por_estado": {e: fila for e in ("alcista", "lateral", "bajista")}} for lado in RESPUESTAS})
        return [vigentes[lado][e]["accion"] for e in ("alcista", "bajista") for lado in ("vende", "compra")]
    assert acciones(0.9, 0.9) == ["esperar", "ahora", "igual", "igual"]
    assert acciones(0.1, 0.1) == ["igual", "igual", "ahora", "esperar"]
    assert acciones(0.3, 0.7) == ["igual"] * 4, "Una señal que falla en la mitad reciente se retira"
    assert acciones(0.3, None) == ["igual", "igual", "ahora", "esperar"], "Sin mitad reciente decide toda la historia"

    # Compra y venta invertidas en la fuente: el precio de venta es siempre el mayor.
    crudo = b"datetime,blue_sell,blue_buy,official_sell\n2026-04-29,10.18,10.22,6.96\n2026-04-30,10.09,10.01,6.96\n"
    leido = leer(crudo, date(2026, 5, 1))
    assert leido["digital"].tolist() == [10.22, 10.09] and leido["compra"].tolist() == [10.18, 10.01], "leer() debe ordenar compra y venta"

    # Una descarga rota no se publica.
    for roto, motivo in (
        (sintetica([10.0, 10.0, 14.0]), "salto"),
        (sintetica([10.0]).drop(index=range(100, 120)), "hueco"),
        (pd.concat([sintetica([10.0]), sintetica([10.0]).tail(1)]), "duplicado"),
    ):
        try:
            validar(roto)
        except ValueError:
            continue
        raise AssertionError(f"validar() debió rechazar la serie con {motivo}")

    datos = exportar(pico)
    json.dumps(datos, allow_nan=False)  # falla si quedó algún NaN o tipo no serializable
    largos = {len(v) for v in datos["series"].values()}
    assert largos == {len(pico)}, f"Todas las series deben tener el mismo largo, hay {largos}"
    assert len(datos["indicadores"]) == 12 and all(e["nivel"] in ("alto", "bajo", "normal") for e in datos["indicadores"])
    assert {"vende", "compra", "grilla", "contraste"} <= set(datos["validacion"])
    assert "</script" not in construir_prueba(datos), "Los datos incrustados no pueden cerrar el script"
    print("OK: indicadores, lecturas espejo, régimen, calculadora, veredicto, regla en tendencia, validación de la descarga y exportación")


def construir_prueba(datos: dict) -> str:
    """Arma una página mínima en memoria con un dato hostil, para probar el incrustado."""
    import tempfile

    hostil = {**datos, "meta": {**datos["meta"], "fuente": "</script><script>alert(1)"}}
    with tempfile.TemporaryDirectory() as carpeta:
        plantilla = Path(carpeta) / "plantilla.html"
        plantilla.write_text('<script>const D = "__DATOS__";', encoding="utf-8")
        return construir(hostil, plantilla).lower().removeprefix("<script>")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offline", action="store_true", help="No descargar; usar el CSV en cache.")
    parser.add_argument("--test", action="store_true", help="Correr el autochequeo y salir.")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):  # la consola de Windows usa cp1252
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if args.test:
        return test()

    marco = indicadores(cargar(args.offline, datetime.now(BOLIVIA).date()))
    datos = exportar(marco)
    PUBLICO.mkdir(exist_ok=True)
    (PUBLICO / "datos.json").write_text(json.dumps(datos, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    print(resumen(datos))
    plantilla = SITIO / "plantilla.html"
    if plantilla.exists():
        (PUBLICO / "index.html").write_text(construir(datos, plantilla), encoding="utf-8")
        shutil.copyfile(SITIO / "vista.png", PUBLICO / "vista.png")
        print(f"\nPágina: {PUBLICO / 'index.html'}")


if __name__ == "__main__":
    main()
