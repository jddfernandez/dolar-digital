"""Compara tres formas de usar el mismo puntaje compuesto.

    reversion  el puntaje alto vende y el bajo compra (metodologia del equipo)
    tendencia  la reversion solo se opera cuando la EMA50 confirma el giro
    momentum   sigue la tendencia en vez de apostar contra ella

Mide tasa de acierto y retorno medio en la direccion de la senal, por horizonte
y por sub-periodo. Uso: python comparar_estrategias.py [--offline]
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta

import pandas as pd

import tc_digital_senales as t

HORIZONTES = (5, 10, 20, 30, 60, 90)
# Dias que deben pasar entre dos senales de una misma estrategia. Sin esto, la
# que cruza la EMA50 dispara varias veces en una misma semana de indecision.
ENFRIAMIENTO = 10
# La reversion se puede operar si el puntaje toco el umbral en esta ventana.
VENTANA = 20


def espaciar(candidatas: pd.Series) -> list[int]:
    """Posiciones de las senales dejando al menos ENFRIAMIENTO dias entre ellas."""
    elegidas: list[int] = []
    for posicion in candidatas.to_numpy().nonzero()[0]:
        if not elegidas or posicion - elegidas[-1] >= ENFRIAMIENTO:
            elegidas.append(int(posicion))
    return elegidas


def estrategias(marco: pd.DataFrame) -> dict[str, pd.Series]:
    """Cada estrategia es una serie con +1 (comprar), -1 (vender) o 0."""
    alto = (marco["score"] >= t.UMBRAL).fillna(False)
    bajo = (marco["score"] <= -t.UMBRAL).fillna(False)

    sobre = marco["digital"] > marco["ema50"]
    cruza_arriba = sobre & ~sobre.shift(fill_value=False)
    cruza_abajo = ~sobre & sobre.shift(fill_value=False)
    hubo_alto = alto.rolling(VENTANA, min_periods=1).sum() > 0
    hubo_bajo = bajo.rolling(VENTANA, min_periods=1).sum() > 0
    valido = marco.index >= t.CALENTAMIENTO

    def armar(compra: pd.Series, venta: pd.Series) -> pd.Series:
        direccion = pd.Series(0, index=marco.index)
        direccion[compra & valido] = 1
        direccion[venta & valido] = -1
        return direccion

    return {
        "reversion": armar(bajo, alto),
        "tendencia": armar(hubo_bajo & cruza_arriba, hubo_alto & cruza_abajo),
        "momentum": armar(alto, bajo),
    }


def evaluar(marco: pd.DataFrame, direccion: pd.Series) -> pd.DataFrame:
    """Una fila por senal, con el retorno a favor en cada horizonte."""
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


def tabla(resultados: dict[str, pd.DataFrame]) -> str:
    lineas = [
        f"{'estrategia':<11} {'n':>3}  " + "  ".join(f"{'@' + str(h) + 'd':>14}" for h in HORIZONTES),
        f"{'':<11} {'':>3}  " + "  ".join(f"{'acierto  retorno':>14}" for _ in HORIZONTES),
        "-" * (16 + 16 * len(HORIZONTES)),
    ]
    for nombre, filas in resultados.items():
        if filas.empty:
            lineas.append(f"{nombre:<11}   0  (sin senales)")
            continue
        celdas = []
        for h in HORIZONTES:
            r = filas[f"r{h}"].dropna()
            celdas.append(f"{(r > 0).mean():>6.0%} {r.mean():>+7.1f}%" if len(r) else f"{'-':>14}")
        lineas.append(f"{nombre:<11} {len(filas):>3}  " + "  ".join(celdas))
    return "\n".join(lineas)


def por_periodo(resultados: dict[str, pd.DataFrame], horizonte: int = 30) -> str:
    """Estabilidad: la misma metrica partida por ano, para ver si se sostiene."""
    lineas = [f"Acierto y retorno a {horizonte} dias, por ano de la senal:"]
    for nombre, filas in resultados.items():
        if filas.empty:
            continue
        partes = []
        for ano, grupo in filas.groupby(filas["fecha"].dt.year):
            r = grupo[f"r{horizonte}"].dropna()
            partes.append(f"{ano}: {(r > 0).mean():.0%} ({len(r)} senales, {r.mean():+.1f}%)" if len(r) else f"{ano}: s/d")
        lineas.append(f"  {nombre:<11} " + "   ".join(partes))
    return "\n".join(lineas)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--offline", action="store_true", help="No descargar; usar el CSV en cache.")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    marco = t.indicadores(t.cargar(args.offline, date.today() - timedelta(days=1)))
    resultados = {nombre: evaluar(marco, d) for nombre, d in estrategias(marco).items()}

    print(f"Muestra: {marco['fecha'].iloc[0]:%d-%m-%Y} a {marco['fecha'].iloc[-1]:%d-%m-%Y}")
    print(f"Autocorrelacion del retorno diario: {marco['digital'].pct_change().autocorr(1):+.3f}")
    print("'retorno' = variacion media a favor de la senal; negativo = la senal perdio.\n")
    print(tabla(resultados), "\n")
    print(por_periodo(resultados), "\n")

    for nombre, filas in resultados.items():
        if filas.empty:
            continue
        print(f"--- {nombre} ({len(filas)} senales) ---")
        vista = filas.assign(senal=filas["direccion"].map({1: "COMPRAR", -1: "VENDER"}))
        print(
            vista[["fecha", "digital", "rsi", "score", "senal", "r30"]]
            .rename(columns={"r30": "a favor 30d %"})
            .to_string(index=False, formatters={"fecha": lambda f: f"{f:%d-%m-%Y}"})
        )
        print()


if __name__ == "__main__":
    main()
