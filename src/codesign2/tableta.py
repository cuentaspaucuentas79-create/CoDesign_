"""La sesión de dibujo de la tableta: trazos, lectura en cada pausa, ✓/✗ y SolidWorks.

Sin red ni hilos: el servidor (`servidor.py`) la llama desde su bucle y lanza `leer` en un hilo
aparte con una foto del estado (`foto()`), para no bloquear la llegada de trazos.

Flujo: el dibujante dibuja; en cada pausa se lee UNA operación nueva (`busqueda.siguiente_operacion`)
y se propone como fantasma. ✓ la añade al programa (y a SolidWorks); ✗ la descarta y enseña la
siguiente lectura; una lectura descartada no vuelve a proponerse.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from itertools import count

import numpy as np

from .busqueda import Candidata, siguiente_operacion
from .programa import Circ, Extrusion, Programa, Rect
from .solidworks import a_solidworks
from .trazos import preparar
from .vista import Camara

CAMARA = Camara()
REJILLA_MM = 10.0                    # lado de un cuadro de la rejilla isométrica, en mm de la pieza
ESCALA_ISO = float(np.sqrt(2 / 3))   # mm de pantalla por mm de pieza en la proyección isométrica


AL_CERO_MM = 2.0                     # un lado de la base dibujado a menos de esto de un eje, va al eje

# Lo que ve el dibujante (textos y ejes dibujados) va SIEMPRE en coordenadas de SolidWorks: Y arriba y el mismo
# 0,0,0. Por dentro el núcleo sigue con Z arriba; la conversión es `a_solidworks(p, True)`.
CARAS_SW = {(1, 0, 0): "derecha (+X)", (-1, 0, 0): "izquierda (−X)", (0, 1, 0): "de arriba (+Y)",
            (0, -1, 0): "de abajo (−Y)", (0, 0, 1): "de delante (+Z)", (0, 0, -1): "de atrás (−Z)"}


def _num(x: float) -> str:
    return f"{round(x, 1) + 0.0:g}".replace(".", ",").replace("-", "−")


def nombre_cara(normal) -> str:
    n = a_solidworks(normal, True)
    return CARAS_SW.get(tuple(int(round(v)) for v in n) if np.abs(n).max() > 0.999 else (), "inclinada")


def describir(op: Extrusion) -> str:
    """La operación con las coordenadas que se ven en SolidWorks."""
    p = op.perfil
    c = a_solidworks(op.cara.a_3d([(p.cu, p.cv)])[0], True)
    centro = " ".join(f"{e} {_num(v)}" + (";" if e != "Z" else "") for e, v in zip("XYZ", c))
    if isinstance(p, Rect):
        # lados con el eje de SolidWorks al que van
        _, u, v, _ = op.cara.marco()
        eje = lambda w: "XYZ"[int(np.argmax(np.abs(a_solidworks(w, True))))]
        forma = f"{_num(p.a)} mm en {eje(u)} × {_num(p.b)} mm en {eje(v)}"
    else:
        forma = f"Ø{_num(2 * p.r)} mm"
    verbo = "Saliente" if op.modo == "suma" else ("Taladro" if isinstance(p, Circ) else "Cajera")
    largo = "alto" if op.modo == "suma" else "fondo"
    return f"{verbo} {forma}, {_num(op.distancia)} mm de {largo}, cara {nombre_cara(op.cara.normal)}, centro {centro}"


def al_cero(op: Extrusion, tol: float = AL_CERO_MM) -> Extrusion:
    """Los lados de la base dibujados casi sobre un eje van exactos al eje: así la pieza se apoya en el 0,0,0."""
    p = op.perfil
    if not isinstance(p, Rect):
        return op
    lados = [0.0 if abs(x) <= tol else x for x in (p.cu - p.a / 2, p.cu + p.a / 2, p.cv - p.b / 2, p.cv + p.b / 2)]
    u0, u1, v0, v1 = lados
    return replace(op, perfil=Rect((u0 + u1) / 2, (v0 + v1) / 2, u1 - u0, v1 - v0))


PARECIDA_MM = 2.0                    # una lectura descartada tampoco vuelve con medidas casi iguales


def parecidas(a: Extrusion, b: Extrusion, tol: float = PARECIDA_MM) -> bool:
    """Misma operación salvo unos pocos mm: misma orientación de cara, modo y tipo de perfil."""
    if a.modo != b.modo or type(a.perfil) is not type(b.perfil):
        return False
    na, nb = np.asarray(a.cara.normal, float), np.asarray(b.cara.normal, float)
    if na @ nb < 0.999:
        return False
    ca, cb = a.cara.a_3d([(a.perfil.cu, a.perfil.cv)])[0], b.cara.a_3d([(b.perfil.cu, b.perfil.cv)])[0]
    medidas = ("a", "b") if hasattr(a.perfil, "a") else ("r",)
    return (np.linalg.norm(ca - cb) <= tol and abs(a.distancia - b.distancia) <= tol
            and all(abs(getattr(a.perfil, m) - getattr(b.perfil, m)) <= tol for m in medidas))


def _lineas(pieza) -> list[list[list[float]]]:
    if pieza is None:
        return []
    return [np.round(a, 2).tolist() for a in CAMARA.aristas_visibles(pieza)]


@dataclass
class Foto:
    """Lo que necesita una lectura, copiado: la sesión puede cambiar mientras se lee."""
    generacion: int
    programa: Programa
    trazos: list[np.ndarray]
    rechazadas: tuple[Extrusion, ...]


@dataclass
class Sesion:
    programa: Programa = field(default_factory=Programa)
    trazos: list[tuple[str, np.ndarray]] = field(default_factory=list)   # (id, puntos (n, 2) en mm)
    rechazadas: list[Extrusion] = field(default_factory=list)
    candidatas: list[Candidata] = field(default_factory=list)            # la primera es la propuesta
    generacion: int = 0                                                  # sube con cada cambio
    _ids: count = field(default_factory=lambda: count(1))

    # ------------------------------------------------------------------ cambios del dibujante
    def trazo(self, id_: str, puntos) -> None:
        p = np.asarray(puntos, float)[:, :2]
        if len(p) >= 2:
            self.trazos.append((id_, p))
            self._cambio()

    def deshacer_trazo(self) -> bool:
        if not self.trazos:
            return False
        self.trazos.pop()
        self._cambio()
        return True

    def nueva(self) -> None:
        self.programa, self.trazos, self.rechazadas = Programa(), [], []
        self._cambio()

    def _cambio(self) -> None:
        self.generacion += 1
        self.candidatas = []

    # ------------------------------------------------------------------ lectura (en un hilo)
    def foto(self) -> Foto | None:
        if not self.trazos:
            return None
        return Foto(self.generacion, self.programa, [p for _, p in self.trazos], tuple(self.rechazadas))

    @staticmethod
    def leer(f: Foto, k: int = 5) -> list[Candidata]:
        """Las lecturas de la siguiente operación, sin las descartadas; las fiables primero."""
        cands = siguiente_operacion(f.programa, preparar(f.trazos), CAMARA, k=k)
        if not f.programa.operaciones:
            for c in cands:
                c.operacion = al_cero(c.operacion)
                c.programa = Programa((c.operacion,))
        return [c for c in cands if c.explica_nuevos and not any(parecidas(c.operacion, r) for r in f.rechazadas)]

    def recibir_lectura(self, f: Foto, cands: list[Candidata]) -> bool:
        """Guarda la lectura si la sesión no ha cambiado mientras se leía."""
        if f.generacion != self.generacion:
            return False
        self.candidatas = cands
        return True

    # ------------------------------------------------------------------ ✓ / ✗
    def confirmar(self) -> Extrusion | None:
        if not self.candidatas:
            return None
        c = self.candidatas[0]
        self.programa = c.programa
        self.generacion += 1
        self.candidatas = []
        return c.operacion

    def rechazar(self) -> None:
        if self.candidatas:
            self.rechazadas.append(self.candidatas.pop(0).operacion)

    def deshacer_operacion(self) -> Extrusion | None:
        if not self.programa.operaciones:
            return None
        op = self.programa.operaciones[-1]
        self.programa = Programa(self.programa.operaciones[:-1])
        self.rechazadas.append(op)            # no volver a proponer lo que se acaba de quitar
        self._cambio()
        return op

    # ------------------------------------------------------------------ mensajes a la tableta
    def mensaje_pieza(self) -> dict:
        return {"t": "pieza", "lineas": _lineas(self.programa.compilar()),
                "operaciones": [f"{i}. {describir(op)}" for i, op in enumerate(self.programa.operaciones, 1)], "n_trazos": len(self.trazos)}

    def mensaje_propuesta(self) -> dict:
        if not self.candidatas:
            return {"t": "propuesta", "id": None}
        c = self.candidatas[0]
        return {"t": "propuesta", "id": f"p{self.generacion}_{len(self.rechazadas)}",
                "texto": describir(c.operacion), "dudosa": not c.fiable,
                "alternativas": len(self.candidatas) - 1,
                "fantasma": _lineas(c.programa.compilar())}
