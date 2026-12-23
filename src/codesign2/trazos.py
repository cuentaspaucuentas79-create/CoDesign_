"""Preparar los trazos antes de leerlos: partir por las esquinas.

Una mano real no levanta el lápiz en cada esquina: dibuja dos o tres aristas de un tirón. La
búsqueda razona arista a arista (cada trazo explica o no una arista del modelo), así que un trazo
con esquinas se parte en tramos rectos. Las elipses (círculos vistos en isométrica) no se parten.
"""
from __future__ import annotations

import numpy as np

from .contornos import _elipse, _muestrear, cerrar
from .verificador import Trazo, remuestrear


def _rdp(p: np.ndarray, eps: float) -> list[int]:
    """Índices que conserva Ramer-Douglas-Peucker."""
    if len(p) < 3:
        return list(range(len(p)))
    a, b = p[0], p[-1]
    ab = b - a
    largo = np.linalg.norm(ab)
    if largo < 1e-9:
        d = np.linalg.norm(p - a, axis=1)
    else:
        w = p - a
        d = np.abs(ab[0] * w[:, 1] - ab[1] * w[:, 0]) / largo
    i = int(np.argmax(d))
    if d[i] <= eps:
        return [0, len(p) - 1]
    izq, der = _rdp(p[: i + 1], eps), _rdp(p[i:], eps)
    return izq[:-1] + [j + i for j in der]


def es_elipse(t: Trazo, tol: float) -> bool:
    """¿El trazo es (casi) una elipse completa? Ajuste algebraico de cónica con distancia geométrica
    aproximada (Sampson); exige que dé la vuelta (más de 270° alrededor del centro)."""
    p = remuestrear(t, 0.5)
    if len(p) < 10:
        return False
    c0 = p.mean(0)
    s = float(np.abs(p - c0).max()) or 1.0
    q = (p - c0) / s
    x, y = q[:, 0], q[:, 1]
    D = np.c_[x * x, x * y, y * y, x, y, np.ones_like(x)]
    _, _, vt = np.linalg.svd(D, full_matrices=False)
    A, B, C, Dx, Ey, F = vt[-1]
    if B * B - 4 * A * C >= 0:          # no es una elipse
        return False
    val = D @ vt[-1]
    gx, gy = 2 * A * x + B * y + Dx, B * x + 2 * C * y + Ey
    dist = np.abs(val) / np.maximum(np.hypot(gx, gy), 1e-9) * s
    if np.sqrt((dist ** 2).mean()) > 0.25 * tol:
        return False
    den = 4 * A * C - B * B
    centro = np.array([(B * Ey - 2 * C * Dx) / den, (B * Dx - 2 * A * Ey) / den])
    ang = np.unwrap(np.arctan2(*(q - centro).T[::-1]))
    return abs(ang[-1] - ang[0]) > 1.5 * np.pi


OVALO_ERROR, OVALO_MIN = 0.035, 0.25     # desviación a su elipse (relativa al tamaño) y proporción mínima de los ejes
_ovalos: dict[int, tuple] = {}


def ovalo(t: Trazo) -> tuple[np.ndarray, float, float, np.ndarray] | None:
    """Si el trazo es un óvalo cerrado a mano (con la punta pasada o no): (centro, semieje mayor, menor, trazo sin
    colas). Más tolerante que `es_elipse`: un círculo pequeño y rápido no llega a ser la elipse exacta de la cara."""
    guardado = _ovalos.get(id(t))
    if guardado is not None and guardado[0] is t:
        return guardado[1]
    r = _leer_ovalo(t)
    if len(_ovalos) > 4096:
        _ovalos.clear()
    _ovalos[id(t)] = (t, r)
    return r


def _leer_ovalo(t: Trazo):
    tam = float(np.ptp(t, axis=0).max())
    if len(t) < 8 or tam < 3:
        return None
    p = cerrar([t])
    if p is None or len(p) < 8:
        return None
    el = _elipse(_muestrear(p, 96))
    if el is None:
        return None
    c, ejes, e = el
    menor, mayor = np.linalg.norm(ejes, axis=1)
    if e > OVALO_ERROR * 2 * mayor or menor < OVALO_MIN * mayor:
        return None
    return c, float(mayor), float(menor), p


def _soltar_ovalo(t: Trazo) -> list[Trazo] | None:
    """Una recta y un óvalo sin levantar el lápiz (el lado y la base de un cilindro): los dos por separado."""
    p = remuestrear(t, 0.5)
    n = len(p)
    if n < 24:
        return None
    for q in (p, p[::-1]):
        d = np.linalg.norm(q[None, -1] - q[: n - 12], axis=1)
        for k in np.argsort(d)[:1]:                     # donde el final vuelve a pasar por el propio trazo
            lazo, recta = q[k:], q[: k + 1]
            if d[k] > 0.25 * float(np.ptp(lazo, axis=0).max()) or len(recta) < 8 or ovalo(lazo) is None:
                continue
            return [recta, ovalo(lazo)[3]]
    return None


def partir(t: Trazo, tol: float, angulo: float = 25.0, minimo: float | None = None) -> list[Trazo]:
    """Parte un trazo en sus tramos rectos por las esquinas (giro > `angulo` grados). Las elipses y
    los trazos sin esquinas se devuelven enteros. Los tramos de menos de `minimo` mm (ganchos en
    las puntas) se descartan."""
    minimo = tol if minimo is None else minimo
    if es_elipse(t, tol):
        return [t]
    if (o := ovalo(t)) is not None:
        return [o[3]]
    if (suelto := _soltar_ovalo(t)) is not None:
        return [*partir(suelto[0], tol, angulo, minimo), suelto[1]]
    p = remuestrear(t, 0.5)
    if len(p) < 3:
        return [t]
    idx = _rdp(p, 0.4 * tol)
    cortes = [0]
    for k in range(1, len(idx) - 1):
        a, b, c = p[idx[k - 1]], p[idx[k]], p[idx[k + 1]]
        u, v = b - a, c - b
        cosg = u @ v / ((np.linalg.norm(u) * np.linalg.norm(v)) or 1.0)
        if np.degrees(np.arccos(np.clip(cosg, -1, 1))) > angulo:
            cortes.append(idx[k])
    cortes.append(len(p) - 1)
    if len(cortes) == 2:
        return [t]
    tramos = [p[i: j + 1] for i, j in zip(cortes[:-1], cortes[1:])]
    largos = [float(np.linalg.norm(np.diff(x, axis=0), axis=1).sum()) for x in tramos]
    return [x for x, l in zip(tramos, largos) if l >= minimo] or [t]


def preparar(trazos: list[Trazo], tol: float | None = None) -> list[Trazo]:
    """Los trazos tal como los lee la búsqueda: partidos por las esquinas."""
    from .verificador import tolerancia
    tol = tolerancia(trazos) if tol is None else tol
    return [x for t in trazos for x in partir(t, tol)]
