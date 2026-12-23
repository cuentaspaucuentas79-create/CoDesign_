"""Modo 2D: dibujar de frente sobre una cara plana elegida y leer el perfil (cualquier contorno cerrado, con agujeros).

Aquí no hay ambigüedad de profundidad: la cara se conoce, así que cada trazo está en su plano. El dibujante
pone aparte si es saliente o corte y cuántos mm. Los trazos llegan en mm de la pantalla de `camara_de(cara)`,
que mira la cara de frente con la misma orientación que «Normal a» en SolidWorks.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from build123d import GeomType, Part

from .busqueda import CaraVisible, _ajuste_circulo, caras_visibles
from .contornos import leer_contorno
from .literal import leer_literal
from .programa import Cara, Circ, Contorno, Perfil, Rect, como_contorno
from .verificador import distancias, remuestrear
from .vista import Camara

REDONDEO_MM = 0.5      # las medidas del croquis se redondean a esto
IMAN_MM = 1.5          # un lado a menos de esto del borde de la cara va al borde (no deja láminas)
CUADRADO = 0.92        # lados más parecidos que esto: la mano quería un cuadrado
ERROR_MAX = 0.07       # desviación media máxima del trazo al perfil, relativa a su tamaño
CUBIERTO_MIN = 0.8     # parte del contorno que tiene que estar dibujada (o ser borde de la cara)


def camara_de(cara: Cara) -> Camara:
    """La cara de frente. Laterales: arriba es arriba. Tapa y fondo: como las vistas superior e inferior
    de SolidWorks (X a la derecha)."""
    n = np.asarray(cara.normal, float)
    arriba = (0.0, float(np.sign(n[2])), 0.0) if abs(n[2]) > 0.9 else (0.0, 0.0, 1.0)
    return Camara(direccion=tuple(map(float, n)), arriba=arriba)


def _misma_cara(a: Cara, b: Cara) -> bool:
    n = np.asarray(a.normal, float)
    return bool(n @ np.asarray(b.normal, float) > 0.999
                and abs((np.asarray(a.punto, float) - np.asarray(b.punto, float)) @ n) < 0.02)


def buscar_cara(planas: list[CaraVisible], cara: Cara) -> int | None:
    return next((i for i, c in enumerate(planas) if _misma_cara(c.cara, cara)), None)


def geometria(pieza: Part | None) -> dict:
    """La pieza en 3D para que la tableta la gire y sepa qué cara se toca (coordenadas del núcleo).
    caras: triángulos hacia fuera y el índice de la cara plana (o None si es curva); aristas: polilíneas."""
    if pieza is None:
        return {"caras": [], "aristas": []}
    planas = caras_visibles(pieza, None)
    caras = []
    for f in pieza.faces():
        i = None
        if f.geom_type == GeomType.PLANE:
            i = buscar_cara(planas, Cara(tuple(f.normal_at()), tuple(f.center())))
        vs, ts = f.tessellate(0.2, 0.2)
        caras.append({"i": i, "v": [[round(v.X, 3), round(v.Y, 3), round(v.Z, 3)] for v in vs],
                      "t": [list(t) for t in ts]})
    aristas = []
    for e in pieza.edges():
        n = 2 if e.geom_type == GeomType.LINE else 49
        aristas.append([[round(c, 3) for c in tuple(e.position_at(s))] for s in np.linspace(0, 1, n)])
    return {"caras": caras, "aristas": aristas}


# ---------------------------------------------------------------- leer el perfil
def _grupos(trazos: list[np.ndarray]) -> list[list[int]]:
    """Trazos que se tocan (o casi) por las puntas forman un mismo perfil; uno ya cerrado va solo. En orden
    de dibujo."""
    pts = [remuestrear(t, 0.5) for t in trazos]
    tam = [float(np.linalg.norm(np.ptp(p, axis=0))) for p in pts]
    solo = [float(np.linalg.norm(p[0] - p[-1])) < 0.15 * t for p, t in zip(pts, tam)]
    padre = list(range(len(pts)))

    def raiz(i):
        while padre[i] != i:
            i = padre[i]
        return i
    for i in range(len(pts)):
        for j in range(i):
            if solo[i] or solo[j]:
                continue
            puntas = min(distancias(pts[i][[0, -1]], pts[j]).min(), distancias(pts[j][[0, -1]], pts[i]).min())
            if puntas < max(1.5, 0.12 * max(tam[i], tam[j])):
                padre[raiz(i)] = raiz(j)
    grupos: dict[int, list[int]] = {}
    for i in range(len(pts)):
        grupos.setdefault(raiz(i), []).append(i)
    return sorted(grupos.values(), key=min)


def _ajuste_rect(p: np.ndarray) -> tuple[float, float, float, float]:
    """Lados u0, u1, v0, v1: cada punto cuenta para su lado más cercano; el lado va a la mediana."""
    u0, v0 = np.percentile(p, 3, axis=0)
    u1, v1 = np.percentile(p, 97, axis=0)
    for _ in range(4):
        d = np.abs(np.c_[p[:, 0] - u0, p[:, 0] - u1, p[:, 1] - v0, p[:, 1] - v1])
        lado = d.argmin(1)
        m = [float(np.median(p[lado == k, k // 2])) if (lado == k).sum() > 2 else x
             for k, x in enumerate((u0, u1, v0, v1))]
        u0, u1, v0, v1 = m
    return u0, u1, v0, v1


def _en_borde(q: np.ndarray, lim, tol: float) -> np.ndarray:
    u0, u1, v0, v1 = lim
    return (np.minimum(np.abs(q[:, 0] - u0), np.abs(q[:, 0] - u1)) < tol) \
        | (np.minimum(np.abs(q[:, 1] - v0), np.abs(q[:, 1] - v1)) < tol)


def leer_perfil(trazos: list[np.ndarray], limites) -> Perfil | None:
    """El rectángulo o círculo que dibujan estos trazos (uv de la cara), o None si no está claro."""
    p = np.vstack([remuestrear(t, 0.5) for t in trazos])
    tam = float(np.ptp(p, axis=0).max())
    if len(p) < 8 or tam < 2:
        return None
    opciones = []
    u0, u1, v0, v1 = _ajuste_rect(p)
    if u1 - u0 > 1 and v1 - v0 > 1:
        opciones.append(Rect((u0 + u1) / 2, (v0 + v1) / 2, u1 - u0, v1 - v0))
    c = _ajuste_circulo(p)
    if c is not None and c[2] < tam:
        opciones.append(Circ(*c[:3]))
    mejor = None
    for o in opciones:
        borde = remuestrear(o.contorno(), 0.5)
        menor = min(o.a, o.b) if isinstance(o, Rect) else 2 * o.r
        error = float(distancias(p, borde).mean()) / menor
        tol = max(1.0, 0.12 * menor)
        cubierto = distancias(borde, p) < tol
        if isinstance(o, Rect):                      # un lado puede ser el propio borde de la cara
            cubierto |= _en_borde(borde, limites, tol)
        if error < ERROR_MAX and cubierto.mean() >= CUBIERTO_MIN and (mejor is None or error < mejor[0]):
            mejor = (error, o)
    return mejor[1] if mejor else None


def ajustar(perfil: Perfil, cara: Cara, limites) -> Perfil:
    """Medidas y posición redondeadas (en coordenadas de la pieza, no de la cara) y lados al borde de la cara."""
    o, u, v, _ = cara.marco()
    ou, ov = float(o @ u), float(o @ v)

    def red(x, o_): return round((x + o_) / REDONDEO_MM) * REDONDEO_MM - o_
    if isinstance(perfil, Contorno):                 # ya llega ordenado y a medida de `leer_contorno`
        return perfil
    if isinstance(perfil, Circ):
        return Circ(red(perfil.cu, ou), red(perfil.cv, ov), max(REDONDEO_MM, round(2 * perfil.r / REDONDEO_MM) * REDONDEO_MM) / 2)

    def lado(x, o_, a, b):
        cerca = min((a, b), key=lambda e: abs(e - x))
        return cerca if abs(cerca - x) <= IMAN_MM else red(x, o_)
    lu0, lu1, lv0, lv1 = limites
    u0, u1 = (lado(perfil.cu + s * perfil.a / 2, ou, lu0, lu1) for s in (-1, 1))
    v0, v1 = (lado(perfil.cv + s * perfil.b / 2, ov, lv0, lv1) for s in (-1, 1))
    if u1 - u0 < REDONDEO_MM or v1 - v0 < REDONDEO_MM:      # más pequeño que el imán: tal como se dibujó
        return perfil
    if CUADRADO < (u1 - u0) / (v1 - v0) < 1 / CUADRADO and u1 - u0 != v1 - v0:
        (u0, u1), (v0, v1) = _cuadrar((u0, u1), (v0, v1), limites, (ou, ov), red)
    return Rect((u0 + u1) / 2, (v0 + v1) / 2, u1 - u0, v1 - v0)


def _cuadrar(u, v, limites, origen, red):
    """Un rectángulo casi cuadrado, cuadrado: el lado es la media, y lo que ya va al borde de la cara no se mueve."""
    ejes = [(u, limites[:2], origen[0]), (v, limites[2:], origen[1])]
    pegados = [[x in lim for x in par] for par, lim, _ in ejes]
    if all(map(all, pegados)):
        return u, v                                  # ocupa la cara entera: manda la cara
    fijo = next((par[1] - par[0] for (par, _, _), p in zip(ejes, pegados) if all(p)), None)
    lado = fijo if fijo is not None else red((u[1] - u[0] + v[1] - v[0]) / 2, 0.0)
    salida = []
    for (par, _, o_), p in zip(ejes, pegados):
        ini = par[0] if p[0] else (par[1] - lado if p[1] else red((par[0] + par[1] - lado) / 2, o_))
        salida.append((ini, ini + lado))
    return salida


def _dentro(q, pol: np.ndarray) -> bool:
    x, y = q
    a, b = pol, np.roll(pol, -1, 0)
    cruza = (a[:, 1] > y) != (b[:, 1] > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xs = a[:, 0] + (y - a[:, 1]) / (b[:, 1] - a[:, 1]) * (b[:, 0] - a[:, 0])
    return bool((cruza & (x < xs)).sum() % 2)


@dataclass
class Croquis:
    """Una cara elegida y lo dibujado sobre ella."""
    plana: CaraVisible
    trazos: list[tuple[str, np.ndarray]] = field(default_factory=list)     # mm de la pantalla de `camara`
    perfil: Perfil | None = None                                            # el leído, pendiente de ✓
    usados: list[str] = field(default_factory=list)                         # ids de los trazos del perfil
    fuera: bool = False             # se ha salido de la cara con el perfil puesto: se empuja en la vista 3D
    literal: bool = False           # True: el trazo tal cual, solo cerrado (`literal.py`); False: la forma corregida
    avisado: bool = False           # ya se avisó de que el dibujo no se entiende: la próxima salida lo descarta

    @property
    def camara(self) -> Camara:
        return camara_de(self.plana.cara)

    def a_uv(self, q) -> np.ndarray:
        o, u, v, n = self.plana.cara.marco()
        p = self.camara.retroproyectar(q, o, n) - o
        return np.c_[p @ u, p @ v]

    def a_pantalla(self, uv) -> np.ndarray:
        return self.camara.proyectar(self.plana.cara.a_3d(uv))

    def _leer_grupo(self, uv: list[np.ndarray]) -> Perfil | None:
        o, u, v, _ = self.plana.cara.marco()
        if self.literal:
            p = leer_literal(uv, self.plana.limites)
        else:
            p = leer_contorno(uv, self.plana.limites, (float(o @ u), float(o @ v)), REDONDEO_MM, IMAN_MM)
            p = p if p is not None else leer_perfil(uv, self.plana.limites)
            p = p and ajustar(p, self.plana.cara, self.plana.limites)
        if p is None:
            return None
        try:                                         # solo vale si encierra un área de verdad (sin cruzarse)
            return p if como_contorno(p).cara().is_valid else None
        except Exception:  # noqa: BLE001 — el núcleo no pudo hacer la cara
            return None

    def leer(self) -> bool:
        """Lee el primer perfil claro de los dibujados, con los que lleve dentro como agujeros. True si hay uno."""
        self.perfil, self.usados = None, []
        uv = [self.a_uv(t) for _, t in self.trazos]
        leidos = [(g, p) for g in _grupos(uv) if (p := self._leer_grupo([uv[i] for i in g])) is not None]
        if not leidos:
            return False
        bordes = [p.contorno() for _, p in leidos]
        def dentro_de(a, b): return a != b and all(_dentro(q, bordes[b]) for q in bordes[a][::4])
        fuera = next(k for k in range(len(leidos)) if not any(dentro_de(k, m) for m in range(len(leidos))))
        # agujeros: los que están dentro y no dentro de otro agujero
        en = [k for k in range(len(leidos)) if dentro_de(k, fuera)]
        en = [k for k in en if not any(dentro_de(k, m) for m in en)]
        g, p = leidos[fuera]
        self.perfil = como_contorno(p, tuple(leidos[k][1] for k in en)) if en else p
        self.usados = [self.trazos[i][0] for i in [*g, *(i for k in en for i in leidos[k][0])]]
        return True

    def gastar(self) -> None:
        """Quita los trazos del perfil leído (aceptado o rechazado)."""
        self.trazos = [t for t in self.trazos if t[0] not in self.usados]
        self.perfil, self.usados = None, []
