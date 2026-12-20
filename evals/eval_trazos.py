"""Eval de lectura de trazos «a mano»: cada imperfección de una mano real por separado y todas juntas.

Uso: python evals/eval_trazos.py [piezas_por_variante] [operaciones]

Mismas piezas y semillas en todas las variantes: la diferencia con «limpio» es lo que cuesta esa
imperfección. Pieza bien = misma forma que la real (desviación media de las caras < 1 mm).
"""
import sys
import time

import numpy as np
from eval_sintetico import misma_forma, pieza_aleatoria

from codesign2 import Camara, leer_pieza
from codesign2.sintetico import IMPERFECCIONES, dibujar_a_mano

VARIANTES = {"limpio": ()} | {k: (k,) for k in IMPERFECCIONES} | {"todas": tuple(IMPERFECCIONES)}


def main(n: int = 12, ops: int = 3, solo: str | None = None):
    cam = Camara()
    rng = np.random.default_rng(2027)
    piezas = []
    while len(piezas) < n:
        k = 1 + len(piezas) % ops
        p = pieza_aleatoria(k, rng)
        if len(p.operaciones) == k:
            piezas.append((p, int(rng.integers(1e6))))
    print(f"{n} piezas de 1 a {ops} operaciones")
    print(f"{'variante':>10} {'bien':>7} {'s/pieza':>8}  fallos (pieza: operaciones leídas/reales)")
    for nombre, imp in VARIANTES.items():
        if solo and nombre != solo:
            continue
        bien, fallos, t0 = 0, [], time.perf_counter()
        for i, (verdad, semilla) in enumerate(piezas):
            trazos, _ = dibujar_a_mano(verdad, cam, imp, semilla=semilla)
            leido = leer_pieza(trazos, cam)
            if misma_forma(leido, verdad):
                bien += 1
            else:
                fallos.append(f"{i}:{len(leido.operaciones)}/{len(verdad.operaciones)}")
        dt = (time.perf_counter() - t0) / n
        print(f"{nombre:>10} {bien:>3}/{n:<3} {dt:>8.2f}  {' '.join(fallos)}", flush=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    main(*(int(x) for x in a[:2]), *(a[2:3]))
