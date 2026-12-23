"""Verificador: ¿cuánto del dibujo explica una pieza?

Compara los trazos (pantalla, mm) con las aristas visibles de la pieza proyectadas con la
misma cámara. Da dos números que mandan sobre cualquier lectura:
- trazos explicados: los que caen sobre alguna arista del modelo;
- aristas sin trazo: partes del modelo que nadie dibujó (inventar forma).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from build123d import Part
from scipy.spatial import cKDTree

from .vista import Camara

Trazo = np.ndarray  # (n, 2) en mm, en el plano de la pantalla


def remuestrear(t: Trazo, paso: float = 1.0) -> Trazo:
    t = np.asarray(t, float)
    if len(t) < 2:
        return t
    seg = np.linalg.norm(np.diff(t, axis=0), axis=1)
    s = np.r_[0, np.cumsum(seg)]
    if s[-1] < 1e-9:
        return t[:1]
    n = max(2, int(np.ceil(s[-1] / paso)) + 1)
    si = np.linspace(0, s[-1], n)
    return np.c_[np.interp(si, s, t[:, 0]), np.interp(si, s, t[:, 1])]


_remuestreos: dict[int, tuple[Trazo, Trazo]] = {}


def remuestreado(t: Trazo) -> Trazo:
    """`remuestrear(t)` (paso 1 mm), calculado una vez por trazo: en cada pausa la búsqueda evalúa
    decenas de hipótesis contra los mismos trazos. Los trazos no se modifican una vez dibujados."""
    guardado = _remuestreos.get(id(t))
    if guardado is not None and guardado[0] is t:
        return guardado[1]
    r = remuestrear(t)
    r.flags.writeable = False
    if len(_remuestreos) > 4096:
        _remuestreos.clear()
    _remuestreos[id(t)] = (t, r)
    return r


def distancias(puntos: np.ndarray, nube: np.ndarray) -> np.ndarray:
    """Distancia de cada punto al punto más cercano de la nube (las dos ya densas)."""
    if len(nube) == 0:
        return np.full(len(puntos), np.inf)
    return cKDTree(nube).query(puntos)[0]


def tolerancia(trazos: list[Trazo]) -> float:
    """2 % de la diagonal del dibujo, con un mínimo de 1,5 mm (temblor real de la mano)."""
    p = np.vstack(trazos)
    diag = float(np.linalg.norm(p.max(0) - p.min(0)))
    return max(1.5, 0.02 * diag)


@dataclass
class Evaluacion:
    explicado: np.ndarray          # bool por trazo
    error_trazos: np.ndarray       # distancia media de cada trazo al modelo (mm)
    aristas_sin_trazo: float       # fracción de la longitud del modelo que nadie dibujó
    chamfer: float                 # distancia de Chamfer bidireccional media (mm)

    @property
    def frac_explicados(self) -> float:
        return float(self.explicado.mean()) if len(self.explicado) else 0.0

    @property
    def puntuacion(self) -> float:
        """Más baja = mejor. Penaliza por igual dejar trazos sin explicar e inventar aristas."""
        return (1 - self.frac_explicados) + self.aristas_sin_trazo + 0.05 * self.chamfer


def evaluar_aristas(trazos: list[Trazo], aristas: list[np.ndarray], tol: float | None = None) -> Evaluacion:
    tol = tolerancia(trazos) if tol is None else tol
    tr = [remuestreado(t) for t in trazos]
    ar = np.vstack([remuestrear(a) for a in aristas]) if aristas else np.zeros((0, 2))
    todos = np.vstack(tr)
    d_tr = distancias(todos, ar)
    err = np.array([d.mean() for d in np.split(d_tr, np.cumsum([len(t) for t in tr])[:-1])])
    d_ar = distancias(ar, todos) if len(ar) else np.zeros(0)
    sin_trazo = float((d_ar > tol).mean()) if len(d_ar) else 1.0
    chamfer = float(d_tr.mean() + (d_ar.mean() if len(d_ar) else 0.0))
    return Evaluacion(explicado=err < tol, error_trazos=err, aristas_sin_trazo=sin_trazo, chamfer=chamfer)


def evaluar(trazos: list[Trazo], pieza: Part | None, camara: Camara, tol: float | None = None) -> Evaluacion:
    aristas = camara.aristas_visibles(pieza) if pieza is not None else []
    return evaluar_aristas(trazos, aristas, tol)


ALAMBRE = 0.8          # parte de las aristas ocultas que tiene que estar dibujada para que sea un dibujo «en alambre»


def sobre_ocultas(trazos: list[Trazo], explicado: np.ndarray, pieza: Part, camara: Camara, tol: float) -> np.ndarray:
    """Por trazo: ¿está explicado contando también las aristas ocultas? Quien dibuja una caja «en alambre»
    dibuja las doce, y las de detrás no son otra operación. Solo cuentan si el dibujo es de verdad en alambre
    (casi todas las ocultas están dibujadas) o si con ellas ya no queda nada por explicar: una arista oculta
    suelta puede coincidir en la pantalla con la de una operación nueva."""
    if explicado.all():
        return explicado
    ocultas = [remuestrear(a) for a in camara.aristas_visibles(pieza, ocultas=True)]
    if not ocultas:
        return explicado
    tr, oc = [remuestreado(t) for t in trazos], np.vstack(ocultas)
    vistas = np.vstack([remuestrear(a) for a in camara.aristas_visibles(pieza)])
    claras = oc[distancias(oc, vistas) > 1.5 * tol]      # en una placa fina, las ocultas van pegadas a las visibles
    if len(claras) < max(5 * tol, 0.15 * len(oc)):
        return explicado
    todas = np.vstack([oc, vistas])
    con = explicado | np.array([distancias(t, todas).mean() < tol for t in tr], bool)
    dibujadas = float((distancias(claras, np.vstack(tr)) < tol).mean())
    return con if con.all() or dibujadas > ALAMBRE else explicado


def lectura_fiable(reclamados: set[int], explicados: set[int]) -> bool:
    """Regla de Free2CAD: si la geometría corrige más de la mitad del grupo que la lectura
    reclamaba, la lectura se descarta y esos trazos se quedan como dibujo."""
    if not reclamados:
        return False
    cambian = len(reclamados ^ explicados)
    return cambian <= len(reclamados) / 2
