"""Un ensamblaje de la tableta: qué piezas de la biblioteca lleva, cuántas veces y dónde está cada una.

Las piezas van por referencia: al editar una, cambia en todos los ensamblajes. Las uniones y la tornillería las deduce
`conjunto.py` de la geometría. Para que las caras lleguen a tocarse y los taladros a coincidir moviendo con el dedo hay
un imán: al soltar, taladros iguales casi alineados se alinean, y caras casi en contacto o casi a ras se juntan.
Posiciones en coordenadas del núcleo (Z arriba, mm).
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from functools import lru_cache

import numpy as np

from .conjunto import TOL, Conjunto, Pieza, Pose
from .croquis import geometria
from .ensamblaje import plan_ensamblaje, solido
from .programa import Circ, Programa

EJES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 0.0, 1.0), "Z": (0.0, -1.0, 0.0)}     # los de SolidWorks, en el núcleo
IMAN_MM = 3.0
SEPARACION_MM = 20.0


@dataclass(frozen=True)
class Instancia:
    id: str
    pieza: str                 # id en la biblioteca
    n: int                     # «Placa-1», «Placa-2», como en SolidWorks
    pose: Pose = Pose()


@dataclass
class Rasgos:
    planos: list[tuple[np.ndarray, np.ndarray]]                 # (normal, puntos de la cara)
    cilindros: list[tuple[np.ndarray, np.ndarray, float, bool]]  # (punto del eje, eje, radio, ¿agujero?)
    puntos: np.ndarray


@lru_cache(maxsize=256)
def geometria_de(programa: Programa) -> dict:
    return geometria(programa.compilar())


@lru_cache(maxsize=256)
def rasgos(programa: Programa) -> Rasgos:
    g, planos = geometria_de(programa), []
    for c in g["caras"]:
        v = np.array(c["v"], float)
        if c["i"] is not None:
            a, b, d = v[c["t"][0]]
            n = np.cross(b - a, d - a)
            planos.append((n / np.linalg.norm(n), v))
    cil = []
    for op in programa.operaciones:
        if isinstance(op.perfil, Circ):
            n = np.asarray(op.cara.normal, float)
            cil.append((op.cara.a_3d([(op.perfil.cu, op.perfil.cv)])[0], n, op.perfil.r, op.modo == "resta"))
    return Rasgos(planos, cil, np.vstack([np.array(c["v"], float) for c in g["caras"]]))


def _caja(programa: Programa, pose: Pose) -> tuple[np.ndarray, np.ndarray]:
    p = pose.punto(rasgos(programa).puntos)
    return p.min(0), p.max(0)


def _solapan(a: np.ndarray, b: np.ndarray, n: np.ndarray, margen: float) -> bool:
    """¿Se solapan (cajas) las sombras de a y b sobre el plano de normal n?"""
    u = np.cross(n, (1, 0, 0) if abs(n[0]) < 0.9 else (0, 1, 0))
    u /= np.linalg.norm(u)
    for e in (u, np.cross(n, u)):
        x, y = a @ e, b @ e
        if min(x.max(), y.max()) - max(x.min(), y.min()) < margen:
            return False
    return True


def iman(programa: Programa, pose: Pose, otras: list[tuple[Programa, Pose]], libres=None, alcance: float = IMAN_MM) -> Pose:
    """La posición con lo que casi encaja, encajado. `libres`: direcciones en las que se ha movido (por defecto, todas):
    el imán no mueve la pieza en las demás, salvo que se haya deslizado hasta quedar justo encima de otra: entonces se
    cierra el hueco. Primero taladros, luego caras en contacto, luego caras a ras."""
    if libres is None:
        P = np.eye(3)
    else:
        q, r = np.linalg.qr(np.array(libres, float).reshape(-1, 3).T)
        q = q[:, np.abs(np.diag(r)) > 1e-6]
        P = q @ q.T
    mia = rasgos(programa)

    def valido(s): return np.linalg.norm(s) <= alcance and np.linalg.norm(s - P @ s) < 1e-3

    def cilindros():
        for c, e, r, hueco in mia.cilindros:
            c, e = pose.punto(c), pose.vector(e)
            for prog, po in otras:
                ra = rasgos(prog)
                if not _solapan(pose.punto(mia.puntos), po.punto(ra.puntos), e, 1.0):
                    continue
                for c2, e2, r2, hueco2 in ra.cilindros:
                    c2, e2 = po.punto(c2), po.vector(e2)
                    if abs(abs(e @ e2) - 1) > 1e-6 or not (hueco or hueco2):
                        continue
                    if hueco and hueco2 and abs(r - r2) > TOL / 2 or hueco != hueco2 and (r2 if hueco else r) > (r if hueco else r2) + TOL / 2:
                        continue                         # agujeros distintos, o un eje que no cabe
                    s = (c2 - c) - ((c2 - c) @ e) * e
                    if valido(s):
                        yield s, np.eye(3) - np.outer(e, e)

    def caras(signo):
        for n, v in mia.planos:
            n, v = pose.vector(n), pose.punto(v)
            if np.linalg.norm(P @ n) < 0.999:
                continue
            for prog, po in otras:
                ra = rasgos(prog)
                if signo > 0:                            # a ras: solo con piezas que ya están al lado
                    a, b = pose.punto(mia.puntos), po.punto(ra.puntos)
                    if np.any(a.min(0) > b.max(0) + alcance) or np.any(b.min(0) > a.max(0) + alcance):
                        continue
                for n2, v2 in ra.planos:
                    n2 = po.vector(n2)
                    if n @ n2 * signo < 1 - 1e-6:
                        continue
                    v2 = po.punto(v2)
                    s = ((v2[0] - v[0]) @ n) * n
                    if valido(s) and (signo > 0 or _solapan(v, v2, n, 1.0)):
                        yield s, np.outer(n, n)

    for buscar in (cilindros, lambda: caras(-1), lambda: caras(1)):
        while (ops := list(buscar())):
            s, fijo = min(ops, key=lambda o: np.linalg.norm(o[0]))
            pose, antes = pose.movida(s), P
            P = P - fijo @ P
            if np.allclose(P, antes):
                break
    if libres is not None and round(float(np.trace(q @ q.T))) == 2:
        P = np.eye(3) - q @ q.T                          # la normal del plano por el que se ha deslizado
        if (ops := list(caras(-1))):
            pose = pose.movida(min(ops, key=lambda o: np.linalg.norm(o[0]))[0])      # si ya toca algo, no se mueve
    return pose


@dataclass
class Montaje:
    id: str
    nombre: str
    archivo: str = ""
    instancias: tuple[Instancia, ...] = ()
    version: int = 0
    historia: list[tuple[Instancia, ...]] = field(default_factory=list)

    def instancia(self, id_: str) -> Instancia | None:
        return next((i for i in self.instancias if i.id == id_), None)

    def _cambiar(self, instancias) -> None:
        nuevas = tuple(instancias)
        if nuevas != self.instancias:
            self.historia = [*self.historia[-49:], self.instancias]
            self.instancias = nuevas
            self.version += 1

    def _pose(self, id_: str, pose: Pose) -> None:
        self._cambiar(replace(i, pose=pose) if i.id == id_ else i for i in self.instancias)

    def poner(self, id_: str, pieza: str, programas: dict[str, Programa]) -> Instancia:
        """Otra vez esa pieza, a la derecha de lo que ya hay y sin tocarlo."""
        x = 0.0
        if self.instancias:
            x = max(_caja(programas[i.pieza], i.pose)[1][0] for i in self.instancias) + SEPARACION_MM \
                - _caja(programas[pieza], Pose())[0][0]
        n = 1 + max((i.n for i in self.instancias if i.pieza == pieza), default=0)
        nueva = Instancia(id_, pieza, n, Pose(t=(round(float(x), 3), 0.0, 0.0)))
        self._cambiar((*self.instancias, nueva))
        return nueva

    def mover(self, id_: str, t, programas: dict[str, Programa], libres=None, alcance: float = IMAN_MM) -> None:
        i = self.instancia(id_)
        if i is None:
            return
        otras = [(programas[o.pieza], o.pose) for o in self.instancias if o.id != id_]
        pose = Pose(i.pose.r, tuple(round(float(x), 6) for x in t))
        self._pose(id_, iman(programas[i.pieza], pose, otras, libres, alcance))

    def girar(self, id_: str, eje: str, grados: float, programas: dict[str, Programa]) -> None:
        """Gira la pieza sobre su propio centro, alrededor de un eje de SolidWorks."""
        i = self.instancia(id_)
        if i is None:
            return
        a, k = np.radians(grados), np.array(EJES[eje])
        K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        u, _, vt = np.linalg.svd((np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * K @ K) @ i.pose.rot)
        r = u @ vt                                       # ortogonal del todo: los giros no acumulan error
        r = np.where(np.abs(r - np.round(r)) < 1e-9, np.round(r) + 0.0, r)
        p = rasgos(programas[i.pieza]).puntos
        c = (p.min(0) + p.max(0)) / 2
        t = i.pose.punto(c) - r @ c
        self._pose(id_, Pose(tuple(map(float, r.ravel())), tuple(round(float(x), 6) for x in t)))

    def quitar(self, id_: str) -> None:
        self._cambiar(i for i in self.instancias if i.id != id_)

    def deshacer(self) -> bool:
        if not self.historia:
            return False
        self.instancias = self.historia.pop()
        self.version += 1
        return True

    # ------------------------------------------------------------------ uniones y mensajes
    def conjunto(self, nombres: dict[str, str], programas: dict[str, Programa]) -> Conjunto:
        return Conjunto(tuple(Pieza(f"{nombres[i.pieza]}-{i.n}", programas[i.pieza], i.pose) for i in self.instancias))

    def a_dict(self) -> dict:
        return {"id": self.id, "nombre": self.nombre, "archivo": self.archivo, "instancias": [
            {"id": i.id, "pieza": i.pieza, "n": i.n, "r": list(i.pose.r), "t": list(i.pose.t)} for i in self.instancias]}

    @classmethod
    def desde_dict(cls, d: dict) -> "Montaje":
        return cls(d["id"], d["nombre"], d["archivo"], tuple(
            Instancia(i["id"], i["pieza"], i["n"], Pose(tuple(i["r"]), tuple(i["t"]))) for i in d["instancias"]))


@lru_cache(maxsize=64)
def geometria_normalizada(designacion: str) -> dict:
    return geometria(solido(designacion))


def analizar(c: Conjunto) -> dict:
    """Lo que se deduce de cómo están puestas las piezas: textos, tornillería que se ve e interferencias. Lento: en un hilo."""
    if not c.piezas:
        return {"textos": [], "avisos": [], "tornilleria": [], "normalizadas": {}}
    plan, uniones, cuenta = plan_ensamblaje(c), c.uniones(), {}
    for x in plan.componentes:
        if x.tipo != "pieza":
            cuenta[x.designacion] = cuenta.get(x.designacion, 0) + 1
    apoyos, ejes = (sum(u.tipo == t for u in uniones) for t in ("apoyo", "eje"))
    textos = [f"{n} × {d}" for d, n in sorted(cuenta.items())]
    textos += [f"{apoyos} apoyo{'s' * (apoyos > 1)}"] * bool(apoyos) + [f"{ejes} eje{'s' * (ejes > 1)}"] * bool(ejes)
    avisos = [f"{a} y {b} se pisan: {v:,.0f} mm³".replace(",", ".") for a, b, v in c.interferencias()]
    avisos += [f"Taladros de {'–'.join(u.piezas)}: {u.datos['tornillo']}" for u in uniones
               if u.tipo == "atornillada" and not u.datos.get("largo")]
    return {"textos": textos, "avisos": avisos, "normalizadas": {d: geometria_normalizada(d) for d in cuenta},
            "tornilleria": [{"d": x.designacion, "r": list(x.pose().r), "t": list(x.origen)}
                            for x in plan.componentes if x.tipo != "pieza"]}
