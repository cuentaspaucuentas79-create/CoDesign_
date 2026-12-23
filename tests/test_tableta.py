"""La sesión de la tableta: lectura en la pausa, ✓, ✗ (sin volver a proponer lo parecido) y deshacer."""
import unittest

import numpy as np

from codesign2 import SUELO, Cara, Extrusion, Programa, Rect
from codesign2.solidworks import a_solidworks
from codesign2.tableta import CAMARA, Sesion, describir, parecidas


def trazos_de_caja(a=60.0, b=40.0, h=20.0):
    pieza = Programa((Extrusion(SUELO, Rect(0, 0, a, b), h),)).compilar()
    return CAMARA.aristas_visibles(pieza)


class TestSesion(unittest.TestCase):
    def leer(self, s):
        f = s.foto()
        self.assertTrue(s.recibir_lectura(f, Sesion.leer(f)))

    def test_caja_se_lee_y_se_confirma(self):
        s = Sesion()
        for i, t in enumerate(trazos_de_caja()):
            s.trazo(f"t{i}", t)
        self.leer(s)
        self.assertTrue(s.candidatas and s.candidatas[0].fiable)
        self.assertEqual(s.mensaje_propuesta()["fantasma"] != [], True)
        op = s.confirmar()
        self.assertEqual(op.modo, "suma")
        self.assertAlmostEqual(op.distancia, 20, delta=1.5)
        self.assertEqual(len(s.programa.operaciones), 1)

    def test_lectura_vieja_se_descarta(self):
        s = Sesion()
        s.trazo("a", trazos_de_caja()[0])
        f = s.foto()
        s.trazo("b", trazos_de_caja()[1])
        self.assertFalse(s.recibir_lectura(f, []))

    def test_rechazo_no_vuelve_ni_parecido(self):
        s = Sesion()
        for i, t in enumerate(trazos_de_caja()):
            s.trazo(f"t{i}", t)
        self.leer(s)
        primera = s.candidatas[0].operacion
        s.rechazar()
        self.leer(s)
        self.assertFalse(any(parecidas(c.operacion, primera) for c in s.candidatas))

    def test_deshacer_operacion(self):
        s = Sesion()
        for i, t in enumerate(trazos_de_caja()):
            s.trazo(f"t{i}", t)
        self.leer(s)
        s.confirmar()
        self.assertIsNotNone(s.deshacer_operacion())
        self.assertEqual(s.programa.operaciones, ())

    def test_parecidas(self):
        a = Extrusion(SUELO, Rect(0, 0, 60, 40), 20)
        self.assertTrue(parecidas(a, Extrusion(SUELO, Rect(0.5, 0, 61, 40), 21)))
        self.assertFalse(parecidas(a, Extrusion(SUELO, Rect(0, 0, 60, 40), 30)))
        self.assertFalse(parecidas(a, Extrusion(SUELO, Rect(0, 0, 60, 40), 20, "resta")))


class TestEjesComunes(unittest.TestCase):
    def test_textos_en_coordenadas_de_solidworks(self):
        op = Extrusion(Cara((0.0, -1.0, 0.0), (0.0, -30.0, 10.0)), Rect(5, 0, 20, 8), 12, "resta")
        self.assertEqual(describir(op), "Cajera 20 mm en X × 8 mm en Y, 12 mm de fondo, cara de delante (+Z), "
                                        "centro X 5; Y 10; Z 30")

    def test_la_base_casi_en_el_cero_va_al_cero(self):
        s = Sesion()
        pieza = Programa((Extrusion(SUELO, Rect(31, -20.8, 60, 40), 20),)).compilar()   # esquina en (1, −0,8)
        for i, t in enumerate(CAMARA.aristas_visibles(pieza)):
            s.trazo(f"t{i}", t)
        s.recibir_lectura(*(lambda f: (f, Sesion.leer(f)))(s.foto()))
        esquinas = s.confirmar().solido().bounding_box()
        self.assertEqual((esquinas.min.X, esquinas.max.Y, esquinas.min.Z), (0, 0, 0))

    def test_la_isometrica_de_la_tableta_es_la_de_solidworks(self):
        """X abajo a la derecha, Y arriba, Z abajo a la izquierda, como la isométrica de SolidWorks."""
        ejes_nucleo = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)      # los que dibuja app.js
        self.assertTrue(np.allclose([a_solidworks(v, True) for v in ejes_nucleo], np.eye(3)))
        x, y, z = CAMARA.proyectar(ejes_nucleo)
        self.assertTrue(x[0] > 0 > x[1] and abs(y[0]) < 1e-9 < y[1] and z[0] < 0 and z[1] < 0)


class TestServidorSolidWorksFalla(unittest.TestCase):
    def test_si_solidworks_falla_se_quita_del_programa(self):
        import asyncio
        from codesign2.puente_sw import FalloOperacion
        from codesign2.servidor import Servidor

        class SWQueFalla:
            async def pieza(self, archivo, programa):
                raise FalloOperacion(0, RuntimeError("no creó la operación"))

        async def prueba():
            srv = Servidor("t", solidworks=False, grabar=False)
            srv.sw = SWQueFalla()
            for i, t in enumerate(trazos_de_caja()):
                srv.sesion.trazo(f"t{i}", t)
            f = srv.sesion.foto()
            srv.sesion.recibir_lectura(f, Sesion.leer(f))
            await srv.recibir({"t": "si"})
            await asyncio.sleep(0.1)
            if srv.temporizador:
                srv.temporizador.cancel()
            return srv.sesion.programa.operaciones

        self.assertEqual(asyncio.run(prueba()), ())


if __name__ == "__main__":
    unittest.main()
