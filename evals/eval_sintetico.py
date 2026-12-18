"""Eval sintético: piezas aleatorias de 1 a N operaciones, dibujadas en isométrica con temblor,
leídas de principio a fin encadenando la mejor lectura fiable.

Uso: python evals/eval_sintetico.py [piezas_por_longitud] [max_operaciones]

Métrica principal: pieza bien = desviación media de las caras < 1 mm (la misma forma, aunque la
secuencia elegida sea otra). Ojo: Free2CAD (84/70/54/28 % con 2/3/4/5 ops) mide sobre formas más
variadas y con una tolerancia distinta; la comparación es orientativa.
"""
import sys
import time

import numpy as np

from codesign2 import SUELO, Camara, Cara, Circ, Extrusion, Programa, Rect, leer_pieza
from codesign2.sintetico import dibujar


def pieza_aleatoria(n_ops: int, rng) -> Programa:
    a, b, t = rng.uniform(70, 140), rng.uniform(50, 100), rng.uniform(6, 20)
    ops = [Extrusion(SUELO, Rect(0, 0, round(a), round(b)), round(t))]
    arriba = Cara((0, 0, 1), (0, 0, round(t)))
    ocupadas = []
    intentos = 0
    while len(ops) < n_ops and intentos < 200:
        intentos += 1
        tipo = rng.choice(["saliente", "cajera", "taladro"])
        if tipo == "taladro":
            r = round(rng.uniform(3, 8))
            w = h = 2 * r
        else:
            w, h = round(rng.uniform(12, a / 2)), round(rng.uniform(12, b / 2))
        cu = round(rng.uniform(-a / 2 + w / 2 + 6, a / 2 - w / 2 - 6))
        cv = round(rng.uniform(-b / 2 + h / 2 + 6, b / 2 - h / 2 - 6))
        caja = (cu - w / 2 - 4, cu + w / 2 + 4, cv - h / 2 - 4, cv + h / 2 + 4)
        if any(not (caja[1] < o[0] or caja[0] > o[1] or caja[3] < o[2] or caja[2] > o[3]) for o in ocupadas):
            continue
        ocupadas.append(caja)
        if tipo == "taladro":
            ops.append(Extrusion(arriba, Circ(cu, cv, r), round(t), "resta"))
        elif tipo == "cajera":
            ops.append(Extrusion(arriba, Rect(cu, cv, w, h), round(rng.uniform(2, t - 2)), "resta"))
        else:
            ops.append(Extrusion(arriba, Rect(cu, cv, w, h), round(rng.uniform(5, 25)), "suma"))
    return Programa(tuple(ops))


def misma_forma(a: Programa, b: Programa, mm: float = 1.0) -> bool:
    """Misma forma con una desviación media de las caras menor que `mm`: la diferencia simétrica
    de volumen dividida por la superficie de la pieza real. Un 3 % de volumen castigaba de más
    a las placas finas (0,4 mm de error en 9 mm de espesor ya es un 4 %)."""
    if not a.operaciones:
        return False
    pa, pb = a.compilar(), b.compilar()
    return ((pa - pb).volume + (pb - pa).volume) / pb.area < mm


def main(n: int = 10, maximo: int = 4):
    cam = Camara()
    rng = np.random.default_rng(2026)
    print(f"{'ops':>3} {'bien':>8} {'ops leídas = reales':>20} {'s/pieza':>8}")
    for k in range(1, maximo + 1):
        bien = iguales = 0
        t0 = time.perf_counter()
        hechas = 0
        while hechas < n:
            verdad = pieza_aleatoria(k, rng)
            if len(verdad.operaciones) != k:
                continue
            trazos, _ = dibujar(verdad, cam, semilla=int(rng.integers(1e6)))
            leido = leer_pieza(trazos, cam)
            bien += misma_forma(leido, verdad)
            iguales += len(leido.operaciones) == k
            hechas += 1
        dt = (time.perf_counter() - t0) / n
        print(f"{k:>3} {bien:>4}/{n:<3} {iguales:>16}/{n:<3} {dt:>8.2f}")


if __name__ == "__main__":
    main(*(int(x) for x in sys.argv[1:]))
