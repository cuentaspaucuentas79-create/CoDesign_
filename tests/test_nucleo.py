import numpy as np
import pytest

from codesign2 import SUELO, Camara, Cara, Circ, Extrusion, Programa, Rect, evaluar, siguiente_operacion, leer_pieza
from codesign2.sintetico import dibujar
from codesign2.verificador import lectura_fiable

CAM = Camara()
PLACA = Extrusion(SUELO, Rect(0, 0, 100, 60), 10, "suma")
ARRIBA = Cara((0, 0, 1), (0, 0, 10))


def volumen(prog):
    return prog.compilar().volume


def test_placa_compila_con_su_volumen():
    assert volumen(Programa((PLACA,))) == pytest.approx(100 * 60 * 10)


def test_taladro_y_saliente_sobre_cara():
    prog = Programa((PLACA,
                     Extrusion(ARRIBA, Rect(20, 0, 30, 20), 15, "suma"),
                     Extrusion(ARRIBA, Circ(-30, 0, 5), 10, "resta")))
    esperado = 100 * 60 * 10 + 30 * 20 * 15 - np.pi * 25 * 10
    assert volumen(prog) == pytest.approx(esperado, rel=1e-3)
    assert prog.describir()[2].startswith("3. Taladro")


def test_proyeccion_coincide_con_la_vista_de_opencascade():
    pieza = Programa((PLACA,)).compilar()
    nuestros = CAM.proyectar(np.array([(v.X, v.Y, v.Z) for v in pieza.vertices()]))
    extremos = np.vstack([a[[0, -1]] for a in CAM.aristas_visibles(pieza)])
    d = np.sqrt(((extremos[:, None] - nuestros[None]) ** 2).sum(-1)).min(1)
    assert d.max() < 1e-3


def test_retroproyectar_es_la_inversa_sobre_un_plano():
    p = np.array([[12.0, -7.0, 10.0], [-40.0, 25.0, 10.0]])
    q = CAM.proyectar(p)
    assert np.allclose(CAM.retroproyectar(q, (0, 0, 10), (0, 0, 1)), p, atol=1e-9)


def test_el_verificador_prefiere_la_pieza_correcta():
    verdad = Programa((PLACA, Extrusion(ARRIBA, Rect(20, 0, 30, 20), 15, "suma")))
    trazos, _ = dibujar(verdad, CAM, semilla=1)
    bien = evaluar(trazos, verdad.compilar(), CAM)
    corta = evaluar(trazos, Programa((PLACA, Extrusion(ARRIBA, Rect(20, 0, 30, 20), 5, "suma"))).compilar(), CAM)
    cajera = evaluar(trazos, Programa((PLACA, Extrusion(ARRIBA, Rect(20, 0, 30, 20), 5, "resta"))).compilar(), CAM)
    assert bien.frac_explicados == 1.0 and bien.aristas_sin_trazo < 0.05
    assert bien.puntuacion < corta.puntuacion and bien.puntuacion < cajera.puntuacion


def test_regla_de_la_mitad():
    assert lectura_fiable({1, 2, 3, 4}, {1, 2, 3})
    assert not lectura_fiable({1, 2, 3, 4}, {1, 7, 8})
    assert not lectura_fiable(set(), {1})


def _parecido(a: Programa, b: Programa, mm: float = 1.0) -> bool:
    """Desviación media de las caras < 1 mm (diferencia simétrica / superficie)."""
    va, vb = a.compilar(), b.compilar()
    return ((va - vb).volume + (vb - va).volume) / vb.area < mm


CASOS = {
    "placa": Programa((PLACA,)),
    "saliente": Programa((PLACA, Extrusion(ARRIBA, Rect(20, 0, 30, 20), 15, "suma"))),
    "cajera": Programa((PLACA, Extrusion(ARRIBA, Rect(-20, 5, 30, 24), 6, "resta"))),
    "taladro": Programa((PLACA, Extrusion(ARRIBA, Circ(25, 0, 8), 10, "resta"))),
}


@pytest.mark.parametrize("nombre", list(CASOS))
def test_lee_la_siguiente_operacion(nombre):
    verdad = CASOS[nombre]
    trazos, _ = dibujar(verdad, CAM, semilla=2)
    confirmado = Programa(verdad.operaciones[:-1])
    cands = siguiente_operacion(confirmado, trazos, CAM)
    assert cands, "ninguna hipótesis"
    mejor = cands[0]
    assert mejor.fiable
    assert mejor.operacion.modo == verdad.operaciones[-1].modo
    assert _parecido(mejor.programa, verdad), "\n".join(mejor.programa.describir())


def test_lee_una_pieza_de_tres_operaciones_entera():
    verdad = Programa((PLACA,
                       Extrusion(ARRIBA, Rect(20, 0, 30, 20), 15, "suma"),
                       Extrusion(ARRIBA, Circ(-30, 0, 6), 10, "resta")))
    trazos, _ = dibujar(verdad, CAM, semilla=3)
    leido = leer_pieza(trazos, CAM)
    assert len(leido.operaciones) == 3, "\n".join(leido.describir())
    assert _parecido(leido, verdad), "\n".join(leido.describir())


def test_trazos_sin_sentido_se_quedan_como_dibujo():
    rng = np.random.default_rng(0)
    trazos, _ = dibujar(Programa((PLACA,)), CAM, semilla=4)
    garabato = [np.cumsum(rng.normal(0, 3, (40, 2)), 0) + [5, 5]]
    cands = siguiente_operacion(Programa((PLACA,)), trazos + garabato, CAM)
    assert not any(c.fiable for c in cands)


def test_partir_un_trazo_por_sus_esquinas_y_no_las_elipses():
    from codesign2.trazos import es_elipse, partir
    ele = np.c_[np.linspace(0, 40, 41), np.zeros(41)]
    ele = np.vstack([ele, np.c_[np.full(30, 40.0), np.linspace(1, 30, 30)]])   # una L de un tirón
    assert len(partir(ele, 1.5)) == 2
    recta = np.c_[np.linspace(0, 40, 41), 0.3 * np.sin(np.linspace(0, 6, 41))]  # recta con temblor
    assert len(partir(recta, 1.5)) == 1
    a = np.linspace(0, 2 * np.pi * 1.05, 80)                                   # elipse que se pasa
    elipse = np.c_[8 * np.cos(a), 4.6 * np.sin(a)]
    assert es_elipse(elipse, 1.5) and len(partir(elipse, 1.5)) == 1


@pytest.mark.parametrize("semilla", [4, 6, 8])
def test_lee_una_pieza_dibujada_sin_levantar_el_lapiz(semilla):
    """Varias aristas en un mismo trazo: se parten por las esquinas y la pieza se lee igual
    (misma forma: desviación media de las caras < 1 mm, como en los evals)."""
    from codesign2.sintetico import dibujar_a_mano
    verdad = Programa((PLACA, Extrusion(ARRIBA, Rect(20, 0, 30, 20), 15, "suma")))
    trazos, _ = dibujar_a_mano(verdad, CAM, ("seguidos",), semilla=semilla)
    leido = leer_pieza(trazos, CAM)
    a, b = leido.compilar(), verdad.compilar()
    assert len(leido.operaciones) == 2
    assert ((a - b).volume + (b - a).volume) / b.area < 1.0
