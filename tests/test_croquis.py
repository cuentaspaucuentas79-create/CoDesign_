"""Modo 2D: elegir cualquier cara, dibujar de frente, salir y empujar."""
import asyncio

import numpy as np
import pytest

from codesign2 import SUELO, Circ, Extrusion, Programa, Rect
from codesign2.busqueda import caras_visibles
from codesign2.croquis import geometria
from codesign2.mano import a_mano
from codesign2.tableta import CAMARA, Sesion

CAJA = Programa((Extrusion(SUELO, Rect(60, -40, 120, 80), 50),))


def sesion(programa=CAJA) -> Sesion:
    s = Sesion()
    s.programa, s.version = programa, 1
    return s


def dibujar(s, i, perfil, semilla=0, lados=False):
    assert s.abrir_croquis(i, s.version)
    for k, t in enumerate(a_mano(perfil.contorno(), np.random.default_rng(semilla), por_lados=lados)):
        s.trazo_croquis(f"c{k}", s.croquis.a_pantalla(t))


@pytest.mark.parametrize("cara", range(6))
def test_en_cada_cara_rectangulo_saliente_y_circulo_pasante(cara):
    for perfil, modo, mm in ((Rect(-9, 6, 22, 12), "suma", 8), (Circ(12, -7, 5), "resta", None)):
        s = sesion()
        antes = s.programa.compilar().volume
        dibujar(s, cara, perfil, lados=isinstance(perfil, Rect))
        assert s.salir_de_cara() and s.croquis.fuera
        op = s.confirmar_perfil(modo, mm)
        assert type(op.perfil) is type(perfil) and abs(op.perfil.cu - perfil.cu) <= 1 and abs(op.perfil.cv - perfil.cv) <= 1
        area = perfil.a * perfil.b if isinstance(perfil, Rect) else np.pi * perfil.r ** 2
        fondo = mm or {0: 120, 1: 80, 2: 50}[int(np.argmax(np.abs(op.cara.normal)))]
        assert s.programa.compilar().volume - antes == pytest.approx((1 if modo == "suma" else -1) * area * fondo, rel=0.15)
        assert s.croquis is None


def test_la_cara_se_ve_de_frente_y_con_la_orientacion_de_solidworks():
    s = sesion()
    for i, c in enumerate(caras_visibles(CAJA.compilar(), None)):
        s.abrir_croquis(i, s.version)
        x, y, z = s.croquis.camara.ejes()
        assert np.allclose(z, c.cara.normal)
        assert np.allclose(y, (0, 0, 1)) if abs(z[2]) < 0.5 else np.allclose(x, (1, 0, 0))


def test_la_geometria_mira_hacia_fuera():
    """Los triángulos encierran el volumen con signo +: la tableta sabe qué lado es el de fuera."""
    p = CAJA.con(Extrusion(caras_visibles(CAJA.compilar(), CAMARA)[0].cara, Circ(0, 0, 10), 15, "resta")).compilar()
    v = 0.0
    for c in geometria(p)["caras"]:
        for t in c["t"]:
            a, b, d = (np.array(c["v"][k]) for k in t)
            v += a @ np.cross(b, d) / 6
    assert v == pytest.approx(p.volume, rel=0.01)


def test_salir_con_un_garabato_avisa_una_vez_y_luego_lo_descarta():
    s = sesion()
    s.abrir_croquis(0, s.version)
    s.trazo_croquis("a", [(0, 0), (20, 0), (25, 14)])
    assert not s.salir_de_cara() and s.croquis is not None
    assert s.salir_de_cara() and s.croquis is None


def test_un_dibujo_fuera_de_la_cara_no_se_hace():
    s = sesion()
    dibujar(s, 0, Circ(300, 0, 10))
    s.salir_de_cara()
    with pytest.raises(ValueError):
        s.confirmar_perfil("suma", 10)
    assert len(s.programa.operaciones) == 1 and s.croquis.perfil is not None


def test_version_vieja_no_abre_cara():
    assert not sesion().abrir_croquis(0, 0)


def test_lo_que_se_quita_en_2d_no_vuelve_como_propuesta():
    """Cortar en 2D una esquina dibujada en la isométrica no deja trazos «sin explicar»; deshacer los recupera."""
    s = sesion(Programa())
    for i, t in enumerate(CAMARA.aristas_visibles(CAJA.compilar())):
        s.trazo(f"t{i}", t)
    s.recibir_lectura(*(lambda f: (f, Sesion.leer(f)))(s.foto()))
    s.confirmar()
    arriba = next(i for i, c in enumerate(caras_visibles(s.programa.compilar(), None)) if c.cara.normal[2] > 0.9)
    dibujar(s, arriba, Rect(35, -25, 50, 30))
    s.salir_de_cara()
    s.confirmar_perfil("resta", None)
    f = s.foto()
    assert f is None or not [c for c in Sesion.leer(f) if c.fiable]
    s.deshacer_operacion()
    assert len(s.programa.operaciones) == 1 and all(n == 1 for n in s.resueltos.values())     # solo lo que explica la caja
    s.deshacer_operacion()
    assert not s.resueltos


def test_servidor_cara_dibujo_salir_empujar():
    from codesign2.servidor import Servidor

    async def prueba():
        srv = Servidor("t", solidworks=False, grabar=False)
        srv.sesion.programa, srv.sesion.version = CAJA, 1
        enviados = []

        async def enviar(m): enviados.append(m)
        srv.enviar = enviar
        await srv.recibir({"t": "cara", "i": 2, "version": 1})
        c = srv.sesion.croquis
        for t in a_mano(Circ(0, 0, 9).contorno(), np.random.default_rng(1)):
            await srv.recibir({"t": "stroke", "croquis": True, "id": "a", "points": c.a_pantalla(t).tolist()})
        await srv.recibir({"t": "salir_cara"})
        perfil = [m for m in enviados if m["t"] == "perfil"][-1]
        await srv.recibir({"t": "si_perfil", "id": perfil["id"], "modo": "resta", "distancia": 5})
        await srv.recibir({"t": "si_perfil", "id": perfil["id"], "modo": "resta", "distancia": 5})    # doble toque
        srv.temporizador.cancel()
        return srv.sesion.programa.operaciones
    ops = asyncio.run(prueba())
    assert len(ops) == 2 and ops[1].modo == "resta" and ops[1].distancia == 5


def formas():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))
    from eval_contornos import FORMAS, firma
    return FORMAS, firma


@pytest.mark.parametrize("nombre", ["rectángulo", "círculo", "triángulo", "equilátero", "L", "hexágono", "rect. girado",
                                    "ranura", "redondeado", "media luna", "curva libre"])
def test_cada_forma_dibujada_a_mano_se_lee(nombre):
    from codesign2.contornos import leer_contorno
    FORMAS, firma = formas()
    f = FORMAS[nombre]
    bien = sum(firma(leer_contorno(a_mano(f.contorno(), np.random.default_rng(k), 0.008, k % 2 == 0)) or f) == firma(f)
               for k in range(6))
    assert bien >= 5


def test_contorno_con_agujero_y_plan_de_solidworks():
    from codesign2.programa import a_dict, desde_dict
    from codesign2.solidworks import plan
    s = sesion()
    dibujar(s, 0, Rect(0, 0, 40, 30))
    for t in a_mano(Circ(5, 0, 6).contorno(), np.random.default_rng(3)):
        s.trazo_croquis("agujero", s.croquis.a_pantalla(t))
    assert s.salir_de_cara() and len(s.croquis.perfil.huecos) == 1
    v = s.programa.compilar().volume
    s.confirmar_perfil("suma", 10)
    assert s.programa.compilar().volume - v == pytest.approx((1200 - np.pi * 36) * 10, rel=0.08)
    assert desde_dict(a_dict(s.programa)) .compilar().volume == pytest.approx(s.programa.compilar().volume)
    lazos = plan(s.programa, y_arriba=True)[1].croquis["lazos"]
    assert [len(x) for x in lazos] == [4, 1] and lazos[1][0][0] == "C"


def test_una_raya_o_un_dibujo_abierto_no_es_un_contorno():
    from codesign2.contornos import leer_contorno
    assert leer_contorno([np.array([(0, 0), (40, 1.0)])]) is None
    assert leer_contorno([np.array([(0, 0), (40, 0), (40, 30.0)])]) is None
