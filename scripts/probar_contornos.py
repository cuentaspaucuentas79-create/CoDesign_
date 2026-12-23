"""Formas libres del modo 2D, de la mano a SolidWorks: se dibujan a mano, se leen, se construyen y se comparan.

    python scripts/probar_contornos.py                       # con SolidWorks abierto; pieza sin guardar, se cierra
    python scripts/probar_contornos.py --sin-solidworks

Una placa con las ocho formas en fila: arriba como saliente y abajo como corte, con el volumen tras cada operación.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
from eval_contornos import FORMAS, firma  # noqa: E402

from codesign2 import SUELO, Circ, Extrusion, Programa, Rect  # noqa: E402
from codesign2.busqueda import caras_visibles  # noqa: E402
from codesign2.mano import a_mano  # noqa: E402
from codesign2.programa import como_contorno  # noqa: E402
from codesign2.solidworks import plan  # noqa: E402
from codesign2.tableta import Sesion, describir  # noqa: E402

NOMBRES = ["triángulo", "L", "hexágono", "ranura", "rect. girado", "redondeado", "media luna", "curva libre", "con agujero"]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    formas = {**FORMAS, "con agujero": como_contorno(Rect(0, 0, 50, 34), (Circ(8, 0, 9),))}
    s, rng, mal = Sesion(), np.random.default_rng(11), 0
    s.programa, s.version = Programa((Extrusion(SUELO, Rect(35 * len(NOMBRES), 0, 70 * len(NOMBRES), 80), 20),)), 1
    for modo, arriba in (("suma", True), ("resta", False)):
        for k, nombre in enumerate(NOMBRES):
            i = next(i for i, c in enumerate(caras_visibles(s.programa.compilar(), None))
                     if (c.cara.normal[2] > 0.9) == arriba and abs(c.cara.normal[2]) > 0.9
                     and abs(c.cara.punto[2] - (20 if arriba else 0)) < 1e-6)
            assert s.abrir_croquis(i, s.version)
            f = formas[nombre]
            c, sitio = f.contorno(), np.array([35 + 70 * k, 0.0])
            centro = (c.min(0) + c.max(0)) / 2
            lazos = [c, *(h.contorno() for h in getattr(f, "huecos", ()))]
            # la pantalla de la cara de arriba es (x, y); la de abajo, (x, −y)
            for n, lazo in enumerate(lazos):
                for m, t in enumerate(a_mano(lazo - centro, rng, 0.008, por_lados=n == 0 and k % 2 == 0)):
                    s.trazo_croquis(f"{n}_{m}", t + sitio)
            if not s.salir_de_cara() or s.croquis is None:
                print("  NO LEÍDO", nombre); mal += 1; s.cerrar_croquis(); continue
            bien = firma(s.croquis.perfil) == firma(f) and len(getattr(s.croquis.perfil, "huecos", ())) == len(lazos) - 1
            op = s.confirmar_perfil(modo, 9 if modo == "suma" else 6)
            mal += not bien
            print(f"  {'bien' if bien else 'MAL '} {nombre}: {describir(op)}")
    if "--sin-solidworks" not in sys.argv:
        from codesign2 import solidworks_com as sw
        app = sw.conectar()
        activo = sw._t(app.ActiveDoc, "IModelDoc2")
        titulo = activo.GetTitle() if activo is not None else None
        doc = sw.nueva_pieza(app)
        try:
            for n, paso in enumerate(plan(s.programa, y_arriba=True), 1):
                try:
                    sw.aplicar_paso(doc, paso)
                except Exception as e:  # noqa: BLE001
                    print("  SolidWorks FALLA", paso.nombre, e); mal += 1; break
                v, nuestro = sw.volumen_mm3(doc), Programa(s.programa.operaciones[:n]).compilar().volume
                error = abs(v - nuestro) / nuestro               # con curvas libres SolidWorks mide el volumen a ±0,01 %
                mal += error > 1.5e-4
                print(f"  SolidWorks {paso.nombre}: {v:.1f} mm³, núcleo {nuestro:.1f} ({error:.4%})")
            if "--foto" in sys.argv:
                sw.ver_isometrica(doc)
                doc.SaveBMP(sys.argv[sys.argv.index("--foto") + 1], 1400, 700)
        finally:
            app.CloseDoc(doc.GetTitle())
            if titulo:
                app.ActivateDoc3(titulo, False, 0, 0)
        # la curva libre, sola: en una pieza pequeña su diferencia sí se ve
        sola = next(o for o in s.programa.operaciones if getattr(o.perfil, "tramos", (("",),))[0][0] == "S")
        prog = Programa((Extrusion(SUELO, sola.perfil, 10),))
        doc = sw.nueva_pieza(app)
        try:
            sw.aplicar_paso(doc, plan(prog, y_arriba=True)[0])
            error = abs(sw.volumen_mm3(doc) / prog.compilar().volume - 1)
        finally:
            app.CloseDoc(doc.GetTitle())
            if titulo:
                app.ActivateDoc3(titulo, False, 0, 0)
        mal += error > 2e-3
        print(f"  Curva libre sola: diferencia de volumen {error:.3%}")
    print("OK" if not mal else f"{mal} fallos")
    sys.exit(1 if mal else 0)


if __name__ == "__main__":
    main()
