"""Prueba en SolidWorks real: ¿tiene la pieza las mismas X, Y, Z que enseña la tableta?

    python scripts/probar_ejes.py          # con SolidWorks abierto; crea una pieza sin guardar y la cierra

Pieza asimétrica en los tres ejes y descentrada. Compara, vértice a vértice, las coordenadas que da SolidWorks
con las que usa la tableta (`a_solidworks`), que son también las de sus ejes dibujados y sus textos.
"""
import sys

import numpy as np

from codesign2 import SUELO, Cara, Extrusion, Programa, Rect
from codesign2 import solidworks_com as sw
from codesign2.solidworks import a_solidworks, plan
from codesign2.tableta import describir

PIEZA = Programa((
    Extrusion(SUELO, Rect(35, -20, 70, 40), 15),                       # X 0..70, Y 0..15, Z 0..40
    Extrusion(Cara((0, 0, 1), (0, 0, 15)), Rect(10, -5, 20, 10), 25),   # torre en la esquina del origen
    Extrusion(Cara((1, 0, 0), (70, 0, 0)), Rect(-30, 5, 12, 6), 9),     # saliente a la derecha
))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    app = sw.conectar()
    activo = sw._t(app.ActiveDoc, "IModelDoc2")
    titulo = activo.GetTitle() if activo is not None else None
    doc = sw.nueva_pieza(app)
    try:
        sw.poner_ejes(doc)
        for op, paso in zip(PIEZA.operaciones, plan(PIEZA, y_arriba=True)):
            sw.aplicar_paso(doc, paso)
            print(f"  {paso.nombre}: {describir(op)}")
        real = np.array(sw.vertices_mm(doc))
        if len(sys.argv) > 1:
            sw.ver_isometrica(doc)
            doc.SaveBMP(sys.argv[1], 900, 600)
    finally:
        app.CloseDoc(doc.GetTitle())
        if titulo:
            app.ActivateDoc3(titulo, False, 0, 0)
    tableta = np.array([a_solidworks((v.X, v.Y, v.Z), True) for v in PIEZA.compilar().vertices()])
    d = np.linalg.norm(real[:, None] - tableta[None], axis=2)
    peor = max(d.min(0).max(), d.min(1).max())
    print(f"  {len(real)} vértices en SolidWorks, {len(tableta)} en la tableta; mayor diferencia {peor:.6f} mm")
    print(f"  X {real[:, 0].min():.1f}..{real[:, 0].max():.1f}  Y {real[:, 1].min():.1f}..{real[:, 1].max():.1f}"
          f"  Z {real[:, 2].min():.1f}..{real[:, 2].max():.1f}")
    if len(real) != len(tableta) or peor > 1e-3:
        sys.exit("NO COINCIDE")
    print("OK: mismas coordenadas en la tableta y en SolidWorks.")


if __name__ == "__main__":
    main()
