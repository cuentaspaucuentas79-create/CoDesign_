"""La sesión de dibujo de la tableta: trazos, lectura en cada pausa, ✓/✗ y SolidWorks.

Sin red ni hilos: el servidor (`servidor.py`) la llama desde su bucle y lanza `leer` en un hilo
aparte con una foto del estado (`foto()`), para no bloquear la llegada de trazos.

Flujo: el dibujante dibuja; en cada pausa se lee UNA operación nueva (`busqueda.siguiente_operacion`)
y se propone como fantasma. ✓ la añade al programa (y a SolidWorks); ✗ la descarta y enseña la
siguiente lectura; una lectura descartada no vuelve a proponerse.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import count

import numpy as np

from .busqueda import Candidata, siguiente_operacion
from .programa import Extrusion, Programa
from .trazos import preparar
from .vista import Camara

CAMARA = Camara()
REJILLA_MM = 10.0                    # lado de un cuadro de la rejilla isométrica, en mm de la pieza
ESCALA_ISO = float(np.sqrt(2 / 3))   # mm de pantalla por mm de pieza en la proyección isométrica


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
                "operaciones": self.programa.describir(), "n_trazos": len(self.trazos)}

    def mensaje_propuesta(self) -> dict:
        if not self.candidatas:
            return {"t": "propuesta", "id": None}
        c = self.candidatas[0]
        return {"t": "propuesta", "id": f"p{self.generacion}_{len(self.rechazadas)}",
                "texto": c.operacion.describir(), "dudosa": not c.fiable,
                "alternativas": len(self.candidatas) - 1,
                "fantasma": _lineas(c.programa.compilar())}
