"""La sesión de la tableta: lectura en la pausa, ✓, ✗ (sin volver a proponer lo parecido) y deshacer."""
import unittest

import numpy as np

from codesign2 import SUELO, Extrusion, Programa, Rect
from codesign2.tableta import CAMARA, Sesion, parecidas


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



class TestServidorSolidWorksFalla(unittest.TestCase):
    def test_si_solidworks_falla_se_quita_del_programa(self):
        import asyncio
        from codesign2.servidor import Servidor

        class SWQueFalla:
            async def anadir(self, programa):
                raise RuntimeError("no creó la operación")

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
