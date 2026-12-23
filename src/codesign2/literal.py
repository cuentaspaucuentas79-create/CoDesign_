"""Modo literal del dibujo 2D: el trazo tal cual, solo cerrado y sin cruces, para poder extruirlo.

No se endereza, no se escuadra y no se redondea nada. Lo único que se cambia: las puntas que faltan se unen con una
recta, lo que se pasa de la esquina se recorta en el cruce, y el temblor del sensor (décimas de mm) se alisa.
El resultado se parte por las esquinas y cada lado es una curva que pasa por el trazo (o una recta, si lo es), así
SolidWorks recibe pocas entidades y no cientos de segmentos.
"""
from __future__ import annotations

import numpy as np

from .contornos import _largo, _muestrear, _t, cerrar
from .programa import Contorno

DESVIO_MM = 0.25          # lo que el contorno puede apartarse del trazo (menos si el dibujo es pequeño)
CIERRE_LITERAL = 0.5      # hueco máximo que se cierra, relativo al tamaño: aquí solo se pide cerrarlo
ESQUINA = 38.0            # giro (grados) que separa dos lados


def _cruces(p: np.ndarray) -> np.ndarray:
    """Pares (i, j) de lados no vecinos de la línea cerrada p que se cortan."""
    a, d = p, np.roll(p, -1, 0) - p
    n = len(p)
    w = a[None] - a[:, None]                                    # w[i, j] = a_j − a_i
    den = d[:, None, 0] * d[None, :, 1] - d[:, None, 1] * d[None, :, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        s = (w[..., 0] * d[None, :, 1] - w[..., 1] * d[None, :, 0]) / den
        t = (w[..., 0] * d[:, None, 1] - w[..., 1] * d[:, None, 0]) / den
    si = (np.abs(den) > 1e-12) & (s >= 0) & (s <= 1) & (t >= 0) & (t <= 1)
    i, j = np.nonzero(np.triu(si, 2))
    return np.array([(x, y) for x, y in zip(i, j) if not (x == 0 and y == n - 1)], int).reshape(-1, 2)


def _area(p: np.ndarray) -> float:
    x, y = p.T
    return abs(float(x @ np.roll(y, -1) - y @ np.roll(x, -1))) / 2


def sin_cruces(p: np.ndarray) -> np.ndarray:
    """Quita los bucles: en cada cruce se queda el lado de más área (el dibujo) y se va el otro (la punta que sobra)."""
    while len(p) > 3 and len(c := _cruces(p)):
        i, j = min(c, key=lambda ij: min(ij[1] - ij[0], len(p) - ij[1] + ij[0]))      # primero, los bucles pequeños
        d1, d2, w = p[i + 1] - p[i], p[(j + 1) % len(p)] - p[j], p[j] - p[i]
        x = p[i] + (w[0] * d2[1] - w[1] * d2[0]) / (d1[0] * d2[1] - d1[1] * d2[0]) * d1
        uno, otro = np.vstack([x, p[i + 1: j + 1]]), np.vstack([p[: i + 1], x, p[j + 1:]])
        p = uno if _area(uno) > _area(otro) else otro
        p = p[np.linalg.norm(p - np.roll(p, 1, 0), axis=1) > 1e-9]
    return p


def _esquinas(p: np.ndarray, k: int) -> list[int]:
    """Puntos donde el trazo dobla de golpe (cuerdas de k puntos a cada lado)."""
    v1, v2 = p - np.roll(p, k, 0), np.roll(p, -k, 0) - p
    giro = np.degrees(np.abs(np.arctan2(v1[:, 0] * v2[:, 1] - v1[:, 1] * v2[:, 0], (v1 * v2).sum(1))))
    salida: list[int] = []
    for i in np.argsort(-giro):
        if giro[i] < ESQUINA:
            break
        if all(min(abs(i - e), len(p) - abs(i - e)) > k for e in salida):
            salida.append(int(i))
    return sorted(salida)


def _distancia(q: np.ndarray, linea: np.ndarray) -> float:
    """Lo máximo que se apartan los puntos q de la línea abierta."""
    a, d = linea[:-1], np.diff(linea, axis=0)
    s = np.clip(((q[:, None] - a) * d).sum(2) / np.maximum((d * d).sum(1), 1e-12), 0, 1)
    return float(np.linalg.norm(q[:, None] - a - s[..., None] * d, axis=2).min(1).max())


def _lado(q: np.ndarray, tol: float) -> list[tuple]:
    """Un lado (de esquina a esquina): una recta, la curva con menos puntos que no se aparta del trazo o, si tiene
    un quiebro que ninguna curva sigue (un repaso, un empalme), sus dos mitades por ese quiebro."""
    if len(q) < 4 or _distancia(q, q[[0, -1]]) <= tol:
        return [("L", _t(q[0]), _t(q[-1]))]
    for n in (4, 7, 11, 16):
        if n >= len(q) - 1:
            break
        t = ("S", *map(_t, q[np.linspace(0, len(q) - 1, n + 1).round().astype(int)]))
        c = Contorno((t,)).contorno()
        if _distancia(q, c) <= tol and _distancia(c, q) <= tol:
            return [t]
    m = max(1, min(3, (len(q) - 1) // 3))
    i = np.arange(m, len(q) - m)
    a, b = q[i] - q[i - m], q[i + m] - q[i]
    giro = np.abs(np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(1)))
    k = int(i[int(giro.argmax())])
    return _lado(q[: k + 1], tol) + _lado(q[k:], tol)


def _recortado(q: np.ndarray, tol: float) -> np.ndarray:
    """Los puntos que hacen falta para no apartarse más de tol con rectas (Douglas-Peucker)."""
    a, d = q[0], q[-1] - q[0]
    l = np.linalg.norm(d)
    e = np.linalg.norm(q - a, axis=1) if l < 1e-9 else np.abs((q - a) @ np.array([-d[1], d[0]])) / l
    i = int(e.argmax())
    if e[i] <= tol or len(q) < 3:
        return q[[0, -1]]
    return np.vstack([_recortado(q[: i + 1], tol)[:-1], _recortado(q[i:], tol)])


def leer_literal(trazos: list[np.ndarray], limites=None) -> Contorno | None:
    """El contorno que dibujan estos trazos, sin corregir la forma. None si no encierra un área."""
    p = cerrar(trazos, limites, CIERRE_LITERAL)
    if p is None or _largo(p) < 4:
        return None
    tam = float(np.ptp(p, axis=0).max())
    tol = min(DESVIO_MM, 0.01 * tam)
    n = int(np.clip(_largo(np.vstack([p, p[:1]])) / max(tol, 0.1), 80, 500))
    p = sin_cruces(_muestrear(p, n))
    if len(p) < 4 or _area(p) < 0.03 * tam * tam:
        return None
    n = max(80, round(n * _largo(p) / _largo(np.vstack([p, p[:1]]))))
    p = _muestrear(p, n)
    k = max(3, round(0.018 * n))
    esq = _esquinas(p, k)
    # solo el temblor del sensor: media de tres puntos, sin tocar las esquinas
    liso = (np.roll(p, 1, 0) + 2 * p + np.roll(p, -1, 0)) / 4
    liso[esq] = p[esq]
    p = liso
    if esq:
        lados = [p[np.arange(a, (b if b > a else b + n) + 1) % n] for a, b in zip(esq, esq[1:] + esq[:1])]
    else:
        lados = [np.vstack([p, p[:1]])]
    c = Contorno(tuple(t for q in lados for t in _lado(q, tol)))
    borde = c.contorno()
    borde = borde[np.linalg.norm(borde - np.roll(borde, 1, 0), axis=1) > 1e-6]
    if not len(_cruces(borde)):
        return c
    # si las curvas se cruzan en una esquina muy cerrada, el mismo trazo con rectas cortas
    v = np.vstack([_recortado(p[: n // 2 + 1], tol)[:-1], _recortado(np.vstack([p[n // 2:], p[:1]]), tol)[:-1]])
    v = sin_cruces(v)
    return Contorno(tuple(("L", _t(v[i]), _t(v[(i + 1) % len(v)])) for i in range(len(v)))) if len(v) >= 3 else None
