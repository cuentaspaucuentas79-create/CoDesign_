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

from .busqueda import Candidata, caras_visibles, siguiente_operacion
from .croquis import Croquis, buscar_cara, geometria
from .programa import Cara, Circ, Contorno, Extrusion, Programa, Rect, a_dict, desde_dict
from .solidworks import a_solidworks
from .trazos import preparar
from .verificador import evaluar, todo_dibujado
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


def _medidas(cara: Cara, p) -> tuple[str, str]:
    """(forma, centro) de un perfil, con los ejes de SolidWorks."""
    c = a_solidworks(cara.a_3d([(p.cu, p.cv)])[0], True)
    centro = "centro " + " ".join(f"{e} {_num(v)}" + (";" if e != "Z" else "") for e, v in zip("XYZ", c))
    if isinstance(p, (Rect, Contorno)):
        a, b = (p.a, p.b) if isinstance(p, Rect) else (p.caja[1] - p.caja[0], p.caja[3] - p.caja[2])
        # lados con el eje de SolidWorks al que van
        _, u, v, _ = cara.marco()
        eje = lambda w: "XYZ"[int(np.argmax(np.abs(a_solidworks(w, True))))]
        forma = f"{_num(a)} mm en {eje(u)} × {_num(b)} mm en {eje(v)}"
        if isinstance(p, Contorno):
            forma = f"{p.nombre()}, {forma}"
    else:
        forma = f"Ø{_num(2 * p.r)} mm"
    return forma, centro


def describir(op: Extrusion) -> str:
    """La operación con las coordenadas que se ven en SolidWorks."""
    p = op.perfil
    forma, centro = _medidas(op.cara, p)
    verbo = "Saliente" if op.modo == "suma" else ("Taladro" if isinstance(p, Circ) else "Cajera")
    largo = "alto" if op.modo == "suma" else "fondo"
    return f"{verbo} {forma}, {_num(op.distancia)} mm de {largo}, cara {nombre_cara(op.cara.normal)}, {centro}"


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
    croquis: Croquis | None = None                                       # la cara en la que se dibuja en 2D
    resueltos: dict[str, int] = field(default_factory=dict)              # trazos que ya no se leen (ver abajo)
    literal: bool = False                                                # modo 2D: el trazo tal cual o corregido
    version: int = 0                                                     # sube cuando cambia la pieza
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
        self.croquis, self.resueltos = None, {}
        self.version += 1
        self._cambio()

    def _cambio(self) -> None:
        self.generacion += 1
        self.candidatas = []

    # ------------------------------------------------------------------ lectura (en un hilo)
    def foto(self) -> Foto | None:
        trazos = [p for i, p in self.trazos if i not in self.resueltos]
        if not trazos or self.croquis:
            return None
        return Foto(self.generacion, self.programa, trazos, tuple(self.rechazadas))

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
        vivos = [(i, t) for i, t in self.trazos if i not in self.resueltos]
        if vivos and todo_dibujado(preparar([t for _, t in vivos]), self.programa.compilar(), CAMARA):
            self.resueltos.update({i: len(self.programa.operaciones) for i, _ in vivos})   # vuelven si se deshace
        self.version += 1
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
        self.resueltos = {i: n for i, n in self.resueltos.items() if n <= len(self.programa.operaciones)}
        self.croquis = None
        self.version += 1
        self.rechazadas.append(op)            # no volver a proponer lo que se acaba de quitar
        self._cambio()
        return op

    # ------------------------------------------------------------------ modo 2D sobre una cara
    def abrir_croquis(self, i: int, version: int) -> bool:
        """La cara plana `i` de la pieza que tiene la tableta (`version`); False si la pieza ya es otra."""
        planas = caras_visibles(self.programa.compilar(), None) if self.programa.operaciones else []
        if version != self.version or not 0 <= i < len(planas):
            return False
        previo = self.croquis                        # volver a la misma cara conserva lo dibujado
        self.croquis = Croquis(planas[i], previo.trazos if previo and buscar_cara(planas, previo.plana.cara) == i else [], literal=self.literal)
        self._cambio()
        return True

    def cerrar_croquis(self) -> None:
        self.croquis = None
        self._cambio()

    def trazo_croquis(self, id_: str, puntos) -> None:
        p = np.asarray(puntos, float)[:, :2]
        if self.croquis and len(p) >= 2:
            self.croquis.trazos.append((id_, p))
            self.croquis.perfil, self.croquis.avisado = None, False

    def poner_literal(self, literal: bool) -> None:
        """Formal (la forma corregida) o literal (el trazo tal cual). Lo ya dibujado se vuelve a leer."""
        self.literal, cr = bool(literal), self.croquis
        if cr is None or cr.literal == self.literal:
            return
        cr.literal, cr.avisado = self.literal, False
        if cr.trazos and not cr.leer():
            cr.fuera = False                         # en este modo no se entiende: se vuelve a la cara

    def salir_de_cara(self) -> bool:
        """Al salir de la cara, lo dibujado se queda sobre ella para empujarlo. False si no se entiende todavía
        (se avisa una vez; la segunda salida lo descarta)."""
        cr = self.croquis
        if cr is None:
            return True
        if cr.trazos and cr.leer():
            cr.fuera = True
            return True
        if cr.trazos and not cr.avisado:
            cr.avisado = True
            return False
        self.cerrar_croquis()
        return True

    def confirmar_perfil(self, modo: str, distancia: float | None) -> Extrusion:
        """Hace la operación del perfil leído. distancia None en un corte = pasante. ValueError si no se puede."""
        cr = self.croquis
        if cr is None or cr.perfil is None:
            raise ValueError("No hay ningún perfil que hacer")
        tope = cr.plana.profundidad
        if modo == "resta":
            distancia = tope if distancia is None else min(float(distancia), tope)
        if modo not in ("suma", "resta") or distancia is None or not 0 < float(distancia) < 10000:
            raise ValueError("Falta la profundidad en mm")
        op = Extrusion(cr.plana.cara, cr.perfil, round(float(distancia), 3), modo, "usuario")
        antes = self.programa.compilar()
        nuevo = self.programa.con(op)
        pieza = nuevo.compilar()
        cambio = pieza.volume - antes.volume
        if (cambio if modo == "suma" else -cambio) < 1e-3 or pieza.volume < 1e-3:
            raise ValueError("Ahí no toca la pieza: dibuja sobre el material de la cara")
        if len(pieza.solids()) > len(antes.solids()):
            raise ValueError("Ahí no toca la pieza: dibuja sobre el material de la cara" if modo == "suma"
                             else "Eso dejaría la pieza en dos trozos")
        # Los trazos de la isométrica que explicaban aristas que ahora desaparecen ya están resueltos: si se
        # volvieran a leer, pedirían deshacer lo que se acaba de hacer. Vuelven si se deshace la operación.
        vivos = [(i, t) for i, t in self.trazos if i not in self.resueltos]
        if vivos:
            sueltos = [t for _, t in vivos]
            a, b = evaluar(sueltos, antes, CAMARA).explicado, evaluar(sueltos, pieza, CAMARA).explicado
            self.resueltos.update({i: len(nuevo.operaciones) for (i, _), x, y in zip(vivos, a, b) if x and not y})
        self.programa = nuevo
        self.version += 1
        cr.gastar()
        planas = caras_visibles(pieza, None)
        k = buscar_cara(planas, cr.plana.cara)
        if cr.trazos and k is not None:              # queda otro perfil dibujado en la misma cara: es el siguiente
            cr.plana = planas[k]
            cr.fuera = cr.leer()
        else:
            self.croquis = None
        self._cambio()
        return op

    def mensaje_croquis(self) -> dict:
        cr = self.croquis
        if cr is None:
            return {"t": "croquis", "abierto": False, "literal": self.literal}
        u0, u1, v0, v1 = cr.plana.limites
        esq = cr.a_pantalla([(u0, v0), (u1, v1)])
        cam = cr.camara
        planas = caras_visibles(self.programa.compilar(), None)
        return {"t": "croquis", "abierto": True, "literal": self.literal, "fuera": cr.fuera, "i": buscar_cara(planas, cr.plana.cara),
                "dir": cam.direccion, "arriba": cam.arriba, "nombre": nombre_cara(cr.plana.cara.normal),
                "caja": [*esq.min(0).round(3).tolist(), *esq.max(0).round(3).tolist()],
                "trazos": [[i, p.round(3).tolist()] for i, p in cr.trazos]}

    def mensaje_perfil(self) -> dict:
        cr = self.croquis
        if cr is None or cr.perfil is None:
            return {"t": "perfil", "id": None}
        forma, centro = _medidas(cr.plana.cara, cr.perfil)
        circ = isinstance(cr.perfil, Circ)
        return {"t": "perfil", "id": f"c{self.version}_{cr.usados[0]}{'l' * cr.literal}", "circulo": circ,
                "texto": f"Tal cual: {forma}, {centro}" if cr.literal else f"{forma}, {centro}" if isinstance(cr.perfil, Contorno) else f"{'Círculo' if circ else 'Rectángulo'} {forma}, {centro}",
                "tope": round(cr.plana.profundidad, 3),
                "normal": [float(x) for x in cr.plana.cara.normal],
                "base": cr.plana.cara.a_3d(cr.perfil.contorno()).round(3).tolist(),
                "contorno": cr.a_pantalla(cr.perfil.contorno()).round(3).tolist(),
                "huecos": [{"contorno": cr.a_pantalla(h.contorno()).round(3).tolist(),
                            "base": cr.plana.cara.a_3d(h.contorno()).round(3).tolist()}
                           for h in getattr(cr.perfil, "huecos", ())]}

    # ------------------------------------------------------------------ guardar y abrir
    def a_dict(self) -> dict:
        """Todo lo que hay en la hoja, para seguir donde se dejó (también a medio dibujar en una cara)."""
        def puntos(ts): return [[i, p.round(3).tolist()] for i, p in ts]
        cr = self.croquis
        return {"programa": a_dict(self.programa), "trazos": puntos(self.trazos),
                "rechazadas": a_dict(Programa(tuple(self.rechazadas))), "resueltos": self.resueltos, "literal": self.literal,
                "croquis": cr and {"normal": list(cr.plana.cara.normal), "punto": list(cr.plana.cara.punto),
                                   "trazos": puntos(cr.trazos), "fuera": cr.fuera}}

    @classmethod
    def desde_dict(cls, d: dict) -> "Sesion":
        def puntos(ts): return [(i, np.asarray(p, float)) for i, p in ts]
        s = cls(programa=desde_dict(d["programa"]), trazos=puntos(d["trazos"]),
                rechazadas=list(desde_dict(d["rechazadas"]).operaciones), resueltos=dict(d["resueltos"]), literal=d["literal"])
        if d["croquis"] and s.programa.operaciones:
            c, planas = d["croquis"], caras_visibles(s.programa.compilar(), None)
            i = buscar_cara(planas, Cara(tuple(c["normal"]), tuple(c["punto"])))
            if i is not None:
                s.croquis = Croquis(planas[i], puntos(c["trazos"]), literal=s.literal)
                s.croquis.fuera = c["fuera"] and s.croquis.leer()
        return s

    # ------------------------------------------------------------------ mensajes a la tableta
    def mensaje_pieza(self) -> dict:
        return {"t": "pieza", "lineas": _lineas(self.programa.compilar()),
                "operaciones": [f"{i}. {describir(op)}" for i, op in enumerate(self.programa.operaciones, 1)], "n_trazos": len(self.trazos), "version": self.version, "resueltos": list(self.resueltos),
                **geometria(self.programa.compilar())}

    def mensaje_propuesta(self) -> dict:
        if not self.candidatas:
            return {"t": "propuesta", "id": None}
        c = self.candidatas[0]
        return {"t": "propuesta", "id": f"p{self.generacion}_{len(self.rechazadas)}",
                "texto": describir(c.operacion), "dudosa": not c.fiable,
                "alternativas": len(self.candidatas) - 1,
                "fantasma": _lineas(c.programa.compilar())}
