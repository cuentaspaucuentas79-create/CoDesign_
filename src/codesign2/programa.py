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
from build123d import Circle, Edge, Face, Part, Plane, Pos, Rectangle, Vector, Wire, extrude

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


def _arco(a, m, b, n: int = 24) -> np.ndarray:
    """Puntos del arco que va de a a b pasando por m."""
    a, m, b = (np.asarray(x, float) for x in (a, m, b))
    A = 2 * np.array([m - a, b - a])
    if abs(np.linalg.det(A)) < 1e-9:
        return np.array([a, b])
    c = np.linalg.solve(A, [m @ m - a @ a, b @ b - a @ a])
    r = np.linalg.norm(a - c)
    t0, tm, t1 = (np.arctan2(*(x - c)[::-1]) for x in (a, m, b))
    giro = (t1 - t0) % (2 * np.pi)
    if (tm - t0) % (2 * np.pi) > giro:                 # m no está yendo en sentido antihorario: al revés
        giro -= 2 * np.pi
    t = t0 + np.linspace(0, giro, n)
    return c + r * np.c_[np.cos(t), np.sin(t)]


@dataclass(frozen=True)
class Contorno:
    """Contorno cerrado cualquiera, con sus agujeros. Cada tramo empieza donde acaba el anterior:
    ("L", a, b) recta; ("A", a, medio, b) arco por tres puntos; ("S", a, ..., b) curva libre por esos puntos
    (si a == b, ella sola cierra el contorno). Puntos (u, v) en el plano de la cara."""
    tramos: tuple[tuple, ...]
    huecos: tuple["Perfil", ...] = ()

    def aristas(self) -> list[Edge]:
        salida = []
        for tipo, *pts in self.tramos:
            v = [Vector(*q) for q in pts]
            if tipo == "L":
                salida.append(Edge.make_line(*v))
            elif tipo == "A":
                salida.append(Edge.make_three_point_arc(*v))
            elif pts[0] == pts[-1]:
                salida.append(Edge.make_spline(v[:-1], periodic=True))
            else:
                salida.append(Edge.make_spline(v))
        return salida

    def contorno(self) -> np.ndarray:
        partes = []
        for (tipo, *pts), e in zip(self.tramos, self.aristas()):
            if tipo == "L":
                partes.append(np.linspace(pts[0], pts[1], 8))
            elif tipo == "A":
                partes.append(_arco(*pts))
            else:
                partes.append(np.array([tuple(e.position_at(s))[:2] for s in np.linspace(0, 1, 8 * len(pts))]))
        return np.vstack(partes)

    def cara(self) -> Face:
        return Face(Wire(self.aristas()), [_alambre(h) for h in self.huecos])

    @property
    def caja(self) -> tuple[float, float, float, float]:
        c = self.contorno()
        (u0, v0), (u1, v1) = c.min(0), c.max(0)
        return float(u0), float(u1), float(v0), float(v1)

    @property
    def cu(self) -> float:
        return (self.caja[0] + self.caja[1]) / 2

    @property
    def cv(self) -> float:
        return (self.caja[2] + self.caja[3]) / 2

    def nombre(self) -> str:
        tipos = "".join(t[0] for t in self.tramos)
        n = len(tipos)
        if set(tipos) == {"L"}:
            nombre = {3: "Triángulo", 4: "Cuadrilátero", 5: "Pentágono", 6: "Hexágono", 8: "Octógono"}.get(n, f"Polígono de {n} lados")
            lados = [np.subtract(t[2], t[1]) for t in self.tramos]
            if n == 4 and all(abs(a @ b) < 1e-3 * np.linalg.norm(a) * np.linalg.norm(b) for a, b in zip(lados, lados[1:])):
                nombre = "Rectángulo"
            elif n == 6:                                    # una L también tiene seis lados
                giros = [np.sign(a[0] * b[1] - a[1] * b[0]) for a, b in zip(lados, lados[1:] + lados[:1])]
                nombre = nombre if len(set(giros)) == 1 else "Contorno en L"
        elif set(tipos) == {"S"} and n == 1:
            nombre = "Elipse" if self._es_elipse() else "Curva libre"
        elif tipos in ("LALA", "ALAL") and not self.huecos and self._es_ranura():
            nombre = "Ranura"
        else:
            nombre = f"Contorno de {n} tramos"
        return nombre + (f" con {len(self.huecos)} agujero{'s' if len(self.huecos) > 1 else ''}" if self.huecos else "")

    def _es_elipse(self) -> bool:
        """¿Los puntos de la curva están sobre una misma elipse? (una cónica exacta, no una parecida)"""
        q = np.asarray(self.tramos[0][1:-1], float)
        if len(q) < 8:
            return False
        q = (q - q.mean(0)) / np.abs(q - q.mean(0)).max()
        x, y = q.T
        _, s, vt = np.linalg.svd(np.c_[x * x, x * y, y * y, x, y, np.ones(len(q))], full_matrices=False)
        return bool(s[-1] < 1e-3 and vt[-1][1] ** 2 < 4 * vt[-1][0] * vt[-1][2])

    def _es_ranura(self) -> bool:
        a, b = (np.subtract(t[2], t[1]) for t in self.tramos if t[0] == "L")
        return bool(a @ b < -0.999 * np.linalg.norm(a) * np.linalg.norm(b))

    def describir(self) -> str:
        u0, u1, v0, v1 = self.caja
        return f"{self.nombre().lower()} de {u1 - u0:.1f} × {v1 - v0:.1f} mm en ({self.cu:.1f}, {self.cv:.1f})"


def _alambre(p: "Perfil") -> Wire:
    if isinstance(p, Contorno):
        return Wire(p.aristas())
    if isinstance(p, Circ):
        return (Pos(p.cu, p.cv) * Circle(p.r)).face().outer_wire()
    return (Pos(p.cu, p.cv) * Rectangle(p.a, p.b)).face().outer_wire()


def como_contorno(p: "Perfil", huecos: tuple = ()) -> Contorno:
    """Un rectángulo o un círculo, como contorno al que se le pueden poner agujeros."""
    if isinstance(p, Contorno):
        return replace(p, huecos=tuple(huecos))
    if isinstance(p, Circ):
        a, b, c, d = ((p.cu + p.r * x, p.cv + p.r * y) for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1)))
        return Contorno((("A", a, b, c), ("A", c, d, a)), tuple(huecos))
    u0, u1, v0, v1 = p.cu - p.a / 2, p.cu + p.a / 2, p.cv - p.b / 2, p.cv + p.b / 2
    e = ((u0, v0), (u1, v0), (u1, v1), (u0, v1))
    return Contorno(tuple(("L", e[k], e[(k + 1) % 4]) for k in range(4)), tuple(huecos))


Perfil = Rect | Circ | Contorno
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
        if isinstance(p, Contorno):
            boceto = plano * p.cara()
        else:
            boceto = plano * Pos(p.cu, p.cv) * (Rectangle(p.a, p.b) if isinstance(p, Rect) else Circle(p.r))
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
def _perfil_a_dict(p: Perfil) -> dict:
    if isinstance(p, Rect):
        return {"tipo": "rect", "cu": p.cu, "cv": p.cv, "a": p.a, "b": p.b}
    if isinstance(p, Circ):
        return {"tipo": "circ", "cu": p.cu, "cv": p.cv, "r": p.r}
    return {"tipo": "contorno", "tramos": [[t, *map(list, pts)] for t, *pts in p.tramos],
            "huecos": [_perfil_a_dict(h) for h in p.huecos]}


def _perfil_desde_dict(d: dict) -> Perfil:
    if d["tipo"] == "rect":
        return Rect(d["cu"], d["cv"], d["a"], d["b"])
    if d["tipo"] == "circ":
        return Circ(d["cu"], d["cv"], d["r"])
    return Contorno(tuple((t, *map(tuple, pts)) for t, *pts in d["tramos"]), tuple(map(_perfil_desde_dict, d["huecos"])))


def a_dict(p: Programa) -> dict:
    ops = []
    for op in p.operaciones:
        perfil = _perfil_a_dict(op.perfil)
        ops.append({"cara": {"normal": list(op.cara.normal), "punto": list(op.cara.punto)}, "perfil": perfil,
                    "distancia": op.distancia, "modo": op.modo, "origen": op.origen})
    return {"version": 1, "unidades": "mm", "operaciones": ops}


def desde_dict(d: dict) -> Programa:
    ops = []
    for o in d["operaciones"]:
        perfil = _perfil_desde_dict(o["perfil"])
        cara = Cara(tuple(o["cara"]["normal"]), tuple(o["cara"]["punto"]))
        ops.append(Extrusion(cara, perfil, o["distancia"], o["modo"], o.get("origen", "lectura")))
    return Programa(tuple(ops))
