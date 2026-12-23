"""El mismo cuadrado torcido y sin cerrar, en formal y en literal, como saliente y como corte, en SolidWorks real.

    python scripts/probar_literal.py                     # con SolidWorks abierto; pieza sin guardar, se cierra
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from test_literal import torcido  # noqa: E402

from codesign2 import SUELO, Extrusion, Programa, Rect  # noqa: E402
from codesign2.busqueda import caras_visibles  # noqa: E402
from codesign2.solidworks import plan  # noqa: E402
from codesign2.tableta import Sesion, describir  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    s, mal = Sesion(), 0
    s.programa, s.version = Programa((Extrusion(SUELO, Rect(0, 0, 240, 60), 20),)), 1
    for k, (literal, modo) in enumerate(((False, "suma"), (True, "suma"), (False, "resta"), (True, "resta"))):
        s.poner_literal(literal)
        i = next(i for i, c in enumerate(caras_visibles(s.programa.compilar(), None)) if c.cara.normal[2] > 0.9 and abs(c.cara.punto[2] - 20) < 1e-6)
        assert s.abrir_croquis(i, s.version)
        s.trazo_croquis("a", torcido() + (60 * k - 90, 0))
        assert s.salir_de_cara() and s.croquis.fuera
        print(" ", "literal" if literal else "formal ", describir(s.confirmar_perfil(modo, 8)))
    if "--sin-solidworks" not in sys.argv:
        from codesign2 import solidworks_com as sw
        app = sw.conectar()
        activo = sw._t(app.ActiveDoc, "IModelDoc2")
        titulo = activo.GetTitle() if activo is not None else None
        doc = sw.nueva_pieza(app)
        try:
            for n, paso in enumerate(plan(s.programa, y_arriba=True), 1):
                sw.aplicar_paso(doc, paso)
                v, nuestro = sw.volumen_mm3(doc), Programa(s.programa.operaciones[:n]).compilar().volume
                error = abs(v - nuestro) / nuestro
                mal += error > 1.5e-4
                print(f"  SolidWorks {paso.nombre}: {v:.1f} mm³, núcleo {nuestro:.1f} ({error:.4%})")
        finally:
            app.CloseDoc(doc.GetTitle())
            if titulo:
                app.ActivateDoc3(titulo, False, 0, 0)
    print("OK" if not mal else f"{mal} fallos")
    sys.exit(1 if mal else 0)


if __name__ == "__main__":
    main()
