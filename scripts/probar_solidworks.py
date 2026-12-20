"""Prueba en SolidWorks real (Windows): construye un programa y compara el volumen con el del núcleo.

    pip install -e . pywin32
    python scripts/probar_solidworks.py                 # pieza de ejemplo
    python scripts/probar_solidworks.py programa.json   # un programa guardado con programa.a_dict
    python scripts/probar_solidworks.py --caras         # saliente y corte en las seis caras (12 piezas)

Compara volumen y centro de masas: el volumen solo no ve una operación reflejada o enterrada.

Abre antes SolidWorks (sin el panel del MCP, que ya es otro cliente COM). Crea una pieza nueva sin
guardarla: no toca ningún archivo tuyo.
"""
import json
import sys

from codesign2 import SUELO, Cara, Circ, Extrusion, Programa, Rect
from codesign2.programa import desde_dict
from codesign2.solidworks import plan
from build123d import CenterOf

from codesign2.solidworks_com import centro_de_masas_mm, conectar, construir

EJEMPLO = Programa((
    Extrusion(SUELO, Rect(0, 0, 100, 60), 10),
    Extrusion(Cara((0, 0, 1), (0, 0, 10)), Rect(20, 0, 30, 20), 15),
    Extrusion(Cara((0, 0, 1), (0, 0, 10)), Circ(-30, 0, 5), 10, "resta"),
    Extrusion(Cara((0, -1, 0), (0, -30, 5)), Rect(-30, 0, 20, 4), 8, "resta"),   # cara de delante: Planta
    Extrusion(Cara((1, 0, 0), (50, 0, 5)), Circ(0, 0, 4), 12),                    # lateral: Vista lateral
))


B = Extrusion(SUELO, Rect(0, 0, 100, 60), 40)
CARAS = {"arriba +Z": ((0, 0, 1), (0, 0, 40)), "abajo -Z": ((0, 0, -1), (0, 0, 0)),
         "delante -Y": ((0, -1, 0), (0, -30, 20)), "detrás +Y": ((0, 1, 0), (0, 30, 20)),
         "derecha +X": ((1, 0, 0), (50, 0, 20)), "izquierda -X": ((-1, 0, 0), (-50, 0, 20))}


def comparar(prog, app=None, cerrar=False) -> bool:
    """Construye `prog` en SolidWorks y lo compara con el núcleo. True si coinciden."""
    pieza = prog.compilar()
    c = pieza.center(CenterOf.MASS)
    doc, real = construir(prog, app)
    cdm = centro_de_masas_mm(doc)
    error = abs(real - pieza.volume) / pieza.volume
    desvio = max(abs(a - b) for a, b in zip(cdm, (c.X, c.Y, c.Z)))
    print(f"  volumen: núcleo {pieza.volume:.1f} mm³, SolidWorks {real:.1f} mm³ ({error:.3%}); "
          f"centro de masas a {desvio:.4f} mm")
    if cerrar and app is not None:
        app.CloseDoc(doc.GetTitle())
    return error <= 1e-4 and desvio <= 1e-3


def caras():
    app, fallos = conectar(), []
    for nombre, (normal, punto) in CARAS.items():
        for modo in ("suma", "resta"):
            prog = Programa((B, Extrusion(Cara(normal, punto), Circ(12, 9, 4), 12, modo)))
            print(f"{nombre}, {'saliente' if modo == 'suma' else 'corte'}:")
            if not comparar(prog, app, cerrar=True):
                fallos.append(f"{nombre} {modo}")
    if fallos:
        print("NO COINCIDE:", ", ".join(fallos))
        sys.exit(1)
    print("OK: las seis caras, con saliente y con corte, dan la misma pieza que el programa.")


def main():
    if sys.argv[1:] == ["--caras"]:
        return caras()
    prog = desde_dict(json.load(open(sys.argv[1], encoding="utf-8"))) if len(sys.argv) > 1 else EJEMPLO
    print("Programa:")
    print("\n".join("  " + l for l in prog.describir()))
    print("Árbol en SolidWorks:")
    for p in plan(prog):
        print(f"  {p.nombre}: plano {p.plano}, desplazamiento {p.desplazamiento} mm, {p.operacion} "
              f"{p.profundidad} mm {'+' if p.hacia_normal else '-'}normal")
    if not comparar(prog):
        print("NO COINCIDE: revisa el último paso que se vea mal en el árbol.")
        sys.exit(1)
    print("OK: el árbol de SolidWorks da la misma pieza que el programa.")


if __name__ == "__main__":
    main()
