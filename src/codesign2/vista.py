"""La cámara de la tableta: proyección ortográfica (isométrica por defecto) y su inversa.

El dibujante dibuja sobre una rejilla isométrica; sus trazos viven en el plano de la
pantalla, en mm. La cámara pasa del espacio de la pieza a ese plano y al revés (sobre
un plano conocido, como la cara en la que se dibuja).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from build123d import Part

ISO = (1.0, -1.0, 1.0)


@dataclass(frozen=True)
class Camara:
    direccion: tuple[float, float, float] = ISO   # desde dónde se mira (hacia el origen)
    arriba: tuple[float, float, float] = (0.0, 0.0, 1.0)
    distancia: float = 1000.0                       # solo sitúa el punto de vista; la vista es ortográfica

    def ejes(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        z = np.asarray(self.direccion, float)
        z /= np.linalg.norm(z)
        x = np.cross(np.asarray(self.arriba, float), z)
        x /= np.linalg.norm(x)
        return x, np.cross(z, x), z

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

    def aristas_visibles(self, pieza: Part, paso: float = 2.0) -> list[np.ndarray]:
        """Aristas visibles de la pieza en la pantalla (eliminación de líneas ocultas de OpenCASCADE),
        muestreadas cada `paso` mm. Es lo que un dibujante que solo dibuja aristas vería."""
        punto = tuple(np.asarray(self.direccion, float) / np.linalg.norm(self.direccion) * self.distancia)
        salida = pieza.drawing_view(punto, self.arriba, (0, 0, 0))
        lineas = []
        for e in salida.visible:
            n = max(2, int(np.ceil(e.length / paso)) + 1)
            pts = np.array([[p.X, p.Y] for p in (e.position_at(t) for t in np.linspace(0, 1, n))])
            lineas.append(pts)
        return lineas
