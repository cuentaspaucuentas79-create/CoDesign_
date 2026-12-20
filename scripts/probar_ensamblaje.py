"""Prueba en SolidWorks real (Windows): monta la máquina del plan y la comprueba. Imprime UNA línea.

    python scripts/probar_ensamblaje.py            # dos placas, separador, 4 × M6x45 con tuerca
    python scripts/probar_ensamblaje.py -v         # además, una línea por componente que falle

Construye cada pieza, la guarda en %TEMP%\\codesign2_ensamblaje\\<fecha>\\, la inserta desplazada y deja
que las relaciones de posición la lleven a su sitio. Comprueba: número de componentes, volumen de
cada uno frente al núcleo y a las cotas ISO, origen y eje de cada uno frente a lo que dicta el conjunto,
y cero interferencias (detección de SolidWorks). No toca ningún archivo tuyo.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
from test_conjunto import maquina  # noqa: E402

from codesign2.ensamblaje import plan_ensamblaje  # noqa: E402
from codesign2.ensamblaje_com import construir, interferencias, posicion, volumen_componente  # noqa: E402

TOL_VOL, TOL_MM = 1e-4, 1e-3


def main(verbose: bool) -> int:
    plan = plan_ensamblaje(maquina())
    doc, comps, carpeta = construir(plan)
    fallos, peor_vol, peor_mm = [], 0.0, 0.0
    for c in plan.componentes:
        sw = comps[c.nombre]
        v = volumen_componente(sw)
        ev = abs(v - c.volumen_mm3) / c.volumen_mm3
        origen, z = posicion(sw)
        em = max(np.abs(origen - c.origen).max(), np.abs(z - c.eje_z).max() * 10)
        peor_vol, peor_mm = max(peor_vol, ev), max(peor_mm, em)
        if ev > TOL_VOL or em > TOL_MM:
            fallos.append(c.nombre)
            if verbose:
                print(f"  {c.nombre}: volumen {v:.1f} / {c.volumen_mm3:.1f}; origen {np.round(origen, 3)} "
                      f"/ {c.origen}; z {np.round(z, 3)} / {c.eje_z}")
    n_int = interferencias(doc)
    tornillos = {c.designacion for c in plan.componentes if c.tipo == "tornillo"}
    ok = not fallos and n_int == 0 and not plan.avisos
    print(f"{'OK' if ok else 'FALLO'} ensamblaje: {plan.resumen()} ({', '.join(sorted(tornillos))}); "
          f"volumen peor {peor_vol:.2e}; posición peor {peor_mm:.4f} mm; interferencias {n_int}; "
          f"fallan {fallos or 'ninguno'}; avisos {len(plan.avisos)}; en {carpeta}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main("-v" in sys.argv))
