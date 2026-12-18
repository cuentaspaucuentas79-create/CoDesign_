"""Prueba en SolidWorks real (Windows): construye un programa y compara el volumen con el del núcleo.

    pip install -e . pywin32
    python scripts/probar_solidworks.py                 # pieza de ejemplo
    python scripts/probar_solidworks.py programa.json   # un programa guardado con programa.a_dict

Abre antes SolidWorks (sin el panel del MCP, que ya es otro cliente COM). Crea una pieza nueva sin
guardarla: no toca ningún archivo tuyo.
"""
import json
import sys

from codesign2 import SUELO, Cara, Circ, Extrusion, Programa, Rect
from codesign2.programa import desde_dict
from codesign2.solidworks import plan
from codesign2.solidworks_com import construir

EJEMPLO = Programa((
    Extrusion(SUELO, Rect(0, 0, 100, 60), 10),
    Extrusion(Cara((0, 0, 1), (0, 0, 10)), Rect(20, 0, 30, 20), 15),
    Extrusion(Cara((0, 0, 1), (0, 0, 10)), Circ(-30, 0, 5), 10, "resta"),
    Extrusion(Cara((0, -1, 0), (0, -30, 5)), Rect(-30, 0, 20, 4), 8, "resta"),   # cara de delante: Planta
    Extrusion(Cara((1, 0, 0), (50, 0, 5)), Circ(0, 0, 4), 12),                    # lateral: Vista lateral
))


def main():
    prog = desde_dict(json.load(open(sys.argv[1], encoding="utf-8"))) if len(sys.argv) > 1 else EJEMPLO
    print("Programa:")
    print("\n".join("  " + l for l in prog.describir()))
    print("Árbol en SolidWorks:")
    for p in plan(prog):
        print(f"  {p.nombre}: plano {p.plano}, desplazamiento {p.desplazamiento} mm, {p.operacion} "
              f"{p.profundidad} mm {'+' if p.hacia_normal else '-'}normal")
    esperado = prog.compilar().volume
    _, real = construir(prog)
    error = abs(real - esperado) / esperado
    print(f"Volumen: núcleo {esperado:.1f} mm³, SolidWorks {real:.1f} mm³ ({error:.3%})")
    if error > 1e-4:
        print("NO COINCIDE: revisa el último paso que se vea mal en el árbol (planos 1 y 2 sin verificar).")
        sys.exit(1)
    print("OK: el árbol de SolidWorks da la misma pieza que el programa.")


if __name__ == "__main__":
    main()
