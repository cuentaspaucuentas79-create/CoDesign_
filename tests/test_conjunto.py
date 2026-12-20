import numpy as np
import pytest

from codesign2 import SUELO, Cara, Circ, Extrusion, Rect
from codesign2.conjunto import Conjunto, largo_tornillo, metrica_de_paso

ESQUINAS = [(-30, -15), (30, -15), (-30, 15), (30, 15)]


def placa(z: float, nombre: str, c: Conjunto) -> Conjunto:
    base = Cara((0, 0, 1), (0, 0, z))
    c = c.con_operacion(Extrusion(base, Rect(0, 0, 100, 60), 8), nombre)
    for x, y in ESQUINAS:
        c = c.con_operacion(Extrusion(Cara((0, 0, 1), (0, 0, z + 8)), Circ(x, y, 3.3), 8, "resta"), nombre)
    return c


def maquina() -> Conjunto:
    """Dos placas, un separador y cuatro tornillos M6: la primera máquina del plan."""
    c = placa(0, "PlacaInferior", Conjunto())
    sep = Cara((0, 0, 1), (0, 0, 8))
    c = c.con_operacion(Extrusion(sep, Rect(0, 0, 80, 40), 20), "Separador")
    for x, y in ESQUINAS:
        c = c.con_operacion(Extrusion(Cara((0, 0, 1), (0, 0, 28)), Circ(x, y, 3.3), 20, "resta"), "Separador")
    return placa(28, "PlacaSuperior", c)


def test_metricas_y_largos_normalizados():
    assert metrica_de_paso(6.6) == 6 and metrica_de_paso(9.0) == 8 and metrica_de_paso(7.7) is None
    assert largo_tornillo(36, 6) == 45          # 36 + 4,8 de tuerca + 2 hilos = 42,8 → 45


def test_la_maquina_no_tiene_interferencias():
    assert maquina().interferencias() == []


def test_lee_cuatro_uniones_atornilladas_m6():
    us = [u for u in maquina().uniones() if u.tipo == "atornillada"]
    assert len(us) == 4
    for u in us:
        assert set(u.piezas) == {"PlacaInferior", "Separador", "PlacaSuperior"}
        assert u.datos["agarre_mm"] == pytest.approx(36)
        assert u.datos["tornillo"] == "ISO 4762 M6x45" and u.datos["tuerca"] == "ISO 4032 M6"


def test_lee_los_apoyos_entre_placas_y_separador():
    apoyos = {tuple(sorted(u.piezas)): u for u in maquina().uniones() if u.tipo == "apoyo"}
    assert set(apoyos) == {("PlacaInferior", "Separador"), ("PlacaSuperior", "Separador")}
    area = 80 * 40 - 4 * np.pi * 3.3 ** 2
    for u in apoyos.values():
        assert u.datos["area_mm2"] == pytest.approx(area, rel=1e-3)


def test_lista_de_materiales():
    lm = dict(maquina().lista_de_materiales())
    assert lm["ISO 4762 M6x45"] == 4 and lm["ISO 4032 M6"] == 4 and lm["ISO 7089 6"] == 8
    assert lm["Separador (fabricada)"] == 1


def test_eje_en_un_taladro_de_otra_pieza():
    c = Conjunto().con_operacion(Extrusion(SUELO, Rect(0, 0, 60, 40), 10), "Soporte")
    c = c.con_operacion(Extrusion(Cara((0, 0, 1), (0, 0, 10)), Circ(0, 0, 5.05), 10, "resta"), "Soporte")
    c = c.con_operacion(Extrusion(Cara((0, 0, -1), (0, 0, 10)), Circ(0, 0, 5), 10), "Eje")      # dentro del taladro
    c = c.con_operacion(Extrusion(Cara((0, 0, 1), (0, 0, 10)), Circ(0, 0, 5), 30), "Eje")
    ejes = [u for u in c.uniones() if u.tipo == "eje"]
    assert len(ejes) == 1 and ejes[0].datos["holgura"] == pytest.approx(0.1)


def test_detecta_interferencias():
    c = Conjunto().con_operacion(Extrusion(SUELO, Rect(0, 0, 50, 50), 10), "A")
    c = c.con_operacion(Extrusion(Cara((0, 0, 1), (0, 0, 5)), Rect(0, 0, 20, 20), 10), "B")
    assert c.interferencias() == [("A", "B", pytest.approx(2000.0))]


def test_la_operacion_va_a_la_pieza_de_su_cara():
    c = maquina()
    op = Extrusion(Cara((0, 0, 1), (0, 0, 36)), Rect(0, 0, 20, 10), 5)
    assert c.pieza_de_cara(op) == "PlacaSuperior"
    assert c.pieza_de_cara(Extrusion(SUELO, Rect(200, 0, 10, 10), 5)) is None


def test_leer_el_conjunto_propone_crecer_o_pieza_nueva():
    from codesign2.conjunto import leer_siguiente
    from codesign2.programa import Programa
    from codesign2.sintetico import dibujar
    from codesign2.vista import Camara
    cam = Camara()
    # placa y, encima, un bloque que es otra pieza
    placa_ = Extrusion(SUELO, Rect(0, 0, 100, 60), 8)
    bloque = Extrusion(Cara((0, 0, 1), (0, 0, 8)), Rect(10, 0, 40, 30), 20)
    trazos, _ = dibujar(Programa((placa_, bloque)), cam, semilla=5)
    c = Conjunto().con_operacion(placa_, "Placa")
    props = leer_siguiente(c, trazos, cam)
    assert props[0].pieza == "Placa" and not props[0].nueva
    assert props[1].nueva and props[1].candidata is props[0].candidata
    c2 = props[1].aplicar(c)
    assert [p.nombre for p in c2.piezas] == ["Placa", "Pieza2"]
    assert c2.interferencias() == []
    assert [u.tipo for u in c2.uniones()] == ["apoyo"]
    assert "Atornillada" in next(u for u in maquina().uniones() if u.tipo == "atornillada").describir()
