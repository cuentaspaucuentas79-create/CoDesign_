"""Modo literal: el trazo tal cual, cerrado y sin cruces; el mismo dibujo en formal queda exacto."""
import asyncio

import numpy as np
import pytest

from codesign2.literal import _cruces, _distancia, leer_literal
from codesign2.mano import a_mano
from codesign2.programa import Contorno, Rect
from test_croquis import formas, sesion


def torcido(hueco=4.0):
    """Un cuadrado de 40 mal hecho, de un trazo: lados combados, esquinas fuera de sitio y sin cerrar."""
    e = np.array([(0, 0), (41, 2.0), (38.5, 41), (-1.5, 39), (0.5, hueco)])
    lados = []
    for k in range(4):
        s = np.linspace(0, 1, 40)[:, None]
        d = e[k + 1] - e[k]
        lados.append(e[k] + s * d + np.sin(np.pi * s) * np.array([d[1], -d[0]]) / np.linalg.norm(d) * (1.2, -0.9, 1.0, -0.7)[k])
    return np.vstack(lados) - 20


def borde(c):
    b = c.contorno()
    return b[np.linalg.norm(b - np.roll(b, 1, 0), axis=1) > 1e-6]


def test_el_mismo_cuadrado_torcido_en_formal_y_en_literal():
    s, t = sesion(), torcido()
    s.abrir_croquis(0, s.version)
    s.trazo_croquis("a", s.croquis.a_pantalla(t))
    assert s.salir_de_cara() and isinstance(s.croquis.perfil, Rect)
    assert s.croquis.perfil.a == s.croquis.perfil.b == pytest.approx(40, abs=1)          # cuadrado exacto
    formal = s.mensaje_perfil()["id"]
    s.poner_literal(True)                              # con el dibujo ya hecho y sin volver a la cara
    c = s.croquis.perfil
    assert s.croquis.fuera and isinstance(c, Contorno) and s.mensaje_perfil()["id"] != formal
    b = borde(c)
    assert _distancia(t, np.vstack([b, b[:1]])) < 0.4 and not len(_cruces(b))
    antes = s.programa.compilar().volume
    x, y = np.vstack([t, t[:1]]).T
    area = abs(x[:-1] @ y[1:] - y[:-1] @ x[1:]) / 2
    s.confirmar_perfil("suma", 10)
    assert s.programa.compilar().volume - antes == pytest.approx(area * 10, rel=0.01)


def test_casi_cuadrado_respeta_el_borde_de_la_cara():
    from codesign2.croquis import ajustar
    from codesign2.programa import SUELO
    lim = (-60, 60, -40, 40)
    r = ajustar(Rect(-39.5, 0, 40, 38.6), SUELO, lim)                    # a 0,5 mm del borde izquierdo
    assert r.a == r.b and r.cu - r.a / 2 == -60
    r = ajustar(Rect(0, 0, 78, 79.5), SUELO, lim)                        # de borde a borde en v
    assert (r.a, r.b, r.cv) == (80, 80, 0)
    assert ajustar(Rect(0, 0, 40, 35), SUELO, lim).b == 35               # un rectángulo de verdad no se toca


def test_esquinas_que_se_pasan_se_recortan_en_el_cruce():
    lados = [np.linspace(a, b, 30) for a, b in (((-3, 0), (43, 0)), ((40, -3), (40, 33)), ((43, 30), (-3, 30)), ((0, 33), (0, -3)))]
    c = leer_literal([np.array(l, float) for l in lados])
    b = borde(c)
    assert not len(_cruces(b)) and np.allclose([b.min(0), b.max(0)], [(0, 0), (40, 30)], atol=0.4)


def test_una_raya_o_dos_lados_no_son_un_contorno():
    assert leer_literal([np.array([(0, 0), (40, 1.0)])]) is None
    assert leer_literal([np.array([(0, 0), (40, 0), (40, 30.0)])]) is None


def test_todas_las_formas_a_mano_quedan_cerradas_sin_cruces_y_pegadas_al_trazo():
    FORMAS, _ = formas()
    for nombre, f in FORMAS.items():
        for k in range(12):
            tr = a_mano(f.contorno(), np.random.default_rng(k), (0.006, 0.012, 0.018)[k % 3], k % 2 == 0)
            c = leer_literal(tr)
            assert c is not None, (nombre, k)
            b = borde(c)
            assert not len(_cruces(b)) and c.cara().is_valid, (nombre, k)
            p = np.vstack(tr)
            assert _distancia(b, np.vstack([*tr, tr[0][:1]])) < 0.02 * np.ptp(p, axis=0).max() + 0.3, (nombre, k)
            assert len(c.tramos) <= 30, (nombre, k, len(c.tramos))


def test_servidor_cambia_de_modo_sin_perder_el_empuje():
    from codesign2.servidor import Servidor

    async def prueba():
        srv = Servidor("t", solidworks=False, grabar=False)
        srv.sesion = sesion()
        enviados = []

        async def enviar(m): enviados.append(m)
        srv.enviar = enviar
        await srv.recibir({"t": "cara", "i": 0, "version": 1})
        await srv.recibir({"t": "stroke", "croquis": True, "id": "a", "points": srv.sesion.croquis.a_pantalla(torcido()).tolist()})
        await srv.recibir({"t": "salir_cara"})
        enviados.clear()
        await srv.recibir({"t": "literal", "literal": True})
        srv.temporizador.cancel()
        return enviados
    m = asyncio.run(prueba())
    assert [x["t"] for x in m] == ["perfil"] and m[0]["texto"].startswith("Tal cual")
