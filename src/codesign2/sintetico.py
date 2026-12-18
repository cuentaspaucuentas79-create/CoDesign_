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
