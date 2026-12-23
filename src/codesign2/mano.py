"""Dibujar «a mano» un contorno exacto, para probar el modo 2D: temblor, lados torcidos, puntas que se pasan
o se quedan cortas y, si se pide, un trazo por lado."""
from __future__ import annotations

import numpy as np

from .verificador import remuestrear


def a_mano(contorno, rng: np.random.Generator, temblor: float = 0.012, por_lados: bool = False) -> list[np.ndarray]:
    """Trazos de una mano que dibuja `contorno` (polilínea cerrada). El temblor es relativo al tamaño."""
    c = np.asarray(contorno, float)
    tam = float(np.ptp(c, axis=0).max())
    if por_lados:                                    # una línea por lado: se corta donde gira más de 25°
        d = np.diff(c, axis=0)
        d = d[np.linalg.norm(d, axis=1) > 1e-9]
        a = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
        pts = np.vstack([c[:1], c[:1] + np.cumsum(d, axis=0)])
        cortes = [0, *(np.flatnonzero(np.abs(np.diff(a)) > np.radians(25)) + 1), len(pts) - 1]
        tramos = [pts[i:j + 1] for i, j in zip(cortes[:-1], cortes[1:])]
    else:
        tramos = [c]
    salida = []
    for t in tramos:
        p = remuestrear(t, tam / 80)
        s = np.linspace(0, 1, len(p))[:, None]
        onda = sum(rng.normal(0, temblor * tam / k, (1, 2)) * np.sin(np.pi * k * s + rng.uniform(0, 6)) for k in (1, 2, 3))
        p = p + onda + rng.normal(0, 0.0015 * tam, p.shape)
        if por_lados and len(p) > 6:                 # puntas: se pasan o se quedan cortas
            for i, j in ((0, 3), (-1, -4)):
                v = p[i] - p[j]
                p[i] = p[i] + v / (np.linalg.norm(v) or 1) * rng.uniform(-0.02, 0.03) * tam
        salida.append(p)
    return salida
