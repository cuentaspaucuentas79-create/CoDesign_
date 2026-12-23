"""La cámara de la tableta: proyección ortográfica (isométrica por defecto) y su inversa.

El dibujante dibuja sobre una rejilla isométrica; sus trazos viven en el plano de la
pantalla, en mm. La cámara pasa del espacio de la pieza a ese plano y al revés (sobre
un plano conocido, como la cara en la que se dibuja).
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from build123d import Part
from nanocct.BRepAdaptor import BRepAdaptor_Curve
from nanocct.BRepLib import BRepLib
from nanocct.GCPnts import GCPnts_AbscissaPoint, GCPnts_UniformAbscissa
from nanocct.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt
from nanocct.HLRAlgo import HLRAlgo_Projector
from nanocct.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from nanocct.TopAbs import TopAbs_ShapeEnum
from nanocct.TopExp import TopExp_Explorer
from nanocct.TopoDS import Edge as _arista

ISO = (1.0, -1.0, 1.0)


@dataclass(frozen=True)
class Camara:
    direccion: tuple[float, float, float] = ISO   # desde dónde se mira (hacia el origen)
    arriba: tuple[float, float, float] = (0.0, 0.0, 1.0)
    distancia: float = 1000.0                       # solo sitúa el punto de vista; la vista es ortográfica

    def ejes(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        return _ejes(self.direccion, self.arriba)

    def proyectar(self, p) -> np.ndarray:
        x, y, _ = self.ejes()
        p = np.atleast_2d(np.asarray(p, float))
        return np.c_[p @ x, p @ y]

    def retroproyectar(self, q, origen, normal) -> np.ndarray:
        """Puntos 2D de la pantalla → puntos 3D sobre el plano (origen, normal)."""
        x, y, z = self.ejes()
        q = np.atleast_2d(np.asarray(q, float))
        o, n = np.asarray(origen, float), np.asarray(normal, float)
        rayo = q[:, :1] * x + q[:, 1:2] * y
        den = z @ n
        if abs(den) < 1e-6:
            raise ValueError("El plano se ve de canto: no se puede retroproyectar.")
        t = ((o - rayo) @ n) / den
        return rayo + t[:, None] * z

    def mira_hacia(self, normal) -> float:
        """> 0 si la cara de esa normal se ve desde la cámara."""
        return float(np.asarray(normal, float) @ self.ejes()[2])

    def aristas_visibles(self, pieza: Part, paso: float = 2.0, ocultas: bool = False) -> list[np.ndarray]:
        """Aristas visibles de la pieza en la pantalla (eliminación de líneas ocultas de OpenCASCADE),
        muestreadas cada `paso` mm. Es lo que un dibujante que solo dibuja aristas vería.

        Llama directamente al HLR de OpenCASCADE, como `Part.drawing_view` de build123d pero sin su
        limpieza de aristas repetidas, que costaba el 90 % del tiempo (54 ms → 4 ms por pieza) y que
        aquí no hace falta: una pieza fundida no devuelve aristas repetidas (misma longitud total).
        Con `ocultas`, las que tapa la propia pieza (quien dibuja en alambre también las dibuja).
        Sí se unen los tramos de una misma arista que el HLR parte (`_unir_tramos`)."""
        d = np.asarray(self.direccion, float)
        d /= np.linalg.norm(d)
        ojo = d * self.distancia
        ejes = gp_Ax2()
        ejes.SetAxis(gp_Ax1(gp_Pnt(*ojo), gp_Dir(*d)))
        ejes.SetYDirection(gp_Dir(*np.asarray(self.arriba, float)))
        hlr = HLRBRep_Algo()
        hlr.Add(pieza.wrapped)
        hlr.Projector(HLRAlgo_Projector(ejes))
        hlr.Update()
        hlr.Hide()
        formas = HLRBRep_HLRToShape(hlr)
        lineas = []
        grupos = (formas.HCompound(), formas.Rg1LineHCompound(), formas.OutLineHCompound()) if ocultas \
            else (formas.VCompound(), formas.Rg1LineVCompound(), formas.OutLineVCompound())
        for grupo in grupos:
            if grupo.IsNull():
                continue
            exp = TopExp_Explorer(grupo, TopAbs_ShapeEnum.TopAbs_EDGE)
            while exp.More():
                e = _arista(exp.Current())
                exp.Next()
                BRepLib.BuildCurves3d_s(e, 1e-6)
                curva = BRepAdaptor_Curve(e)
                largo = GCPnts_AbscissaPoint.Length_s(curva)
                if largo <= 1e-6:
                    continue
                n = max(2, int(np.ceil(largo / paso)) + 1)
                reparto = GCPnts_UniformAbscissa(curva, n, curva.FirstParameter(), curva.LastParameter())
                us = [reparto.Parameter(i) for i in range(1, reparto.NbPoints() + 1)]
                pts = np.array([[q.X(), q.Y()] for q in (curva.Value(u) for u in us)])
                lineas.append((pts, _tangente(curva, us[0]), _tangente(curva, us[-1])))
        return _unir_tramos(lineas)


@lru_cache(maxsize=64)
def _ejes(direccion, arriba) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Ejes de la cámara, calculados una vez por cámara (solo lectura)."""
    z = np.asarray(direccion, float)
    z /= np.linalg.norm(z)
    x = np.cross(np.asarray(arriba, float), z)
    x /= np.linalg.norm(x)
    salida = (x, np.cross(z, x), z)
    for a in salida:
        a.flags.writeable = False
    return salida


def _tangente(curva, u: float) -> np.ndarray:
    t = curva.DN(u, 1)
    v = np.array([t.X(), t.Y()])
    return v / (np.linalg.norm(v) or 1.0)


def _unir_tramos(tramos: list[tuple[np.ndarray, np.ndarray, np.ndarray]], tol: float = 1e-3,
                 angulo: float = 0.05) -> list[np.ndarray]:
    """Une los tramos que siguen uno al otro sin esquina (el HLR parte un círculo en varios trozos):
    una arista que el dibujante haría de un trazo vuelve a ser una sola línea. Cada tramo llega con
    sus puntos y la tangente exacta de la curva al principio y al final."""
    lineas = [t for t in tramos if len(t[0]) >= 2]
    cos_max = np.cos(angulo)
    while len(lineas) > 1:
        fin = np.array([l[0][-1] for l in lineas])
        t_fin = np.array([l[2] for l in lineas])
        ini = np.array([l[0][0] for l in lineas])
        t_ini = np.array([l[1] for l in lineas])
        # el final de i con el principio de j (j tal cual) o con el final de j (j al revés)
        directo = (np.linalg.norm(fin[:, None] - ini[None], axis=2) < tol) & (t_fin @ t_ini.T > cos_max)
        reves = (np.linalg.norm(fin[:, None] - fin[None], axis=2) < tol) & (t_fin @ -t_fin.T > cos_max)
        np.fill_diagonal(directo, False)
        np.fill_diagonal(reves, False)
        pares = np.argwhere(directo | reves)
        if not len(pares):
            break
        i, j = pares[0]
        (a, ta0, _), (b, tb0, tb1) = lineas[i], lineas[j]
        lineas[i] = (np.vstack([a, b[1:]]), ta0, tb1) if directo[i, j] else (np.vstack([a, b[::-1][1:]]), ta0, -tb0)
        del lineas[j]
    return [t[0] for t in lineas]
