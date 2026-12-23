"""Búsqueda de la siguiente operación.

En cada pausa del lápiz: los trazos que la pieza confirmada aún no explica se leen como
UNA operación nueva sobre una cara visible. Se enumeran hipótesis baratas en 2D
(cara × perfil × suma/resta × profundidad), se quedan las mejores y el núcleo
(OpenCASCADE) las compila y las verifica contra TODOS los trazos.

Es la versión sin aprendizaje del bucle de Free2CAD: el modelo entrenado llegará después
para ordenar estas hipótesis, no para decidir.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from itertools import combinations

import numpy as np
from build123d import GeomType, Part
from scipy.spatial import cKDTree

from .programa import SUELO, Cara, Circ, Extrusion, Programa, Rect
from .verificador import Evaluacion, Trazo, todo_dibujado, evaluar, lectura_fiable, remuestreado, remuestrear, sobre_ocultas, tolerancia
from .trazos import ovalo, preparar
from .vista import Camara


# ---------------------------------------------------------------- cobertura rápida en 2D
class Cobertura:
    """Rejilla booleana: ¿hay algún trazo a menos de `tol` de este punto? Consulta O(1)."""

    def __init__(self, trazos: list[Trazo], tol: float):
        pts = np.vstack([remuestrear(t, tol / 3) for t in trazos])
        self.celda = tol / 2
        self.min = pts.min(0) - 2 * tol
        ij = np.floor((pts - self.min) / self.celda).astype(int)
        forma = ij.max(0) + 6
        g = np.zeros(forma, bool)
        g[ij[:, 0], ij[:, 1]] = True
        dil = g.copy()
        for di in (-2, -1, 0, 1, 2):
            for dj in (-2, -1, 0, 1, 2):
                if di * di + dj * dj <= 4:
                    dil |= np.roll(np.roll(g, di, 0), dj, 1)
        self.g = dil

    def fraccion(self, pts: np.ndarray) -> float:
        ij = np.floor((pts - self.min) / self.celda).astype(int)
        dentro = (ij >= 0).all(1) & (ij[:, 0] < self.g.shape[0]) & (ij[:, 1] < self.g.shape[1])
        ok = np.zeros(len(pts), bool)
        ok[dentro] = self.g[ij[dentro, 0], ij[dentro, 1]]
        return float(ok.mean()) if len(pts) else 0.0


# ---------------------------------------------------------------- caras candidatas
@dataclass
class CaraVisible:
    cara: Cara
    limites: tuple[float, float, float, float] | None   # umin, umax, vmin, vmax en el marco de la cara
    profundidad: float                                  # cuánto material hay detrás (para restas)


def caras_visibles(pieza: Part | None, camara: Camara | None) -> list[CaraVisible]:
    """Caras planas que ve la cámara (todas si camara es None)."""
    if pieza is None:
        return [CaraVisible(SUELO, None, 0.0)]
    vistas: dict[tuple, CaraVisible] = {}
    bb = pieza.bounding_box()
    esquinas = np.array([[x, y, z] for x in (bb.min.X, bb.max.X) for y in (bb.min.Y, bb.max.Y)
                         for z in (bb.min.Z, bb.max.Z)])
    for f in pieza.faces():
        if f.geom_type != GeomType.PLANE:
            continue
        n = np.array(tuple(f.normal_at()))
        if camara is not None and camara.mira_hacia(n) <= 0.1:
            continue
        c = np.array(tuple(f.center()))
        clave = tuple(np.round(n, 3)) + (round(float(c @ n), 2),)
        cara = Cara(tuple(map(float, n)), tuple(map(float, c)))
        o, u, v, nn = cara.marco()
        vs = np.array([(p.X, p.Y, p.Z) for p in f.vertices()])
        uv = np.c_[(vs - o) @ u, (vs - o) @ v]
        lim = (uv[:, 0].min(), uv[:, 0].max(), uv[:, 1].min(), uv[:, 1].max())
        prof = float(((o - esquinas) @ nn).max())
        if clave in vistas:   # caras coplanares: se unen sus límites
            a = vistas[clave].limites
            lim = (min(a[0], lim[0]), max(a[1], lim[1]), min(a[2], lim[2]), max(a[3], lim[3]))
            cara = vistas[clave].cara
        vistas[clave] = CaraVisible(cara, lim, prof)
    return list(vistas.values())


# ---------------------------------------------------------------- perfiles desde los trazos
def _agrupar(valores: list[tuple[float, float]], tol: float, maximo: int) -> list[float]:
    """Agrupa posiciones cercanas (peso = longitud del trazo) y devuelve las más apoyadas."""
    grupos: list[list[tuple[float, float]]] = []
    for x, w in sorted(valores):
        if grupos and x - grupos[-1][-1][0] <= tol:
            grupos[-1].append((x, w))
        else:
            grupos.append([(x, w)])
    medias = [(sum(x * w for x, w in g) / sum(w for _, w in g), sum(w for _, w in g)) for g in grupos]
    medias.sort(key=lambda m: -m[1])
    return sorted(m[0] for m in medias[:maximo])


def _ajuste_circulo(uv: np.ndarray) -> tuple[float, float, float, float] | None:
    if len(uv) < 6:
        return None
    A = np.c_[2 * uv, np.ones(len(uv))]
    b = (uv ** 2).sum(1)
    (cu, cv, c), *_ = np.linalg.lstsq(A, b, rcond=None)
    r2 = c + cu * cu + cv * cv
    if r2 <= 0:
        return None
    r = float(np.sqrt(r2))
    res = float(np.sqrt(((np.linalg.norm(uv - [cu, cv], axis=1) - r) ** 2).mean()))
    ang = np.unwrap(np.arctan2(uv[:, 1] - cv, uv[:, 0] - cu))
    return float(cu), float(cv), r, res if abs(ang[-1] - ang[0]) > 1.5 * np.pi else np.inf


@dataclass
class Lectura:
    """Lo que los trazos pendientes dicen sobre una cara: rectas en u y en v, círculos y alturas.
    Todo retroproyectado sobre el plano de la cara. Un trazo que en realidad está a una altura d
    sobre la cara aparece desplazado d·desplazamiento; por eso las aristas ocultas de la base se
    pueden recuperar desde la tapa."""
    lu: list[tuple[float, float]]
    lv: list[tuple[float, float]]
    circulos: list[tuple[float, float, float]]
    alturas: list[float]
    desplazamiento: np.ndarray


def leer_cara(cv_: CaraVisible, pendientes: list[Trazo], camara: Camara, tol: float) -> Lectura | None:
    o, u, v, n = cv_.cara.marco()
    try:
        r = camara.retroproyectar(camara.proyectar(o + n), o, n)[0]
    except ValueError:
        return None
    desp = np.array([(r - o) @ u, (r - o) @ v])
    n_pantalla = camara.proyectar(o + n)[0] - camara.proyectar(o)[0]
    largo_n = float(np.linalg.norm(n_pantalla))
    lu, lv, circulos, alturas = [], [], [], []
    for t in pendientes:
        t = remuestreado(t)
        p3 = camara.retroproyectar(t, o, n)
        uv = np.c_[(p3 - o) @ u, (p3 - o) @ v]
        largo = float(np.linalg.norm(np.diff(uv, axis=0), axis=1).sum())
        largo_pant = float(np.linalg.norm(np.diff(t, axis=0), axis=1).sum())
        if largo_pant < tol:
            continue
        c = t.mean(0)
        _, s, vt = np.linalg.svd(t - c, full_matrices=False)
        if s[1] / np.sqrt(len(t)) < max(0.5, 0.03 * largo_pant):          # recta en pantalla
            if largo_n > 1e-6 and abs(vt[0] @ n_pantalla) / largo_n > 0.98:
                alturas.append(largo_pant / largo_n)                        # arista según la normal
                continue
            cu_ = uv.mean(0)
            _, _, vt2 = np.linalg.svd(uv - cu_, full_matrices=False)
            d = vt2[0]
            if abs(d[0]) > 0.97:
                lv.append((float(cu_[1]), largo))
            elif abs(d[1]) > 0.97:
                lu.append((float(cu_[0]), largo))
            continue
        circ = _ajuste_circulo(uv)
        if circ and circ[3] < max(0.6, 0.1 * circ[2]) and circ[2] > tol:
            circulos.append(circ[:3])
        elif (o_ := ovalo(t)) is not None and (frente := camara.mira_hacia(n)) > 0.1:
            # a mano, un círculo pequeño no sale con la elipse de su cara: vale su centro y su área
            c3 = camara.retroproyectar(o_[0], o, n)[0] - o
            circulos.append((float(c3 @ u), float(c3 @ v), float(np.sqrt(o_[1] * o_[2] / frente))))
    return Lectura(lu, lv, circulos, alturas, desp)


def alturas_por_paralelas(lec: Lectura, tol: float, maximo_lineas: int = 6) -> list[tuple[float, float]]:
    """Alturas candidatas que no dependen de dónde empiezan o acaban los trazos: la arista de la tapa
    se ve desplazada d·desplazamiento respecto a la de la base, así que la distancia entre dos rectas
    paralelas de la cara, dividida por el desplazamiento, es una altura posible. Las rectas cortas
    (menos de 2·tol) no cuentan. Devuelve (altura, peso)."""
    salida = []
    for lineas, desp in ((lec.lu, lec.desplazamiento[0]), (lec.lv, lec.desplazamiento[1])):
        if abs(desp) < 0.3:
            continue
        pos = _agrupar([(x, w) for x, w in lineas if w > 2 * tol], tol, maximo_lineas)
        for a, b in combinations(pos, 2):
            salida.append((abs(b - a) / abs(desp), 1.0))
    return salida


def _corregir_alturas(del_trazo: list[float], de_paralelas: list[float], tol: float) -> list[float]:
    """La altura que da el largo de un trazo vertical falla tanto como la mano se pase o se quede
    corta en sus puntas; la de dos rectas paralelas no. Cada altura del trazo se cambia por la de
    paralelas más cercana si está a menos de `tol`; si no hay ninguna, se queda como estaba."""
    salida = []
    for h in del_trazo:
        cerca = [p for p in de_paralelas if abs(p - h) < tol]
        salida.append(min(cerca, key=lambda p: abs(p - h)) if cerca else h)
    return sorted(set(salida))


def perfiles(lec: Lectura, d: float, tol: float, limites=None, maximo_lineas: int = 6) -> list[Rect | Circ]:
    """Perfiles candidatos si la operación tiene altura d (con signo): las rectas pueden venir de la
    base (tal cual) o de la tapa (desplazadas -d·desplazamiento)."""
    su, sv = d * lec.desplazamiento
    us = _agrupar(lec.lu + [(x - su, w) for x, w in lec.lu], tol, maximo_lineas)
    vs = _agrupar(lec.lv + [(x - sv, w) for x, w in lec.lv], tol, maximo_lineas)
    salida: list[Rect | Circ] = [Rect((a + b) / 2, (c + e) / 2, b - a, e - c)
                                 for a, b in combinations(us, 2) for c, e in combinations(vs, 2)
                                 if b - a > 2 * tol and e - c > 2 * tol]
    for cu, cv, r in lec.circulos:
        salida.append(Circ(round(cu, 2), round(cv, 2), round(r, 2)))
        salida.append(Circ(round(cu - su, 2), round(cv - sv, 2), round(r, 2)))
    if limites is not None:
        u0, u1, v0, v1 = limites
        def cabe(p):
            box = (p.cu - p.a / 2, p.cu + p.a / 2, p.cv - p.b / 2, p.cv + p.b / 2) if isinstance(p, Rect) \
                else (p.cu - p.r, p.cu + p.r, p.cv - p.r, p.cv + p.r)
            return box[0] >= u0 - tol and box[1] <= u1 + tol and box[2] >= v0 - tol and box[3] <= v1 + tol
        salida = [p for p in salida if cabe(p)]
    return salida


def alambre(cara: Cara, perfil: Rect | Circ, d: float, camara: Camara) -> np.ndarray:
    """Todas las aristas (visibles u ocultas) de la extrusión, en pantalla: base, tapa y laterales."""
    _, _, _, n = cara.marco()
    base = cara.a_3d(perfil.contorno())
    tapa = base + d * n
    partes = [base, tapa]
    if isinstance(perfil, Rect):
        for k in (0, 12, 24, 36):
            partes.append(np.linspace(base[k], tapa[k], 10))
    return camara.proyectar(np.vstack(partes))


def _recuerdo(puntos: cKDTree, alambre_: np.ndarray, tol: float) -> float:
    """Fracción de los puntos de los trazos pendientes (ya en un árbol) que caen sobre el alambre de
    la hipótesis: a menos de `tol` (estricto) de algún punto del alambre."""
    cerca = puntos.sparse_distance_matrix(cKDTree(alambre_[::2]), np.nextafter(tol, 0), output_type="ndarray")
    marcados = np.zeros(puntos.n, bool)
    marcados[cerca["i"]] = True
    return float(marcados.mean())


def _f1(precision: float, recuerdo: float) -> float:
    return 0.0 if precision + recuerdo == 0 else 2 * precision * recuerdo / (precision + recuerdo)


# ---------------------------------------------------------------- la búsqueda
@dataclass
class Candidata:
    operacion: Extrusion
    programa: Programa
    evaluacion: Evaluacion
    explica_nuevos: set[int]
    reclamados: set[int]
    rompe: set[int]
    fiable: bool
    puntuacion: float = field(init=False)

    def __post_init__(self):
        self.puntuacion = self.evaluacion.puntuacion + 0.5 * len(self.rompe) / max(1, len(self.evaluacion.explicado))


def siguiente_operacion(programa: Programa, trazos: list[Trazo], camara: Camara = Camara(),
                        k: int = 3, verificar: int = 10) -> list[Candidata]:
    """Las k mejores lecturas de la siguiente operación, ya verificadas por el núcleo.
    Lista vacía si no hay trazos sin explicar o ninguna hipótesis compila."""
    tol = tolerancia(trazos)
    pieza = programa.compilar()
    if pieza is not None:
        ev0 = evaluar(trazos, pieza, camara, tol)
        antes = set(np.flatnonzero(sobre_ocultas(trazos, ev0.explicado, pieza, camara, tol)))
    else:
        antes = set()
    pend_idx = [i for i in range(len(trazos)) if i not in antes]
    if not pend_idx:
        return []
    pendientes = [trazos[i] for i in pend_idx]
    cob = Cobertura(pendientes, tol)
    puntos_pend = cKDTree(np.vstack([remuestrear(t, tol / 2) for t in pendientes]))
    diag = float(np.linalg.norm(np.ptp(np.vstack(trazos), axis=0)))

    hipotesis = []   # (puntuación 2D, Extrusion)
    for cv_ in caras_visibles(pieza, camara):
        lec = leer_cara(cv_, pendientes, camara, tol)
        if lec is None:
            continue
        alturas = _corregir_alturas(_agrupar([(h, 1.0) for h in lec.alturas], tol, 4),
                                    [h for h, _ in alturas_por_paralelas(lec, tol)], tol) \
            or list(np.arange(2.0, diag, 2.0))
        modos = ("suma",) if pieza is None else ("suma", "resta")
        for modo in modos:
            tope = cv_.profundidad if modo == "resta" else diag
            ds = [h for h in alturas if 0.5 * tol < h <= tope + tol]
            for d in sorted(set(ds) | ({float(tope)} if modo == "resta" else set())):
                ds_ = d if modo == "suma" else -d
                for perfil in perfiles(lec, ds_, tol, cv_.limites):
                    if modo == "resta" and isinstance(perfil, Circ) and d != tope:
                        continue      # taladro: pasante por defecto (su fondo no se ve; supuesto de ingeniería)
                    al = alambre(cv_.cara, perfil, ds_, camara)
                    s = _f1(cob.fraccion(al), _recuerdo(puntos_pend, al, tol))
                    hipotesis.append((s, Extrusion(cv_.cara, perfil, round(float(min(d, tope) if modo == "resta" else d), 2), modo)))

    hipotesis.sort(key=lambda h: -h[0])
    # diversidad: la mejor de cada familia (cara × suma/resta × rectángulo/círculo) pasa al núcleo seguro;
    # el resto de plazas, por puntuación. El 2D no ve las líneas ocultas y no debe decidir solo.
    familias, primero = set(), []
    for h in hipotesis:
        f = (h[1].cara, h[1].modo, type(h[1].perfil))
        if f not in familias:
            familias.add(f)
            primero.append(h)
    hipotesis = primero + [h for h in hipotesis if h not in primero]
    verificar += len(primero)
    candidatas: list[Candidata] = []
    vistas = set()
    for _, op in hipotesis:
        if len(candidatas) >= verificar:
            break
        clave = (op.cara, op.perfil, round(op.distancia, 1), op.modo)
        if clave in vistas:
            continue
        vistas.add(clave)
        nuevo = programa.con(op)
        try:
            p2 = nuevo.compilar()
            ev = evaluar(trazos, p2, camara, tol)
        except Exception:
            continue
        ahora = set(np.flatnonzero(ev.explicado))
        al = alambre(op.cara, op.perfil, op.distancia if op.modo == "suma" else -op.distancia, camara)
        cob_al = Cobertura([al], tol)
        reclamados = {i for i in pend_idx if cob_al.fraccion(remuestreado(trazos[i])) > 0.8}
        nuevos = ahora - antes
        candidatas.append(Candidata(op, nuevo, ev, nuevos, reclamados, antes - ahora,
                                    fiable=lectura_fiable(reclamados, nuevos) and len(nuevos) > 0))
    candidatas.sort(key=lambda c: (not c.fiable, c.puntuacion))
    if candidatas and candidatas[0].fiable and not (
            candidatas[0].operacion.modo == "resta" and isinstance(candidatas[0].operacion.perfil, Circ)):
        candidatas[0] = _afinar(candidatas[0], programa, trazos, camara, tol)
    return candidatas[:k]


def _afinar(c: Candidata, programa: Programa, trazos: list[Trazo], camara: Camara, tol: float) -> Candidata:
    """Ajuste fino de la profundidad de la mejor lectura con el núcleo (búsqueda lineal local)."""
    mejor = c
    for delta in (-1.0, -0.5, 0.5, 1.0):
        d = c.operacion.distancia + delta
        if d <= 0:
            continue
        op = replace(c.operacion, distancia=round(d, 2))
        nuevo = programa.con(op)
        try:
            ev = evaluar(trazos, nuevo.compilar(), camara, tol)
        except Exception:
            continue
        if ev.chamfer < mejor.evaluacion.chamfer - 1e-6 and ev.frac_explicados >= mejor.evaluacion.frac_explicados:
            mejor = Candidata(op, nuevo, ev, c.explica_nuevos, c.reclamados, c.rompe, c.fiable)
    return mejor


def leer_pieza(trazos: list[Trazo], camara: Camara = Camara(), max_operaciones: int = 8) -> Programa:
    """Lee una pieza entera encadenando la mejor lectura fiable (como si el dibujante aceptara
    cada propuesta). Para evaluar; en la tableta cada paso espera la ✓ del dibujante."""
    trazos = preparar(trazos)
    prog = Programa()
    for _ in range(max_operaciones):
        cands = [c for c in siguiente_operacion(prog, trazos, camara) if c.fiable]
        if not cands:
            break
        prog = cands[0].programa
        if todo_dibujado(trazos, prog.compilar(), camara):
            break
    return prog
