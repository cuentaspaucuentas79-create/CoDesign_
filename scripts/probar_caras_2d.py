"""Modo 2D en las seis caras de una caja: elegir cara, dibujar a mano un rectángulo y un círculo, empujar.

    python scripts/probar_caras_2d.py                 # lectura y posición, con el núcleo
    python scripts/probar_caras_2d.py --solidworks    # además construye la pieza en SolidWorks y la compara

En cada cara, un saliente rectangular y un corte circular en sitios asimétricos; en SolidWorks, todo en una pieza.
"""
import sys

import numpy as np

from codesign2 import SUELO, Circ, Extrusion, Programa, Rect
from codesign2.busqueda import caras_visibles
from codesign2.mano import a_mano
from codesign2.solidworks import a_solidworks, plan
from codesign2.tableta import Sesion, nombre_cara

CAJA = Extrusion(SUELO, Rect(60, -40, 120, 80), 50)


def dibujar(s: Sesion, i: int, perfil, rng, modo: str, mm, lados: bool):
    """Como la tableta: toca la cara, dibuja, sale y empuja. Devuelve la operación hecha."""
    assert s.abrir_croquis(i, s.version)
    for k, t in enumerate(a_mano(perfil.contorno(), rng, por_lados=lados)):
        s.trazo_croquis(f"{i}{k}", s.croquis.a_pantalla(t))
    if not s.salir_de_cara() or s.croquis is None:
        return None
    return s.confirmar_perfil(modo, mm)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    rng, s, mal, peor = np.random.default_rng(7), Sesion(), 0, 0.0
    s.programa, s.version = Programa((CAJA,)), 1
    normales = [c.cara.normal for c in caras_visibles(s.programa.compilar(), None)]
    for normal in normales:
        for perfil, modo, mm in ((Rect(-9, 6, 22, 12), "suma", 8), (Circ(20, -7, 5), "resta", 11)):
            planas = caras_visibles(s.programa.compilar(), None)
            i = next(k for k, c in enumerate(planas) if np.allclose(c.cara.normal, normal)
                     and (c.limites[1] - c.limites[0]) * (c.limites[3] - c.limites[2]) > 1500)
            # el perfil se pide respecto al centro de la cara de la caja, que puede no ser el de la cara ya tocada
            o, u, v, n = planas[i].cara.marco()
            c0 = np.array([60.0, -40, 25]); c0 = c0 + ((o - c0) @ n) * n
            du, dv = (c0 - o) @ u, (c0 - o) @ v
            real = (Rect(perfil.cu + du, perfil.cv + dv, perfil.a, perfil.b) if isinstance(perfil, Rect)
                    else Circ(perfil.cu + du, perfil.cv + dv, perfil.r))
            quiero = Extrusion(planas[i].cara, real, mm, modo).solido()
            op = dibujar(s, i, real, rng, modo, mm, isinstance(perfil, Rect))
            if op is None:
                print("  NO LEÍDO", nombre_cara(normal), modo); mal += 1; continue
            a, b = quiero.bounding_box(), op.solido().bounding_box()
            d = max(np.abs(np.array(tuple(a.min)) - tuple(b.min)).max(), np.abs(np.array(tuple(a.max)) - tuple(b.max)).max())
            peor = max(peor, d)
            bien = type(op.perfil) is type(perfil) and d <= 1.5
            mal += not bien
            print(f"  {'bien' if bien else 'MAL '} {nombre_cara(normal):15} {'saliente' if modo == 'suma' else 'corte':8} a {d:.2f} mm")
    print(f"{2 * len(normales) - mal}/{2 * len(normales)} operaciones en su cara y sitio; mayor desvío {peor:.2f} mm")
    if "--solidworks" in sys.argv:
        from codesign2 import solidworks_com as sw
        app = sw.conectar()
        activo = sw._t(app.ActiveDoc, "IModelDoc2")
        titulo = activo.GetTitle() if activo is not None else None
        doc = sw.nueva_pieza(app)
        try:
            for paso in plan(s.programa, y_arriba=True):
                sw.aplicar_paso(doc, paso)
            doc.ForceRebuild3(False)
            v, real = sw.volumen_mm3(doc), np.array(sw.vertices_mm(doc))
        finally:
            app.CloseDoc(doc.GetTitle())
            if titulo:
                app.ActivateDoc3(titulo, False, 0, 0)
        pieza = s.programa.compilar()
        nuestros = np.array([a_solidworks((p.X, p.Y, p.Z), True) for p in pieza.vertices()])
        # los vértices de las cajas (los de un círculo son la costura, que cada programa pone donde quiere)
        cajas = np.array([a_solidworks((p.X, p.Y, p.Z), True) for op in s.programa.operaciones
                          if isinstance(op.perfil, Rect) for p in op.solido().vertices()])
        d = np.linalg.norm(cajas[:, None] - real[None], axis=2).min(1).max()
        print(f"SolidWorks: {v:.1f} mm³, núcleo {pieza.volume:.1f} mm³; {len(cajas)} vértices, mayor diferencia {d:.6f} mm")
        mal += abs(v - pieza.volume) > 1e-4 * pieza.volume or d > 1e-3
    sys.exit(1 if mal else 0)


if __name__ == "__main__":
    main()
