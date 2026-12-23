"""Conjunto: varias piezas, cada una con su programa, y las uniones que se leen de la geometría.

Cada pieza lleva su posición (`Pose`); por defecto, la del dibujo, así que un conjunto leído de un
solo dibujo ya está colocado. En los ensamblajes de la tableta la pone el dibujante. Las uniones se infieren con reglas sobre el
núcleo, nunca se inventan:

- atornillada: taladros coaxiales del mismo diámetro en piezas que se tocan → tornillo y tuerca
  normalizados, con la métrica sacada del diámetro de paso (ISO 273, serie media);
- eje: un cilindro saliente de una pieza concéntrico con un taladro de otra;
- apoyo: caras planas enfrentadas y en contacto entre dos piezas.

Además se comprueban interferencias: dos piezas que comparten volumen son un error del dibujo
o de la lectura, y se dice en vez de taparlo.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from itertools import combinations

import numpy as np
from build123d import GeomType, Location, Part, Plane, Vector

from .programa import Circ, Extrusion, Programa

# Diámetro de paso (ISO 273, serie media) → métrica. Paso de rosca gruesa para la tuerca.
PASO_A_METRICA = [(3.4, 3), (4.5, 4), (5.5, 5), (6.6, 6), (9.0, 8), (11.0, 10), (13.5, 12), (15.5, 14), (17.5, 16)]
PASO_ROSCA = {3: 0.5, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0, 16: 2.0}
LARGOS = [8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60, 65, 70, 80, 90, 100, 110, 120, 130, 140, 150]
TOL = 0.2   # mm: coaxialidad, contacto, diámetros


@dataclass(frozen=True)
class Pose:
    """Dónde está una pieza en el conjunto: p ↦ r·p + t. r por filas; mm. Coordenadas del núcleo (Z arriba)."""
    r: tuple[float, ...] = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    t: tuple[float, float, float] = (0.0, 0.0, 0.0)

    @property
    def rot(self) -> np.ndarray:
        return np.array(self.r, float).reshape(3, 3)

    def punto(self, p) -> np.ndarray:
        return np.asarray(p, float) @ self.rot.T + np.array(self.t, float)

    def vector(self, v) -> np.ndarray:
        return np.asarray(v, float) @ self.rot.T

    def a_local(self, p) -> np.ndarray:
        return (np.asarray(p, float) - np.array(self.t, float)) @ self.rot

    def vector_a_local(self, v) -> np.ndarray:
        return np.asarray(v, float) @ self.rot

    def movida(self, d) -> "Pose":
        return Pose(self.r, tuple(round(float(a + b), 6) for a, b in zip(self.t, d)))

    def lugar(self) -> Location:
        r = self.rot
        return Location(Plane(origin=Vector(*self.t), x_dir=Vector(*r[:, 0]), z_dir=Vector(*r[:, 2])))


@dataclass(frozen=True)
class Pieza:
    nombre: str
    programa: Programa = field(default_factory=Programa)
    pose: Pose = Pose()

    def con(self, op: Extrusion) -> "Pieza":
        return replace(self, programa=self.programa.con(op))


@dataclass(frozen=True)
class Taladro:
    pieza: str
    centro: np.ndarray        # punto del eje en la cara de entrada
    eje: np.ndarray           # unitario, hacia dentro de la pieza
    diametro: float
    profundidad: float


@dataclass
class Union:
    tipo: str                 # "atornillada" | "eje" | "apoyo"
    piezas: tuple[str, str]
    datos: dict
    origen: str = "codigo"    # lo calculó el código a partir de la geometría

    def describir(self) -> str:
        a, b = self.piezas[0], self.piezas[-1]
        if self.tipo == "atornillada":
            return (f"Atornillada {'–'.join(self.piezas)}: {self.datos['tornillo']} + {self.datos['tuerca']}"
                    f" en {self.datos['punto']}")
        if self.tipo == "eje":
            return f"Eje {a}–{b}: Ø{self.datos['diametro']:.1f} mm en {self.datos['punto']}"
        return f"Apoyo {a}–{b}: {self.datos['area_mm2']:.0f} mm² de contacto, normal {self.datos['normal']}"


def metrica_de_paso(diametro: float) -> int | None:
    """Métrica cuyo diámetro de paso (serie media) es el más cercano, si lo es de verdad (±0,4 mm)."""
    d, m = min(PASO_A_METRICA, key=lambda x: abs(x[0] - diametro))
    return m if abs(d - diametro) <= 0.4 else None


def largo_tornillo(agarre: float, m: int) -> int | None:
    """Largo normalizado para atravesar `agarre` mm y una tuerca (0,8·d) con dos hilos que sobresalgan."""
    minimo = agarre + 0.8 * m + 2 * PASO_ROSCA[m]
    return next((l for l in LARGOS if l >= minimo), None)


@dataclass(frozen=True)
class Conjunto:
    piezas: tuple[Pieza, ...] = ()

    # --- edición --------------------------------------------------------------------------------
    def pieza(self, nombre: str) -> Pieza:
        return next(p for p in self.piezas if p.nombre == nombre)

    def con_operacion(self, op: Extrusion, pieza: str | None = None) -> "Conjunto":
        """Añade la operación a una pieza existente, o a una pieza nueva si `pieza` no existe o es None."""
        if pieza is None:
            pieza = f"Pieza{len(self.piezas) + 1}"
        if any(p.nombre == pieza for p in self.piezas):
            return replace(self, piezas=tuple(p.con(op) if p.nombre == pieza else p for p in self.piezas))
        return replace(self, piezas=self.piezas + (Pieza(pieza, Programa((op,))),))

    def pieza_de_cara(self, op: Extrusion) -> str | None:
        """La pieza sobre cuya superficie está la cara base de la operación (o None: el suelo)."""
        punto = np.asarray(op.cara.a_3d([(op.perfil.cu, op.perfil.cv)])[0])
        mejor, dmin = None, TOL
        for nombre, solido in self.compilar().items():
            for f in solido.faces():
                if f.geom_type != GeomType.PLANE:
                    continue
                n = np.array(tuple(f.normal_at()))
                if np.allclose(n, op.cara.normal, atol=1e-6) and abs((punto - np.array(tuple(f.center()))) @ n) < TOL:
                    d = f.distance_to(tuple(punto))
                    if d < dmin:
                        mejor, dmin = nombre, d
        return mejor

    # --- núcleo ---------------------------------------------------------------------------------
    def compilar(self) -> dict[str, Part]:
        return {p.nombre: p.programa.compilar() if p.pose == Pose() else p.programa.compilar().moved(p.pose.lugar())
                for p in self.piezas if p.programa.operaciones}

    def como_programa(self) -> Programa:
        """Todas las operaciones en un solo programa: el contexto para leer la siguiente operación."""
        return Programa(tuple(op for p in self.piezas for op in p.programa.operaciones))

    def interferencias(self, minimo_mm3: float = 1.0) -> list[tuple[str, str, float]]:
        s = self.compilar()
        salida = []
        for a, b in combinations(s, 2):
            comun = s[a] & s[b]
            v = comun.volume if comun is not None else 0.0
            if v > minimo_mm3:
                salida.append((a, b, round(v, 1)))
        return salida

    def taladros(self) -> list[Taladro]:
        out = []
        for p in self.piezas:
            for op in p.programa.operaciones:
                if op.modo == "resta" and isinstance(op.perfil, Circ):
                    c = p.pose.punto(op.cara.a_3d([(op.perfil.cu, op.perfil.cv)])[0])
                    n = p.pose.vector(op.cara.normal)
                    out.append(Taladro(p.nombre, c, -n / np.linalg.norm(n), 2 * op.perfil.r, op.distancia))
        return out

    # --- uniones --------------------------------------------------------------------------------
    def uniones(self) -> list[Union]:
        solidos = self.compilar()
        tocan = {(a, b) for a, b in combinations(solidos, 2) if solidos[a].distance_to(solidos[b]) < TOL}
        tocan |= {(b, a) for a, b in tocan}
        out = self._atornilladas(tocan) + self._ejes(tocan) + self._apoyos(solidos, tocan)
        return out

    def _atornilladas(self, tocan) -> list[Union]:
        hs = self.taladros()
        grupos: list[list[Taladro]] = []
        for h in hs:
            for g in grupos:
                r = g[0]
                lateral = (h.centro - r.centro) - ((h.centro - r.centro) @ r.eje) * r.eje
                if abs(abs(h.eje @ r.eje) - 1) < 1e-6 and np.linalg.norm(lateral) < TOL \
                        and abs(h.diametro - r.diametro) < TOL:
                    g.append(h)
                    break
            else:
                grupos.append([h])
        out = []
        for g in grupos:
            eje = g[0].eje
            # tramo de cada taladro a lo largo del eje común; las piezas, en el orden en que las cruza el tornillo
            tramos = [((h.centro - g[0].centro) @ eje, (h.centro - g[0].centro) @ eje + h.profundidad * (h.eje @ eje))
                      for h in g]
            orden = sorted(range(len(g)), key=lambda i: min(tramos[i]))
            nombres = list(dict.fromkeys(g[i].pieza for i in orden))
            if len(nombres) < 2 or not all((a, b) in tocan for a, b in zip(nombres, nombres[1:])):
                continue
            ini = min(min(t) for t in tramos)
            agarre = max(max(t) for t in tramos) - ini
            m = metrica_de_paso(g[0].diametro)
            datos = {"punto": tuple(round(float(x), 6) for x in g[0].centro + ini * eje),
                     "eje": tuple(round(float(x), 9) for x in eje), "agarre_mm": round(agarre, 2),
                     "diametro_paso": g[0].diametro}
            if m is None:
                datos.update(tornillo=f"tornillo para Ø{g[0].diametro:.1f} (sin métrica normalizada)",
                             tuerca="sin decidir", problema="el diámetro no es un paso normalizado ISO 273")
            else:
                largo = largo_tornillo(agarre, m)
                datos.update(metrica=m, largo=largo, tornillo=f"ISO 4762 M{m}x{largo}",
                             tuerca=f"ISO 4032 M{m}", arandelas=f"2 × ISO 7089 {m}")
            out.append(Union("atornillada", tuple(nombres), datos))
        return out

    def _ejes(self, tocan) -> list[Union]:
        out = []
        hs = self.taladros()
        for p in self.piezas:
            for op in p.programa.operaciones:
                if op.modo != "suma" or not isinstance(op.perfil, Circ) or op is p.programa.operaciones[0]:
                    continue
                c = p.pose.punto(op.cara.a_3d([(op.perfil.cu, op.perfil.cv)])[0])
                n = p.pose.vector(op.cara.normal)
                for h in hs:
                    if h.pieza == p.nombre or (p.nombre, h.pieza) not in tocan:
                        continue
                    lateral = (h.centro - c) - ((h.centro - c) @ n) * n
                    if abs(abs(h.eje @ n) - 1) < 1e-6 and np.linalg.norm(lateral) < TOL \
                            and h.diametro >= 2 * op.perfil.r - TOL:
                        out.append(Union("eje", (p.nombre, h.pieza), {
                            "diametro": 2 * op.perfil.r, "holgura": round(h.diametro - 2 * op.perfil.r, 3),
                            "punto": tuple(round(float(x), 2) for x in c)}))
        return out

    def _apoyos(self, solidos, tocan) -> list[Union]:
        out = []
        for a, b in combinations(solidos, 2):
            if (a, b) not in tocan:
                continue
            area, normal, punto = 0.0, None, None
            for fa in solidos[a].faces():
                if fa.geom_type != GeomType.PLANE:
                    continue
                na = np.array(tuple(fa.normal_at()))
                for fb in solidos[b].faces():
                    if fb.geom_type != GeomType.PLANE:
                        continue
                    nb = np.array(tuple(fb.normal_at()))
                    if not np.allclose(na, -nb, atol=1e-6):
                        continue
                    d = float((np.array(tuple(fa.center())) - np.array(tuple(fb.center()))) @ na)
                    if abs(d) > TOL:
                        continue
                    try:                             # las dos, en el mismo plano exacto: con giros queda polvo numérico
                        comun = fa & fb.moved(Location(Vector(*(d * na))))
                        s = comun.area if comun is not None else 0.0
                    except Exception:  # noqa: BLE001 — una intersección degenerada no es un apoyo
                        s = 0.0
                    if s > area:
                        area, normal = s, tuple(round(float(x), 9) for x in na)
                        punto = tuple(round(float(x), 6) for x in tuple(comun.center()))
            if area > 1.0:
                out.append(Union("apoyo", (a, b), {"area_mm2": round(area, 1), "normal": normal,
                                                   "punto": punto}))
        return out

    def lista_de_materiales(self) -> list[tuple[str, int]]:
        cuenta: dict[str, int] = {}
        for p in self.piezas:
            cuenta[f"{p.nombre} (fabricada)"] = 1
        for u in self.uniones():
            if u.tipo == "atornillada" and "metrica" in u.datos:
                for clave in ("tornillo", "tuerca"):
                    cuenta[u.datos[clave]] = cuenta.get(u.datos[clave], 0) + 1
                cuenta[f"ISO 7089 {u.datos['metrica']}"] = cuenta.get(f"ISO 7089 {u.datos['metrica']}", 0) + 2
        return sorted(cuenta.items())


# ---------------------------------------------------------------- leer el conjunto
@dataclass
class Propuesta:
    """Una lectura de la siguiente operación y a qué pieza va. Para una suma sobre una pieza hay
    siempre dos propuestas: crece esa pieza, o empieza una pieza nueva apoyada en ella. La geometría
    no las distingue: decide el dibujante (✓ a la primera, ✗ enseña la otra)."""
    candidata: object          # busqueda.Candidata
    pieza: str                 # destino (existente o nueva)
    nueva: bool

    def aplicar(self, c: Conjunto) -> Conjunto:
        return c.con_operacion(self.candidata.operacion, self.pieza)


def leer_siguiente(c: Conjunto, trazos, camara=None, k: int = 3) -> list[Propuesta]:
    from .busqueda import siguiente_operacion
    from .vista import Camara
    camara = camara or Camara()
    nueva = f"Pieza{len(c.piezas) + 1}"
    salida = []
    for cand in siguiente_operacion(c.como_programa(), trazos, camara, k=k):
        destino = c.pieza_de_cara(cand.operacion)
        if destino is None:
            salida.append(Propuesta(cand, nueva, True))
        elif cand.operacion.modo == "suma":
            salida += [Propuesta(cand, destino, False), Propuesta(cand, nueva, True)]
        else:
            salida.append(Propuesta(cand, destino, False))
    return salida
