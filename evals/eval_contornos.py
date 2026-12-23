"""Eval del modo 2D: contornos dibujados a mano (temblor, puntas, de un trazo o lado a lado) → forma leída.

    python evals/eval_contornos.py [-v] [--semilla 100]    # otra semilla: otros dibujos

Bien = misma forma (tipo y número de tramos) y desviación media al contorno real < 3 % del tamaño.
"""
import sys
import time

import numpy as np

from codesign2.contornos import leer_contorno
from codesign2.mano import a_mano
from codesign2.programa import Circ, Contorno, Rect
from codesign2.verificador import distancias, remuestrear


def poligono(v):
    v = [tuple(map(float, p)) for p in v]
    return Contorno(tuple(("L", v[k], v[(k + 1) % len(v)]) for k in range(len(v))))


def regular(n, r, fase=90.0):
    t = np.radians(fase + np.arange(n) * 360 / n)
    return poligono(np.c_[r * np.cos(t), r * np.sin(t)])


def girado(a, b, g):
    c, s = np.cos(np.radians(g)), np.sin(np.radians(g))
    return poligono([(x * c - y * s, x * s + y * c) for x, y in ((-a / 2, -b / 2), (a / 2, -b / 2), (a / 2, b / 2), (-a / 2, b / 2))])


_t = np.linspace(0, 2 * np.pi, 15)[:-1]
_r = 20 + 5 * np.cos(2 * _t) + 3 * np.sin(3 * _t)
_libre = [(float(r * np.cos(t)), float(r * np.sin(t))) for r, t in zip(_r, _t)]
q = 8 * (1 - np.sqrt(.5))
FORMAS = {
    "rectángulo": Rect(0, 0, 50, 30), "círculo": Circ(0, 0, 18), "triángulo": poligono([(0, 0), (50, 0), (15, 35)]),
    "equilátero": regular(3, 25), "L": poligono([(0, 0), (50, 0), (50, 15), (18, 15), (18, 40), (0, 40)]),
    "hexágono": regular(6, 22, 0), "rect. girado": girado(50, 26, 28),
    "ranura": Contorno((("L", (-15., -8.), (15., -8.)), ("A", (15., -8.), (23., 0.), (15., 8.)),
                        ("L", (15., 8.), (-15., 8.)), ("A", (-15., 8.), (-23., 0.), (-15., -8.)))),
    "redondeado": Contorno((("L", (-17., -15.), (17., -15.)), ("A", (17., -15.), (25 - q, -15 + q), (25., -7.)),
                            ("L", (25., -7.), (25., 7.)), ("A", (25., 7.), (25 - q, 15 - q), (17., 15.)),
                            ("L", (17., 15.), (-17., 15.)), ("A", (-17., 15.), (-25 + q, 15 - q), (-25., 7.)),
                            ("L", (-25., 7.), (-25., -7.)), ("A", (-25., -7.), (-25 + q, -15 + q), (-17., -15.)))),
    "media luna": Contorno((("L", (-20., 0.), (20., 0.)), ("A", (20., 0.), (0., 20.), (-20., 0.)))),
    "curva libre": Contorno((("S", *_libre, _libre[0]),)),
}


def firma(p) -> str:
    return "".join(sorted(t[0] for t in p.tramos)) if isinstance(p, Contorno) else type(p).__name__


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    base = int(sys.argv[sys.argv.index("--semilla") + 1]) if "--semilla" in sys.argv else 0
    total = bien_total = 0
    peor = 0.0
    for nombre, forma in FORMAS.items():
        c, bien, n, malos = forma.contorno(), 0, 0, []
        tam = np.ptp(c, axis=0).max()
        for temblor in (0.006, 0.012, 0.018):
            for lados in (False, True):
                for semilla in range(base, base + 8):
                    rng = np.random.default_rng([semilla, int(lados), int(temblor * 1e4)])
                    ini = int(rng.integers(len(c)))              # se empieza a dibujar por cualquier sitio
                    cc = np.vstack([c[ini:], c[:ini + 1]]) if not lados else c
                    t0 = time.perf_counter()
                    p = leer_contorno(a_mano(cc, rng, temblor, lados))
                    peor = max(peor, time.perf_counter() - t0)
                    ok = p is not None and firma(p) == firma(forma) and \
                        distancias(remuestrear(p.contorno(), .5), remuestrear(c, .5)).mean() < 0.03 * tam
                    n += 1
                    bien += ok
                    if not ok:
                        malos.append(f"{temblor:g}{'L' if lados else ''}:{firma(p) if p else '—'}")
        total += n; bien_total += bien
        print(f"{nombre:>13} {bien:>3}/{n}" + ("  " + " ".join(malos[:9]) if "-v" in sys.argv else ""))
    print(f"contornos: {bien_total}/{total} · lectura más lenta {1000 * peor:.0f} ms")


if __name__ == "__main__":
    main()
