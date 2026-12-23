"""Del conjunto (paso 4) al ensamblaje de SolidWorks: el plan, sin SolidWorks.

El conjunto ya está colocado (todas las piezas en el mismo espacio del dibujo), así que cada pieza
fabricada se construye en su propio archivo con su origen en el origen del dibujo. Las relaciones de
posición se sacan de las uniones que leyó el código, nunca se inventan:

- apoyo → coincidente entre las dos caras planas en contacto (normales opuestas);
- atornillada → concéntrica entre los taladros de las dos piezas (con el giro bloqueado: el tornillo
  no deja girar una placa respecto a otra);
- cada tornillo: concéntrico con el taladro de la pieza por donde entra y la cara de apoyo de la
  cabeza coincidente con la cara de entrada; cada tuerca, igual en la cara de salida.

La primera pieza queda fija. Cada pieza siguiente se coloca con un apoyo y un taladro común con una
pieza ya colocada; si no hay ninguno, se fija donde está y se dice (no se adivina una relación).

Tornillos y tuercas: cotas ISO 4762 (cabeza cilíndrica con hueco hexagonal) e ISO 4032 (tuerca
hexagonal), sin rosca modelada. Toolbox de SolidWorks 2020 no tiene API para generar una medida,
así que se construyen aquí con esas cotas; se pueden cambiar por Toolbox con «Reemplazar componente».

Coordenadas en mm. Cada selector describe una cara en el espacio de SU pieza.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field, replace

import numpy as np

from .conjunto import TOL, Conjunto, Pose, Union
from .solidworks import PasoSW, a_solidworks

# ISO 4762: diámetro de cabeza dk, altura k, entrecaras del hueco s, profundidad del hueco t (máximos/nominales)
ISO_4762 = {3: (5.5, 3, 2.5, 1.3), 4: (7, 4, 3, 2), 5: (8.5, 5, 4, 2.5), 6: (10, 6, 5, 3), 8: (13, 8, 6, 4),
            10: (16, 10, 8, 5), 12: (18, 12, 10, 6), 14: (21, 14, 12, 7), 16: (24, 16, 14, 8)}
# ISO 4032: entrecaras s, altura m
ISO_4032 = {3: (5.5, 2.4), 4: (7, 3.2), 5: (8, 4.7), 6: (10, 5.2), 8: (13, 6.8), 10: (16, 8.4),
            12: (18, 10.8), 14: (21, 12.8), 16: (24, 14.8)}


def area_hexagono(entrecaras: float) -> float:
    return math.sqrt(3) / 2 * entrecaras ** 2


@dataclass(frozen=True)
class Selector:
    """Una cara de una pieza, por geometría (espacio de la pieza, mm)."""
    tipo: str                  # "plano" | "cilindro"
    punto: tuple               # plano: un punto de la cara; cilindro: un punto del eje
    direccion: tuple           # plano: normal hacia fuera; cilindro: eje (el signo no importa)
    radio: float = 0.0


@dataclass
class Componente:
    nombre: str
    tipo: str                  # "pieza" | "tornillo" | "tuerca"
    designacion: str
    pasos: list[PasoSW] | None  # tornillos y tuercas: su árbol; piezas: None (se usa su programa)
    volumen_mm3: float
    origen: tuple              # dónde debe acabar el origen de la pieza en el ensamblaje (mm)
    eje_z: tuple               # hacia dónde debe acabar el +Z de la pieza
    programa: object = None
    r: tuple | None = None     # giro completo (por filas); None: cualquiera con ese eje_z (tornillos y tuercas)

    def pose(self) -> Pose:
        if self.r is not None:
            return Pose(self.r, self.origen)
        z = np.asarray(self.eje_z, float)
        x = np.cross((0, 1, 0) if abs(z[1]) < 0.9 else (1, 0, 0), z)
        x /= np.linalg.norm(x)
        return Pose(tuple(float(a) for a in np.c_[x, np.cross(z, x), z].ravel()), self.origen)


@dataclass
class Relacion:
    tipo: str                  # "coincidente" | "concentrica"
    a: tuple[str, Selector]
    b: tuple[str, Selector]
    bloquear_giro: bool = False
    motivo: str = ""


@dataclass
class PlanEnsamblaje:
    componentes: list[Componente]
    fija: str
    relaciones: list[Relacion]
    avisos: list[str] = field(default_factory=list)
    fijas_extra: list[str] = field(default_factory=list)   # piezas sin relaciones: se fijan donde están

    def resumen(self) -> str:
        n = {t: sum(c.tipo == t for c in self.componentes) for t in ("pieza", "tornillo", "tuerca")}
        return (f"{n['pieza']} piezas, {n['tornillo']} tornillos, {n['tuerca']} tuercas, "
                f"{len(self.relaciones)} relaciones")


# ---------------------------------------------------------------- tornillería
def pasos_tornillo(m: int, largo: float) -> list[PasoSW]:
    """ISO 4762: cara de apoyo de la cabeza en z=0, cabeza hacia +Z, caña hacia −Z."""
    dk, k, s, t = ISO_4762[m]
    return [
        PasoSW("Cabeza", 0, 0.0, {"tipo": "circ", "x": 0.0, "y": 0.0, "r": dk / 2}, "extrusion", True, k),
        PasoSW("Cana", 0, 0.0, {"tipo": "circ", "x": 0.0, "y": 0.0, "r": m / 2}, "extrusion", False, largo),
        PasoSW("Hueco", 0, float(k), {"tipo": "hex", "x": 0.0, "y": 0.0, "s": s}, "corte", False, t),
    ]


def volumen_tornillo(m: int, largo: float) -> float:
    dk, k, s, t = ISO_4762[m]
    return math.pi * (dk / 2) ** 2 * k + math.pi * (m / 2) ** 2 * largo - area_hexagono(s) * t


def pasos_tuerca(m: int) -> list[PasoSW]:
    """ISO 4032: caras en z=0 y z=altura, agujero del diámetro nominal (sin rosca)."""
    s, h = ISO_4032[m]
    return [
        PasoSW("Base", 0, 0.0, {"tipo": "hex", "x": 0.0, "y": 0.0, "s": s}, "extrusion", True, h),
        PasoSW("Agujero", 0, float(h), {"tipo": "circ", "x": 0.0, "y": 0.0, "r": m / 2}, "corte", False, h),
    ]


def volumen_tuerca(m: int) -> float:
    s, h = ISO_4032[m]
    return (area_hexagono(s) - math.pi * (m / 2) ** 2) * h


def solido(designacion: str):
    """El tornillo o la tuerca como sólido del núcleo, para verlo en la tableta: las mismas cotas que en SolidWorks."""
    from build123d import Align, Cylinder, Pos, RegularPolygon, extrude
    norma, medida = designacion.rsplit(" ", 1)
    abajo, arriba = (Align.CENTER, Align.CENTER, Align.MIN), (Align.CENTER, Align.CENTER, Align.MAX)
    if norma == "ISO 4762":
        m, largo = (int(x) for x in medida[1:].split("x"))
        dk, k, s, t = ISO_4762[m]
        hueco = Pos(0, 0, k - t) * extrude(RegularPolygon(s / math.sqrt(3), 6), amount=t)
        return Cylinder(dk / 2, k, align=abajo) + Cylinder(m / 2, largo, align=arriba) - hueco
    m = int(medida[1:])
    s, h = ISO_4032[m]
    return extrude(RegularPolygon(s / math.sqrt(3), 6), amount=h) - Cylinder(m / 2, h, align=abajo)


# ---------------------------------------------------------------- plan
def _v(x) -> tuple:
    return tuple(round(float(a), 9) + 0.0 for a in x)


def _taladro_de(c: Conjunto, pieza: str, union: Union):
    p0, e = np.asarray(union.datos["punto"], float), np.asarray(union.datos["eje"], float)
    for h in c.taladros():
        lateral = (h.centro - p0) - ((h.centro - p0) @ e) * e
        if h.pieza == pieza and np.linalg.norm(lateral) < TOL:
            return h
    raise ValueError(f"no se encuentra el taladro de {pieza} en {union.describir()}")


def _cil(h) -> Selector:
    return Selector("cilindro", _v(h.centro), _v(h.eje), h.diametro / 2)


def _girar_selector(s: Selector) -> Selector:
    return replace(s, punto=_v(a_solidworks(s.punto, True)), direccion=_v(a_solidworks(s.direccion, True)))


def _y_arriba(p: PlanEnsamblaje) -> PlanEnsamblaje:
    """El mismo plan con las piezas y el ensamblaje en los ejes de SolidWorks (Y arriba), como los construye la tableta.
    Tornillos y tuercas no cambian por dentro: solo su sitio."""
    g = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)
    piezas = {c.nombre for c in p.componentes if c.tipo == "pieza"}
    for c in p.componentes:
        c.origen = _v(a_solidworks(c.origen, True))
        if c.r is not None:
            r = g @ np.array(c.r).reshape(3, 3) @ g.T
            c.r, c.eje_z = _v(r.ravel()), _v(r[:, 2])
        else:
            c.eje_z = _v(a_solidworks(c.eje_z, True))
    for r in p.relaciones:
        r.a, r.b = ((n, _girar_selector(s) if n in piezas else s) for n, s in (r.a, r.b))
    return p


def plan_ensamblaje(c: Conjunto, y_arriba: bool = False) -> PlanEnsamblaje:
    """El plan. Los selectores de cada pieza van en el espacio de esa pieza. y_arriba: en los ejes de la tableta."""
    uniones = c.uniones()
    solidos = c.compilar()
    comps = [Componente(p.nombre, "pieza", p.nombre, None, solidos[p.nombre].volume, _v(p.pose.t), _v(p.pose.rot[:, 2]),
                        p.programa, _v(p.pose.r)) for p in c.piezas if p.nombre in solidos]
    poses = {p.nombre: p.pose for p in c.piezas}
    avisos, rel = [], []

    def en_pieza(nombre: str, s: Selector) -> tuple[str, Selector]:
        q = poses[nombre]
        return nombre, replace(s, punto=_v(q.a_local(s.punto)), direccion=_v(q.vector_a_local(s.direccion)))
    atornilladas = [u for u in uniones if u.tipo == "atornillada"]
    apoyos = [u for u in uniones if u.tipo == "apoyo"]

    # piezas: la primera fija, cada siguiente con un apoyo y un taladro común con una ya colocada
    fija = comps[0].nombre
    colocadas, pendientes = {fija}, [x.nombre for x in comps[1:]]
    while pendientes:
        for nombre in pendientes:
            hecho = False
            for ap in apoyos:
                if nombre not in ap.piezas:
                    continue
                otra = ap.piezas[0] if ap.piezas[1] == nombre else ap.piezas[1]
                if otra not in colocadas:
                    continue
                comun = next((u for u in atornilladas if nombre in u.piezas and otra in u.piezas), None)
                if comun is None:
                    continue
                n = np.asarray(ap.datos["normal"], float)     # normal de la cara de ap.piezas[0]
                pa = Selector("plano", ap.datos["punto"], _v(n))
                pb = Selector("plano", ap.datos["punto"], _v(-n))
                rel.append(Relacion("coincidente", en_pieza(ap.piezas[0], pa), en_pieza(ap.piezas[1], pb), motivo=ap.describir()))
                rel.append(Relacion("concentrica", en_pieza(nombre, _cil(_taladro_de(c, nombre, comun))),
                                    en_pieza(otra, _cil(_taladro_de(c, otra, comun))), bloquear_giro=True,
                                    motivo=comun.describir()))
                hecho = True
                break
            if hecho:
                colocadas.add(nombre)
                pendientes.remove(nombre)
                break
        else:
            for nombre in pendientes:
                avisos.append(f"{nombre}: sin apoyo y taladro común con otra pieza; se fija donde está")
            colocadas |= set(pendientes)
            pendientes = []
    sueltas = [x for x in comps[1:] if x.nombre not in {r.a[0] for r in rel} | {r.b[0] for r in rel}]
    fijas_extra = [x.nombre for x in sueltas]

    # tornillos y tuercas
    for i, u in enumerate(atornilladas, 1):
        if "metrica" not in u.datos or u.datos["largo"] is None:
            avisos.append(f"{u.describir()}: sin tornillo normalizado, no se monta")
            continue
        m, largo = u.datos["metrica"], u.datos["largo"]
        e = np.asarray(u.datos["eje"], float)
        entrada = np.asarray(u.datos["punto"], float)
        salida = entrada + u.datos["agarre_mm"] * e
        hi, hs = _taladro_de(c, u.piezas[0], u), _taladro_de(c, u.piezas[-1], u)
        t, n = f"Tornillo{i}", f"Tuerca{i}"
        comps.append(Componente(t, "tornillo", u.datos["tornillo"], pasos_tornillo(m, largo),
                                volumen_tornillo(m, largo), _v(entrada), _v(-e)))
        comps.append(Componente(n, "tuerca", u.datos["tuerca"], pasos_tuerca(m), volumen_tuerca(m),
                                _v(salida + ISO_4032[m][1] * e), _v(-e)))
        cana = Selector("cilindro", (0, 0, 0), (0, 0, 1), m / 2)
        rel += [
            Relacion("concentrica", (t, cana), en_pieza(u.piezas[0], _cil(hi)), motivo=f"{t} en su taladro"),
            Relacion("coincidente", (t, Selector("plano", (0, 0, 0), (0, 0, -1))),
                     en_pieza(u.piezas[0], Selector("plano", _v(entrada), _v(-e))), motivo=f"cabeza de {t} apoyada"),
            Relacion("concentrica", (n, cana), en_pieza(u.piezas[-1], _cil(hs)), motivo=f"{n} en su taladro"),
            Relacion("coincidente", (n, Selector("plano", (0, 0, ISO_4032[m][1]), (0, 0, 1))),
                     en_pieza(u.piezas[-1], Selector("plano", _v(salida), _v(e))), motivo=f"{n} apoyada"),
        ]
    p = PlanEnsamblaje(comps, fija, rel, avisos, fijas_extra)
    return _y_arriba(p) if y_arriba else p
