"""Programa de diseño: la fuente de verdad de una pieza.

Una pieza es una lista ordenada de operaciones legibles. Cada operación es una extrusión
(suma o resta) de un perfil dibujado sobre una cara. La cara se identifica por geometría
(normal y un punto de su plano), nunca por un nombre interno del CAD, para que el mismo
programa pueda traducirse a SolidWorks o a cualquier otro programa.

Unidades: milímetros.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Literal

import numpy as np
from build123d import Circle, Part, Plane, Pos, Rectangle, Vector, extrude

Vec3 = tuple[float, float, float]


@dataclass(frozen=True)
class Cara:
    """Plano de una cara de la pieza: normal hacia fuera y un punto del plano."""
    normal: Vec3
    punto: Vec3

    def marco(self) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """Origen y ejes (u, v, n) del plano. Determinista: el mismo plano da siempre el mismo marco.
        Se calcula una vez por cara (la búsqueda lo pide miles de veces); los vectores son de solo lectura."""
        return _marco(self.normal, self.punto)

    def plano(self) -> Plane:
        o, u, _, n = self.marco()
        return Plane(origin=Vector(*o), x_dir=Vector(*u), z_dir=Vector(*n))

    def a_3d(self, uv) -> np.ndarray:
        o, u, v, _ = self.marco()
        uv = np.atleast_2d(np.asarray(uv, float))
        return o + uv[:, :1] * u + uv[:, 1:2] * v


@lru_cache(maxsize=4096)
def _marco(normal, punto) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    n = np.asarray(normal, float)
    n = n / np.linalg.norm(n)
    ref = np.array([1.0, 0, 0]) if abs(n[0]) < 0.9 else np.array([0, 1.0, 0])
    u = ref - n * (ref @ n)
    u /= np.linalg.norm(u)
    v = np.cross(n, u)
    salida = (np.asarray(punto, float), u, v, n)
    for a in salida:
        a.flags.writeable = False
    return salida


SUELO = Cara(normal=(0.0, 0.0, 1.0), punto=(0.0, 0.0, 0.0))


@dataclass(frozen=True)
class Rect:
    """Rectángulo en coordenadas del plano de la cara: centro (cu, cv) y lados a (en u) y b (en v)."""
    cu: float
    cv: float
    a: float
    b: float

    def contorno(self, n: int = 12) -> np.ndarray:
        u0, u1 = self.cu - self.a / 2, self.cu + self.a / 2
        v0, v1 = self.cv - self.b / 2, self.cv + self.b / 2
        esq = [(u0, v0), (u1, v0), (u1, v1), (u0, v1), (u0, v0)]
        tramos = [np.linspace(esq[i], esq[i + 1], n) for i in range(4)]
        return np.vstack(tramos)

    def describir(self) -> str:
        return f"rectángulo {self.a:.1f} × {self.b:.1f} mm en ({self.cu:.1f}, {self.cv:.1f})"


@dataclass(frozen=True)
class Circ:
    cu: float
    cv: float
    r: float

    def contorno(self, n: int = 48) -> np.ndarray:
        t = np.linspace(0, 2 * np.pi, n)
        return np.c_[self.cu + self.r * np.cos(t), self.cv + self.r * np.sin(t)]

    def describir(self) -> str:
        return f"círculo Ø{2 * self.r:.1f} mm en ({self.cu:.1f}, {self.cv:.1f})"


Perfil = Rect | Circ
Modo = Literal["suma", "resta"]
Origen = Literal["usuario", "lectura", "codigo", "supuesto"]


@dataclass(frozen=True)
class Extrusion:
    """Extrusión de un perfil sobre una cara. «suma» crece hacia fuera; «resta» entra en la pieza."""
    cara: Cara
    perfil: Perfil
    distancia: float
    modo: Modo = "suma"
    origen: Origen = "lectura"

    def solido(self) -> Part:
        plano = self.cara.plano()
        p = self.perfil
        boceto = Rectangle(p.a, p.b) if isinstance(p, Rect) else Circle(p.r)
        boceto = plano * Pos(p.cu, p.cv) * boceto
        d = self.distancia if self.modo == "suma" else -self.distancia
        return extrude(boceto, amount=d)

    def describir(self) -> str:
        verbo = "Saliente" if self.modo == "suma" else ("Taladro" if isinstance(self.perfil, Circ) else "Cajera")
        n = tuple(round(x, 2) for x in self.cara.normal)
        return f"{verbo}: {self.perfil.describir()}, {self.distancia:.1f} mm, sobre la cara de normal {n}"


@dataclass(frozen=True)
class Programa:
    operaciones: tuple[Extrusion, ...] = field(default_factory=tuple)

    def con(self, op: Extrusion) -> "Programa":
        return replace(self, operaciones=self.operaciones + (op,))

    def compilar(self) -> Part | None:
        """El sólido del programa. Los prefijos ya compilados se reutilizan: en cada pausa la búsqueda
        compila decenas de hipótesis que comparten todas la pieza confirmada."""
        return _compilar(self.operaciones)

    def describir(self) -> list[str]:
        return [f"{i + 1}. {op.describir()}" for i, op in enumerate(self.operaciones)]


@lru_cache(maxsize=256)
def _compilar(operaciones: tuple[Extrusion, ...]) -> Part | None:
    if not operaciones:
        return None
    pieza, op = _compilar(operaciones[:-1]), operaciones[-1]
    s = op.solido()
    if pieza is None:
        if op.modo == "resta":
            raise ValueError("La primera operación no puede restar: no hay pieza.")
        return s
    return pieza + s if op.modo == "suma" else pieza - s


# ---------------------------------------------------------------- guardar y leer (JSON)
def a_dict(p: Programa) -> dict:
    ops = []
    for op in p.operaciones:
        perfil = ({"tipo": "rect", "cu": op.perfil.cu, "cv": op.perfil.cv, "a": op.perfil.a, "b": op.perfil.b}
                  if isinstance(op.perfil, Rect) else
                  {"tipo": "circ", "cu": op.perfil.cu, "cv": op.perfil.cv, "r": op.perfil.r})
        ops.append({"cara": {"normal": list(op.cara.normal), "punto": list(op.cara.punto)}, "perfil": perfil,
                    "distancia": op.distancia, "modo": op.modo, "origen": op.origen})
    return {"version": 1, "unidades": "mm", "operaciones": ops}


def desde_dict(d: dict) -> Programa:
    ops = []
    for o in d["operaciones"]:
        pf = o["perfil"]
        perfil = (Rect(pf["cu"], pf["cv"], pf["a"], pf["b"]) if pf["tipo"] == "rect"
                  else Circ(pf["cu"], pf["cv"], pf["r"]))
        cara = Cara(tuple(o["cara"]["normal"]), tuple(o["cara"]["punto"]))
        ops.append(Extrusion(cara, perfil, o["distancia"], o["modo"], o.get("origen", "lectura")))
    return Programa(tuple(ops))
