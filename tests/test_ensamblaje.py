import math

import numpy as np

from codesign2.ensamblaje import plan_ensamblaje, volumen_tornillo, volumen_tuerca
from test_conjunto import maquina


def test_plan_de_la_maquina():
    p = plan_ensamblaje(maquina())
    assert p.resumen() == "3 piezas, 4 tornillos, 4 tuercas, 20 relaciones"
    assert p.fija == "PlacaInferior" and p.avisos == [] and p.fijas_extra == []
    tornillos = [c for c in p.componentes if c.tipo == "tornillo"]
    assert {c.designacion for c in tornillos} == {"ISO 4762 M6x45"}
    # la cabeza apoya en la cara de arriba de la placa superior (z = 36) y la caña baja
    assert all(math.isclose(c.origen[2], 36) and c.eje_z == (0, 0, 1) for c in tornillos)
    tuercas = [c for c in p.componentes if c.tipo == "tuerca"]
    assert all(math.isclose(c.origen[2], -5.2, abs_tol=1e-6) for c in tuercas)


def test_cada_pieza_movil_tiene_apoyo_y_taladro():
    p = plan_ensamblaje(maquina())
    for nombre in ("Separador", "PlacaSuperior"):
        tipos = sorted(r.tipo for r in p.relaciones if nombre in (r.a[0], r.b[0]) and
                       not any(x.startswith(("Tornillo", "Tuerca")) for x in (r.a[0], r.b[0])))
        assert "coincidente" in tipos and "concentrica" in tipos
    coinc = [r for r in p.relaciones if r.tipo == "coincidente" and r.a[0] == "PlacaInferior"]
    assert np.allclose(np.add(coinc[0].a[1].direccion, coinc[0].b[1].direccion), 0)


def test_volumenes_iso():
    # M6x45: cabeza Ø10x6 + caña Ø6x45 − hueco hexagonal entrecaras 5 x 3
    assert math.isclose(volumen_tornillo(6, 45), math.pi * 25 * 6 + math.pi * 9 * 45 - 3 * math.sqrt(3) / 2 * 25)
    assert math.isclose(volumen_tuerca(6), (math.sqrt(3) / 2 * 100 - math.pi * 9) * 5.2)


def test_pieza_sin_union_se_fija_y_se_avisa():
    from codesign2 import SUELO, Extrusion, Rect
    from codesign2.conjunto import Conjunto
    c = Conjunto().con_operacion(Extrusion(SUELO, Rect(0, 0, 40, 40), 10), "A")
    c = c.con_operacion(Extrusion(SUELO, Rect(100, 0, 40, 40), 10), "B")
    p = plan_ensamblaje(c)
    assert p.fijas_extra == ["B"] and len(p.avisos) == 1 and p.relaciones == []
