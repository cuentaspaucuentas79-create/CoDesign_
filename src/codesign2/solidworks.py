"""Del programa confirmado al árbol de operaciones de SolidWorks: el plan, sin SolidWorks.

Cada operación del programa pasa a ser un croquis en uno de los tres planos base de SolidWorks,
desplazado hasta la cara (inicio con desplazamiento), y una extrusión o un corte ciegos. La cara
se elige por geometría (su normal y su distancia al origen), nunca por el nombre o el índice
interno de una cara de SolidWorks, que cambian al reconstruir. Así el árbol queda con una
operación por operación del programa, en el mismo orden.

Convenciones (coordenadas de la pieza = coordenadas de SolidWorks, en mm):
- normal ±Z → plano 0 (Alzado/Front, XY): croquis (x, y) = (X, Y); su normal es +Z.
- normal ±Y → plano 1 (Planta/Top, XZ):   croquis (x, y) = (X, -Z); su normal es +Y.
- normal ±X → plano 2 (Vista lateral/Right, YZ): croquis (x, y) = (-Z, Y); su normal es +X.
Son las convenciones habituales de SolidWorks; las tres están VERIFICADAS en SolidWorks 2020 SP5
(20/12/2026, `scripts/probar_solidworks.py --caras`: saliente y corte en las seis caras).

Este módulo es puro Python (se prueba en cualquier sistema). Lo ejecuta `solidworks_com.py` en Windows.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

from .programa import Circ, Contorno, Extrusion, Programa, Rect, como_contorno

PLANOS = {  # eje de la normal → (índice del plano base, normal del plano, ejes del croquis en 3D)
    2: (0, np.array([0, 0, 1.0]), np.array([1, 0, 0.0]), np.array([0, 1, 0.0])),
    1: (1, np.array([0, 1, 0.0]), np.array([1, 0, 0.0]), np.array([0, 0, -1.0])),
    0: (2, np.array([1, 0, 0.0]), np.array([0, 0, -1.0]), np.array([0, 1, 0.0])),
}

# Con «Y arriba» (la tableta): la pieza se gira para que en SolidWorks se vea como en la tableta. El núcleo
# tiene Z arriba y la cámara de la tableta mira desde (1, -1, 1); SolidWorks tiene Y arriba y su isométrica
# mira desde (1, 1, 1). Giro núcleo → SolidWorks: (x, y, z) ↦ (x, z, −y). Aquí, cada plano base de
# SolidWorks con su normal y sus ejes de croquis escritos en coordenadas del NÚCLEO:
#   Alzado (Z_sw = −y), Planta (Y_sw = z), Vista lateral (X_sw = x).
# Prueba real de Pau (23/12): sin el giro, la cara larga dibujada en un eje salía en otro.
PLANOS_Y_ARRIBA = {
    1: (0, np.array([0, -1, 0.0]), np.array([1, 0, 0.0]), np.array([0, 0, 1.0])),
    2: (1, np.array([0, 0, 1.0]), np.array([1, 0, 0.0]), np.array([0, 1, 0.0])),
    0: (2, np.array([1, 0, 0.0]), np.array([0, 1, 0.0]), np.array([0, 0, 1.0])),
}


def a_solidworks(p, y_arriba: bool):
    """Punto o vector del núcleo en coordenadas de SolidWorks."""
    x, y, z = np.asarray(p, float)
    return np.array([x, z, -y]) if y_arriba else np.array([x, y, z])


@dataclass
class PasoSW:
    nombre: str              # nombre legible de la operación en el árbol
    plano: int               # 0 Alzado, 1 Planta, 2 Vista lateral (por posición, no por nombre: idioma)
    desplazamiento: float    # mm a lo largo de la normal del plano base hasta la cara
    croquis: dict            # {"tipo": "rect", "x1", "y1", "x2", "y2"} o {"tipo": "circ", "x", "y", "r"}
                             # o {"tipo": "contorno", "lazos": [[["L"|"A"|"S", [x, y], ...], ...], ...]} (mm)
    operacion: str           # "extrusion" | "corte"
    hacia_normal: bool       # True: hacia la normal del plano base; False: al revés
    profundidad: float       # mm


def _plano_de(op: Extrusion, planos=PLANOS) -> tuple[int, np.ndarray, np.ndarray, np.ndarray, int]:
    n = np.asarray(op.cara.normal, float)
    eje = int(np.argmax(np.abs(n)))
    if abs(abs(n[eje]) - 1) > 1e-6:
        raise NotImplementedError(f"cara inclinada (normal {op.cara.normal}): todavía no se traduce")
    idx, nb, ex, ey = planos[eje]
    signo = int(np.sign(n @ nb))
    return idx, nb, ex, ey, signo


def _lazos(p, a_croquis) -> list:
    """El contorno y sus agujeros como listas de tramos en coordenadas del croquis; un círculo, [["C", centro, r]]."""
    if isinstance(p, Circ):
        return [[["C", a_croquis((p.cu, p.cv)), float(p.r)]]]
    c = como_contorno(p, p.huecos if isinstance(p, Contorno) else ())
    propio = [[t, *(a_croquis(q) for q in pts)] for t, *pts in c.tramos]
    return [propio, *(lazo for h in c.huecos for lazo in _lazos(h, a_croquis))]


def plan(programa: Programa, y_arriba: bool = False) -> list[PasoSW]:
    """Pasos de SolidWorks. y_arriba=True gira la pieza para que se vea en SolidWorks como en la tableta."""
    pasos = []
    cuenta = {"Saliente": 0, "Cajera": 0, "Taladro": 0}
    for op in programa.operaciones:
        idx, nb, ex, ey, signo = _plano_de(op, PLANOS_Y_ARRIBA if y_arriba else PLANOS)
        desplazamiento = float(np.asarray(op.cara.punto) @ nb)
        p = op.perfil
        if isinstance(p, Rect):
            esquinas = op.cara.a_3d([(p.cu - p.a / 2, p.cv - p.b / 2), (p.cu + p.a / 2, p.cv + p.b / 2)])
            (x1, x2), (y1, y2) = esquinas @ ex, esquinas @ ey
            croquis = {"tipo": "rect", "x1": float(x1), "y1": float(y1), "x2": float(x2), "y2": float(y2)}
        elif isinstance(p, Contorno):
            def a_croquis(q, cara=op.cara, ex=ex, ey=ey):
                c = cara.a_3d([q])[0]
                return [round(float(c @ ex), 6), round(float(c @ ey), 6)]
            croquis = {"tipo": "contorno", "lazos": _lazos(p, a_croquis)}
        else:
            c = op.cara.a_3d([(p.cu, p.cv)])[0]
            croquis = {"tipo": "circ", "x": float(c @ ex), "y": float(c @ ey), "r": float(p.r)}
        suma = op.modo == "suma"
        tipo = "Saliente" if suma else ("Taladro" if isinstance(p, Circ) else "Cajera")
        if pasos:
            cuenta[tipo] += 1
        pasos.append(PasoSW(
            nombre=f"{tipo}{cuenta[tipo]}" if pasos else "Base",
            plano=idx, desplazamiento=round(desplazamiento, 6), croquis=croquis,
            operacion="extrusion" if suma else "corte",
            hacia_normal=(signo > 0) == suma,     # suma: hacia fuera de la cara; resta: hacia dentro
            profundidad=float(op.distancia)))
    return pasos


def plan_dict(programa: Programa) -> list[dict]:
    return [asdict(p) for p in plan(programa)]
