"""Dibujos sintéticos a partir de un programa: la receta de Free2CAD.

Se dibujan las aristas visibles de la pieza final con la cámara de la tableta, con temblor,
y cada trazo se etiqueta con la operación que creó su arista. El orden va de lo grande a lo
pequeño por operación, con un poco de desorden dentro de cada una.
"""
from __future__ import annotations

import numpy as np

from .programa import Programa
from .verificador import remuestrear
from .vista import Camara


def dibujar(programa: Programa, camara: Camara = Camara(), temblor: float = 0.4,
            semilla: int = 0) -> tuple[list[np.ndarray], list[int]]:
    rng = np.random.default_rng(semilla)
    final = camara.aristas_visibles(programa.compilar())
    # etiqueta: la primera operación cuya pieza intermedia ya tenía esa arista
    intermedias = [camara.aristas_visibles(Programa(programa.operaciones[: i + 1]).compilar())
                   for i in range(len(programa.operaciones))]
    trazos, etiquetas = [], []
    for a in final:
        a = remuestrear(a, 1.0)
        etiqueta = len(programa.operaciones) - 1
        for i, inter in enumerate(intermedias):
            nube = np.vstack([remuestrear(x, 0.25) for x in inter])
            d = np.sqrt(((a[:, None] - nube[None]) ** 2).sum(-1)).min(1)
            if (d < 0.5).mean() > 0.8:
                etiqueta = i
                break
        ruido = rng.normal(0, temblor, a.shape)
        ruido = np.cumsum(ruido, 0) / np.sqrt(np.arange(1, len(a) + 1))[:, None]   # temblor suave
        trazos.append(a + ruido)
        etiquetas.append(etiqueta)
    orden = sorted(range(len(trazos)), key=lambda i: (etiquetas[i], rng.random()))
    return [trazos[i] for i in orden], [etiquetas[i] for i in orden]


# ---------------------------------------------------------------- dibujo «a mano»
#: Cada imperfección de una mano real, por separado, para saber cuál rompe la lectura.
#: Los valores son supuestos razonables (no medidos aún con dibujos de Pau).
IMPERFECCIONES = {
    "extremos": "cada trazo se pasa o se queda corto hasta 3 mm en cada punta",
    "desvio": "cada recta gira ±2° (σ) y se comba un 1 % de su largo",
    "partidos": "un 30 % de las aristas se dibujan en dos trazos, con hueco o solape de 1 mm",
    "seguidos": "un 35 % de las esquinas se dibujan sin levantar el lápiz (2 o 3 aristas en un trazo)",
    "circulos": "las elipses empiezan en cualquier punto y cubren de 320° a 400°",
    "repasos": "un 10 % de las aristas se repasan con un segundo trazo casi encima",
}


def _alargar(t: np.ndarray, d0: float, d1: float) -> np.ndarray:
    """Alarga (d > 0) o acorta (d < 0) un trazo abierto por cada punta, siguiendo su tangente."""
    t = remuestrear(t, 0.5)
    if len(t) < 4:
        return t
    def punta(t, d):
        if d >= 0:
            v = t[-1] - t[-3]
            v /= np.linalg.norm(v) or 1.0
            return np.vstack([t, t[-1] + np.outer(np.linspace(0.5, d, max(1, int(d / 0.5))), v)]) if d > 0.5 else t
        n = int(-d / 0.5)
        return t[: max(2, len(t) - n)]
    t = punta(t, d1)
    return punta(t[::-1], d0)[::-1]


def _combar(t: np.ndarray, ang: float, flecha: float) -> np.ndarray:
    c = t.mean(0)
    R = np.array([[np.cos(ang), -np.sin(ang)], [np.sin(ang), np.cos(ang)]])
    t = (t - c) @ R.T + c
    eje = t[-1] - t[0]
    largo = np.linalg.norm(eje)
    if largo < 1e-6:
        return t
    nrm = np.array([-eje[1], eje[0]]) / largo
    s = np.linspace(0, 1, len(t))
    return t + np.outer(4 * flecha * s * (1 - s), nrm)


def dibujar_a_mano(programa: Programa, camara: Camara = Camara(), imperfecciones=tuple(IMPERFECCIONES),
                   temblor: float = 0.4, semilla: int = 0) -> tuple[list[np.ndarray], list[int]]:
    """Como `dibujar`, con las imperfecciones elegidas de una mano real (ver IMPERFECCIONES)."""
    rng = np.random.default_rng(semilla)
    limpios, etiquetas = dibujar(programa, camara, temblor=0.0, semilla=semilla)
    usar = set(imperfecciones)
    cerrado = [np.linalg.norm(t[0] - t[-1]) < 1e-3 and len(t) > 8 for t in limpios]
    rectos = [(t, e) for t, e, c in zip(limpios, etiquetas, cerrado) if not c]
    elipses = [(t, e) for t, e, c in zip(limpios, etiquetas, cerrado) if c]

    if "seguidos" in usar:   # encadenar aristas que comparten esquina
        libres, cadenas = list(range(len(rectos))), []
        while libres:
            i = libres.pop(int(rng.integers(len(libres))))
            t, e = rectos[i]
            for _ in range(2):
                if rng.random() > 0.35:
                    break
                for j in libres:
                    u = rectos[j][0]
                    if np.linalg.norm(u[0] - t[-1]) < 0.5:
                        t = np.vstack([t, u[1:]])
                    elif np.linalg.norm(u[-1] - t[-1]) < 0.5:
                        t = np.vstack([t, u[::-1][1:]])
                    else:
                        continue
                    e = min(e, rectos[j][1])
                    libres.remove(j)
                    break
            cadenas.append((t, e))
        rectos = cadenas

    salida = []
    for t, e in rectos:
        if "desvio" in usar:
            t = _combar(remuestrear(t, 0.5), rng.normal(0, np.radians(2)),
                        rng.normal(0, 0.01) * float(np.linalg.norm(t[-1] - t[0])))
        if "extremos" in usar:
            t = _alargar(t, rng.uniform(-3, 3), rng.uniform(-3, 3))
        partes = [t]
        if "partidos" in usar and rng.random() < 0.3 and len(t) > 10:
            t = remuestrear(t, 0.5)
            k, hueco = int(len(t) * rng.uniform(0.3, 0.7)), int(rng.choice([-2, 2]))
            partes = [t[: k + max(0, -hueco)], t[k + max(0, hueco):]]
        for p in partes:
            salida.append((p, e))
            if "repasos" in usar and rng.random() < 0.1:
                salida.append((p + rng.normal(0, 0.5, 2), e))
    for t, e in elipses:
        if "circulos" in usar:
            t = remuestrear(t, 0.5)[:-1]
            n = len(t)
            t = np.roll(t, -int(rng.integers(n)), 0)
            vueltas = rng.uniform(320, 400) / 360
            t = np.vstack([t] * 2)[: max(4, int(n * vueltas))]
        salida.append((t, e))

    trazos = []
    for t, _ in salida:
        t = remuestrear(t, 1.0)
        ruido = rng.normal(0, temblor, t.shape)
        trazos.append(t + np.cumsum(ruido, 0) / np.sqrt(np.arange(1, len(t) + 1))[:, None])
    orden = sorted(range(len(salida)), key=lambda i: (salida[i][1], rng.random()))
    return [trazos[i] for i in orden], [salida[i][1] for i in orden]
