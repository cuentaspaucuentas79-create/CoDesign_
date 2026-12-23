"""Eval de dibujos reales: reproduce cada sesión grabada trazo a trazo, como en la tableta, aceptando
cada lectura fiable (lo que haría el dibujante si todas fueran buenas), y compara la secuencia de
operaciones con la esperada. Salida resumida: aciertos y casos que fallan.

    python evals/eval_reales.py [--dir sesiones/antiguas] [-v]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "scripts"))
from reproducir_sesion import trazos_de  # noqa: E402

from codesign2.programa import Circ  # noqa: E402
from codesign2.tableta import Sesion  # noqa: E402


def tipo(op) -> str:
    return "saliente" if op.modo == "suma" else ("taladro" if isinstance(op.perfil, Circ) else "cajera")


def reproducir(ruta: Path) -> tuple[list[str], float]:
    s, maximo = Sesion(), 0.0
    for _, m in trazos_de(str(ruta)):
        if m["t"] == "deshacer_trazo":
            s.deshacer_trazo()
            continue
        s.trazo(m["id"], [p[:2] for p in m["points"]])
        while True:                                    # una pausa tras cada trazo (cota superior del trabajo)
            f = s.foto()
            if f is None:                              # todo lo dibujado está ya en la pieza
                break
            t0 = time.perf_counter()
            s.recibir_lectura(f, Sesion.leer(f))
            maximo = max(maximo, time.perf_counter() - t0)
            if not (s.candidatas and s.candidatas[0].fiable):
                break
            s.confirmar()
    return [tipo(o) for o in s.programa.operaciones], maximo


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(RAIZ / "sesiones" / "antiguas"))
    ap.add_argument("-v", action="store_true")
    a = ap.parse_args()
    casos = json.loads((RAIZ / "evals" / "casos_reales.json").read_text(encoding="utf8"))["casos"]
    bien, primera, fallos, faltan, peor = 0, 0, [], [], 0.0
    for c in casos:
        ruta = Path(a.dir) / f"{c['sesion']}.jsonl"
        if not ruta.exists():
            faltan.append(c["sesion"])
            continue
        ops, t = reproducir(ruta)
        peor = max(peor, t)
        primera += ops[:1] == c["ops"][:1]
        if ops == c["ops"]:
            bien += 1
        else:
            fallos.append(f"{c['sesion'][-15:]}: {'+'.join(ops) or '—'}")
        if a.v:
            print(c["sesion"], ops, f"{t:.2f} s")
    n = len(casos) - len(faltan)
    print(f"reales: {bien}/{n} (primera operación bien {primera}/{n}) · lectura más lenta {peor:.2f} s" + (f" · sin sesión: {len(faltan)}" if faltan else ""))
    for f in fallos:
        print("  falla", f)


if __name__ == "__main__":
    main()
