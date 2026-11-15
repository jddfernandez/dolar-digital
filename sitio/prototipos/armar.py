"""Arma los prototipos de diseño con los datos reales: python sitio/prototipos/armar.py"""
import json
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent.parent))
import tc_digital_senales as t  # noqa: E402

datos = json.loads((t.PUBLICO / "datos.json").read_text(encoding="utf-8"))
salida = t.PUBLICO / "prototipos"
salida.mkdir(parents=True, exist_ok=True)
for plantilla in sorted(AQUI.glob("*.html")):
    (salida / plantilla.name).write_text(t.construir(datos, plantilla), encoding="utf-8")
    print(salida / plantilla.name)
