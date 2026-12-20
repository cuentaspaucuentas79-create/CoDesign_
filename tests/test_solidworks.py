"""El plan de SolidWorks, ejecutado aquí con build123d siguiendo las MISMAS convenciones de planos
que asume `solidworks_com.py`: si el plan es correcto, sale la misma pieza que el programa."""
import numpy as np
import pytest
from build123d import Circle, Plane, Pos, Rectangle, Vector, extrude

from codesign2 import SUELO, Cara, Circ, Extrusion, Programa, Rect
from codesign2.programa import a_dict, desde_dict
from codesign2.solidworks import PLANOS, plan

POR_PLANO = {v[0]: v for v in PLANOS.values()}


def ejecutar_como_solidworks(pasos):
    pieza = None
    for p in pasos:
        _, nb, ex, ey = POR_PLANO[p.plano]
        plano = Plane(origin=Vector(*(nb * p.desplazamiento)), x_dir=Vector(*ex), z_dir=Vector(*np.cross(ex, ey)))
        c = p.croquis
        if c["tipo"] == "rect":
            b = Pos((c["x1"] + c["x2"]) / 2, (c["y1"] + c["y2"]) / 2) * Rectangle(abs(c["x2"] - c["x1"]), abs(c["y2"] - c["y1"]))
        else:
            b = Pos(c["x"], c["y"]) * Circle(c["r"])
        s = extrude(plano * b, amount=p.profundidad if p.hacia_normal else -p.profundidad)
        pieza = s if pieza is None else (pieza + s if p.operacion == "extrusion" else pieza - s)
    return pieza


def test_los_ejes_del_croquis_son_coherentes_con_la_normal():
    for _, nb, ex, ey in PLANOS.values():
        assert np.allclose(np.cross(ex, ey), nb)


PIEZAS = {
    "placa con saliente y taladro": Programa((
        Extrusion(SUELO, Rect(0, 0, 100, 60), 10),
        Extrusion(Cara((0, 0, 1), (0, 0, 10)), Rect(20, 0, 30, 20), 15),
        Extrusion(Cara((0, 0, 1), (0, 0, 10)), Circ(-30, 0, 5), 10, "resta"))),
    "cajera en la cara de delante": Programa((
        Extrusion(SUELO, Rect(0, 0, 100, 60), 20),
        Extrusion(Cara((0, -1, 0), (0, -30, 10)), Rect(10, 0, 30, 8), 12, "resta"))),
    "saliente en el lateral derecho": Programa((
        Extrusion(SUELO, Rect(0, 0, 100, 60), 20),
        Extrusion(Cara((1, 0, 0), (50, 0, 10)), Circ(5, 3, 6), 25))),
    "saliente por debajo": Programa((
        Extrusion(SUELO, Rect(0, 0, 80, 40), 10),
        Extrusion(Cara((0, 0, -1), (0, 0, 0)), Rect(0, 0, 20, 20), 5))),
}


@pytest.mark.parametrize("nombre", list(PIEZAS))
def test_el_plan_reproduce_la_pieza(nombre):
    prog = PIEZAS[nombre]
    a, b = prog.compilar(), ejecutar_como_solidworks(plan(prog))
    assert b.volume == pytest.approx(a.volume, rel=1e-6)
    assert (a - b).volume + (b - a).volume < 1e-6 * a.volume


def test_un_paso_por_operacion_con_nombre_legible():
    pasos = plan(PIEZAS["placa con saliente y taladro"])
    assert [p.nombre for p in pasos] == ["Base", "Saliente1", "Taladro1"]
    assert pasos[1].desplazamiento == 10 and pasos[2].operacion == "corte" and not pasos[2].hacia_normal


def test_el_programa_se_guarda_y_se_lee_igual():
    prog = PIEZAS["cajera en la cara de delante"]
    assert desde_dict(a_dict(prog)) == prog


class _Falso:
    """Lo mínimo de un documento de SolidWorks para ver qué argumentos recibe cada operación."""
    def __init__(self):
        self.llamadas = []
        doc = self

        class Feat:
            Name = ""
            def __init__(s, tipo="RefPlane", quedan=0): s.tipo, s.quedan = tipo, quedan
            def GetTypeName2(s): return s.tipo
            def GetNextFeature(s): return Feat("RefPlane", s.quedan - 1) if s.quedan else None
            def Select2(s, *a): return True

        class SM:
            def InsertSketch(s, *a): pass
            def CreateCornerRectangle(s, *a): return object()
            def CreateCircleByRadius(s, *a): return object()

        class FM:
            def FeatureExtrusion3(s, *a): doc.llamadas.append(("extrusion", a)); return Feat("Extrusion")
            def FeatureCut4(s, *a): doc.llamadas.append(("corte", a)); return Feat("Cut")

        self._feat, self.SketchManager, self.FeatureManager = Feat, SM(), FM()

    def FirstFeature(self): return self._feat("RefPlane", 2)   # Alzado, Planta, Vista lateral
    def FeatureByPositionReverse(self, n): return self._feat("ProfileFeature")
    def ClearSelection2(self, *a): pass


def test_el_sentido_va_en_dir_y_nunca_en_flip():
    """En SolidWorks 2020 SP5 el sentido lo da Dir (3.er argumento); Flip (2.º) es el lado del corte.
    Con el sentido en Flip, un saliente en abajo, delante o izquierda quedaba enterrado en la pieza."""
    from codesign2.solidworks_com import aplicar_paso
    for normal, punto in [((0, 0, -1), (0, 0, 0)), ((0, 0, 1), (0, 0, 10)), ((-1, 0, 0), (-50, 0, 5))]:
        for modo in ("suma", "resta"):
            paso = plan(Programa((Extrusion(SUELO, Rect(0, 0, 100, 60), 10),
                                  Extrusion(Cara(normal, punto), Circ(0, 0, 4), 5, modo))))[1]
            doc = _Falso()
            aplicar_paso(doc, paso)
            op, a = doc.llamadas[0]
            assert a[0] is True and a[1] is False
            assert a[2] == (paso.hacia_normal if op == "corte" else not paso.hacia_normal)
